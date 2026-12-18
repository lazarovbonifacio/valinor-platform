"""HTTP integration tests for the Valinor Keycloak grant service."""

from __future__ import annotations

import copy
import json
import logging
import threading
import urllib.error
import urllib.request
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from http.server import HTTPServer
from typing import Callable, Iterator

from server import build_handler


class _FakeKeycloakAdmin:
    """In-memory fake KeycloakAdmin with call counters and failure injection."""

    def __init__(
        self,
        users: list[dict] | None = None,
        roles: dict[str, list[str]] | None = None,
        fail_with: Exception | None = None,
    ) -> None:
        self.users: dict[str, dict] = {}
        self.user_roles: dict[str, list[str]] = copy.deepcopy(roles or {})
        self.user_groups: dict[str, set[str]] = {}
        self.create_user_calls = 0
        self.update_user_calls = 0
        self.fail_with = fail_with

        for u in users or []:
            uid = u["id"]
            self.users[uid] = copy.deepcopy(u)
            self.user_groups[uid] = set()

    def _maybe_fail(self) -> None:
        if self.fail_with is not None:
            raise self.fail_with

    def get_user_by_email(self, email: str) -> dict | None:
        self._maybe_fail()
        for u in self.users.values():
            if u.get("email") == email:
                return copy.deepcopy(u)
        return None

    def create_user(self, user_data: dict) -> str:
        self._maybe_fail()
        self.create_user_calls += 1
        uid = str(uuid.uuid4())
        created = copy.deepcopy(user_data)
        created["id"] = uid
        self.users[uid] = created
        self.user_groups[uid] = set()
        return uid

    def update_user(self, user_id: str, user_data: dict) -> None:
        self._maybe_fail()
        self.update_user_calls += 1
        self.users[user_id].update(copy.deepcopy(user_data))

    def add_user_to_group(self, user_id: str, group_name: str) -> None:
        self._maybe_fail()
        self.user_groups.setdefault(user_id, set()).add(group_name)

    def get_user_roles(self, user_id: str) -> list[str]:
        self._maybe_fail()
        return list(self.user_roles.get(user_id, []))


@contextmanager
def _running_server(
    client: _FakeKeycloakAdmin,
    clock: Callable[[], datetime],
) -> Iterator[str]:
    handler_cls = build_handler(client=client, clock=clock)
    httpd = HTTPServer(("127.0.0.1", 0), handler_cls)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=2)


def _request_json(
    url: str,
    method: str = "POST",
    body: bytes | dict | None = None,
) -> tuple[int, dict]:
    data = None
    headers = {"Accept": "application/json"}
    if isinstance(body, dict):
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    elif isinstance(body, bytes):
        data = body
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read().decode("utf-8"))


def test_grant_returns_username_and_expires_60_min_after_clock() -> None:
    """POST /grant returns 200 with username and expiresAt = clock() + 60m."""
    client = _FakeKeycloakAdmin()
    fixed_now = datetime(2026, 12, 4, 10, 0, 0, tzinfo=timezone.utc)

    with _running_server(client, lambda: fixed_now) as base_url:
        status, payload = _request_json(
            f"{base_url}/grant",
            body={"email": "dev@valinor.local", "sessionId": "sess-123"},
        )

    assert status == 200
    assert payload == {
        "username": "dev",
        "expiresAt": (fixed_now + timedelta(minutes=60)).isoformat(),
    }


def test_invalid_email_is_400() -> None:
    """POST /grant with invalid email returns 400."""
    client = _FakeKeycloakAdmin()
    fixed_now = datetime(2026, 12, 4, 10, 0, 0, tzinfo=timezone.utc)

    with _running_server(client, lambda: fixed_now) as base_url:
        status, payload = _request_json(
            f"{base_url}/grant",
            body={"email": "not-an-email", "sessionId": "sess-123"},
        )

    assert status == 400
    assert "error" in payload


