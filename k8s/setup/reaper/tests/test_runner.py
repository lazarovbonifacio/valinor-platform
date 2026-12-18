"""Unit tests for Valinor FinOps Reaper runner and orchestration invariants.

Adheres strictly to AGENTS.md §4 and Task 11 specifications.
"""

from __future__ import annotations

from datetime import datetime, timezone
import pytest

from reaper.core import Resource
from reaper.ports import AuditPort, IdentityPort, ResourceProvider
from reaper.runner import RunReport, run_once


class FakeResourceProvider:
    """Fake ResourceProvider tracking actions and supporting simulated failures."""

    def __init__(
        self,
        resources: list[Resource],
        actions_log: list[str] | None = None,
        fail_ids: set[str] | None = None,
        fail_list: bool = False,
    ) -> None:
        self.resources = list(resources)
        self.actions_log = actions_log if actions_log is not None else []
        self.fail_ids = set(fail_ids or [])
        self.fail_list = fail_list
        self.destroyed_resources: list[Resource] = []

    def list_resources(self) -> list[Resource]:
        if self.fail_list:
            raise RuntimeError("Cloud provider list API failure")
        return list(self.resources)

    def destroy(self, r: Resource) -> None:
        if r.id in self.fail_ids:
            raise RuntimeError(f"Failed to destroy resource {r.id}")
        self.actions_log.append(f"destroy:{r.id}")
        self.destroyed_resources.append(r)


class FakeIdentityPort:
    """Fake IdentityPort tracking disabled users and call order."""

    def __init__(self, actions_log: list[str] | None = None) -> None:
        self.actions_log = actions_log if actions_log is not None else []
        self.disabled_users: list[str] = []

    def disable_user(self, email: str) -> None:
        self.actions_log.append(f"disable_user:{email}")
        self.disabled_users.append(email)


class FakeAuditPort:
    """Fake AuditPort tracking audit events and call order."""

    def __init__(self, actions_log: list[str] | None = None) -> None:
        self.actions_log = actions_log if actions_log is not None else []
        self.events: list[tuple[str, dict[str, str]]] = []

    def log(self, event: str, **fields: str) -> None:
        self.actions_log.append(f"audit:{event}:{fields.get('resource_id', '')}")
        self.events.append((event, fields))


@pytest.fixture
def now() -> datetime:
    return datetime(2026, 9, 6, 12, 0, 0, tzinfo=timezone.utc)


def test_destroys_then_disables_user_then_audits_in_order(now: datetime) -> None:
    """AGENTS.md §4: Ordem de encerramento:

    destruir infraestrutura -> desabilitar usuário -> registrar ttl_expired no Loki.
    """
    actions_log: list[str] = []
    resource = Resource(
        id="spoke-cluster-01",
        kind="SpokeCluster",
        tags={
            "Environment": "ephemeral-demo",
            "CreatedAt": "2026-09-06T10:00:00Z",  # 2 hours ago (expired)
            "TTLMinutes": "60",
            "OwnerEmail": "user@example.com",
        },
    )

    provider = FakeResourceProvider([resource], actions_log=actions_log)
    identity = FakeIdentityPort(actions_log=actions_log)
    audit = FakeAuditPort(actions_log=actions_log)

    report = run_once([provider], identity, audit, now)

    assert actions_log == [
        "destroy:spoke-cluster-01",
        "disable_user:user@example.com",
        "audit:ttl_expired:spoke-cluster-01",
    ]
    assert report.destroyed == [resource]
    assert report.failed == []
    assert report.invalid == []


def test_user_not_disabled_if_destroy_fails_and_retried_next_run(now: datetime) -> None:
    """AGENTS.md §4: Se a destruição falhar, o usuário permanece habilitado

    para nova tentativa no próximo ciclo.
    """
    resource = Resource(
        id="spoke-cluster-02",
        kind="SpokeCluster",
        tags={
            "Environment": "ephemeral-demo",
            "CreatedAt": "2026-09-06T10:00:00Z",
            "TTLMinutes": "60",
            "OwnerEmail": "retry@example.com",
        },
    )

    # First cycle: destroy fails
    provider = FakeResourceProvider([resource], fail_ids={"spoke-cluster-02"})
    identity = FakeIdentityPort()
    audit = FakeAuditPort()

    report1 = run_once([provider], identity, audit, now)

    assert len(report1.failed) == 1
    assert report1.failed[0][0].id == "spoke-cluster-02"
    assert "Failed to destroy resource spoke-cluster-02" in report1.failed[0][1]
    assert report1.destroyed == []
    # User must NOT be disabled on destruction failure
    assert identity.disabled_users == []
    assert audit.events == []

    # Second cycle (next run): provider recovers, destruction succeeds
    provider.fail_ids.clear()
    report2 = run_once([provider], identity, audit, now)

    assert report2.destroyed == [resource]
    assert report2.failed == []
    # Now user is disabled and audit event logged
    assert identity.disabled_users == ["retry@example.com"]
    assert len(audit.events) == 1
    assert audit.events[0][0] == "ttl_expired"


