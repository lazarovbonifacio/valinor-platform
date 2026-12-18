"""Unit tests for Valinor FinOps Reaper core expiration logic."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from reaper.core import Resource, is_expired, select_expired


def test_not_expired_at_exactly_60_minutes() -> None:
    created_at_str = "2026-09-06T10:00:00Z"
    now = datetime(2026, 9, 6, 11, 0, 0, tzinfo=timezone.utc)
    tags = {
        "Environment": "ephemeral-demo",
        "CreatedAt": created_at_str,
        "TTLMinutes": "60",
    }

    assert not is_expired(tags, now)

    resource = Resource(id="spoke-1", kind="EKSCluster", tags=tags)
    expired, invalid = select_expired([resource], now)
    assert len(expired) == 0
    assert len(invalid) == 0


def test_expired_at_60m01s() -> None:
    created_at_str = "2026-09-06T10:00:00Z"
    now = datetime(2026, 9, 6, 11, 0, 1, tzinfo=timezone.utc)
    tags = {
        "Environment": "ephemeral-demo",
        "CreatedAt": created_at_str,
        "TTLMinutes": "60",
    }

    assert is_expired(tags, now)

    resource = Resource(id="spoke-1", kind="EKSCluster", tags=tags)
    expired, invalid = select_expired([resource], now)
    assert len(expired) == 1
    assert expired[0].id == "spoke-1"
    assert len(invalid) == 0


def test_non_utc_offset_handled() -> None:
    # 10:00:00-03:00 is 13:00:00 UTC
    created_at_str = "2026-09-06T10:00:00-03:00"

    # exactly 60 minutes later: 14:00:00 UTC
    now_60m = datetime(2026, 9, 6, 14, 0, 0, tzinfo=timezone.utc)
    tags = {
        "Environment": "ephemeral-demo",
        "CreatedAt": created_at_str,
        "TTLMinutes": "60",
    }
    assert not is_expired(tags, now_60m)

    # 60m 01s later: 14:00:01 UTC
    now_60m01s = datetime(2026, 9, 6, 14, 0, 1, tzinfo=timezone.utc)
    assert is_expired(tags, now_60m01s)


def test_ignores_resources_without_environment_tag() -> None:
    now = datetime(2026, 9, 6, 12, 0, 0, tzinfo=timezone.utc)

    # Missing Environment tag
    tags_no_env = {
        "CreatedAt": "2026-09-06T10:00:00Z",
    }
    assert not is_expired(tags_no_env, now)

    # Different Environment tag
    tags_prod = {
        "Environment": "production",
        "CreatedAt": "2026-09-06T10:00:00Z",
    }
    assert not is_expired(tags_prod, now)

    resources = [
        Resource(id="hub-cluster", kind="EKSCluster", tags=tags_prod),
        Resource(id="landing-zone", kind="VPC", tags=tags_no_env),
    ]
    expired, invalid = select_expired(resources, now)
    assert len(expired) == 0
    assert len(invalid) == 0


def test_missing_created_at_reported_not_expired() -> None:
    now = datetime(2026, 9, 6, 11, 0, 0, tzinfo=timezone.utc)
    tags = {
        "Environment": "ephemeral-demo",
    }

    with pytest.raises(ValueError, match="Missing CreatedAt tag"):
        is_expired(tags, now)

    resource = Resource(id="broken-spoke", kind="Spoke", tags=tags)
    expired, invalid = select_expired([resource], now)
    assert len(expired) == 0
    assert len(invalid) == 1
    res, reason = invalid[0]
    assert res.id == "broken-spoke"
    assert "Missing CreatedAt tag" in reason


def test_naive_datetime_rejected() -> None:
    # Naive CreatedAt
    tags_naive = {
        "Environment": "ephemeral-demo",
        "CreatedAt": "2026-09-06T10:00:00",
    }
    now_aware = datetime(2026, 9, 6, 11, 30, 0, tzinfo=timezone.utc)

    with pytest.raises(ValueError, match="Naive datetime rejected; CreatedAt must have timezone"):
        is_expired(tags_naive, now_aware)

    resource_naive = Resource(id="naive-res", kind="Spoke", tags=tags_naive)
    expired, invalid = select_expired([resource_naive], now_aware)
    assert len(expired) == 0
    assert len(invalid) == 1
    assert "Naive datetime rejected" in invalid[0][1]

    # Naive now
    tags_aware = {
        "Environment": "ephemeral-demo",
        "CreatedAt": "2026-09-06T10:00:00Z",
    }
    now_naive = datetime(2026, 9, 6, 11, 30, 0)
    with pytest.raises(ValueError, match="Naive datetime rejected; now must have timezone"):
        is_expired(tags_aware, now_naive)


def test_ttl_above_60_capped() -> None:
    created_at_str = "2026-09-06T10:00:00Z"
    tags = {
        "Environment": "ephemeral-demo",
        "CreatedAt": created_at_str,
        "TTLMinutes": "120",  # Attempt to exceed 60m cap
    }

    # At 60m: not expired
    now_60m = datetime(2026, 9, 6, 11, 0, 0, tzinfo=timezone.utc)
    assert not is_expired(tags, now_60m)

    # At 60m 1s: expired (because 120 is capped to 60)
    now_60m01s = datetime(2026, 9, 6, 11, 0, 1, tzinfo=timezone.utc)
    assert is_expired(tags, now_60m01s)


def test_invalid_iso_format_reported_in_invalid_list() -> None:
    tags = {
        "Environment": "ephemeral-demo",
        "CreatedAt": "not-a-valid-date",
    }
    now = datetime(2026, 9, 6, 11, 0, 0, tzinfo=timezone.utc)

    with pytest.raises(ValueError, match="Invalid CreatedAt ISO-8601 format"):
        is_expired(tags, now)

    resource = Resource(id="bad-iso", kind="Spoke", tags=tags)
    expired, invalid = select_expired([resource], now)
    assert len(expired) == 0
    assert len(invalid) == 1
    assert "Invalid CreatedAt ISO-8601 format" in invalid[0][1]


def test_invalid_or_negative_ttl_defaults_to_60() -> None:
    created_at_str = "2026-09-06T10:00:00Z"
    now_60m = datetime(2026, 9, 6, 11, 0, 0, tzinfo=timezone.utc)
    now_60m01s = datetime(2026, 9, 6, 11, 0, 1, tzinfo=timezone.utc)

    for invalid_ttl in ["not-a-number", "-10", "0"]:
        tags = {
            "Environment": "ephemeral-demo",
            "CreatedAt": created_at_str,
            "TTLMinutes": invalid_ttl,
        }
        assert not is_expired(tags, now_60m)
        assert is_expired(tags, now_60m01s)


def test_mixed_resource_batch_processing() -> None:
    now = datetime(2026, 9, 6, 11, 0, 1, tzinfo=timezone.utc)
    batch = [
        Resource(
            id="exp-1",
            kind="EKSCluster",
            tags={"Environment": "ephemeral-demo", "CreatedAt": "2026-09-06T10:00:00Z"},
        ),
        Resource(
            id="active-1",
            kind="EKSCluster",
            tags={"Environment": "ephemeral-demo", "CreatedAt": "2026-09-06T10:30:00Z"},
        ),
        Resource(
            id="prod-1",
            kind="EKSCluster",
            tags={"Environment": "production", "CreatedAt": "2026-09-06T00:00:00Z"},
        ),
        Resource(
            id="invalid-1",
            kind="EKSCluster",
            tags={"Environment": "ephemeral-demo", "CreatedAt": "invalid-timestamp"},
        ),
    ]

    expired, invalid = select_expired(batch, now)
    assert [r.id for r in expired] == ["exp-1"]
    assert [r.id for r, _ in invalid] == ["invalid-1"]

