"""Minimal stdlib HTTP server exposing temporary Keycloak viewer provisioning."""

from __future__ import annotations

import http.client
import json
import logging
import os
import sys
import urllib.error
import urllib.parse
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, Callable

from grant import KeycloakAdmin, SecurityError, grant_viewer
from keycloak_http import (
    KeycloakError,
    KeycloakHttpAdmin,
    client_credentials_token_provider,
)

logger = logging.getLogger("valinor.keycloak_grant")

MAX_BODY_BYTES = 65536


def build_handler(
    client: KeycloakAdmin,
    clock: Callable[[], datetime] | None = None,
) -> type[BaseHTTPRequestHandler]:
    """Construct a BaseHTTPRequestHandler bound to the given KeycloakAdmin client and clock."""
    resolved_clock = clock or (lambda: datetime.now(timezone.utc))

    class GrantRequestHandler(BaseHTTPRequestHandler):
        """HTTP handler serving GET /healthz and POST /grant."""

        def log_message(self, format: str, *args: Any) -> None:
            logger.info("%s - %s", self.address_string(), format % args)

        def _send_json(self, status_code: int, payload: dict[str, Any]) -> None:
            encoded = json.dumps(payload).encode("utf-8")
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def do_GET(self) -> None:
            path = urllib.parse.urlsplit(self.path).path
            if path == "/healthz":
                self._send_json(200, {"status": "ok"})
                return
            self._send_json(404, {"error": "Not found"})

        def do_POST(self) -> None:
            path = urllib.parse.urlsplit(self.path).path
            if path != "/grant":
                self._send_json(404, {"error": "Not found"})
                return

            raw_length = self.headers.get("Content-Length")
            if raw_length is None:
                self._send_json(400, {"error": "Missing Content-Length header"})
                return
            try:
                content_length = int(raw_length)
            except ValueError:
                self._send_json(400, {"error": "Invalid Content-Length header"})
                return
            if content_length <= 0 or content_length > MAX_BODY_BYTES:
                self._send_json(400, {"error": "Invalid request body size"})
                return

            raw_body = self.rfile.read(content_length)
            try:
                payload = json.loads(raw_body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._send_json(400, {"error": "Invalid JSON body"})
                return

            if not isinstance(payload, dict):
                self._send_json(400, {"error": "Request body must be a JSON object"})
                return

            email = payload.get("email")
            session_id = payload.get("sessionId")
            if not isinstance(email, str) or not isinstance(session_id, str) or not session_id.strip():
                self._send_json(
                    400,
                    {"error": "Fields 'email' and 'sessionId' must be non-empty strings"},
                )
                return

            try:
                result = grant_viewer(
                    email=email.strip(),
                    session_id=session_id.strip(),
                    client=client,
                    now=resolved_clock(),
                )
            except SecurityError:
                logger.warning("Grant denied: user holds privileged roles beyond read-only")
                self._send_json(
                    403,
                    {"error": "User holds privileged roles beyond read-only access"},
                )
                return
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
                return
            except (
                KeycloakError,
                urllib.error.URLError,
                http.client.HTTPException,
                OSError,
            ) as exc:
                logger.error("Upstream Keycloak error: %s", type(exc).__name__)
                self._send_json(502, {"error": "Upstream Keycloak request failed"})
                return
            except Exception as exc:
                logger.error("Unexpected upstream error: %s", type(exc).__name__)
                self._send_json(502, {"error": "Upstream Keycloak request failed"})
                return

            self._send_json(
                200,
                {
                    "username": result.username,
                    "expiresAt": result.expires_at.isoformat(),
                },
            )

    return GrantRequestHandler


def main() -> int:
    """Start the HTTP grant server configured via environment variables."""
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    keycloak_url = os.getenv(
        "KEYCLOAK_URL", "http://valinor-keycloak.keycloak.svc:8080"
    )
    realm = os.getenv("KEYCLOAK_REALM", "valinor")
    client_id = os.getenv("KEYCLOAK_GRANT_CLIENT_ID", "valinor-grant")
    client_secret = os.getenv("KEYCLOAK_GRANT_CLIENT_SECRET", "")
    port = int(os.getenv("PORT", "8080"))

    if not client_secret:
        logger.error("KEYCLOAK_GRANT_CLIENT_SECRET is required")
        return 1

    token_provider = client_credentials_token_provider(
        base_url=keycloak_url,
        realm=realm,
        client_id=client_id,
        client_secret=client_secret,
    )
    client = KeycloakHttpAdmin(
        base_url=keycloak_url,
        realm=realm,
        token_provider=token_provider,
    )

    # shortcut: single-thread, upgrade: uvicorn se houver carga
    server = HTTPServer(
        ("0.0.0.0", port),
        build_handler(client=client, clock=lambda: datetime.now(timezone.utc)),
    )
    logger.info("Listening on 0.0.0.0:%d (realm=%s)", port, realm)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
