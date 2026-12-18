"""Unit tests for Keycloak temporary viewer grant."""

from __future__ import annotations

import copy
import uuid
from datetime import datetime, timezone, timedelta
import pytest

from grant import GrantResult, KeycloakAdmin, SecurityError, grant_viewer


class FakeKeycloakAdmin:
    """In-memory fake implementation of KeycloakAdmin protocol."""

    def __init__(
        self,
        users: list[dict] | None = None,
        roles: dict[str, list[str]] | None = None,
        groups: dict[str, set[str]] | None = None,
    ):
        self.users: dict[str, dict] = {}
        self.user_roles: dict[str, list[str]] = {}
        self.user_groups: dict[str, set[str]] = {}

        if users:
            for u in users:
                user_id = u["id"]
                self.users[user_id] = copy.deepcopy(u)
                self.user_groups[user_id] = set()

        if roles:
            self.user_roles = copy.deepcopy(roles)

        if groups:
            self.user_groups = copy.deepcopy(groups)

    def get_user_by_email(self, email: str) -> dict | None:
        for u in self.users.values():
            if u.get("email") == email:
                return copy.deepcopy(u)
        return None

    def create_user(self, user_data: dict) -> str:
        user_id = str(uuid.uuid4())
        created = copy.deepcopy(user_data)
        created["id"] = user_id
        self.users[user_id] = created
        if user_id not in self.user_groups:
            self.user_groups[user_id] = set()
        return user_id

    def update_user(self, user_id: str, user_data: dict) -> None:
        if user_id not in self.users:
            raise KeyError(f"User {user_id} not found")
        self.users[user_id].update(copy.deepcopy(user_data))

    def add_user_to_group(self, user_id: str, group_name: str) -> None:
        if user_id not in self.user_groups:
            self.user_groups[user_id] = set()
        self.user_groups[user_id].add(group_name)

    def get_user_roles(self, user_id: str) -> list[str]:
        return list(self.user_roles.get(user_id, []))


def test_creates_user_in_demo_viewers_group():
    """Test creation of a new temporary viewer in demo-viewers group."""
    client = FakeKeycloakAdmin()
    now = datetime(2026, 11, 26, 10, 0, 0, tzinfo=timezone.utc)
    email = "dev@valinor.local"
    session_id = "demo-session-42"

    result = grant_viewer(email=email, session_id=session_id, client=client, now=now)

    assert isinstance(result, GrantResult)
    assert result.username == "dev"
    assert result.expires_at == now + timedelta(minutes=60)

    # Verify user in client
    user = client.get_user_by_email(email)
    assert user is not None
    user_id = user["id"]
    assert user["username"] == "dev"
    assert user["email"] == email
    assert user["enabled"] is True
    assert user["attributes"]["sessionId"] == "demo-session-42"
    assert user["attributes"]["Environment"] == "ephemeral-demo"
    assert user["attributes"]["expiresAt"] == (now + timedelta(minutes=60)).isoformat()

    # Verify group membership
    assert "demo-viewers" in client.user_groups[user_id]


def test_resubmit_same_email_reuses_user_and_resets_expiry():
    """Test that resubmitting with existing email reuses user and updates expiry."""
    client = FakeKeycloakAdmin()
    t0 = datetime(2026, 11, 26, 10, 0, 0, tzinfo=timezone.utc)
    email = "existing.user@valinor.local"

    # First grant
    res1 = grant_viewer(email=email, session_id="sess-001", client=client, now=t0)
    user1 = client.get_user_by_email(email)
    assert user1 is not None
    original_id = user1["id"]
    assert len(client.users) == 1

    # Simulate user being disabled after session expiration
    client.users[original_id]["enabled"] = False

    # Second grant 30 minutes later with new session
    t1 = t0 + timedelta(minutes=30)
    res2 = grant_viewer(email=email, session_id="sess-002", client=client, now=t1)

    assert res2.username == res1.username
    assert res2.expires_at == t1 + timedelta(minutes=60)
    assert len(client.users) == 1  # Reused, no duplicate

    updated_user = client.get_user_by_email(email)
    assert updated_user["id"] == original_id
    assert updated_user["attributes"]["sessionId"] == "sess-002"
    assert updated_user["attributes"]["expiresAt"] == (t1 + timedelta(minutes=60)).isoformat()
    assert updated_user["enabled"] is True  # Re-activated
    assert "demo-viewers" in client.user_groups[original_id]


def test_invalid_email_rejected():
    """Test that invalid email formats and naive datetime are rejected."""
    client = FakeKeycloakAdmin()
    now = datetime(2026, 11, 26, 10, 0, 0, tzinfo=timezone.utc)

    invalid_emails = [
        "not-an-email",
        "missing-domain@",
        "@no-local-part.com",
        "no-tld@domain",
        "spaces in@domain.com",
        "",
        None,
    ]

    for inv_email in invalid_emails:
        with pytest.raises(ValueError):
            grant_viewer(email=inv_email, session_id="sess-1", client=client, now=now)

    # Naive datetime rejection
    naive_now = datetime(2026, 11, 26, 10, 0, 0)
    with pytest.raises(ValueError, match="timezone-aware"):
        grant_viewer(email="valid@valinor.local", session_id="sess-1", client=client, now=naive_now)


def test_no_roles_beyond_readonly():
    """Test enforcement that users cannot have privileged or admin roles beyond readonly."""
    # Pre-existing user with admin role
    admin_user = {
        "id": "admin-uid-1",
        "username": "admin-user",
        "email": "admin@valinor.local",
        "enabled": True,
        "attributes": {},
    }
    client_with_admin = FakeKeycloakAdmin(
        users=[admin_user],
        roles={"admin-uid-1": ["admin", "role:readonly"]},
    )
    now = datetime(2026, 11, 26, 10, 0, 0, tzinfo=timezone.utc)

    with pytest.raises((SecurityError, ValueError)):
        grant_viewer(
            email="admin@valinor.local",
            session_id="sess-admin",
            client=client_with_admin,
            now=now,
        )

    # Pre-existing user with safe/readonly roles
    readonly_user = {
        "id": "viewer-uid-1",
        "username": "viewer-user",
        "email": "viewer@valinor.local",
        "enabled": True,
        "attributes": {},
    }
    client_with_readonly = FakeKeycloakAdmin(
        users=[readonly_user],
        roles={"viewer-uid-1": ["role:readonly", "Viewer", "user", "offline_access"]},
    )

    result = grant_viewer(
        email="viewer@valinor.local",
        session_id="sess-viewer",
        client=client_with_readonly,
        now=now,
    )
    assert result.username == "viewer-user"
    assert result.expires_at == now + timedelta(minutes=60)
