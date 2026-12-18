"""Unit tests for Keycloak Admin HTTP client and token provider."""

from __future__ import annotations

import io
import json
import urllib.error
import urllib.parse
from datetime import datetime, timedelta, timezone
from email.message import Message
from typing import Callable

import pytest

from grant import SecurityError, grant_viewer
from keycloak_http import (
    KeycloakError,
    KeycloakHttpAdmin,
    client_credentials_token_provider,
)


class _FakeResponse:
    """Minimal context-managed HTTP response stub for urlopen injection."""

    def __init__(
        self,
        body: bytes = b"",
        status: int = 200,
        headers: dict[str, str] | None = None,
    ) -> None:
        self._body = body
        self.status = status
        msg = Message()
        for k, v in (headers or {}).items():
            msg[k] = v
        self.headers = msg

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None


class _RecordingUrlopen:
    """Fake urlopen recording requests and serving scripted responses."""

    def __init__(self, responses: list[_FakeResponse | Exception]) -> None:
        self._responses = list(responses)
        self.requests: list[dict] = []

    def __call__(self, req, timeout: float = 10.0):
        self.requests.append(
            {
                "url": req.full_url,
                "method": req.get_method(),
                "headers": dict(req.header_items()),
                "data": req.data,
                "timeout": timeout,
            }
        )
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class _RoutingUrlopen:
    """Fake urlopen routing requests by (method, path_and_query) for multi-step flows."""

    def __init__(
        self, handler: Callable[[str, str, bytes | None], _FakeResponse]
    ) -> None:
        self._handler = handler
        self.requests: list[dict] = []

    def __call__(self, req, timeout: float = 10.0):
        parsed = urllib.parse.urlsplit(req.full_url)
        path_and_query = parsed.path + (f"?{parsed.query}" if parsed.query else "")
        method = req.get_method()
        self.requests.append(
            {
                "url": req.full_url,
                "path": path_and_query,
                "method": method,
                "headers": dict(req.header_items()),
                "data": req.data,
                "timeout": timeout,
            }
        )
        return self._handler(method, path_and_query, req.data)


def test_get_user_by_email_builds_expected_url_and_returns_match() -> None:
    """Queries /admin/realms/<realm>/users?email=...&exact=true with Bearer token."""
    fake_urlopen = _RecordingUrlopen(
        [
            _FakeResponse(
                json.dumps(
                    [{"id": "u-1", "username": "alice", "email": "alice@valinor.local"}]
                ).encode("utf-8")
            ),
            _FakeResponse(b"[]"),
        ]
    )
    admin = KeycloakHttpAdmin(
        base_url="http://valinor-keycloak.keycloak.svc:8080/",
        realm="valinor",
        token_provider=lambda: "tok-abc",
        urlopen=fake_urlopen,
    )

    assert all(
        callable(getattr(admin, method))
        for method in (
            "get_user_by_email",
            "create_user",
            "update_user",
            "add_user_to_group",
            "get_user_roles",
        )
    )
    user = admin.get_user_by_email("alice@valinor.local")
    assert user == {"id": "u-1", "username": "alice", "email": "alice@valinor.local"}

    req0 = fake_urlopen.requests[0]
    assert req0["method"] == "GET"
    assert (
        req0["url"]
        == "http://valinor-keycloak.keycloak.svc:8080/admin/realms/valinor/users"
        "?email=alice%40valinor.local&exact=true"
    )
    assert req0["headers"]["Authorization"] == "Bearer tok-abc"

    assert admin.get_user_by_email("missing@valinor.local") is None


