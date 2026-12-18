"""Stdlib HTTP client for Keycloak Admin REST API and OIDC client credentials."""

from __future__ import annotations

import http.client
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Mapping


# Built-in Keycloak self-service clients grant default profile/account management
# roles (e.g. view-profile, manage-account) that are not administrative privileges.
_SELF_SERVICE_CLIENT_IDS = frozenset({"account", "account-console"})


class KeycloakError(RuntimeError):
    """Raised on upstream Keycloak HTTP, connectivity, or protocol errors."""


def client_credentials_token_provider(
    base_url: str,
    realm: str,
    client_id: str,
    client_secret: str,
    urlopen: Callable[..., Any] = urllib.request.urlopen,
    timeout: float = 10.0,
    clock: Callable[[], float] = time.monotonic,
) -> Callable[[], str]:
    """Return a callable that provides a cached Keycloak service-account bearer token."""
    if not client_id or not client_secret:
        raise KeycloakError("Keycloak client credentials must be configured")

    token_url = (
        f"{base_url.rstrip('/')}/realms/"
        f"{urllib.parse.quote(realm, safe='')}/protocol/openid-connect/token"
    )
    lock = threading.Lock()
    cached_token: str | None = None
    refresh_after: float = 0.0

    def _get_token() -> str:
        nonlocal cached_token, refresh_after
        with lock:
            now = clock()
            if cached_token is not None and now < refresh_after:
                return cached_token

            form = urllib.parse.urlencode(
                {
                    "grant_type": "client_credentials",
                    "client_id": client_id,
                    "client_secret": client_secret,
                }
            ).encode("utf-8")
            req = urllib.request.Request(
                token_url,
                data=form,
                headers={
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Accept": "application/json",
                },
                method="POST",
            )
            try:
                with urlopen(req, timeout=timeout) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                raise KeycloakError(
                    f"Failed to obtain Keycloak access token (HTTP {exc.code})"
                ) from None
            except (
                urllib.error.URLError,
                http.client.HTTPException,
                OSError,
                UnicodeDecodeError,
                json.JSONDecodeError,
            ):
                raise KeycloakError("Failed to obtain Keycloak access token") from None

            if not isinstance(payload, dict) or not isinstance(payload.get("access_token"), str):
                raise KeycloakError("Keycloak token response missing access_token")

            token = payload["access_token"]
            if not token:
                raise KeycloakError("Keycloak returned empty access_token")

            raw_expires = payload.get("expires_in", 60)
            try:
                expires_in = float(raw_expires)
            except (TypeError, ValueError):
                expires_in = 60.0

            cached_token = token
            refresh_after = now + max(0.0, expires_in - 30.0)
            return token

    return _get_token


def _normalize_attributes(user_data: Mapping[str, Any]) -> dict[str, Any]:
    """Ensure UserRepresentation.attributes values are list[str] for Keycloak."""
    payload = dict(user_data)
    attrs = payload.get("attributes")
    if isinstance(attrs, Mapping):
        normalized: dict[str, list[str]] = {}
        for key, value in attrs.items():
            if isinstance(value, (list, tuple)):
                normalized[str(key)] = [str(item) for item in value]
            else:
                normalized[str(key)] = [str(value)]
        payload["attributes"] = normalized
    return payload


def _find_group_id(groups: Any, group_name: str) -> str | None:
    """Recursively locate a group's id by exact name in Keycloak group listings."""
    if not isinstance(groups, list):
        return None
    for group in groups:
        if not isinstance(group, dict):
            continue
        if group.get("name") == group_name and group.get("id"):
            return str(group["id"])
        nested = _find_group_id(group.get("subGroups"), group_name)
        if nested is not None:
            return nested
    return None


def _extract_role_names(roles_payload: Any) -> list[str]:
    """Extract role names from a Keycloak list[RoleRepresentation]."""
    if not isinstance(roles_payload, list):
        raise KeycloakError("Unexpected Keycloak role list response type")
    names: list[str] = []
    for role in roles_payload:
        if isinstance(role, dict) and role.get("name"):
            names.append(str(role["name"]))
    return names


