"""Azure resource provider adapter for Valinor FinOps Reaper."""

from __future__ import annotations

from typing import Any

from reaper.core import Resource
from reaper.ports import ResourceProvider


class AzureResourceProvider(ResourceProvider):
    """Adapter for Azure resource groups and resources."""

    def __init__(self, client: Any = None, subscription_id: str = "valinor") -> None:
        self._client = client
        self.subscription_id = subscription_id

    def list_resources(self) -> list[Resource]:
        """List Azure resources tagged with Environment: ephemeral-demo."""
        if self._client is None:
            return []

        if hasattr(self._client, "resources") and hasattr(self._client.resources, "list"):
            items = self._client.resources.list(
                filter="tagName eq 'Environment' and tagValue eq 'ephemeral-demo'"
            )
            resources: list[Resource] = []
            for item in items:
                res_id = getattr(item, "id", "")
                res_type = getattr(item, "type", "azure_resource")
                tags = getattr(item, "tags", {}) or {}
                resources.append(Resource(id=res_id, kind=res_type, tags=dict(tags)))
            return resources

        if hasattr(self._client, "list_ephemeral"):
            return self._client.list_ephemeral(subscription_id=self.subscription_id)

        return []

    def destroy(self, r: Resource) -> None:
        """Destroy the Azure resource or resource group."""
        if self._client is not None:
            if hasattr(self._client, "resource_groups") and "resourceGroups" in r.id:
                rg_name = r.id.split("/resourceGroups/")[-1].split("/")[0]
                self._client.resource_groups.begin_delete(rg_name)
            elif hasattr(self._client, "delete_by_id"):
                self._client.delete_by_id(r.id)
            elif hasattr(self._client, "delete"):
                self._client.delete(r.id)
