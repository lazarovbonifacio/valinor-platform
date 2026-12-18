"""Kubernetes resource provider adapter for Valinor FinOps Reaper."""

from __future__ import annotations

from typing import Any

from reaper.core import Resource
from reaper.ports import ResourceProvider


class KubernetesResourceProvider(ResourceProvider):
    """Adapter for Kubernetes namespaces and workloads representing ephemeral spokes."""

    def __init__(self, core_api: Any = None) -> None:
        self._core_api = core_api

    def list_resources(self) -> list[Resource]:
        """List Kubernetes namespaces tagged/labeled with Environment: ephemeral-demo."""
        if self._core_api is None:
            return []

        if hasattr(self._core_api, "list_namespace"):
            label_selector = "Environment=ephemeral-demo"
            try:
                ns_list = self._core_api.list_namespace(label_selector=label_selector)
            except Exception:
                return []

            items = getattr(ns_list, "items", [])
            resources: list[Resource] = []
            for ns in items:
                metadata = getattr(ns, "metadata", None)
                if metadata is None:
                    continue
                name = getattr(metadata, "name", "")
                labels = getattr(metadata, "labels", {}) or {}
                annotations = getattr(metadata, "annotations", {}) or {}
                # Combine annotations and labels into tags
                tags = {**labels, **annotations}
                resources.append(Resource(id=name, kind="Namespace", tags=tags))
            return resources

        if hasattr(self._core_api, "list_ephemeral"):
            return self._core_api.list_ephemeral()

        return []

    def destroy(self, r: Resource) -> None:
        """Delete the Kubernetes namespace."""
        if self._core_api is not None and hasattr(self._core_api, "delete_namespace"):
            self._core_api.delete_namespace(name=r.id)
