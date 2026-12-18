"""Unit tests for Valinor FinOps Reaper CLI entrypoint."""

from __future__ import annotations

import logging
from unittest.mock import MagicMock, patch

import pytest

from reaper.cli import (
    build_audit_adapter,
    build_identity_adapter,
    build_providers,
    main,
    parse_args,
)
from reaper.core import Resource
from reaper.runner import RunReport


def test_parse_args_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    """CLI parse_args handles defaults cleanly without env vars set."""
    monkeypatch.delenv("KUBERNETES_ENABLED", raising=False)
    monkeypatch.delenv("KUBERNETES_SERVICE_HOST", raising=False)
    monkeypatch.delenv("AWS_ENABLED", raising=False)
    monkeypatch.delenv("GCP_ENABLED", raising=False)
    monkeypatch.delenv("AZURE_ENABLED", raising=False)
    monkeypatch.delenv("OCI_ENABLED", raising=False)
    monkeypatch.delenv("KEYCLOAK_URL", raising=False)
    monkeypatch.delenv("LOKI_URL", raising=False)

    args = parse_args([])
    assert args.kubernetes is False
    assert args.aws is False
    assert args.gcp is False
    assert args.azure is False
    assert args.oci is False
    assert args.keycloak_url == "http://valinor-keycloak.keycloak.svc:8080"
    assert args.loki_url == "http://loki.monitoring.svc:3100"


def test_parse_args_env_vars(monkeypatch: pytest.MonkeyPatch) -> None:
    """CLI parse_args respects environment variables."""
    monkeypatch.setenv("KUBERNETES_ENABLED", "true")
    monkeypatch.setenv("AWS_ENABLED", "1")
    monkeypatch.setenv("KEYCLOAK_URL", "https://keycloak.example.com")
    monkeypatch.setenv("LOKI_URL", "https://loki.example.com")

    args = parse_args([])
    assert args.kubernetes is True
    assert args.aws is True
    assert args.keycloak_url == "https://keycloak.example.com"
    assert args.loki_url == "https://loki.example.com"


def test_parse_args_explicit_flags() -> None:
    """CLI flags override defaults."""
    args = parse_args([
        "--kubernetes",
        "--aws",
        "--gcp",
        "--azure",
        "--oci",
        "--keycloak-url",
        "http://custom-keycloak:8080",
        "--loki-url",
        "http://custom-loki:3100",
    ])
    assert args.kubernetes is True
    assert args.aws is True
    assert args.gcp is True
    assert args.azure is True
    assert args.oci is True
    assert args.keycloak_url == "http://custom-keycloak:8080"
    assert args.loki_url == "http://custom-loki:3100"


def test_build_providers() -> None:
    """build_providers instantiates requested provider adapters."""
    providers = build_providers(
        k8s_enabled=True,
        aws_enabled=True,
        gcp_enabled=True,
        azure_enabled=True,
        oci_enabled=True,
    )
    assert len(providers) == 5

    names = {type(p).__name__ for p in providers}
    assert "KubernetesResourceProvider" in names
    assert "AwsResourceProvider" in names
    assert "GcpResourceProvider" in names
    assert "AzureResourceProvider" in names
    assert "OciResourceProvider" in names


def test_build_adapters() -> None:
    """build_identity_adapter and build_audit_adapter return port implementations."""
    identity = build_identity_adapter("http://id.local", realm="test-realm", token="sec")
    assert getattr(identity, "base_url") == "http://id.local"
    assert getattr(identity, "realm") == "test-realm"

    oauth_identity = build_identity_adapter(
        "http://id.local",
        realm="test-realm",
        client_id="valinor-grant",
        client_secret="top-secret",
    )
    assert getattr(oauth_identity, "_token_provider") is not None

    audit = build_audit_adapter("http://audit.local")
    assert getattr(audit, "base_url") == "http://audit.local"


def test_main_clean_run(caplog: pytest.LogCaptureFixture) -> None:
    """main returns 0 and logs summary report."""
    mock_destroyed = Resource(id="ns-1", kind="Namespace", tags={})
    mock_failed = (Resource(id="res-fail", kind="ec2", tags={}), "Timeout error")
    mock_invalid = (Resource(id="res-inv", kind="vm", tags={}), "Invalid date")

    mock_report = RunReport(
        destroyed=[mock_destroyed],
        failed=[mock_failed],
        invalid=[mock_invalid],
    )

    with patch("reaper.cli.run_once", return_value=mock_report) as mock_run:
        with caplog.at_level(logging.INFO):
            exit_code = main(["--aws", "--keycloak-url", "http://kc:8080"])

    assert exit_code == 0
    mock_run.assert_called_once()

    # Verify log output includes summary
    log_text = caplog.text
    assert "Reconciliation finished. Destroyed: 1, Failed: 1, Invalid: 1" in log_text
    assert "Destroyed resource: id=ns-1" in log_text
    assert "Failed to destroy resource: id=res-fail" in log_text
    assert "Invalid resource skipped: id=res-inv" in log_text
