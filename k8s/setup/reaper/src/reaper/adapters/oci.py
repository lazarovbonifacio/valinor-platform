"""Oracle Cloud Infrastructure (OCI) resource provider adapter for Valinor FinOps Reaper."""

from __future__ import annotations

from typing import Any

from reaper.core import Resource
from reaper.ports import ResourceProvider


class OciResourceProvider(ResourceProvider):
    """Adapter for OCI resources via OCI SDK."""

    def __init__(self, client: Any = None, compartment_id: str = "valinor") -> None:
        self._client = client
        self.compartment_id = compartment_id

    def list_resources(self) -> list[Resource]:
        """List OCI resources with freeform tag Environment: ephemeral-demo."""
        if self._client is None:
            return []

        if hasattr(self._client, "list_resources"):
            items = self._client.list_resources(compartment_id=self.compartment_id)
            resources: list[Resource] = []
            for item in items:
                ocid = getattr(item, "id", "")
                res_type = getattr(item, "resource_type", "oci_resource")
                freeform = getattr(item, "freeform_tags", {}) or {}
                if freeform.get("Environment") == "ephemeral-demo":
                    resources.append(Resource(id=ocid, kind=res_type, tags=dict(freeform)))
            return resources

        if hasattr(self._client, "list_ephemeral"):
            return self._client.list_ephemeral(compartment_id=self.compartment_id)

        return []

    def destroy(self, r: Resource) -> None:
        """Destroy or terminate the OCI resource."""
        if self._client is not None:
            if hasattr(self._client, "terminate_resource"):
                self._client.terminate_resource(r.id)
            elif hasattr(self._client, "delete"):
                self._client.delete(r.id)
