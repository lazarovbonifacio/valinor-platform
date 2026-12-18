"""Conformance tests for bootstrap-hub and shell hygiene."""

from __future__ import annotations

import os
import shutil
import subprocess

from conftest import REPO, load_yaml_docs

GITHUB_REPO_URL = "https://github.com/valinor-platform/valinor.git"


def _expected_platform_and_app_images() -> tuple[set[str], set[str]]:
    """Read exact Hub platform and Spoke app image references from tracked manifests."""
    portal_dep = load_yaml_docs("k8s/gitops/hub/portal/deployment.yaml")[0]
    portal_img = portal_dep["spec"]["template"]["spec"]["containers"][0]["image"]

    grant_dep = load_yaml_docs("k8s/gitops/hub/keycloak-grant/deployment.yaml")[0]
    grant_img = grant_dep["spec"]["template"]["spec"]["containers"][0]["image"]

    reaper_cj = load_yaml_docs("k8s/gitops/hub/reaper/cronjob.yaml")[0]
    reaper_img = reaper_cj["spec"]["jobTemplate"]["spec"]["template"]["spec"]["containers"][0][
        "image"
    ]

    api_dep = load_yaml_docs("k8s/gitops/apps/api/deployment.yaml")[0]
    api_img = api_dep["spec"]["template"]["spec"]["containers"][0]["image"]

    frontend_dep = load_yaml_docs("k8s/gitops/apps/frontend/deployment.yaml")[0]
    frontend_img = frontend_dep["spec"]["template"]["spec"]["containers"][0]["image"]

    worker_values = load_yaml_docs("k8s/gitops/apps/worker/values.yaml")[0]
    worker_img = f"{worker_values['image']['repository']}:{worker_values['image']['tag']}"

    return {portal_img, grant_img, reaper_img}, {api_img, frontend_img, worker_img}


def test_scripts_are_shellcheck_clean() -> None:
    """Verify every shell script under scripts/ passes shellcheck cleanly."""
    shellcheck = shutil.which("shellcheck")
    assert shellcheck is not None, "shellcheck must be installed in PATH"

    scripts = sorted((REPO / "scripts").glob("*.sh"))
    names = {p.name for p in scripts}
    assert {"bootstrap-hub.sh", "local-up.sh", "local-down.sh"} <= names, (
        f"Expected lifecycle scripts in scripts/, found {sorted(names)}"
    )
    assert "gitops-local.sh" not in names, "gitops-local.sh must be removed"

    res = subprocess.run(
        [shellcheck, *[str(p) for p in scripts]],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"shellcheck failed:\n{res.stdout}\n{res.stderr}"


def test_bootstrap_hub_removes_imperative_backstage_and_uses_github_root_app() -> None:
    """Verify bootstrap-hub.sh hands Backstage ownership to Argo CD and applies root-app.yaml directly."""
    bootstrap = (REPO / "scripts/bootstrap-hub.sh").read_text(encoding="utf-8")

    assert "bootstrap_backstage" not in bootstrap, (
        "bootstrap_backstage must be removed; Argo CD is now the single owner of Backstage"
    )
    for imperative_manifest in (
        "hub/backstage/configmap.yaml",
        "hub/backstage/deployment.yaml",
        "hub/backstage/service.yaml",
    ):
        assert imperative_manifest not in bootstrap, (
            f"bootstrap-hub.sh must not imperatively apply {imperative_manifest}"
        )

    assert "k8s/gitops/bootstrap/root-app.yaml" in bootstrap
    assert GITHUB_REPO_URL in bootstrap
    assert "valinor-gitea" not in bootstrap


def test_bootstrap_hub_configures_network_secrets_and_spoke_registration() -> None:
    """Verify Docker network, Hub secrets in required namespaces, and Argo Spoke cluster Secret."""
    bootstrap = (REPO / "scripts/bootstrap-hub.sh").read_text(encoding="utf-8")

    assert "valinor-local" in bootstrap
    assert "valinor-gitea" not in bootstrap
    assert "--tls-san=" in bootstrap and "${container_name}" in bootstrap

    assert "valinor-grant-client" in bootstrap
    assert "valinor-identity" in bootstrap
    assert "keycloak" in bootstrap
    assert "keycloak-admin-secret" in bootstrap
    assert "keycloak-db-secret" in bootstrap

    assert "valinor-spoke-local" in bootstrap
    assert "argocd.argoproj.io/secret-type: cluster" in bootstrap
    assert "valinor.io/role: spoke" in bootstrap
    assert "https://valinor-k3s-spoke:6443" in bootstrap
    assert "tlsClientConfig" in bootstrap
    assert "caData" in bootstrap
    assert "certData" in bootstrap
    assert "keyData" in bootstrap


def test_bootstrap_hub_preloads_exact_manifest_images() -> None:
    """Verify bootstrap-hub.sh builds/imports Hub images and leaves Spoke app images to Docker Hub."""
    bootstrap = (REPO / "scripts/bootstrap-hub.sh").read_text(encoding="utf-8")
    hub_images, spoke_images = _expected_platform_and_app_images()

    assert "Never" not in bootstrap, "bootstrap-hub.sh must not reference imagePullPolicy: Never"
    assert "docker save" in bootstrap
    assert "images import -" in bootstrap
    assert "apps/" not in bootstrap, "bootstrap-hub.sh must not build demo apps from removed apps/ dir"

    for img in sorted(hub_images):
        assert img in bootstrap, f"bootstrap-hub.sh must build and preload exact Hub image {img}"

    for img in sorted(spoke_images):
        assert img.startswith("lazarovbonifacio/valinor-") and img.endswith(":latest"), (
            f"Spoke app image must come from Docker Hub lazarovbonifacio/valinor-*:latest, got {img}"
        )
        assert img not in bootstrap, f"Spoke app image {img} should be pulled by k3s, not built locally"


def test_bootstrap_hub_coredns_custom_uses_server_block_not_override() -> None:
    """Verify coredns-custom uses a .server block so hosts does not duplicate k3s NodeHosts in .:53."""
    bootstrap = (REPO / "scripts/bootstrap-hub.sh").read_text(encoding="utf-8")

    assert "valinor-local.override:" not in bootstrap, (
        "k3s .:53 already declares 'hosts /etc/coredns/NodeHosts'; "
        "a .override with 'hosts' crashes CoreDNS with 'this plugin can only be used once per Server Block'"
    )
    assert "valinor-local.server:" in bootstrap
    assert "${SPOKE_CONTAINER}:53 {" in bootstrap
