"""Valinor FinOps Reaper - Core TTL expiration logic.

Pure domain logic with zero external I/O or network dependencies.
Adheres strictly to AGENTS.md §4 FinOps Reaper invariants.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Iterable, Mapping


@dataclass(frozen=True)
class Resource:
    """Represents a cloud or cluster resource subject to lifecycle policies."""

    id: str
    kind: str
    tags: Mapping[str, str]


def is_expired(tags: Mapping[str, str], now: datetime) -> bool:
    """Determine whether a resource has exceeded its allowed TTL.

    Rules:
    - If Environment != "ephemeral-demo", returns False immediately.
    - Validates CreatedAt: must be present, ISO-8601 formatted, and timezone-aware.
    - Validates now: must be timezone-aware.
    - TTLMinutes is parsed (default 60). Capped at 60 (cannot exceed 60).
    - Strict boundary: Expired ONLY when (now - created_at) > timedelta(minutes=ttl_minutes).
      (now - created_at == 60m) -> False.
      (now - created_at == 60m 1s) -> True.
    """
    if tags.get("Environment") != "ephemeral-demo":
        return False

    created_at_raw = tags.get("CreatedAt")
    if not created_at_raw:
        raise ValueError("Missing CreatedAt tag")

    try:
        created_at = datetime.fromisoformat(created_at_raw)
    except Exception as exc:
        raise ValueError(f"Invalid CreatedAt ISO-8601 format: {created_at_raw}") from exc

    if created_at.tzinfo is None or created_at.tzinfo.utcoffset(created_at) is None:
        raise ValueError("Naive datetime rejected; CreatedAt must have timezone")

    if now.tzinfo is None or now.tzinfo.utcoffset(now) is None:
        raise ValueError("Naive datetime rejected; now must have timezone")

    ttl_minutes_raw = tags.get("TTLMinutes", "60")
    try:
        ttl_minutes = int(ttl_minutes_raw)
    except (ValueError, TypeError):
        ttl_minutes = 60

    if ttl_minutes > 60 or ttl_minutes <= 0:
        ttl_minutes = 60

    return (now - created_at) > timedelta(minutes=ttl_minutes)


def select_expired(
    resources: Iterable[Resource],
    now: datetime,
) -> tuple[list[Resource], list[tuple[Resource, str]]]:
    """Filter resources into expired and invalid collections.

    Resources without Environment == "ephemeral-demo" are ignored.

    Returns:
        tuple of (expired_resources, invalid_resources_with_reason)
    """
    expired: list[Resource] = []
    invalid: list[tuple[Resource, str]] = []

    for resource in resources:
        if resource.tags.get("Environment") != "ephemeral-demo":
            continue

        try:
            if is_expired(resource.tags, now):
                expired.append(resource)
        except ValueError as err:
            invalid.append((resource, str(err)))

    return expired, invalid
