"""Keycloak temporary viewer grant logic for Valinor Backstage Scaffolder."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Mapping, Protocol

EMAIL_REGEX = re.compile(r"^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+$")

DEMO_VIEWERS_GROUP = "demo-viewers"

READONLY_ALLOWED_ROLES = {
    "role:readonly",
    "readonly",
    "Viewer",
    "viewer",
    "user",
    "default-roles-valinor",
    "default-roles-master",
    "offline_access",
    "uma_authorization",
}


class SecurityError(ValueError):
    """Raised when user permissions or roles violate security restrictions."""
    pass


@dataclass(frozen=True)
class GrantResult:
    """Result of provisioning a temporary viewer in Keycloak."""
    username: str
    expires_at: datetime


class KeycloakAdmin(Protocol):
    """Protocol for interacting with Keycloak Admin REST API."""

    def get_user_by_email(self, email: str) -> dict | None:
        """Retrieve user by email address."""
        ...

    def create_user(self, user_data: dict) -> str:
        """Create a new user and return their unique user_id."""
        ...

    def update_user(self, user_id: str, user_data: dict) -> None:
        """Update an existing user by user_id."""
        ...

    def add_user_to_group(self, user_id: str, group_name: str) -> None:
        """Add a user to a Keycloak group."""
        ...

    def get_user_roles(self, user_id: str) -> list[str]:
        """Get all assigned roles for a user."""
        ...


def grant_viewer(
    email: str,
    session_id: str,
    client: KeycloakAdmin,
    now: datetime,
) -> GrantResult:
    """Provision or refresh temporary viewer access in Keycloak for an ephemeral demo.

    Args:
        email: Email address of the requester.
        session_id: Unique session identifier for the ephemeral demo.
        client: Keycloak admin client satisfying KeycloakAdmin protocol.
        now: Current timezone-aware datetime.

    Returns:
        GrantResult containing the assigned username and expires_at timestamp.

    Raises:
        ValueError: If email format is invalid or now datetime is naive.
        SecurityError: If the user possesses roles beyond read-only access.
    """
    if not isinstance(email, str) or not EMAIL_REGEX.match(email.strip()):
        raise ValueError(f"Invalid email address: {email!r}")

    if now.tzinfo is None or now.tzinfo.utcoffset(now) is None:
        raise ValueError("Datetime 'now' must be timezone-aware (tzinfo is required)")

    expires_at = now + timedelta(minutes=60)
    expires_at_iso = expires_at.isoformat()

    existing_user = client.get_user_by_email(email)

    if existing_user is None:
        username = email.split("@")[0]
        user_data = {
            "username": username,
            "email": email,
            "enabled": True,
            "attributes": {
                "expiresAt": expires_at_iso,
                "sessionId": session_id,
                "Environment": "ephemeral-demo",
            },
        }
        user_id = client.create_user(user_data)
    else:
        user_id = existing_user["id"]
        username = existing_user.get("username", email.split("@")[0])
        current_attributes = existing_user.get("attributes") or {}
        updated_attributes = dict(current_attributes)
        updated_attributes.update({
            "expiresAt": expires_at_iso,
            "sessionId": session_id,
            "Environment": "ephemeral-demo",
        })
        user_data = {
            "enabled": True,
            "attributes": updated_attributes,
        }
        client.update_user(user_id, user_data)

    client.add_user_to_group(user_id, DEMO_VIEWERS_GROUP)

    # Validate that user has no privileged roles beyond read-only
    assigned_roles = client.get_user_roles(user_id)
    forbidden_roles = [r for r in assigned_roles if r not in READONLY_ALLOWED_ROLES]
    if forbidden_roles:
        raise SecurityError(
            f"User {user_id} has privileged or unauthorized roles beyond read-only: {forbidden_roles}"
        )

    return GrantResult(username=username, expires_at=expires_at)