def test_create_user_posts_normalized_attributes_and_reads_location() -> None:
    """Creates user via POST /users, normalizes attributes to lists, parses Location ID."""
    fake_urlopen = _RecordingUrlopen(
        [
            _FakeResponse(
                body=b"",
                status=201,
                headers={
                    "Location": "http://kc:8080/admin/realms/valinor/users/uid-new-99"
                },
            )
        ]
    )
    admin = KeycloakHttpAdmin(
        base_url="http://kc:8080",
        realm="valinor",
        token_provider=lambda: "tok-1",
        urlopen=fake_urlopen,
    )

    user_id = admin.create_user(
        {
            "username": "dev",
            "email": "dev@valinor.local",
            "enabled": True,
            "attributes": {
                "expiresAt": "2026-12-04T11:00:00+00:00",
                "sessionId": "sess-1",
                "Environment": "ephemeral-demo",
            },
        }
    )

    assert user_id == "uid-new-99"
    req = fake_urlopen.requests[0]
    assert req["method"] == "POST"
    assert req["url"] == "http://kc:8080/admin/realms/valinor/users"
    assert req["headers"]["Content-type"] == "application/json"
    sent = json.loads(req["data"].decode("utf-8"))
    assert sent["attributes"] == {
        "expiresAt": ["2026-12-04T11:00:00+00:00"],
        "sessionId": ["sess-1"],
        "Environment": ["ephemeral-demo"],
    }


def test_update_user_fetches_existing_representation_and_preserves_profile() -> None:
    """update_user GETs existing user, merges enabled/attributes, and PUTs full representation."""
    existing_rep = {
        "id": "uid-1",
        "username": "alice",
        "email": "alice@valinor.local",
        "firstName": "Alice",
        "lastName": "Liddell",
        "emailVerified": True,
        "enabled": False,
        "attributes": {
            "department": ["platform"],
            "expiresAt": ["2026-12-04T09:00:00+00:00"],
        },
    }
    fake_urlopen = _RecordingUrlopen(
        [
            _FakeResponse(json.dumps(existing_rep).encode("utf-8")),
            _FakeResponse(b"", status=204),
        ]
    )
    admin = KeycloakHttpAdmin(
        base_url="http://kc:8080",
        realm="valinor",
        token_provider=lambda: "tok-1",
        urlopen=fake_urlopen,
    )

    admin.update_user(
        "uid-1",
        {
            "enabled": True,
            "attributes": {"expiresAt": "2026-12-04T12:00:00+00:00"},
        },
    )

    assert len(fake_urlopen.requests) == 2
    get_req, put_req = fake_urlopen.requests
    assert get_req["method"] == "GET"
    assert get_req["url"] == "http://kc:8080/admin/realms/valinor/users/uid-1"
    assert put_req["method"] == "PUT"
    assert put_req["url"] == "http://kc:8080/admin/realms/valinor/users/uid-1"

    sent = json.loads(put_req["data"].decode("utf-8"))
    assert sent["username"] == "alice"
    assert sent["email"] == "alice@valinor.local"
    assert sent["firstName"] == "Alice"
    assert sent["lastName"] == "Liddell"
    assert sent["emailVerified"] is True
    assert sent["enabled"] is True
    assert sent["attributes"] == {
        "department": ["platform"],
        "expiresAt": ["2026-12-04T12:00:00+00:00"],
    }


def test_add_user_to_group_resolves_group_name_to_id() -> None:
    """Resolves group name via .../groups and assigns membership via PUT .../users/<id>/groups/<gid>."""
    fake_urlopen = _RecordingUrlopen(
        [
            _FakeResponse(
                json.dumps(
                    [
                        {"id": "grp-prefix", "name": "demo-viewers-extra"},
                        {"id": "grp-42", "name": "demo-viewers"},
                    ]
                ).encode("utf-8")
            ),
            _FakeResponse(b"", status=204),
        ]
    )
    admin = KeycloakHttpAdmin(
        base_url="http://kc:8080",
        realm="valinor",
        token_provider=lambda: "tok-1",
        urlopen=fake_urlopen,
    )

    admin.add_user_to_group("uid-1", "demo-viewers")

    assert len(fake_urlopen.requests) == 2
    lookup_req, join_req = fake_urlopen.requests
    assert lookup_req["method"] == "GET"
    assert (
        lookup_req["url"]
        == "http://kc:8080/admin/realms/valinor/groups?search=demo-viewers&exact=true"
    )
    assert join_req["method"] == "PUT"
    assert join_req["url"] == "http://kc:8080/admin/realms/valinor/users/uid-1/groups/grp-42"


def test_add_user_to_missing_group_raises_keycloak_error() -> None:
    """Missing group raises KeycloakError rather than ValueError."""
    fake_urlopen = _RecordingUrlopen([_FakeResponse(b"[]")])
    admin = KeycloakHttpAdmin(
        base_url="http://kc:8080",
        realm="valinor",
        token_provider=lambda: "tok-1",
        urlopen=fake_urlopen,
    )

    with pytest.raises(KeycloakError, match="demo-viewers"):
        admin.add_user_to_group("uid-1", "demo-viewers")


