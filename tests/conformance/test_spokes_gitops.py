"""Conformance tests for per-instance Spoke ApplicationSet, namespace tags, root-app, and demo apps."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import yaml

from conftest import REPO, load_yaml_docs

GITOPS_REPO_URL = "https://github.com/valinor-platform/valinor.git"

# Hub subdirectories intentionally omitted from root-app child Application discovery (none currently).
HUB_SUBDIRS_WITHOUT_APPLICATION: set[str] = set()


def _load_applicationsets_by_name() -> dict[str, dict[str, Any]]:
    docs = load_yaml_docs("k8s/gitops/spokes/applicationset.yaml")
    return {
        doc["metadata"]["name"]: doc
        for doc in docs
        if doc.get("kind") == "ApplicationSet"
    }


def _render_worker_chart(*extra_args: str) -> list[dict[str, Any]]:
    chart_dir = REPO / "k8s/gitops/apps/worker"
    proc = subprocess.run(
        ["helm", "template", "valinor-worker", str(chart_dir), *extra_args],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"helm template failed: {proc.stderr}"
    return [doc for doc in yaml.safe_load_all(proc.stdout) if doc is not None]


def test_appset_uses_git_files_generator_on_kubernetes_dir_only() -> None:
    """Verify valinor-spoke-apps uses git files generator targeting only kubernetes/*.json."""
    appsets = _load_applicationsets_by_name()
    assert "valinor-spoke-apps" in appsets
    appset = appsets["valinor-spoke-apps"]

    generators = appset.get("spec", {}).get("generators", [])
    assert len(generators) == 1, f"Expected single generator on valinor-spoke-apps, got {generators}"
    git_gen = generators[0].get("git")
    assert isinstance(git_gen, dict), f"Expected git files generator, got {generators[0]}"
    assert git_gen.get("repoURL") == GITOPS_REPO_URL
    assert git_gen.get("revision") == "HEAD"

    files = git_gen.get("files", [])
    assert files == [{"path": "k8s/gitops/spokes/instances/kubernetes/*.json"}], (
        f"Expected git.files to watch only kubernetes/*.json, got {files}"
    )
    assert all("serverless" not in entry.get("path", "") for entry in files)

    template = appset["spec"]["template"]
    assert template["metadata"]["name"] == "{{id}}"
    assert template["spec"]["source"] == {
        "repoURL": GITOPS_REPO_URL,
        "targetRevision": "HEAD",
        "path": "k8s/gitops/apps/{{app}}",
    }
    assert template["spec"]["destination"] == {
        "name": "valinor-spoke-local",
        "namespace": "ephemeral-{{id}}",
    }

    assert (REPO / "k8s/gitops/spokes/instances/kubernetes/.gitkeep").is_file()
    assert (REPO / "k8s/gitops/spokes/instances/serverless/.gitkeep").is_file()


def test_namespace_metadata_labels_only_environment() -> None:
    """Verify Environment+PSS go in namespace labels while email/timestamp/TTL go in annotations."""
    appset = _load_applicationsets_by_name()["valinor-spoke-apps"]
    sync_policy = appset["spec"]["template"]["spec"]["syncPolicy"]

    assert sync_policy.get("automated") == {"prune": True, "selfHeal": True}
    assert "CreateNamespace=true" in sync_policy.get("syncOptions", [])

    ns_meta = sync_policy.get("managedNamespaceMetadata", {})
    labels = ns_meta.get("labels", {})
    annotations = ns_meta.get("annotations", {})

    assert labels.get("Environment") in ("{{environment}}", "ephemeral-demo"), (
        f"Namespace labels must set Environment for Reaper label_selector; got {labels}"
    )
    assert labels.get("app.kubernetes.io/part-of") == "valinor"
    assert labels.get("pod-security.kubernetes.io/enforce") == "restricted"
    assert labels.get("pod-security.kubernetes.io/audit") == "restricted"
    assert labels.get("pod-security.kubernetes.io/warn") == "restricted"

    forbidden_label_keys = {"owneremail", "createdat", "ttlminutes"}
    app_labels = appset["spec"]["template"]["metadata"].get("labels", {})
    for label_map_name, label_map in (
        ("managedNamespaceMetadata.labels", labels),
        ("template.metadata.labels", app_labels),
    ):
        lowered_keys = {k.lower() for k in label_map}
        assert not (lowered_keys & forbidden_label_keys), (
            f"{label_map_name} must never include OwnerEmail/CreatedAt/TTLMinutes: {label_map}"
        )
        for key, val in label_map.items():
            val_str = str(val)
            assert "ownerEmail" not in val_str and "createdAt" not in val_str, (
                f"{label_map_name}[{key}] references invalid label characters (@ or :): {val_str}"
            )

    expected_annotations = {
        "OwnerEmail": "{{ownerEmail}}",
        "CreatedAt": "{{createdAt}}",
        "TTLMinutes": "{{ttlMinutes}}",
        "Provider": "{{provider}}",
        "Compute": "{{compute}}",
        "App": "{{app}}",
    }
    for key, expected_val in expected_annotations.items():
        assert annotations.get(key) == expected_val, (
            f"managedNamespaceMetadata.annotations[{key}] expected {expected_val!r}, got {annotations.get(key)!r}"
        )


def test_root_app_includes_only_application_manifests() -> None:
    """Verify valinor-hub-root restricts directory recursion to */application.yaml."""
    docs = load_yaml_docs("k8s/gitops/bootstrap/root-app.yaml")
    assert len(docs) == 1
    root_app = docs[0]
    assert root_app.get("kind") == "Application"
    assert root_app["metadata"]["name"] == "valinor-hub-root"

    source = root_app["spec"]["source"]
    assert source["path"] == "k8s/gitops/hub"
    assert source.get("directory") == {
        "recurse": True,
        "include": "*/application.yaml",
    }


def test_every_hub_subdir_has_application() -> None:
    """Verify every k8s/gitops/hub subdirectory has application.yaml or is explicitly allowlisted."""
    hub_dir = REPO / "k8s/gitops/hub"
    subdirs = {p.name for p in hub_dir.iterdir() if p.is_dir()}

    missing = sorted(
        name
        for name in subdirs - HUB_SUBDIRS_WITHOUT_APPLICATION
        if not (hub_dir / name / "application.yaml").is_file()
    )
    assert not missing, (
        f"Hub subdirectories missing application.yaml (add application.yaml or document allowlist): {missing}"
    )

    for allowlisted in sorted(HUB_SUBDIRS_WITHOUT_APPLICATION):
        assert (hub_dir / allowlisted).is_dir(), f"Stale allowlist entry: {allowlisted}"
        assert not (hub_dir / allowlisted / "application.yaml").is_file(), (
            f"{allowlisted} now has application.yaml; remove from HUB_SUBDIRS_WITHOUT_APPLICATION"
        )


def test_cluster_appsets_select_spoke_role() -> None:
    """Verify baseline and trivy-operator ApplicationSets select valinor.io/role: spoke."""
    appsets = _load_applicationsets_by_name()
    for name in ("valinor-spoke-baseline", "valinor-spoke-trivy-operator"):
        assert name in appsets, f"Missing ApplicationSet {name}"
        appset = appsets[name]
        generators = appset.get("spec", {}).get("generators", [])
        assert len(generators) == 1
        clusters_gen = generators[0].get("clusters", {})
        match_labels = clusters_gen.get("selector", {}).get("matchLabels", {})
        assert match_labels == {"valinor.io/role": "spoke"}, (
            f"{name} must select clusters with valinor.io/role: spoke, got {match_labels}"
        )

        app_labels = appset["spec"]["template"]["metadata"].get("labels", {})
        assert all("metadata.labels.environment" not in str(v) for v in app_labels.values()), (
            f"{name} template labels still reference removed metadata.labels.environment: {app_labels}"
        )


def test_apps_do_not_hardcode_valinor_apps_namespace() -> None:
    """Verify api and frontend Kustomize bundles omit hardcoded namespace so Argo destination wins."""
    for app in ("api", "frontend"):
        app_dir = Path("k8s/gitops/apps") / app
        kustomization = load_yaml_docs(app_dir / "kustomization.yaml")[0]
        assert "namespace" not in kustomization, (
            f"{app_dir}/kustomization.yaml must not hardcode namespace: {kustomization.get('namespace')!r}"
        )

        for manifest_name in ("deployment.yaml", "service.yaml"):
            docs = load_yaml_docs(app_dir / manifest_name)
            for doc in docs:
                assert "namespace" not in doc.get("metadata", {}), (
                    f"{app_dir}/{manifest_name} must not hardcode metadata.namespace"
                )

        proc = subprocess.run(
            ["kubectl", "kustomize", str(REPO / app_dir)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"kubectl kustomize failed for {app_dir}: {proc.stderr}"
        rendered = [doc for doc in yaml.safe_load_all(proc.stdout) if doc is not None]
        assert rendered, f"Expected rendered manifests from {app_dir}"
        for doc in rendered:
            assert "namespace" not in doc.get("metadata", {}), (
                f"Rendered {doc.get('kind')} in {app_dir} still has metadata.namespace: "
                f"{doc.get('metadata', {}).get('namespace')!r}"
            )


def test_worker_chart_includes_pss_restricted_redis_and_wires_redis_host() -> None:
    """Verify worker chart defaults redis.enabled=true with PSS Restricted Redis and wired REDIS_HOST."""
    values = load_yaml_docs("k8s/gitops/apps/worker/values.yaml")[0]
    assert values.get("redis", {}).get("enabled") is True

    docs = _render_worker_chart()
    deployments = {d["metadata"]["name"]: d for d in docs if d.get("kind") == "Deployment"}
    services = {s["metadata"]["name"]: s for s in docs if s.get("kind") == "Service"}

    assert "valinor-worker" in deployments
    assert "valinor-worker-redis" in deployments, f"Missing Redis Deployment; found {list(deployments)}"
    assert "valinor-worker-redis" in services, f"Missing Redis Service; found {list(services)}"

    for resource in (*deployments.values(), *services.values()):
        assert "namespace" not in resource.get("metadata", {}), (
            f"Worker chart resource {resource['kind']}/{resource['metadata']['name']} must not hardcode namespace"
        )

    worker_container = deployments["valinor-worker"]["spec"]["template"]["spec"]["containers"][0]
    worker_env = {entry["name"]: entry.get("value") for entry in worker_container.get("env", [])}
    assert worker_env.get("REDIS_HOST") == "valinor-worker-redis"

    redis_svc = services["valinor-worker-redis"]
    assert redis_svc["spec"]["ports"][0]["port"] == 6379
    svc_selector = redis_svc["spec"]["selector"]
    redis_pod_spec = deployments["valinor-worker-redis"]["spec"]["template"]["spec"]
    redis_pod_labels = deployments["valinor-worker-redis"]["spec"]["template"]["metadata"]["labels"]
    worker_pod_labels = deployments["valinor-worker"]["spec"]["template"]["metadata"]["labels"]
    assert svc_selector.items() <= redis_pod_labels.items()
    assert not (svc_selector.items() <= worker_pod_labels.items()), (
        "Redis Service selector must not match valinor-worker pods"
    )

    assert redis_pod_spec.get("automountServiceAccountToken") is False
    pod_sc = redis_pod_spec.get("securityContext", {})
    assert pod_sc.get("runAsNonRoot") is True
    assert pod_sc.get("seccompProfile", {}).get("type") == "RuntimeDefault"

    redis_container = redis_pod_spec["containers"][0]
    assert redis_container["image"] == "redis:7-alpine"
    c_sc = redis_container.get("securityContext", {})
    assert c_sc.get("runAsNonRoot") is True
    assert c_sc.get("allowPrivilegeEscalation") is False
    assert c_sc.get("readOnlyRootFilesystem") is True
    assert c_sc.get("capabilities", {}).get("drop") == ["ALL"]
    assert redis_container.get("resources", {}).get("requests")
    assert redis_container.get("resources", {}).get("limits")

    empty_dir_volumes = {
        v["name"]
        for v in redis_pod_spec.get("volumes", [])
        if isinstance(v.get("emptyDir"), dict)
    }
    mounts = {m["mountPath"]: m["name"] for m in redis_container.get("volumeMounts", [])}
    assert "/data" in mounts and mounts["/data"] in empty_dir_volumes
    assert "/tmp" in mounts and mounts["/tmp"] in empty_dir_volumes

    disabled_docs = _render_worker_chart("--set", "redis.enabled=false")
    disabled_names = {d["metadata"]["name"] for d in disabled_docs}
    assert "valinor-worker-redis" not in disabled_names
    disabled_worker = next(
        d for d in disabled_docs if d.get("kind") == "Deployment" and d["metadata"]["name"] == "valinor-worker"
    )
    disabled_env = {
        entry["name"]: entry.get("value")
        for entry in disabled_worker["spec"]["template"]["spec"]["containers"][0].get("env", [])
    }
    assert disabled_env.get("REDIS_HOST") != "valinor-worker-redis"
