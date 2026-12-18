"""Google Cloud Platform resource provider adapter for Valinor FinOps Reaper."""

from __future__ import annotations

from typing import Any

from reaper.core import Resource
from reaper.ports import ResourceProvider


class GcpResourceProvider(ResourceProvider):
    """Adapter for GCP resources via Cloud Asset or Compute SDK."""

    def __init__(self, client: Any = None, project_id: str = "valinor") -> None:
        self._client = client
        self.project_id = project_id

    def list_resources(self) -> list[Resource]:
        """List GCP resources tagged/labeled with environment: ephemeral-demo."""
        if self._client is None:
            return []

        if hasattr(self._client, "search_all_resources"):
            results = self._client.search_all_resources(
                scope=f"projects/{self.project_id}",
                query="labels.environment=ephemeral-demo",
            )
            resources: list[Resource] = []
            for item in results:
                name = getattr(item, "name", str(item))
                asset_type = getattr(item, "asset_type", "gcp_resource")
                labels = getattr(item, "labels", {}) or {}
                resources.append(Resource(id=name, kind=asset_type, tags=dict(labels)))
            return resources

        if hasattr(self._client, "list_ephemeral"):
            return self._client.list_ephemeral(project_id=self.project_id)

        return []

    def destroy(self, r: Resource) -> None:
        """Destroy the GCP resource."""
        if self._client is not None and hasattr(self._client, "delete"):
            self._client.delete(r.id)