def test_get_user_roles_collects_effective_realm_client_and_group_roles() -> None:
    """Queries effective/composite realm, client, and group role mappings."""

    def route(method: str, path: str, _data: bytes | None) -> _FakeResponse:
        assert method == "GET"
        routes = {
            "/admin/realms/valinor/users/uid-1/role-mappings/realm/composite": [
                {"id": "r1", "name": "default-roles-valinor"},
                {"id": "r2", "name": "offline_access"},
            ],
            "/admin/realms/valinor/clients": [
                {"id": "cid-argocd", "clientId": "argocd"},
                {"id": "cid-grafana", "clientId": "grafana"},
            ],
            "/admin/realms/valinor/users/uid-1/role-mappings/clients/cid-argocd/composite": [],
            "/admin/realms/valinor/users/uid-1/role-mappings/clients/cid-grafana/composite": [
                {"id": "cr-direct", "name": "Viewer"}
            ],
            "/admin/realms/valinor/users/uid-1/groups": [
                {"id": "grp-demo", "name": "demo-viewers"}
            ],
            "/admin/realms/valinor/groups/grp-demo/role-mappings/realm/composite": [
                {"id": "r3", "name": "uma_authorization"}
            ],
            "/admin/realms/valinor/groups/grp-demo/role-mappings/clients/cid-argocd/composite": [
                {"id": "cr-grp", "name": "role:readonly"}
            ],
            "/admin/realms/valinor/groups/grp-demo/role-mappings/clients/cid-grafana/composite": [
                {"id": "cr-direct", "name": "Viewer"}
            ],
        }
        assert path in routes, f"Unexpected GET path: {path}"
        return _FakeResponse(json.dumps(routes[path]).encode("utf-8"))

    fake_urlopen = _RoutingUrlopen(route)
    admin = KeycloakHttpAdmin(
        base_url="http://kc:8080",
        realm="valinor",
        token_provider=lambda: "tok-1",
        urlopen=fake_urlopen,
    )

    roles = admin.get_user_roles("uid-1")
    assert roles == [
        "default-roles-valinor",
        "offline_access",
        "Viewer",
        "uma_authorization",
        "role:readonly",
    ]


def test_invalid_json_from_keycloak_raises_keycloak_error() -> None:
    """Malformed upstream JSON raises KeycloakError (not ValueError)."""
    fake_urlopen = _RecordingUrlopen([_FakeResponse(b"<html>502 Bad Gateway</html>")])
    admin = KeycloakHttpAdmin(
        base_url="http://kc:8080",
        realm="valinor",
        token_provider=lambda: "tok-1",
        urlopen=fake_urlopen,
    )

    with pytest.raises(KeycloakError) as exc_info:
        admin.get_user_by_email("alice@valinor.local")
    assert not isinstance(exc_info.value, ValueError)


def test_client_credentials_token_provider_caches_and_refreshes() -> None:
    """Fetches OIDC token with client_credentials, caches until expiry-30s, and refreshes."""
    fake_urlopen = _RecordingUrlopen(
        [
            _FakeResponse(json.dumps({"access_token": "tok-first", "expires_in": 300}).encode("utf-8")),
            _FakeResponse(json.dumps({"access_token": "tok-second", "expires_in": 300}).encode("utf-8")),
        ]
    )
    now_clock = [1000.0]

    provider = client_credentials_token_provider(
        base_url="http://kc:8080/",
        realm="valinor",
        client_id="valinor-grant",
        client_secret="super-secret-value",
        urlopen=fake_urlopen,
        clock=lambda: now_clock[0],
    )

    assert provider() == "tok-first"
    now_clock[0] = 1200.0
    assert provider() == "tok-first"
    assert len(fake_urlopen.requests) == 1

    # Within 30s of expiry (1000 + 300 - 30 = 1270) -> refreshes
    now_clock[0] = 1270.0
    assert provider() == "tok-second"
    assert len(fake_urlopen.requests) == 2

    req0 = fake_urlopen.requests[0]
    assert req0["method"] == "POST"
    assert req0["url"] == "http://kc:8080/realms/valinor/protocol/openid-connect/token"
    parsed_form = urllib.parse.parse_qs(req0["data"].decode("utf-8"))
    assert parsed_form == {
        "grant_type": ["client_credentials"],
        "client_id": ["valinor-grant"],
        "client_secret": ["super-secret-value"],
    }


