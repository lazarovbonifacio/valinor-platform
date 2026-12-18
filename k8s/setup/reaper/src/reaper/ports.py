"""Valinor FinOps Reaper - Ports and Protocols."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from reaper.core import Resource


@runtime_checkable
class ResourceProvider(Protocol):
    """Protocol for cloud/cluster resource providers."""

    def list_resources(self) -> list[Resource]:
        """List all discoverable resources managed by this provider."""
        ...

    def destroy(self, r: Resource) -> None:
        """Destroy the given resource."""
        ...


@runtime_checkable
class IdentityPort(Protocol):
    """Protocol for identity and access management providers."""

    def disable_user(self, email: str) -> None:
        """Disable user account by email address (idempotent)."""
        ...


@runtime_checkable
class AuditPort(Protocol):
    """Protocol for structured audit logging."""

    def log(self, event: str, **fields: str) -> None:
        """Record an audit event with associated metadata fields."""
        ...
