"""Unit tests for Valinor FinOps Reaper adapters.

Verifies protocol compliance and behavior with mocked SDK clients.
"""

from __future__ import annotations

import io
import json
from typing import Any
from unittest.mock import MagicMock
import urllib.error

import pytest

from reaper.adapters import (
    AwsResourceProvider,
    AzureResourceProvider,
    GcpResourceProvider,
    KeycloakIdentityAdapter,
    KubernetesResourceProvider,
    LokiAuditAdapter,
    OciResourceProvider,
)
from reaper.adapters.keycloak import KeycloakError, client_credentials_token_provider
from reaper.core import Resource
from reaper.ports import AuditPort, IdentityPort, ResourceProvider


def test_adapters_satisfy_runtime_checkable_protocols() -> None:
    """All provider and port adapters must satisfy their respective protocols."""
    assert isinstance(AwsResourceProvider(), ResourceProvider)
    assert isinstance(GcpResourceProvider(), ResourceProvider)
    assert isinstance(AzureResourceProvider(), ResourceProvider)
    assert isinstance(OciResourceProvider(), ResourceProvider)
    assert isinstance(KubernetesResourceProvider(), ResourceProvider)
    assert isinstance(KeycloakIdentityAdapter(), IdentityPort)
    assert isinstance(LokiAuditAdapter(), AuditPort)


def test_aws_provider_list_and_destroy() -> None:
    """AwsResourceProvider maps ResourceTagMappingList and dispatches destroy."""
    tagging_mock = MagicMock()
    tagging_mock.get_resources.return_value = {
        "ResourceTagMappingList": [
            {
                "ResourceARN": "arn:aws:ec2:us-east-1:123456789012:instance/i-1234567890abcdef0",
                "Tags": [
                    {"Key": "Environment", "Value": "ephemeral-demo"},
                    {"Key": "OwnerEmail", "Value": "aws-user@valinor.local"},
                    {"Key": "CreatedAt", "Value": "2026-09-06T10:00:00Z"},
                    {"Key": "TTLMinutes", "Value": "60"},
                ],
            }
        ]
    }
    ec2_mock = MagicMock()

    provider = AwsResourceProvider(tagging_client=tagging_mock, ec2_client=ec2_mock)
    resources = provider.list_resources()

    assert len(resources) == 1
    res = resources[0]
    assert res.id == "arn:aws:ec2:us-east-1:123456789012:instance/i-1234567890abcdef0"
    assert res.kind == "ec2"
    assert res.tags["OwnerEmail"] == "aws-user@valinor.local"

    provider.destroy(res)
    ec2_mock.terminate_instances.assert_called_once_with(InstanceIds=[res.id])


def test_kubernetes_provider_list_and_destroy() -> None:
    """KubernetesResourceProvider lists ephemeral namespaces and calls delete_namespace."""
    core_mock = MagicMock()
    ns_mock = MagicMock()
    ns_mock.metadata.name = "ephemeral-demo-spoke-1"
    ns_mock.metadata.labels = {"Environment": "ephemeral-demo"}
    ns_mock.metadata.annotations = {
        "CreatedAt": "2026-09-06T10:00:00Z",
        "TTLMinutes": "60",
        "OwnerEmail": "k8s-eval@valinor.local",
    }
    ns_list_mock = MagicMock()
    ns_list_mock.items = [ns_mock]
    core_mock.list_namespace.return_value = ns_list_mock

    provider = KubernetesResourceProvider(core_api=core_mock)
    resources = provider.list_resources()

    assert len(resources) == 1
    res = resources[0]
    assert res.id == "ephemeral-demo-spoke-1"
    assert res.kind == "Namespace"
    assert res.tags["OwnerEmail"] == "k8s-eval@valinor.local"

    provider.destroy(res)
    core_mock.delete_namespace.assert_called_once_with(name="ephemeral-demo-spoke-1")


def test_keycloak_adapter_disable_user() -> None:
    """KeycloakIdentityAdapter searches user by email and updates enabled=False."""
    http_client = MagicMock()
    user_search_resp = MagicMock()
    user_search_resp.json.return_value = [{"id": "user-uuid-123", "email": "test@demo.local"}]
    http_client.get.return_value = user_search_resp

    adapter = KeycloakIdentityAdapter(
        base_url="http://keycloak.identity.svc:8080",
        realm="valinor",
        http_client=http_client,
    )
    adapter.disable_user("test@demo.local")

    http_client.get.assert_called_once()
    http_client.put.assert_called_once_with(
        "http://keycloak.identity.svc:8080/admin/realms/valinor/users/user-uuid-123",
        json={"enabled": False},
    )