def test_client_credentials_token_provider_does_not_leak_secret_on_error() -> None:
    """Upstream HTTP failure during token fetch never leaks client_secret."""
    secret = "ultra-sensitive-client-secret"
    err = urllib.error.HTTPError(
        url="http://kc:8080/realms/valinor/protocol/openid-connect/token",
        code=401,
        msg="Unauthorized",
        hdrs=Message(),
        fp=io.BytesIO(b'{"error":"invalid_client"}'),
    )
    fake_urlopen = _RecordingUrlopen([err])
    provider = client_credentials_token_provider(
        base_url="http://kc:8080",
        realm="valinor",
        client_id="valinor-grant",
        client_secret=secret,
        urlopen=fake_urlopen,
    )

    with pytest.raises(KeycloakError) as exc_info:
        provider()
    assert secret not in str(exc_info.value)


def _keycloak_router(
    *,
    stored_user: dict | None = None,
    created_id: str = "uid-77",
    clients: list[dict] | None = None,
    user_groups: list[dict] | None = None,
    user_realm_roles: list[dict] | None = None,
    user_client_roles: dict[str, list[dict]] | None = None,
    group_realm_roles: dict[str, list[dict]] | None = None,
    group_client_roles: dict[tuple[str, str], list[dict]] | None = None,
) -> _RoutingUrlopen:
    """Build a stateful fake Keycloak REST router for end-to-end grant_viewer tests."""
    clients_list = clients or [
        {"id": "cid-argocd", "clientId": "argocd"},
        {"id": "cid-grafana", "clientId": "grafana"},
    ]
    groups_list = user_groups or [{"id": "grp-demo", "name": "demo-viewers"}]

    def route(method: str, path: str, data: bytes | None) -> _FakeResponse:
        if method == "GET" and path.startswith("/admin/realms/valinor/users?email="):
            return _FakeResponse(
                json.dumps([stored_user] if stored_user else []).encode("utf-8")
            )
        if method == "POST" and path == "/admin/realms/valinor/users":
            return _FakeResponse(
                b"",
                status=201,
                headers={"Location": f"http://kc:8080/admin/realms/valinor/users/{created_id}"},
            )
        if stored_user and path == f"/admin/realms/valinor/users/{stored_user['id']}":
            if method == "GET":
                return _FakeResponse(json.dumps(stored_user).encode("utf-8"))
            if method == "PUT":
                assert data is not None
                updated = json.loads(data.decode("utf-8"))
                stored_user.clear()
                stored_user.update(updated)
                return _FakeResponse(b"", status=204)
        if (method, path) == (
            "GET",
            "/admin/realms/valinor/groups?search=demo-viewers&exact=true",
        ):
            return _FakeResponse(
                json.dumps([{"id": "grp-demo", "name": "demo-viewers"}]).encode("utf-8")
            )
        if method == "PUT" and path.endswith("/groups/grp-demo"):
            return _FakeResponse(b"", status=204)
        if (method, path) == ("GET", "/admin/realms/valinor/clients"):
            return _FakeResponse(json.dumps(clients_list).encode("utf-8"))
        if method == "GET" and path.endswith("/groups"):
            return _FakeResponse(json.dumps(groups_list).encode("utf-8"))
        if method == "GET" and path.endswith("/role-mappings/realm/composite"):
            if "/groups/" in path:
                gid = path.split("/groups/")[1].split("/")[0]
                return _FakeResponse(
                    json.dumps((group_realm_roles or {}).get(gid, [])).encode("utf-8")
                )
            return _FakeResponse(json.dumps(user_realm_roles or []).encode("utf-8"))
        if method == "GET" and "/role-mappings/clients/" in path:
            cid = path.split("/role-mappings/clients/")[1].split("/")[0]
            if "/groups/" in path:
                gid = path.split("/groups/")[1].split("/")[0]
                return _FakeResponse(
                    json.dumps((group_client_roles or {}).get((gid, cid), [])).encode("utf-8")
                )
            return _FakeResponse(
                json.dumps((user_client_roles or {}).get(cid, [])).encode("utf-8")
            )
        raise AssertionError(f"Unexpected request: {method} {path}")

    return _RoutingUrlopen(route)