def test_privileged_role_is_403() -> None:
    """POST /grant for user carrying non-readonly role returns 403."""
    client = _FakeKeycloakAdmin(
        users=[
            {
                "id": "admin-1",
                "username": "ops",
                "email": "ops@valinor.local",
                "enabled": True,
                "attributes": {},
            }
        ],
        roles={"admin-1": ["realm-admin", "role:readonly"]},
    )
    fixed_now = datetime(2026, 12, 4, 10, 0, 0, tzinfo=timezone.utc)

    with _running_server(client, lambda: fixed_now) as base_url:
        status, payload = _request_json(
            f"{base_url}/grant",
            body={"email": "ops@valinor.local", "sessionId": "sess-999"},
        )

    assert status == 403
    assert "error" in payload


def test_same_email_twice_reuses_user() -> None:
    """Submitting same email twice creates the user once and updates on second call."""
    client = _FakeKeycloakAdmin()
    now_holder = [datetime(2026, 12, 4, 10, 0, 0, tzinfo=timezone.utc)]

    with _running_server(client, lambda: now_holder[0]) as base_url:
        status1, body1 = _request_json(
            f"{base_url}/grant",
            body={"email": "repeat@valinor.local", "sessionId": "sess-1"},
        )
        now_holder[0] = now_holder[0] + timedelta(minutes=15)
        status2, body2 = _request_json(
            f"{base_url}/grant",
            body={"email": "repeat@valinor.local", "sessionId": "sess-2"},
        )

    assert status1 == 200
    assert status2 == 200
    assert body1["username"] == "repeat"
    assert body2["username"] == "repeat"
    assert body2["expiresAt"] == (now_holder[0] + timedelta(minutes=60)).isoformat()
    assert client.create_user_calls == 1
    assert client.update_user_calls == 1
    assert len(client.users) == 1


def test_keycloak_failure_is_502() -> None:
    """Keycloak connectivity/HTTP failure maps to 502."""
    client = _FakeKeycloakAdmin(
        fail_with=urllib.error.URLError("connection refused")
    )
    fixed_now = datetime(2026, 12, 4, 10, 0, 0, tzinfo=timezone.utc)

    with _running_server(client, lambda: fixed_now) as base_url:
        status, payload = _request_json(
            f"{base_url}/grant",
            body={"email": "dev@valinor.local", "sessionId": "sess-1"},
        )

    assert status == 502
    assert "error" in payload


def test_keycloak_failure_never_leaks_secrets(caplog) -> None:
    """Error payloads and logs never expose secrets from upstream exceptions."""
    secret_marker = "TOP-SECRET-TOKEN-VALUE"
    client = _FakeKeycloakAdmin(
        fail_with=urllib.error.URLError(f"connection refused token={secret_marker}")
    )
    fixed_now = datetime(2026, 12, 4, 10, 0, 0, tzinfo=timezone.utc)

    with caplog.at_level(logging.DEBUG):
        with _running_server(client, lambda: fixed_now) as base_url:
            status, payload = _request_json(
                f"{base_url}/grant",
                body={"email": "dev@valinor.local", "sessionId": "sess-1"},
            )

    assert status == 502
    assert secret_marker not in json.dumps(payload)
    assert secret_marker not in caplog.text


def test_healthz_and_bad_requests() -> None:
    """GET /healthz returns 200 ok; malformed JSON or missing sessionId returns 400."""
    client = _FakeKeycloakAdmin()
    fixed_now = datetime(2026, 12, 4, 10, 0, 0, tzinfo=timezone.utc)

    with _running_server(client, lambda: fixed_now) as base_url:
        hz_status, hz_body = _request_json(f"{base_url}/healthz", method="GET")
        bad_json_status, _ = _request_json(f"{base_url}/grant", body=b"{not-json")
        missing_sid_status, _ = _request_json(
            f"{base_url}/grant",
            body={"email": "dev@valinor.local"},
        )
        not_found_status, _ = _request_json(f"{base_url}/unknown", method="GET")

    assert hz_status == 200
    assert hz_body == {"status": "ok"}
    assert bad_json_status == 400
    assert missing_sid_status == 400
    assert not_found_status == 404