def test_one_provider_failure_does_not_stop_others(now: datetime) -> None:
    """Errors in one provider or resource must not abort remaining providers/resources."""
    res_a = Resource(
        id="aws-vpc-fail",
        kind="Vpc",
        tags={
            "Environment": "ephemeral-demo",
            "CreatedAt": "2026-09-06T10:00:00Z",
            "TTLMinutes": "60",
            "OwnerEmail": "owner-a@example.com",
        },
    )
    res_b = Resource(
        id="gcp-gke-ok",
        kind="Cluster",
        tags={
            "Environment": "ephemeral-demo",
            "CreatedAt": "2026-09-06T10:00:00Z",
            "TTLMinutes": "60",
            "OwnerEmail": "owner-b@example.com",
        },
    )

    provider_a = FakeResourceProvider([res_a], fail_ids={"aws-vpc-fail"})
    provider_b = FakeResourceProvider([res_b])
    identity = FakeIdentityPort()
    audit = FakeAuditPort()

    report = run_once([provider_a, provider_b], identity, audit, now)

    assert len(report.failed) == 1
    assert report.failed[0][0] == res_a
    assert report.destroyed == [res_b]
    assert "owner-b@example.com" in identity.disabled_users
    assert "owner-a@example.com" not in identity.disabled_users
    assert any(fields.get("resource_id") == "gcp-gke-ok" for _, fields in audit.events)


def test_one_provider_list_failure_does_not_stop_other_providers(now: datetime) -> None:
    """A complete API failure on provider.list_resources() is isolated."""
    res_b = Resource(
        id="k8s-ns-ok",
        kind="Namespace",
        tags={
            "Environment": "ephemeral-demo",
            "CreatedAt": "2026-09-06T10:00:00Z",
            "TTLMinutes": "60",
            "OwnerEmail": "owner-k8s@example.com",
        },
    )

    provider_broken = FakeResourceProvider([], fail_list=True)
    provider_healthy = FakeResourceProvider([res_b])
    identity = FakeIdentityPort()
    audit = FakeAuditPort()

    report = run_once([provider_broken, provider_healthy], identity, audit, now)

    assert report.destroyed == [res_b]
    assert identity.disabled_users == ["owner-k8s@example.com"]


def test_disable_user_called_once_per_owner_when_multiple_resources(now: datetime) -> None:
    """AGENTS.md §4: Owner deduplication:

    disable_user is called exactly once per owner even when multiple resources expire.
    """
    res1 = Resource(
        id="res-alice-1",
        kind="Vpc",
        tags={
            "Environment": "ephemeral-demo",
            "CreatedAt": "2026-09-06T10:00:00Z",
            "TTLMinutes": "60",
            "OwnerEmail": "alice@example.com",
        },
    )
    res2 = Resource(
        id="res-alice-2",
        kind="Cluster",
        tags={
            "Environment": "ephemeral-demo",
            "CreatedAt": "2026-09-06T10:00:00Z",
            "TTLMinutes": "60",
            "OwnerEmail": "alice@example.com",
        },
    )
    res3 = Resource(
        id="res-bob-1",
        kind="Namespace",
        tags={
            "Environment": "ephemeral-demo",
            "CreatedAt": "2026-09-06T10:00:00Z",
            "TTLMinutes": "60",
            "OwnerEmail": "bob@example.com",
        },
    )

    provider = FakeResourceProvider([res1, res2, res3])
    identity = FakeIdentityPort()
    audit = FakeAuditPort()

    report = run_once([provider], identity, audit, now)

    assert len(report.destroyed) == 3
    # Alice must be disabled only once
    assert identity.disabled_users.count("alice@example.com") == 1
    assert identity.disabled_users.count("bob@example.com") == 1
    assert len(identity.disabled_users) == 2


def test_audit_event_is_ttl_expired(now: datetime) -> None:
    """Audit log must record event 'ttl_expired' with owner and resource_id fields."""
    resource = Resource(
        id="spoke-eval-99",
        kind="SpokeCluster",
        tags={
            "Environment": "ephemeral-demo",
            "CreatedAt": "2026-09-06T10:00:00Z",
            "TTLMinutes": "60",
            "OwnerEmail": "auditor@company.org",
        },
    )

    provider = FakeResourceProvider([resource])
    identity = FakeIdentityPort()
    audit = FakeAuditPort()

    run_once([provider], identity, audit, now)

    assert len(audit.events) == 1
    event_name, fields = audit.events[0]
    assert event_name == "ttl_expired"
    assert fields["owner"] == "auditor@company.org"
    assert fields["resource_id"] == "spoke-eval-99"


def test_invalid_resources_captured_in_report(now: datetime) -> None:
    """Resources with invalid or missing CreatedAt are added to report.invalid and not destroyed."""
    valid_res = Resource(
        id="valid-res",
        kind="Namespace",
        tags={
            "Environment": "ephemeral-demo",
            "CreatedAt": "2026-09-06T10:00:00Z",
            "TTLMinutes": "60",
            "OwnerEmail": "valid@example.com",
        },
    )
    invalid_res = Resource(
        id="invalid-res",
        kind="Namespace",
        tags={
            "Environment": "ephemeral-demo",
            "CreatedAt": "not-a-date",
            "OwnerEmail": "invalid@example.com",
        },
    )

    provider = FakeResourceProvider([valid_res, invalid_res])
    identity = FakeIdentityPort()
    audit = FakeAuditPort()

    report = run_once([provider], identity, audit, now)

    assert report.destroyed == [valid_res]
    assert len(report.invalid) == 1
    assert report.invalid[0][0] == invalid_res
    assert "Invalid CreatedAt ISO-8601 format" in report.invalid[0][1]