def test_grant_viewer_integrates_with_keycloak_http_admin() -> None:
    """Full grant_viewer create flow works end-to-end against KeycloakHttpAdmin."""
    fake_urlopen = _keycloak_router(
        user_realm_roles=[{"name": "default-roles-valinor"}],
        group_client_roles={
            ("grp-demo", "cid-argocd"): [{"name": "role:readonly"}],
            ("grp-demo", "cid-grafana"): [{"name": "Viewer"}],
        },
    )
    admin = KeycloakHttpAdmin(
        base_url="http://kc:8080",
        realm="valinor",
        token_provider=lambda: "tok-1",
        urlopen=fake_urlopen,
    )
    now = datetime(2026, 12, 4, 10, 0, 0, tzinfo=timezone.utc)

    result = grant_viewer(
        email="alice@valinor.local",
        session_id="sess-e2e",
        client=admin,
        now=now,
    )

    assert result.username == "alice"
    assert result.expires_at == now + timedelta(minutes=60)


def test_grant_viewer_renews_existing_user_preserving_profile() -> None:
    """Renewing an existing user via grant_viewer preserves email/username/profile via GET+PUT."""
    stored_user = {
        "id": "uid-existing",
        "username": "alice",
        "email": "alice@valinor.local",
        "firstName": "Alice",
        "lastName": "Tester",
        "emailVerified": True,
        "enabled": False,
        "attributes": {
            "sessionId": ["old-sess"],
            "expiresAt": ["2026-12-04T09:00:00+00:00"],
            "Environment": ["ephemeral-demo"],
        },
    }
    admin = KeycloakHttpAdmin(
        base_url="http://kc:8080",
        realm="valinor",
        token_provider=lambda: "tok-1",
        urlopen=_keycloak_router(
            stored_user=stored_user,
            group_client_roles={("grp-demo", "cid-argocd"): [{"name": "role:readonly"}]},
        ),
    )
    now = datetime(2026, 12, 4, 11, 0, 0, tzinfo=timezone.utc)

    result = grant_viewer(
        email="alice@valinor.local",
        session_id="sess-new",
        client=admin,
        now=now,
    )

    assert result.username == "alice"
    assert stored_user["enabled"] is True
    assert stored_user["email"] == "alice@valinor.local"
    assert stored_user["username"] == "alice"
    assert stored_user["firstName"] == "Alice"
    assert stored_user["lastName"] == "Tester"
    assert stored_user["attributes"]["sessionId"] == ["sess-new"]
    assert stored_user["attributes"]["expiresAt"] == [
        (now + timedelta(minutes=60)).isoformat()
    ]


def test_get_user_roles_blocks_group_inherited_privileged_role() -> None:
    """Privileged client/realm role inherited only via a group triggers SecurityError."""
    existing_user = {
        "id": "uid-grp-admin",
        "username": "ops",
        "email": "ops@valinor.local",
        "enabled": True,
        "attributes": {},
    }
    admin = KeycloakHttpAdmin(
        base_url="http://kc:8080",
        realm="valinor",
        token_provider=lambda: "tok-1",
        urlopen=_keycloak_router(
            stored_user=existing_user,
            user_groups=[
                {"id": "grp-demo", "name": "demo-viewers"},
                {"id": "grp-admins", "name": "platform-admins"},
            ],
            group_client_roles={("grp-admins", "cid-argocd"): [{"name": "role:admin"}]},
        ),
    )
    now = datetime(2026, 12, 4, 11, 0, 0, tzinfo=timezone.utc)

    with pytest.raises(SecurityError, match="role:admin"):
        grant_viewer(
            email="ops@valinor.local",
            session_id="sess-admin",
            client=admin,
            now=now,
        )


