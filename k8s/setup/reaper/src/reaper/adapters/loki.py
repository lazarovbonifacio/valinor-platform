"""Grafana Loki audit adapter for Valinor FinOps Reaper."""

from __future__ import annotations

import json
import time
from typing import Any
import urllib.request

from reaper.ports import AuditPort


class LokiAuditAdapter(AuditPort):
    """Adapter for publishing structured audit events to Grafana Loki push API."""

    def __init__(
        self,
        base_url: str = "http://loki.monitoring.svc:3100",
        http_client: Any = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._http_client = http_client

    def log(self, event: str, **fields: str) -> None:
        """Push structured log event to Loki.

        Format adheres to Loki push API payload:
        POST /loki/api/v1/push
        streams: [{ "stream": { "job": "valinor-reaper", "event": event }, "values": [[timestamp_ns, json_payload]] }]
        """
        payload_data = {"event": event, **fields}
        log_line = json.dumps(payload_data)
        timestamp_ns = str(time.time_ns())

        body_dict = {
            "streams": [
                {
                    "stream": {
                        "job": "valinor-reaper",
                        "event": event,
                    },
                    "values": [
                        [timestamp_ns, log_line],
                    ],
                }
            ]
        }

        if self._http_client is not None:
            push_url = f"{self.base_url}/loki/api/v1/push"
            if hasattr(self._http_client, "post"):
                self._http_client.post(push_url, json=body_dict)
            return

        push_url = f"{self.base_url}/loki/api/v1/push"
        raw_body = json.dumps(body_dict).encode("utf-8")
        req = urllib.request.Request(
            push_url,
            data=raw_body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=5):
                pass
        except Exception:
            pass