class KeycloakHttpAdmin:
    """Keycloak Admin REST API client satisfying the grant.KeycloakAdmin protocol."""

    def __init__(
        self,
        base_url: str,
        realm: str,
        token_provider: Callable[[], str],
        urlopen: Callable[..., Any] = urllib.request.urlopen,
        timeout: float = 10.0,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._realm = realm
        self._token_provider = token_provider
        self._urlopen = urlopen
        self._timeout = timeout

    def _request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | list[Any] | None = None,
    ) -> tuple[int, Any, Any]:
        realm_seg = urllib.parse.quote(self._realm, safe="")
        url = f"{self._base_url}/admin/realms/{realm_seg}{path}"
        token = self._token_provider()
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        }
        data: bytes | None = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        elif method == "PUT":
            data = b""

        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with self._urlopen(req, timeout=self._timeout) as resp:
                raw = resp.read()
                status = getattr(resp, "status", 200)
                resp_headers = getattr(resp, "headers", None)
        except urllib.error.HTTPError as exc:
            raise KeycloakError(
                f"Keycloak admin request failed (HTTP {exc.code})"
            ) from None
        except (urllib.error.URLError, http.client.HTTPException, OSError) as exc:
            raise KeycloakError(
                f"Keycloak admin connection failed ({type(exc).__name__})"
            ) from None

        if not raw:
            return status, None, resp_headers

        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise KeycloakError("Invalid JSON response from Keycloak admin API") from None

        return status, parsed, resp_headers

    def get_user_by_email(self, email: str) -> dict | None:
        """Retrieve a user matching email exactly, or None if not found."""
        query = urllib.parse.urlencode({"email": email, "exact": "true"})
        _, data, _ = self._request("GET", f"/users?{query}")
        if not isinstance(data, list):
            raise KeycloakError("Unexpected Keycloak users response type")
        if not data:
            return None
        return data[0]

    def create_user(self, user_data: dict) -> str:
        """Create a new user and return their Keycloak user UUID."""
        payload = _normalize_attributes(user_data)
        _, data, headers = self._request("POST", "/users", body=payload)

        location = headers.get("Location") if headers is not None else None
        if isinstance(location, str) and location.strip():
            user_id = location.strip().rstrip("/").rsplit("/", 1)[-1]
            if user_id:
                return user_id

        if isinstance(data, dict) and data.get("id"):
            return str(data["id"])

        email = user_data.get("email")
        if isinstance(email, str) and email:
            created = self.get_user_by_email(email)
            if created and created.get("id"):
                return str(created["id"])

        raise KeycloakError("Keycloak did not return user ID on creation")

    def update_user(self, user_id: str, user_data: dict) -> None:
        """Fetch existing user representation, merge updates, and PUT full representation."""
        user_seg = urllib.parse.quote(user_id, safe="")
        _, existing, _ = self._request("GET", f"/users/{user_seg}")
        if not isinstance(existing, dict):
            raise KeycloakError("Unexpected Keycloak user response type")

        merged = dict(existing)
        for key, value in user_data.items():
            if key == "attributes" and isinstance(value, Mapping):
                existing_attrs = existing.get("attributes")
                combined_attrs = (
                    dict(existing_attrs)
                    if isinstance(existing_attrs, Mapping)
                    else {}
                )
                combined_attrs.update(value)
                merged["attributes"] = combined_attrs
            else:
                merged[key] = value

        payload = _normalize_attributes(merged)
        self._request("PUT", f"/users/{user_seg}", body=payload)

    def add_user_to_group(self, user_id: str, group_name: str) -> None:
        """Resolve group_name to its Keycloak group ID and add the user to it."""
        query = urllib.parse.urlencode({"search": group_name, "exact": "true"})
        _, groups, _ = self._request("GET", f"/groups?{query}")
        group_id = _find_group_id(groups, group_name)
        if group_id is None:
            raise KeycloakError(
                f"Group {group_name!r} not found in realm {self._realm!r}"
            )
        user_seg = urllib.parse.quote(user_id, safe="")
        group_seg = urllib.parse.quote(group_id, safe="")
        self._request("PUT", f"/users/{user_seg}/groups/{group_seg}")

    def _collect_effective_roles(
        self, scope_prefix: str, client_ids: list[str]
    ) -> list[str]:
        """Collect effective/composite realm and client roles under a user or group scope."""
        roles: list[str] = []
        _, realm_roles, _ = self._request(
            "GET", f"{scope_prefix}/role-mappings/realm/composite"
        )
        roles.extend(_extract_role_names(realm_roles))

        for cid in client_ids:
            cid_seg = urllib.parse.quote(cid, safe="")
            _, client_roles, _ = self._request(
                "GET", f"{scope_prefix}/role-mappings/clients/{cid_seg}/composite"
            )
            roles.extend(_extract_role_names(client_roles))
        return roles

    def get_user_roles(self, user_id: str) -> list[str]:
        """Return effective realm and client role names (direct, composite, and group-inherited)."""
        user_seg = urllib.parse.quote(user_id, safe="")

        _, clients_payload, _ = self._request("GET", "/clients")
        if not isinstance(clients_payload, list):
            raise KeycloakError("Unexpected Keycloak clients response type")
        client_ids = [
            str(c["id"])
            for c in clients_payload
            if isinstance(c, dict)
            and c.get("id")
            and c.get("clientId") not in _SELF_SERVICE_CLIENT_IDS
        ]

        roles = self._collect_effective_roles(f"/users/{user_seg}", client_ids)

        _, groups_payload, _ = self._request("GET", f"/users/{user_seg}/groups")
        if not isinstance(groups_payload, list):
            raise KeycloakError("Unexpected Keycloak user groups response type")
        for group in groups_payload:
            if isinstance(group, dict) and group.get("id"):
                gid_seg = urllib.parse.quote(str(group["id"]), safe="")
                roles.extend(
                    self._collect_effective_roles(f"/groups/{gid_seg}", client_ids)
                )

        return list(dict.fromkeys(roles))
