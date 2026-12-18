"""Keycloak identity adapter for Valinor FinOps Reaper."""

from __future__ import annotations

import http.client
import json
import threading
import time
from typing import Any, Callable
import urllib.error
import urllib.parse
import urllib.request

from reaper.ports import IdentityPort


class KeycloakError(RuntimeError):
    """Raised on upstream Keycloak authentication, HTTP, or connectivity errors."""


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


class KeycloakIdentityAdapter(IdentityPort):
    """Adapter for Keycloak Admin REST API to manage ephemeral user accounts."""

    def __init__(
        self,
        base_url: str = "http://valinor-keycloak.keycloak.svc:8080",
        realm: str = "valinor",
        token: str = "",
        http_client: Any = None,
        token_provider: Callable[[], str] | None = None,
        urlopen: Callable[..., Any] = urllib.request.urlopen,
        timeout: float = 10.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.realm = realm
        self.token = token
        self._http_client = http_client
        self._token_provider = token_provider
        self._urlopen = urlopen
        self._timeout = timeout

    def _resolve_token(self) -> str:
        token = self._token_provider() if self._token_provider is not None else self.token
        if not token:
            raise KeycloakError(
                "Keycloak credentials not configured "
                "(set KEYCLOAK_CLIENT_ID/KEYCLOAK_CLIENT_SECRET or KEYCLOAK_TOKEN)"
            )
        return token

    def disable_user(self, email: str) -> None:
        """Disable user in Keycloak by finding users matching the email and setting enabled=False.

        Idempotent operation: if user is already disabled or not found, completes without error.
        Raises KeycloakError on authentication, HTTP, or connectivity failures.
        """
        encoded_realm = urllib.parse.quote(self.realm, safe="")
        search_url = (
            f"{self.base_url}/admin/realms/{encoded_realm}/users"
            f"?email={urllib.parse.quote(email)}&exact=true"
        )

        if self._http_client is not None:
            # Generic HTTP client interface (e.g. requests.Session or httpx.Client)
            resp = self._http_client.get(search_url)
            users = resp.json() if hasattr(resp, "json") else json.loads(getattr(resp, "text", "[]"))
            for user in users:
                user_id = user["id"]
                update_url = f"{self.base_url}/admin/realms/{encoded_realm}/users/{user_id}"
                self._http_client.put(update_url, json={"enabled": False})
            return

        token = self._resolve_token()
        req = urllib.request.Request(
            search_url,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
            },
            method="GET",
        )
        try:
            with self._urlopen(req, timeout=self._timeout) as response:
                users = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise KeycloakError(
                f"Keycloak user lookup failed for {email} (HTTP {exc.code})"
            ) from None
        except (
            urllib.error.URLError,
            http.client.HTTPException,
            OSError,
            UnicodeDecodeError,
            json.JSONDecodeError,
        ) as exc:
            raise KeycloakError(
                f"Keycloak user lookup failed for {email}: {type(exc).__name__}"
            ) from None

        if not isinstance(users, list):
            raise KeycloakError(f"Unexpected Keycloak user lookup response for {email}")

        for user in users:
            user_id = user.get("id") if isinstance(user, dict) else None
            if not user_id:
                continue
            update_url = (
                f"{self.base_url}/admin/realms/{encoded_realm}/users/"
                f"{urllib.parse.quote(str(user_id), safe='')}"
            )
            body = json.dumps({"enabled": False}).encode("utf-8")
            put_req = urllib.request.Request(
                update_url,
                data=body,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                },
                method="PUT",
            )
            try:
                with self._urlopen(put_req, timeout=self._timeout):
                    pass
            except urllib.error.HTTPError as exc:
                raise KeycloakError(
                    f"Keycloak user disable failed for {email} (HTTP {exc.code})"
                ) from None
            except (urllib.error.URLError, http.client.HTTPException, OSError) as exc:
                raise KeycloakError(
                    f"Keycloak user disable failed for {email}: {type(exc).__name__}"
                ) from None
