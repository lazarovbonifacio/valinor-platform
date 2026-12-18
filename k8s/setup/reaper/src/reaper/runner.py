"""Valinor FinOps Reaper - Runner and Orchestration."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import logging
from typing import Sequence

from reaper.core import Resource, select_expired
from reaper.ports import AuditPort, IdentityPort, ResourceProvider

logger = logging.getLogger("reaper.runner")


@dataclass(frozen=True)
class RunReport:
    """Report of actions taken during a reaper reconciliation run."""

    destroyed: list[Resource] = field(default_factory=list)
    failed: list[tuple[Resource, str]] = field(default_factory=list)
    invalid: list[tuple[Resource, str]] = field(default_factory=list)


def run_once(
    providers: Sequence[ResourceProvider],
    identity: IdentityPort,
    audit: AuditPort,
    now: datetime,
) -> RunReport:
    """Execute a single reconciliation cycle across all configured providers.

    Ordering per resource (AGENTS.md §4):
    1. Destroy resource (`provider.destroy(r)`)
    2. Disable user in Keycloak (`identity.disable_user(owner_email)`)
    3. Log audit event `ttl_expired` in Loki (`audit.log("ttl_expired", owner=..., resource_id=...)`)

    Invariants:
    - If `destroy(r)` fails, capture in `failed: list[tuple[Resource, str]]`.
    - Do NOT disable user if resource destruction fails.
    - Provider failure isolation: errors in one provider or resource do not abort others.
    - Owner deduplication: `disable_user` is called at most once per owner across all resources.
    """
    destroyed: list[Resource] = []
    failed: list[tuple[Resource, str]] = []
    invalid: list[tuple[Resource, str]] = []
    disabled_owners: set[str] = set()

    for provider in providers:
        try:
            resources = provider.list_resources()
        except Exception:
            # Provider failure isolation: do not abort remaining providers
            continue

        expired_resources, invalid_resources = select_expired(resources, now)
        invalid.extend(invalid_resources)

        for resource in expired_resources:
            try:
                provider.destroy(resource)
            except Exception as exc:
                failed.append((resource, str(exc)))
                continue

            destroyed.append(resource)

            owner = resource.tags.get("OwnerEmail")
            if owner and owner not in disabled_owners:
                try:
                    identity.disable_user(owner)
                    disabled_owners.add(owner)
                except Exception as exc:
                    logger.error(
                        "Failed to disable Keycloak user %s for resource %s: %s",
                        owner,
                        resource.id,
                        exc,
                    )

            try:
                audit.log("ttl_expired", owner=owner or "", resource_id=resource.id)
            except Exception as exc:
                logger.warning(
                    "Failed to emit Loki audit event for resource %s: %s",
                    resource.id,
                    exc,
                )

    return RunReport(
        destroyed=destroyed,
        failed=failed,
        invalid=invalid,
    )