def test_loki_adapter_log() -> None:
    """LokiAuditAdapter formats payload according to Loki push API specification."""
    http_client = MagicMock()
    adapter = LokiAuditAdapter(
        base_url="http://loki.monitoring.svc:3100",
        http_client=http_client,
    )

    adapter.log("ttl_expired", owner="alice@valinor.local", resource_id="res-01")

    http_client.post.assert_called_once()
    call_args = http_client.post.call_args
    assert call_args[0][0] == "http://loki.monitoring.svc:3100/loki/api/v1/push"
    json_payload = call_args[1]["json"]
    assert "streams" in json_payload
    stream_entry = json_payload["streams"][0]
    assert stream_entry["stream"]["job"] == "valinor-reaper"
    assert stream_entry["stream"]["event"] == "ttl_expired"
    log_content = stream_entry["values"][0][1]
    assert '"event": "ttl_expired"' in log_content
    assert '"owner": "alice@valinor.local"' in log_content
    assert '"resource_id": "res-01"' in log_content


class _FakeHTTPResponse:
    def __init__(self, payload: Any) -> None:
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self) -> _FakeHTTPResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


def test_keycloak_client_credentials_token_provider_caches_and_refreshes() -> None:
    """Token provider fetches via client_credentials, caches, and refreshes near expiry."""
    calls: list[Any] = []
    now = [100.0]

    def fake_urlopen(req: Any, timeout: float = 10.0) -> _FakeHTTPResponse:
        calls.append((req.full_url, req.get_method(), req.data))
        return _FakeHTTPResponse({"access_token": f"tok-{len(calls)}", "expires_in": 60})

    provider = client_credentials_token_provider(
        base_url="http://keycloak.local:8080",
        realm="valinor",
        client_id="valinor-grant",
        client_secret="s3cr3t",
        urlopen=fake_urlopen,
        clock=lambda: now[0],
    )

    assert provider() == "tok-1"
    assert provider() == "tok-1"
    assert len(calls) == 1

    # Advance past refresh window (60 - 30 = 30s)
    now[0] = 135.0
    assert provider() == "tok-2"
    assert len(calls) == 2


def test_keycloak_adapter_stdlib_uses_token_provider_and_raises_on_errors() -> None:
    """Stdlib path uses token_provider and raises KeycloakError instead of swallowing 401/500."""
    requests_seen: list[tuple[str, str, str | None]] = []

    def fake_urlopen(req: Any, timeout: float = 10.0) -> _FakeHTTPResponse:
        requests_seen.append((req.get_method(), req.full_url, req.get_header("Authorization")))
        if req.get_method() == "GET":
            return _FakeHTTPResponse([{"id": "u-42", "email": "dev@valinor.local"}])
        return _FakeHTTPResponse({})

    adapter = KeycloakIdentityAdapter(
        base_url="http://keycloak.local:8080",
        realm="valinor",
        token_provider=lambda: "fresh-jwt",
        urlopen=fake_urlopen,
    )
    adapter.disable_user("dev@valinor.local")

    assert len(requests_seen) == 2
    assert requests_seen[0][0] == "GET"
    assert requests_seen[0][2] == "Bearer fresh-jwt"
    assert requests_seen[1][0] == "PUT"
    assert requests_seen[1][1].endswith("/admin/realms/valinor/users/u-42")
    assert requests_seen[1][2] == "Bearer fresh-jwt"

    # Missing credentials must raise KeycloakError
    unconfigured = KeycloakIdentityAdapter(base_url="http://keycloak.local:8080", realm="valinor")
    with pytest.raises(KeycloakError, match="not configured"):
        unconfigured.disable_user("dev@valinor.local")

    # HTTP 401 must raise KeycloakError instead of silently returning
    def unauthorized_urlopen(req: Any, timeout: float = 10.0) -> Any:
        raise urllib.error.HTTPError(
            req.full_url, 401, "Unauthorized", {}, io.BytesIO(b"")
        )

    failing = KeycloakIdentityAdapter(
        base_url="http://keycloak.local:8080",
        realm="valinor",
        token="expired-jwt",
        urlopen=unauthorized_urlopen,
    )
    with pytest.raises(KeycloakError, match="HTTP 401"):
        failing.disable_user("dev@valinor.local")
