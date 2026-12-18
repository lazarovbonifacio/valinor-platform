"""Valinor FinOps Reaper - CLI Entry Point."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import logging
import os
import sys
from typing import Sequence

from reaper.adapters.aws import AwsResourceProvider
from reaper.adapters.azure import AzureResourceProvider
from reaper.adapters.gcp import GcpResourceProvider
from reaper.adapters.keycloak import (
    KeycloakIdentityAdapter,
    client_credentials_token_provider,
)
from reaper.adapters.kubernetes import KubernetesResourceProvider
from reaper.adapters.loki import LokiAuditAdapter
from reaper.adapters.oci import OciResourceProvider
from reaper.ports import AuditPort, IdentityPort, ResourceProvider
from reaper.runner import RunReport, run_once

logger = logging.getLogger("reaper")


def _is_truthy(val: str | None) -> bool:
    if not val:
        return False
    return val.strip().lower() in ("1", "true", "yes", "on", "enabled")


def build_providers(
    k8s_enabled: bool,
    aws_enabled: bool,
    gcp_enabled: bool,
    azure_enabled: bool,
    oci_enabled: bool,
) -> list[ResourceProvider]:
    """Instantiate enabled cloud and cluster resource providers."""
    providers: list[ResourceProvider] = []

    if k8s_enabled:
        core_api = None
        try:
            from kubernetes import client, config  # type: ignore[import-untyped]

            try:
                config.load_incluster_config()
            except Exception:
                try:
                    config.load_kube_config()
                except Exception:
                    pass
            core_api = client.CoreV1Api()
        except ImportError:
            pass
        providers.append(KubernetesResourceProvider(core_api=core_api))

    if aws_enabled:
        providers.append(AwsResourceProvider())

    if gcp_enabled:
        providers.append(GcpResourceProvider())

    if azure_enabled:
        providers.append(AzureResourceProvider())

    if oci_enabled:
        providers.append(OciResourceProvider())

    return providers


def build_identity_adapter(
    url: str,
    realm: str = "valinor",
    token: str = "",
    client_id: str = "",
    client_secret: str = "",
) -> IdentityPort:
    """Instantiate Keycloak identity adapter with client_credentials or static token."""
    token_provider = None
    if client_id and client_secret:
        token_provider = client_credentials_token_provider(
            base_url=url,
            realm=realm,
            client_id=client_id,
            client_secret=client_secret,
        )
    return KeycloakIdentityAdapter(
        base_url=url,
        realm=realm,
        token=token,
        token_provider=token_provider,
    )


def build_audit_adapter(url: str) -> AuditPort:
    """Instantiate Loki audit adapter."""
    return LokiAuditAdapter(base_url=url)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments and environment variable fallbacks."""
    parser = argparse.ArgumentParser(
        prog="reaper",
        description="FinOps Reaper for ephemeral demo environments in Valinor",
    )
    parser.add_argument(
        "--kubernetes",
        action=argparse.BooleanOptionalAction,
        default=_is_truthy(
            os.getenv(
                "KUBERNETES_ENABLED",
                "true" if os.getenv("KUBERNETES_SERVICE_HOST") else "false",
            )
        ),
        help="Enable Kubernetes resource provider (env: KUBERNETES_ENABLED)",
    )
    parser.add_argument(
        "--aws",
        action=argparse.BooleanOptionalAction,
        default=_is_truthy(os.getenv("AWS_ENABLED", "false")),
        help="Enable AWS resource provider (env: AWS_ENABLED)",
    )
    parser.add_argument(
        "--gcp",
        action=argparse.BooleanOptionalAction,
        default=_is_truthy(os.getenv("GCP_ENABLED", "false")),
        help="Enable GCP resource provider (env: GCP_ENABLED)",
    )
    parser.add_argument(
        "--azure",
        action=argparse.BooleanOptionalAction,
        default=_is_truthy(os.getenv("AZURE_ENABLED", "false")),
        help="Enable Azure resource provider (env: AZURE_ENABLED)",
    )
    parser.add_argument(
        "--oci",
        action=argparse.BooleanOptionalAction,
        default=_is_truthy(os.getenv("OCI_ENABLED", "false")),
        help="Enable OCI resource provider (env: OCI_ENABLED)",
    )
    parser.add_argument(
        "--keycloak-url",
        default=os.getenv("KEYCLOAK_URL", "http://valinor-keycloak.keycloak.svc:8080"),
        help="Keycloak Base URL (env: KEYCLOAK_URL)",
    )
    parser.add_argument(
        "--keycloak-realm",
        default=os.getenv("KEYCLOAK_REALM", "valinor"),
        help="Keycloak Realm (env: KEYCLOAK_REALM)",
    )
    parser.add_argument(
        "--keycloak-token",
        default=os.getenv("KEYCLOAK_TOKEN", ""),
        help="Keycloak Admin Token (env: KEYCLOAK_TOKEN)",
    )
    parser.add_argument(
        "--keycloak-client-id",
        default=os.getenv("KEYCLOAK_CLIENT_ID", ""),
        help="Keycloak OIDC Client ID for client_credentials grant (env: KEYCLOAK_CLIENT_ID)",
    )
    parser.add_argument(
        "--keycloak-client-secret",
        default=os.getenv("KEYCLOAK_CLIENT_SECRET", ""),
        help="Keycloak OIDC Client Secret for client_credentials grant (env: KEYCLOAK_CLIENT_SECRET)",
    )
    parser.add_argument(
        "--loki-url",
        default=os.getenv("LOKI_URL", "http://loki.monitoring.svc:3100"),
        help="Loki Push Base URL (env: LOKI_URL)",
    )
    parser.add_argument(
        "--log-level",
        default=os.getenv("LOG_LEVEL", "INFO"),
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging verbosity level",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """Main CLI execution loop."""
    args = parse_args(argv)

    logging.basicConfig(
        level=getattr(logging, args.log_level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    providers = build_providers(
        k8s_enabled=args.kubernetes,
        aws_enabled=args.aws,
        gcp_enabled=args.gcp,
        azure_enabled=args.azure,
        oci_enabled=args.oci,
    )

    identity = build_identity_adapter(
        url=args.keycloak_url,
        realm=args.keycloak_realm,
        token=args.keycloak_token,
        client_id=args.keycloak_client_id,
        client_secret=args.keycloak_client_secret,
    )
    audit = build_audit_adapter(url=args.loki_url)

    logger.info("Starting reaper reconciliation cycle with %d provider(s)", len(providers))
    now = datetime.now(timezone.utc)
    report = run_once(providers=providers, identity=identity, audit=audit, now=now)

    logger.info(
        "Reconciliation finished. Destroyed: %d, Failed: %d, Invalid: %d",
        len(report.destroyed),
        len(report.failed),
        len(report.invalid),
    )

    for item in report.destroyed:
        logger.info("Destroyed resource: id=%s kind=%s", item.id, item.kind)

    for item, err in report.failed:
        logger.error("Failed to destroy resource: id=%s error=%s", item.id, err)

    for item, err in report.invalid:
        logger.warning("Invalid resource skipped: id=%s reason=%s", item.id, err)

    return 0


if __name__ == "__main__":
    sys.exit(main())
