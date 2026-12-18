"""AWS resource provider adapter for Valinor FinOps Reaper."""

from __future__ import annotations

from typing import Any

from reaper.core import Resource
from reaper.ports import ResourceProvider


class AwsResourceProvider(ResourceProvider):
    """Adapter for AWS resources using Resource Groups Tagging API and EC2/EKS SDKs."""

    def __init__(
        self,
        tagging_client: Any = None,
        ec2_client: Any = None,
        session: Any = None,
    ) -> None:
        self._tagging_client = tagging_client
        self._ec2_client = ec2_client
        self._session = session

    def list_resources(self) -> list[Resource]:
        """List AWS resources tagged with Environment: ephemeral-demo."""
        client = self._tagging_client
        if client is None and self._session is not None:
            try:
                client = self._session.client("resourcegroupstaggingapi")
            except Exception:
                client = None

        if client is None:
            return []

        response = client.get_resources(
            TagFilters=[{"Key": "Environment", "Values": ["ephemeral-demo"]}]
        )
        tag_mappings = response.get("ResourceTagMappingList", [])
        resources: list[Resource] = []

        for item in tag_mappings:
            arn = item.get("ResourceARN", "")
            raw_tags = item.get("Tags", [])
            tags = {t["Key"]: t["Value"] for t in raw_tags if "Key" in t and "Value" in t}
            kind = arn.split(":")[2] if ":" in arn else "aws_resource"
            resources.append(Resource(id=arn, kind=kind, tags=tags))

        return resources

    def destroy(self, r: Resource) -> None:
        """Destroy the AWS resource identified by ARN."""
        client = self._ec2_client
        if client is None and self._session is not None:
            try:
                client = self._session.client("ec2")
            except Exception:
                client = None

        if client is not None:
            if "instance" in r.id.lower() or "instance" in r.kind.lower() or "ec2" in r.kind.lower():
                client.terminate_instances(InstanceIds=[r.id])
            elif hasattr(client, "terminate_or_delete"):
                client.terminate_or_delete(r.id)
            elif hasattr(client, "delete_resource"):
                client.delete_resource(ResourceId=r.id)