def test_get_user_roles_blocks_composite_privileged_role() -> None:
    """Privileged role expanded via composite role mapping triggers SecurityError."""
    existing_user = {
        "id": "uid-comp-admin",
        "username": "comp",
        "email": "comp@valinor.local",
        "enabled": True,
        "attributes": {},
    }
    admin = KeycloakHttpAdmin(
        base_url="http://kc:8080",
        realm="valinor",
        token_provider=lambda: "tok-1",
        urlopen=_keycloak_router(
            stored_user=existing_user,
            clients=[{"id": "cid-rm", "clientId": "realm-management"}],
            user_realm_roles=[{"name": "default-roles-valinor"}],
            user_client_roles={"cid-rm": [{"name": "manage-users"}]},
        ),
    )
    now = datetime(2026, 12, 4, 11, 0, 0, tzinfo=timezone.utc)

    with pytest.raises(SecurityError, match="manage-users"):
        grant_viewer(
            email="comp@valinor.local",
            session_id="sess-comp",
            client=admin,
            now=now,
        )


def test_get_user_roles_ignores_builtin_account_self_service_clients() -> None:
    """Built-in account/account-console roles are skipped so default users do not fail read-only checks."""
    existing_user = {
        "id": "uid-acct-viewer",
        "username": "viewer",
        "email": "viewer@valinor.local",
        "enabled": True,
        "attributes": {},
    }
    fake_urlopen = _keycloak_router(
        stored_user=existing_user,
        clients=[
            {"id": "cid-account", "clientId": "account"},
            {"id": "cid-account-console", "clientId": "account-console"},
            {"id": "cid-argocd", "clientId": "argocd"},
        ],
        user_realm_roles=[{"name": "default-roles-valinor"}],
        user_client_roles={
            "cid-account": [
                {"name": "view-profile"},
                {"name": "manage-account"},
                {"name": "manage-account-links"},
            ],
            "cid-account-console": [{"name": "manage-account"}],
        },
        group_client_roles={
            ("grp-demo", "cid-argocd"): [{"name": "role:readonly"}],
            ("grp-demo", "cid-account"): [{"name": "manage-account"}],
        },
    )
    admin = KeycloakHttpAdmin(
        base_url="http://kc:8080",
        realm="valinor",
        token_provider=lambda: "tok-1",
        urlopen=fake_urlopen,
    )

    roles = admin.get_user_roles("uid-acct-viewer")
    assert roles == ["default-roles-valinor", "role:readonly"]
    queried_paths = [req["path"] for req in fake_urlopen.requests]
    assert not any(
        "cid-account" in path or "cid-account-console" in path for path in queried_paths
    )

    now = datetime(2026, 12, 4, 11, 0, 0, tzinfo=timezone.utc)
    result = grant_viewer(
        email="viewer@valinor.local",
        session_id="sess-acct",
        client=admin,
        now=now,
    )
    assert result.username == "viewer"


def test_get_user_roles_still_rejects_privileged_clients_when_account_present() -> None:
    """Skipping account/account-console still inspects and rejects realm-management/custom privileged roles."""
    existing_user = {
        "id": "uid-priv-with-acct",
        "username": "priv",
        "email": "priv@valinor.local",
        "enabled": True,
        "attributes": {},
    }
    admin = KeycloakHttpAdmin(
        base_url="http://kc:8080",
        realm="valinor",
        token_provider=lambda: "tok-1",
        urlopen=_keycloak_router(
            stored_user=existing_user,
            clients=[
                {"id": "cid-account", "clientId": "account"},
                {"id": "cid-account-console", "clientId": "account-console"},
                {"id": "cid-rm", "clientId": "realm-management"},
                {"id": "cid-custom", "clientId": "custom-ops"},
            ],
            user_realm_roles=[{"name": "default-roles-valinor"}],
            user_client_roles={
                "cid-account": [{"name": "view-profile"}],
                "cid-rm": [{"name": "manage-users"}],
                "cid-custom": [{"name": "cluster-write"}],
            },
        ),
    )

    roles = admin.get_user_roles("uid-priv-with-acct")
    assert "manage-users" in roles
    assert "cluster-write" in roles
    assert "view-profile" not in roles

    now = datetime(2026, 12, 4, 11, 0, 0, tzinfo=timezone.utc)
    with pytest.raises(SecurityError, match="manage-users"):
        grant_viewer(
            email="priv@valinor.local",
            session_id="sess-priv",
            client=admin,
            now=now,
        )
