"""Static conformance tests for Kubernetes hub hardening."""

from __future__ import annotations

import fnmatch
import ipaddress
import re
import subprocess
from pathlib import Path
from typing import Any

import yaml

from conftest import REPO, load_yaml_docs

GITHUB_REPO_URL = "https://github.com/valinor-platform/valinor.git"
BOOTSTRAP_DEFAULT_PROJECT_APPS = {"valinor-hub-root", "valinor-projects"}
TEMPLATE_VAR_RE = re.compile(r"\{\{[^}]+\}\}")


def load_all(path: str | Path) -> list[dict[str, Any]]:
    """Load all non-empty YAML documents from a path relative to REPO (or absolute)."""
    return load_yaml_docs(path)


def hub_apps() -> list[Path]:
    """Return sorted Paths to all Argo CD Application manifests under k8s/gitops/hub."""
    return sorted((REPO / "k8s/gitops/hub").glob("*/application.yaml"))


def test_every_hub_dir_with_manifests_has_application() -> None:
    """Verify every k8s/gitops/hub subdirectory containing YAML manifests has application.yaml."""
    hub_dir = REPO / "k8s/gitops/hub"
    missing: list[str] = []
    for subdir in sorted(hub_dir.iterdir()):
        if not subdir.is_dir() or subdir.name == "tests":
            continue
        has_manifests = any(
            p
            for p in subdir.rglob("*.yaml")
            if "tests" not in p.relative_to(subdir).parts
        )
        if has_manifests and not (subdir / "application.yaml").is_file():
            missing.append(subdir.name)

    assert not missing, (
        f"Hub subdirectories with YAML manifests missing application.yaml: {missing}"
    )


def _extract_spec_repo_urls(app_spec: dict[str, Any]) -> set[str]:
    """Extract all source repoURL values from an Argo CD Application or template spec."""
    urls: set[str] = set()
    source = app_spec.get("source")
    if isinstance(source, dict) and source.get("repoURL"):
        urls.add(str(source["repoURL"]))
    for entry in app_spec.get("sources") or []:
        if isinstance(entry, dict) and entry.get("repoURL"):
            urls.add(str(entry["repoURL"]))
    return urls


def _gitops_yaml_files() -> list[Path]:
    """Return non-template YAML manifests under k8s/gitops."""
    gitops_dir = REPO / "k8s/gitops"
    return sorted(
        path
        for path in gitops_dir.rglob("*.yaml")
        if "templates" not in path.relative_to(gitops_dir).parts
    )


def _has_adjacent_shortcut(raw_text: str) -> bool:
    """Verify every `project: default` line has an inline or immediately preceding `# shortcut:` comment."""
    lines = raw_text.splitlines()
    default_indices = [
        idx for idx, line in enumerate(lines) if re.match(r"^\s*project:\s*default\b", line)
    ]
    if not default_indices:
        return False
    for idx in default_indices:
        inline = "# shortcut:" in lines[idx]
        preceding = idx > 0 and lines[idx - 1].lstrip().startswith("# shortcut:")
        if not (inline or preceding):
            return False
    return True


def test_no_application_uses_default_project() -> None:
    """Verify workload Applications and Spoke ApplicationSets move off the default project."""
    violations: list[str] = []

    projects_app_path = REPO / "k8s/gitops/hub/projects/application.yaml"
    if not projects_app_path.is_file():
        violations.append(f"Missing projects Application: {projects_app_path.relative_to(REPO)}")
    else:
        projects_doc = load_all(projects_app_path)[0]
        if projects_doc["metadata"].get("namespace") != "argocd":
            violations.append("valinor-projects must live in namespace argocd")
        if projects_doc["metadata"].get("annotations", {}).get("argocd.argoproj.io/sync-wave") != "-3":
            violations.append("valinor-projects must declare argocd.argoproj.io/sync-wave: '-3'")

    for yaml_path in _gitops_yaml_files():
        rel_path = yaml_path.relative_to(REPO)
        raw_text = yaml_path.read_text(encoding="utf-8")
        for doc in load_all(yaml_path):
            if not isinstance(doc, dict):
                continue
            kind = doc.get("kind")
            if kind == "Application":
                name = doc["metadata"]["name"]
                project = doc["spec"].get("project")
                if name in BOOTSTRAP_DEFAULT_PROJECT_APPS:
                    if project == "default" and not _has_adjacent_shortcut(raw_text):
                        violations.append(f"{rel_path} ({name}) uses default without adjacent # shortcut:")
                    elif project not in ("default", "hub"):
                        violations.append(f"{rel_path} ({name}) unexpected project {project!r}")
                elif project != "hub":
                    violations.append(f"{rel_path} ({name}) has project={project!r}, expected 'hub'")
            elif kind == "ApplicationSet":
                name = doc["metadata"]["name"]
                project = doc["spec"]["template"]["spec"].get("project")
                if project != "spokes":
                    violations.append(
                        f"{rel_path} ({name}) template has project={project!r}, expected 'spokes'"
                    )

    assert not violations, "Applications/ApplicationSets using default or wrong project:\n" + "\n".join(violations)


def _load_spokes_project() -> dict[str, Any]:
    """Load and validate baseline metadata of the spokes AppProject manifest."""
    spokes_path = REPO / "k8s/gitops/hub/projects/appproject-spokes.yaml"
    assert spokes_path.is_file(), f"Missing spokes AppProject: {spokes_path}"
    docs = load_all(spokes_path)
    assert len(docs) == 1
    proj = docs[0]
    assert proj.get("kind") == "AppProject"
    assert proj["metadata"]["name"] == "spokes"
    assert proj["metadata"]["namespace"] == "argocd"
    assert proj["metadata"].get("annotations", {}).get("argocd.argoproj.io/sync-wave") == "-3"
    return proj


def test_spoke_project_limits_destinations() -> None:
    """Verify AppProject spokes restricts destinations, sourceRepos, and namespaced kinds."""
    proj = _load_spokes_project()
    spec = proj["spec"]
    destinations = spec.get("destinations", [])
    assert destinations, "AppProject spokes must define explicit destinations"
    for dest in destinations:
        assert dest.get("name") == "valinor-spoke-local", (
            f"spokes destination must target cluster name valinor-spoke-local, got {dest}"
        )
        assert dest.get("server") != "*"

    dest_namespaces = [str(d.get("namespace", "")) for d in destinations]
    assert set(dest_namespaces) == {"ephemeral-*", "valinor-apps", "trivy-system"}
    assert not any(fnmatch.fnmatchcase("kube-system", pat) for pat in dest_namespaces), (
        f"spokes must not permit kube-system: {dest_namespaces}"
    )
    assert any(fnmatch.fnmatchcase("ephemeral-api-123", pat) for pat in dest_namespaces)

    assert spec.get("namespaceResourceWhitelist") == [{"group": "*", "kind": "*"}]
    assert not spec.get("namespaceResourceBlacklist"), "spokes must not blacklist namespaced kinds"
    assert not spec.get("clusterResourceBlacklist")

    source_repos = set(spec.get("sourceRepos", []))
    assert "*" not in source_repos
    assert GITHUB_REPO_URL in source_repos
    for doc in load_all("k8s/gitops/spokes/applicationset.yaml"):
        if doc.get("kind") == "ApplicationSet":
            template_repos = _extract_spec_repo_urls(doc["spec"]["template"]["spec"])
            assert template_repos <= source_repos, (
                f"ApplicationSet {doc['metadata']['name']} repos {template_repos} missing from spokes sourceRepos {source_repos}"
            )


def test_spoke_project_allows_trivy_cluster_kinds() -> None:
    """Verify AppProject spokes whitelists Namespace plus exact cluster kinds rendered by trivy-operator."""
    proj = _load_spokes_project()
    spec = proj["spec"]

    expected_cluster_kinds = {
        ("", "Namespace"),
        ("apiextensions.k8s.io", "CustomResourceDefinition"),
        ("rbac.authorization.k8s.io", "ClusterRole"),
        ("rbac.authorization.k8s.io", "ClusterRoleBinding"),
        ("aquasecurity.github.io", "ClusterComplianceReport"),
    }
    actual_cluster_kinds = {
        (str(entry.get("group", "")), str(entry.get("kind", "")))
        for entry in spec.get("clusterResourceWhitelist", [])
    }
    assert actual_cluster_kinds == expected_cluster_kinds, (
        f"spokes clusterResourceWhitelist mismatch: expected {sorted(expected_cluster_kinds)}, "
        f"got {sorted(actual_cluster_kinds)}"
    )


def test_hub_project_scopes_destinations_and_source_repos() -> None:
    """Verify AppProject hub restricts destinations to in-cluster and sourceRepos to known repos."""
    hub_path = REPO / "k8s/gitops/hub/projects/appproject-hub.yaml"
    assert hub_path.is_file(), f"Missing hub AppProject: {hub_path}"
    docs = load_all(hub_path)
    assert len(docs) == 1
    proj = docs[0]

    assert proj.get("kind") == "AppProject"
    assert proj["metadata"]["name"] == "hub"
    assert proj["metadata"]["namespace"] == "argocd"
    assert proj["metadata"].get("annotations", {}).get("argocd.argoproj.io/sync-wave") == "-3"

    spec = proj["spec"]
    assert spec.get("destinations") == [
        {"server": "https://kubernetes.default.svc", "namespace": "*"}
    ]
    assert spec.get("clusterResourceWhitelist") == [{"group": "*", "kind": "*"}]

    source_repos = set(spec.get("sourceRepos", []))
    assert "*" not in source_repos
    assert GITHUB_REPO_URL in source_repos
    assert {
        "https://kyverno.github.io/kyverno/",
        "https://vmware-tanzu.github.io/helm-charts",
    } <= source_repos

    for app_path in hub_apps():
        for doc in load_all(app_path):
            if doc.get("kind") == "Application":
                app_repos = _extract_spec_repo_urls(doc["spec"])
                assert app_repos <= source_repos, (
                    f"{app_path.relative_to(REPO)} repos {app_repos} missing from hub sourceRepos {source_repos}"
                )


def _cluster_identifier_matches(app_val: str, proj_val: str) -> bool:
    """Match an Application/template cluster identifier against an AppProject destination pattern."""
    if "{{" in app_val:
        return fnmatch.fnmatchcase(proj_val, TEMPLATE_VAR_RE.sub("*", app_val))
    return fnmatch.fnmatchcase(app_val, proj_val)


def _namespace_matches(app_ns: str, proj_ns: str) -> bool:
    """Match an Application/template namespace (with globs or template vars) against AppProject namespace."""
    candidate = TEMPLATE_VAR_RE.sub("sample", app_ns) if "{{" in app_ns else app_ns
    return fnmatch.fnmatchcase(candidate, proj_ns)


def _destination_admitted(
    app_dest: dict[str, Any], proj_destinations: list[dict[str, Any]]
) -> bool:
    """Return True if app_dest (exactly one of server/name + namespace) matches a project destination."""
    app_server = app_dest.get("server")
    app_name = app_dest.get("name")
    app_ns = app_dest.get("namespace")
    if bool(app_server) == bool(app_name) or not app_ns:
        return False

    for proj_dest in proj_destinations:
        proj_ns = proj_dest.get("namespace")
        if proj_ns is None or not _namespace_matches(str(app_ns), str(proj_ns)):
            continue
        if app_server is not None and proj_dest.get("server") is not None:
            if _cluster_identifier_matches(str(app_server), str(proj_dest["server"])):
                return True
        if app_name is not None and proj_dest.get("name") is not None:
            if _cluster_identifier_matches(str(app_name), str(proj_dest["name"])):
                return True
    return False


def test_applications_and_appsets_destinations_admitted_by_project() -> None:
    """Verify every Hub Application and Spoke ApplicationSet template destination is permitted by its AppProject."""
    projects: dict[str, dict[str, Any]] = {}
    for proj_path in sorted((REPO / "k8s/gitops/hub/projects").glob("appproject-*.yaml")):
        for doc in load_all(proj_path):
            if isinstance(doc, dict) and doc.get("kind") == "AppProject":
                projects[doc["metadata"]["name"]] = doc

    assert {"hub", "spokes"} <= set(projects), f"Expected hub and spokes AppProjects, got {sorted(projects)}"

    targets: list[tuple[str, str, dict[str, Any]]] = []
    for app_path in [*hub_apps(), REPO / "k8s/gitops/bootstrap/root-app.yaml"]:
        for doc in load_all(app_path):
            if doc.get("kind") == "Application":
                targets.append((str(app_path.relative_to(REPO)), doc["metadata"]["name"], doc["spec"]))

    appset_path = REPO / "k8s/gitops/spokes/applicationset.yaml"
    for doc in load_all(appset_path):
        if doc.get("kind") == "ApplicationSet":
            targets.append(
                (str(appset_path.relative_to(REPO)), doc["metadata"]["name"], doc["spec"]["template"]["spec"])
            )

    violations: list[str] = []
    for rel_path, name, spec in targets:
        project_name = spec.get("project")
        dest = spec.get("destination", {})
        if project_name == "default" and name in {"valinor-projects", "valinor-hub-root"}:
            continue
        if project_name not in projects:
            violations.append(f"{rel_path} ({name}) references unknown project {project_name!r}")
            continue
        allowed_dests = projects[project_name]["spec"].get("destinations", [])
        if not _destination_admitted(dest, allowed_dests):
            violations.append(
                f"{rel_path} ({name}) destination {dest} not admitted by project {project_name!r} ({allowed_dests})"
            )

    assert not violations, "Destinations not admitted by assigned AppProject:\n" + "\n".join(violations)


POLICY_PATH = Path("k8s/gitops/hub/policies/pss-restricted.yaml")
CONTAINER_POLICY_RULES = {
    "require-run-as-non-root",
    "require-seccomp-profile",
    "require-allow-privilege-escalation",
    "require-drop-all-capabilities",
    "require-read-only-rootfs",
}
REQUIRED_EXCLUDED_NAMESPACES = {
    "kube-system",
    "argocd",
    "monitoring",
    "velero",
    "kyverno",
    "trivy-system",
    "valinor-system",
    "keycloak",
}


def _extract_excluded_namespaces(rule: dict[str, Any]) -> set[str]:
    """Collect excluded namespace names from a Kyverno rule exclude block."""
    exclude = rule.get("exclude") or {}
    namespaces: set[str] = set()
    direct_res = exclude.get("resources")
    if isinstance(direct_res, dict):
        namespaces.update(str(ns) for ns in direct_res.get("namespaces") or [])
    for branch in ("any", "all"):
        for item in exclude.get(branch) or []:
            res = item.get("resources") if isinstance(item, dict) else None
            if isinstance(res, dict):
                namespaces.update(str(ns) for ns in res.get("namespaces") or [])
    return namespaces


def test_policy_has_foreach_over_containers_and_init() -> None:
    """Verify every container rule in pss-restricted uses foreach over containers and initContainers."""
    docs = load_all(POLICY_PATH)
    assert len(docs) == 1
    policy = docs[0]
    assert policy.get("kind") == "ClusterPolicy"
    assert policy["metadata"]["name"] == "pss-restricted"

    rules = {rule["name"]: rule for rule in policy["spec"].get("rules", [])}
    missing_rules = CONTAINER_POLICY_RULES - set(rules)
    assert not missing_rules, f"Missing expected container rules in {POLICY_PATH}: {sorted(missing_rules)}"

    for rule_name, rule in rules.items():
        validate = rule.get("validate", {})
        for bare_key in ("pattern", "anyPattern"):
            bare_val = validate.get(bare_key)
            if bare_val is not None:
                serialized = str(bare_val)
                assert "containers" not in serialized and "initContainers" not in serialized, (
                    f"Rule {rule_name} must use validate.foreach instead of bare {bare_key} over containers"
                )

        if rule_name in CONTAINER_POLICY_RULES:
            foreach_items = validate.get("foreach")
            assert isinstance(foreach_items, list) and foreach_items, (
                f"Container rule {rule_name} must define validate.foreach"
            )
            list_exprs = [str(item.get("list", "")) for item in foreach_items if isinstance(item, dict)]
            assert any("request.object.spec.containers" in expr for expr in list_exprs), (
                f"Container rule {rule_name} foreach must iterate request.object.spec.containers, got {list_exprs}"
            )
            assert any("initContainers" in expr for expr in list_exprs), (
                f"Container rule {rule_name} foreach must iterate initContainers, got {list_exprs}"
            )


def test_policy_excludes_system_namespaces() -> None:
    """Verify every rule in pss-restricted excludes all required hub/system namespaces."""
    policy = load_all(POLICY_PATH)[0]
    rules = policy["spec"].get("rules", [])
    assert rules, "Expected rules in pss-restricted ClusterPolicy"

    for rule in rules:
        excluded = _extract_excluded_namespaces(rule)
        missing = REQUIRED_EXCLUDED_NAMESPACES - excluded
        assert not missing, (
            f"Rule {rule['name']} missing excluded system namespaces {sorted(missing)} (found {sorted(excluded)})"
        )


def test_policy_starts_in_audit() -> None:
    """Verify pss-restricted starts with validationFailureAction: Audit and a # shortcut: annotation."""
    policy_file = REPO / POLICY_PATH
    raw_text = policy_file.read_text(encoding="utf-8")
    policy = load_all(POLICY_PATH)[0]
    assert policy["spec"].get("validationFailureAction") == "Audit"
    assert "# shortcut:" in raw_text, (
        "pss-restricted.yaml must document Audit mode with a '# shortcut:' comment"
    )


def test_kyverno_and_policies_applications_configured() -> None:
    """Verify valinor-kyverno and valinor-policies Applications declare waves, pinned chart, and exclusions."""
    kyverno_app_path = REPO / "k8s/gitops/hub/kyverno/application.yaml"
    kyverno_values_path = REPO / "k8s/gitops/hub/kyverno/values.yaml"
    policies_app_path = REPO / "k8s/gitops/hub/policies/application.yaml"

    assert kyverno_app_path.is_file(), f"Missing {kyverno_app_path}"
    assert kyverno_values_path.is_file(), f"Missing {kyverno_values_path}"
    assert policies_app_path.is_file(), f"Missing {policies_app_path}"

    kyverno_app = load_all(kyverno_app_path)[0]
    assert kyverno_app["metadata"]["name"] == "valinor-kyverno"
    assert kyverno_app["metadata"]["annotations"].get("argocd.argoproj.io/sync-wave") == "-2"
    assert kyverno_app["spec"]["project"] == "hub"
    assert kyverno_app["spec"]["destination"] == {
        "server": "https://kubernetes.default.svc",
        "namespace": "kyverno",
    }
    assert "CreateNamespace=true" in kyverno_app["spec"]["syncPolicy"].get("syncOptions", [])

    sources = kyverno_app["spec"].get("sources", [])
    assert len(sources) == 2, f"Expected multi-source helm+values on valinor-kyverno, got {sources}"
    chart_src = sources[0]
    assert chart_src["repoURL"] == "https://kyverno.github.io/kyverno/"
    assert chart_src["chart"] == "kyverno"
    assert re.match(r"^3\.\d+\.\d+$", str(chart_src.get("targetRevision", ""))), (
        f"Kyverno chart targetRevision must be pinned 3.x.y semver, got {chart_src.get('targetRevision')!r}"
    )
    assert "$values/k8s/gitops/hub/kyverno/values.yaml" in chart_src.get("helm", {}).get("valueFiles", [])

    policies_app = load_all(policies_app_path)[0]
    assert policies_app["metadata"]["name"] == "valinor-policies"
    assert policies_app["metadata"]["annotations"].get("argocd.argoproj.io/sync-wave") == "-1"
    assert policies_app["spec"]["project"] == "hub"
    assert policies_app["spec"]["source"]["path"] == "k8s/gitops/hub/policies"
    assert policies_app["spec"]["source"].get("directory", {}).get("exclude") == "{application.yaml,tests/*}"
    assert "SkipDryRunOnMissingResource=true" in policies_app["spec"]["syncPolicy"].get("syncOptions", [])


def test_velero_applications_configured() -> None:
    """Verify valinor-velero and valinor-velero-schedule Applications, waves, chart pin, and cleanup."""
    velero_app_path = REPO / "k8s/gitops/hub/velero/application.yaml"
    assert velero_app_path.is_file(), f"Missing {velero_app_path}"
    assert not (REPO / "k8s/gitops/hub/backup/velero.yaml").exists(), (
        "Legacy k8s/gitops/hub/backup/velero.yaml must be removed after moving to k8s/gitops/hub/velero/schedule.yaml"
    )

    apps = {
        doc["metadata"]["name"]: doc
        for doc in load_all(velero_app_path)
        if doc.get("kind") == "Application"
    }
    assert set(apps) == {"valinor-velero", "valinor-velero-schedule"}, (
        f"Expected valinor-velero and valinor-velero-schedule in {velero_app_path}, got {sorted(apps)}"
    )

    velero_app = apps["valinor-velero"]
    assert velero_app["metadata"]["namespace"] == "argocd"
    assert velero_app["metadata"].get("annotations", {}).get("argocd.argoproj.io/sync-wave") == "-2"
    assert velero_app["spec"]["project"] == "hub"
    assert velero_app["spec"]["destination"] == {
        "server": "https://kubernetes.default.svc",
        "namespace": "velero",
    }
    velero_sync_opts = set(velero_app["spec"]["syncPolicy"].get("syncOptions", []))
    assert {"CreateNamespace=true", "ServerSideApply=true"} <= velero_sync_opts

    sources = velero_app["spec"].get("sources", [])
    assert len(sources) == 2, f"Expected multi-source helm+values on valinor-velero, got {sources}"
    chart_src, values_src = sources[0], sources[1]
    assert chart_src["repoURL"] == "https://vmware-tanzu.github.io/helm-charts"
    assert chart_src["chart"] == "velero"
    assert re.match(r"^\d+\.\d+\.\d+$", str(chart_src.get("targetRevision", ""))), (
        f"Velero chart targetRevision must be pinned semver, got {chart_src.get('targetRevision')!r}"
    )
    assert "$values/k8s/gitops/hub/velero/values.yaml" in chart_src.get("helm", {}).get("valueFiles", [])
    assert values_src["repoURL"] == GITHUB_REPO_URL
    assert values_src.get("ref") == "values"

    sched_app = apps["valinor-velero-schedule"]
    assert sched_app["metadata"]["namespace"] == "argocd"
    assert sched_app["metadata"].get("annotations", {}).get("argocd.argoproj.io/sync-wave") == "0"
    assert sched_app["spec"]["project"] == "hub"
    assert sched_app["spec"]["destination"] == {
        "server": "https://kubernetes.default.svc",
        "namespace": "velero",
    }
    sched_src = sched_app["spec"]["source"]
    assert sched_src["repoURL"] == GITHUB_REPO_URL
    assert sched_src["path"] == "k8s/gitops/hub/velero"
    assert sched_src.get("directory", {}).get("include") == "schedule.yaml"
    assert "SkipDryRunOnMissingResource=true" in sched_app["spec"]["syncPolicy"].get("syncOptions", [])


def test_velero_schedule_covers_stateful_namespaces() -> None:
    """Verify Velero Schedule covers all stateful Hub namespaces without touching ephemeral spokes."""
    sched_path = REPO / "k8s/gitops/hub/velero/schedule.yaml"
    assert sched_path.is_file(), f"Missing {sched_path}"
    docs = load_all(sched_path)
    assert len(docs) == 1
    sched = docs[0]

    assert sched.get("apiVersion") == "velero.io/v1"
    assert sched.get("kind") == "Schedule"
    assert sched["metadata"]["namespace"] == "velero"
    assert sched["spec"].get("schedule")

    template = sched["spec"]["template"]
    included = set(template.get("includedNamespaces") or [])
    required = {"keycloak", "monitoring", "argocd", "valinor-identity", "portal"}
    assert required <= included, (
        f"Velero Schedule missing required Hub namespaces {sorted(required - included)}; found {sorted(included)}"
    )
    assert template.get("snapshotVolumes") is True
    assert template.get("storageLocation") == "default"


def test_velero_has_backup_location() -> None:
    """Verify Velero values declare a BackupStorageLocation with Secret reference and zero literal keys."""
    values_path = REPO / "k8s/gitops/hub/velero/values.yaml"
    assert values_path.is_file(), f"Missing {values_path}"
    raw_text = values_path.read_text(encoding="utf-8")
    for forbidden in ("aws_access_key_id", "aws_secret_access_key", "AKIA"):
        assert forbidden not in raw_text, f"Forbidden literal credential marker {forbidden!r} in {values_path}"

    values = load_all(values_path)[0]
    creds = values.get("credentials", {})
    assert creds.get("useSecret") is True
    assert creds.get("existingSecret"), "credentials.existingSecret must reference a pre-existing Secret"
    assert not creds.get("secretContents"), "credentials.secretContents must not embed literal credentials"

    bsls = values.get("configuration", {}).get("backupStorageLocation") or []
    assert isinstance(bsls, list) and bsls, "configuration.backupStorageLocation must define at least one entry"
    default_bsl = next((b for b in bsls if b.get("default") is True), bsls[0])
    assert default_bsl.get("provider") == "aws"
    assert default_bsl.get("bucket"), "BackupStorageLocation must define a bucket"

    bsl_cred = default_bsl.get("credential") or {}
    assert bsl_cred.get("name") == creds["existingSecret"], (
        "BackupStorageLocation.credential.name must reference credentials.existingSecret"
    )
    assert bsl_cred.get("key"), "BackupStorageLocation.credential.key must be set"


def test_velero_values_enforce_pss_restricted() -> None:
    """Verify Velero server, initContainers, and node-agent settings comply with PSS Restricted."""
    values_path = REPO / "k8s/gitops/hub/velero/values.yaml"
    assert values_path.is_file(), f"Missing {values_path}"
    values = load_all(values_path)[0]

    assert values.get("deployNodeAgent") is False, (
        "deployNodeAgent must remain false on Hub (node-agent uses hostPath/root)"
    )

    pod_sc = values.get("podSecurityContext") or {}
    assert pod_sc.get("runAsNonRoot") is True
    assert pod_sc.get("seccompProfile", {}).get("type") == "RuntimeDefault"

    container_sc = values.get("containerSecurityContext") or {}
    assert container_sc.get("runAsNonRoot") is True
    assert container_sc.get("allowPrivilegeEscalation") is False
    assert container_sc.get("readOnlyRootFilesystem") is True
    assert "ALL" in (container_sc.get("capabilities") or {}).get("drop", [])

    init_containers = values.get("initContainers") or []
    assert init_containers, "Velero values must configure provider plugin initContainer"
    for init_c in init_containers:
        isc = init_c.get("securityContext") or {}
        assert isc.get("runAsNonRoot") is True, f"initContainer {init_c.get('name')} must set runAsNonRoot: true"
        assert isc.get("allowPrivilegeEscalation") is False, (
            f"initContainer {init_c.get('name')} must set allowPrivilegeEscalation: false"
        )
        assert isc.get("readOnlyRootFilesystem") is True, (
            f"initContainer {init_c.get('name')} must set readOnlyRootFilesystem: true"
        )
        assert "ALL" in (isc.get("capabilities") or {}).get("drop", []), (
            f"initContainer {init_c.get('name')} must drop ALL capabilities"
        )


def _render_kustomize(rel_dir: str) -> list[dict[str, Any]]:
    """Render a Kustomize directory using kubectl kustomize and parse all YAML docs."""
    proc = subprocess.run(
        ["kubectl", "kustomize", str(REPO / rel_dir)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"kubectl kustomize failed for {rel_dir}: {proc.stderr}"
    return [doc for doc in yaml.safe_load_all(proc.stdout) if doc is not None]


def _render_worker(*extra_args: str) -> list[dict[str, Any]]:
    """Render the valinor-worker Helm chart and parse all YAML docs."""
    proc = subprocess.run(
        ["helm", "template", "valinor-worker", str(REPO / "k8s/gitops/apps/worker"), *extra_args],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"helm template failed for worker: {proc.stderr}"
    return [doc for doc in yaml.safe_load_all(proc.stdout) if doc is not None]


def _load_spoke_template_docs() -> list[dict[str, Any]]:
    """Load all raw YAML manifests from k8s/gitops/spokes/spoke-template."""
    docs: list[dict[str, Any]] = []
    for path in sorted((REPO / "k8s/gitops/spokes/spoke-template").glob("*.yaml")):
        docs.extend(load_all(path))
    return docs


def _spoke_and_app_bundles() -> dict[str, list[dict[str, Any]]]:
    """Return rendered manifests keyed by bundle name for spoke-template and all ephemeral apps."""
    return {
        "spoke-template": _load_spoke_template_docs(),
        "api": _render_kustomize("k8s/gitops/apps/api"),
        "frontend": _render_kustomize("k8s/gitops/apps/frontend"),
        "worker": _render_worker(),
    }


def _is_default_deny(policy: dict[str, Any]) -> bool:
    """Return True when a NetworkPolicy selects all pods and denies both Ingress and Egress."""
    spec = policy.get("spec") or {}
    policy_types = set(spec.get("policyTypes") or [])
    return (
        spec.get("podSelector") == {}
        and {"Ingress", "Egress"} <= policy_types
        and not spec.get("ingress")
        and not spec.get("egress")
    )


def _allows_dns_egress(policy: dict[str, Any]) -> bool:
    """Return True when a NetworkPolicy permits UDP and TCP port 53 egress to kube-dns in kube-system."""
    spec = policy.get("spec") or {}
    if "Egress" not in (spec.get("policyTypes") or []):
        return False
    for rule in spec.get("egress") or []:
        ports = {(p.get("protocol"), p.get("port")) for p in (rule.get("ports") or [])}
        if not {("UDP", 53), ("TCP", 53)} <= ports:
            continue
        for peer in rule.get("to") or []:
            ns_labels = (peer.get("namespaceSelector") or {}).get("matchLabels") or {}
            pod_labels = (peer.get("podSelector") or {}).get("matchLabels") or {}
            if (
                ns_labels.get("kubernetes.io/metadata.name") == "kube-system"
                and pod_labels.get("k8s-app") == "kube-dns"
            ):
                return True
    return False


def _has_peer_port_rule(
    policies: list[dict[str, Any]],
    *,
    target_app_label: str,
    direction: str,
    peer_app_label: str,
    port: int,
) -> bool:
    """Verify a NetworkPolicy targeting target_app_label allows direction traffic on port with peer_app_label."""
    peer_field = "from" if direction == "ingress" else "to"
    policy_type = "Ingress" if direction == "ingress" else "Egress"
    for policy in policies:
        spec = policy.get("spec") or {}
        target_labels = (spec.get("podSelector") or {}).get("matchLabels") or {}
        if target_labels.get("app.kubernetes.io/name") != target_app_label:
            continue
        if policy_type not in (spec.get("policyTypes") or []):
            continue
        for rule in spec.get(direction) or []:
            ports = {(p.get("protocol"), p.get("port")) for p in (rule.get("ports") or [])}
            if ("TCP", port) not in ports:
                continue
            for peer in rule.get(peer_field) or []:
                pod_labels = (peer.get("podSelector") or {}).get("matchLabels") or {}
                if pod_labels.get("app.kubernetes.io/name") == peer_app_label:
                    return True
    return False


def _parse_cpu_millicores(raw: str | int | float) -> int:
    """Convert Kubernetes CPU quantity string to millicores."""
    val = str(raw).strip()
    if val.endswith("m"):
        return int(val[:-1])
    return int(float(val) * 1000)


def _parse_memory_mib(raw: str | int) -> int:
    """Convert Kubernetes memory quantity string to MiB."""
    val = str(raw).strip()
    if val.endswith("Gi"):
        return int(float(val[:-2]) * 1024)
    if val.endswith("Mi"):
        return int(float(val[:-2]))
    raise AssertionError(f"Unsupported memory unit for conformance check: {raw!r}")


def test_each_app_ships_default_deny_and_allow() -> None:
    """Verify spoke-template and every ephemeral app ship default-deny, DNS egress, and explicit allow policies."""
    bundles = _spoke_and_app_bundles()
    policies_by_bundle: dict[str, list[dict[str, Any]]] = {}

    for name, docs in bundles.items():
        policies = [d for d in docs if d.get("kind") == "NetworkPolicy"]
        policies_by_bundle[name] = policies
        assert any(_is_default_deny(p) for p in policies), (
            f"{name} must ship a default-deny NetworkPolicy (podSelector: {{}}, Ingress+Egress)"
        )
        assert any(_allows_dns_egress(p) for p in policies), (
            f"{name} must ship a NetworkPolicy allowing DNS egress (UDP/TCP 53 to kube-system kube-dns)"
        )
        for policy in policies:
            ns = (policy.get("metadata") or {}).get("namespace")
            if name == "spoke-template":
                assert ns == "valinor-apps", f"spoke-template NetworkPolicy must target valinor-apps, got {ns!r}"
            else:
                assert ns is None, f"{name} NetworkPolicy must omit metadata.namespace, got {ns!r}"

    assert _has_peer_port_rule(
        policies_by_bundle["api"],
        target_app_label="valinor-api",
        direction="ingress",
        peer_app_label="valinor-frontend",
        port=8080,
    ), "api NetworkPolicy must allow ingress from valinor-frontend on TCP 8080"

    assert _has_peer_port_rule(
        policies_by_bundle["frontend"],
        target_app_label="valinor-frontend",
        direction="egress",
        peer_app_label="valinor-api",
        port=8080,
    ), "frontend NetworkPolicy must allow egress to valinor-api on TCP 8080"

    frontend_policies = [
        pol
        for pol in policies_by_bundle["frontend"]
        if ((pol.get("spec") or {}).get("podSelector") or {}).get("matchLabels", {}).get("app.kubernetes.io/name")
        == "valinor-frontend"
    ]
    assert frontend_policies, "Expected valinor-frontend NetworkPolicy"
    for pol in frontend_policies:
        ingress_rules = (pol.get("spec") or {}).get("ingress") or []
        assert ingress_rules, "valinor-frontend NetworkPolicy must declare scoped ingress rules on TCP 3000"
        for rule in ingress_rules:
            peers = rule.get("from") or []
            assert peers, "valinor-frontend ingress rule must restrict sources via from:"
            for peer in peers:
                ns_match = (peer.get("namespaceSelector") or {}).get("matchLabels") or {}
                pod_match = (peer.get("podSelector") or {}).get("matchLabels") or {}
                assert "app.kubernetes.io/part-of" not in ns_match, (
                    f"valinor-frontend ingress must not allow broad app.kubernetes.io/part-of namespace peers: {peer}"
                )
                assert ns_match and pod_match, (
                    f"valinor-frontend ingress peer must specify both namespaceSelector and podSelector: {peer}"
                )

    trivy_policies = [
        pol
        for pol in policies_by_bundle["spoke-template"]
        if ((pol.get("spec") or {}).get("podSelector") or {}).get("matchLabels", {}).get("app.kubernetes.io/name")
        == "trivy-operator"
    ]
    assert trivy_policies, "spoke-template must ship a NetworkPolicy for app.kubernetes.io/name: trivy-operator"
    trivy_egress_ports: set[tuple[str | None, int | None]] = set()
    for pol in trivy_policies:
        spec = pol.get("spec") or {}
        assert "Egress" in (spec.get("policyTypes") or [])
        egress_rules = spec.get("egress") or []
        assert egress_rules, "trivy-operator NetworkPolicy must permit API/DB egress"
        for rule in egress_rules:
            to_peers = rule.get("to") or []
            assert to_peers, f"trivy-operator egress rule must define explicit to: destinations: {rule}"
            for peer in to_peers:
                ip_block = peer.get("ipBlock")
                if isinstance(ip_block, dict) and ip_block.get("cidr") == "0.0.0.0/0":
                    assert "169.254.169.254/32" in (ip_block.get("except") or []), (
                        "Broad 0.0.0.0/0 ipBlock on trivy-operator must exclude 169.254.169.254/32"
                    )
                    assert "# shortcut:" in (REPO / "k8s/gitops/spokes/spoke-template/networkpolicy.yaml").read_text(
                        encoding="utf-8"
                    )
            for p in rule.get("ports") or []:
                trivy_egress_ports.add((p.get("protocol"), p.get("port")))
    assert {("TCP", 443), ("TCP", 6443)} <= trivy_egress_ports, (
        f"trivy-operator NetworkPolicy must allow TCP 443 and 6443 egress, got {trivy_egress_ports}"
    )

    assert _has_peer_port_rule(
        policies_by_bundle["worker"],
        target_app_label="valinor-worker",
        direction="egress",
        peer_app_label="valinor-worker-redis",
        port=6379,
    ), "worker NetworkPolicy must allow egress from valinor-worker to valinor-worker-redis on TCP 6379"

    assert _has_peer_port_rule(
        policies_by_bundle["worker"],
        target_app_label="valinor-worker-redis",
        direction="ingress",
        peer_app_label="valinor-worker",
        port=6379,
    ), "worker redis NetworkPolicy must allow ingress from valinor-worker on TCP 6379"

    worker_no_redis = _render_worker("--set", "redis.enabled=false")
    no_redis_policies = [d for d in worker_no_redis if d.get("kind") == "NetworkPolicy"]
    assert any(_is_default_deny(p) for p in no_redis_policies)
    assert any(
        any(
            ("TCP", 6379) in {(p.get("protocol"), p.get("port")) for p in (rule.get("ports") or [])}
            for rule in (pol.get("spec") or {}).get("egress") or []
        )
        for pol in no_redis_policies
        if ((pol.get("spec") or {}).get("podSelector") or {}).get("matchLabels", {}).get("app.kubernetes.io/name")
        == "valinor-worker"
    ), "worker with redis.enabled=false must allow external Redis egress on TCP 6379"


def test_namespaces_have_quota_and_limitrange() -> None:
    """Verify spoke-template and every ephemeral app ship bounded ResourceQuota and LimitRange."""
    bundles = _spoke_and_app_bundles()

    for name, docs in bundles.items():
        quotas = [d for d in docs if d.get("kind") == "ResourceQuota"]
        limits = [d for d in docs if d.get("kind") == "LimitRange"]
        assert len(quotas) == 1, f"{name} must ship exactly one ResourceQuota, found {len(quotas)}"
        assert len(limits) == 1, f"{name} must ship exactly one LimitRange, found {len(limits)}"

        quota = quotas[0]
        limit_range = limits[0]
        for obj in (quota, limit_range):
            ns = (obj.get("metadata") or {}).get("namespace")
            if name == "spoke-template":
                assert ns == "valinor-apps", f"spoke-template {obj['kind']} must target valinor-apps, got {ns!r}"
            else:
                assert ns is None, f"{name} {obj['kind']} must omit metadata.namespace, got {ns!r}"

        hard = (quota.get("spec") or {}).get("hard") or {}
        for key in ("requests.cpu", "requests.memory", "limits.cpu", "limits.memory", "pods"):
            assert key in hard, f"{name} ResourceQuota missing spec.hard[{key!r}]"
        assert 0 < _parse_cpu_millicores(hard["requests.cpu"]) <= 2000
        assert 0 < _parse_memory_mib(hard["requests.memory"]) <= 2048
        assert 0 < int(str(hard["pods"])) <= 20

        container_limits = [
            entry for entry in ((limit_range.get("spec") or {}).get("limits") or []) if entry.get("type") == "Container"
        ]
        assert container_limits, f"{name} LimitRange must define a Container limit entry"
        cl = container_limits[0]
        for section in ("min", "defaultRequest", "default", "max"):
            assert "cpu" in (cl.get(section) or {}) and "memory" in (cl.get(section) or {}), (
                f"{name} LimitRange Container entry missing {section} cpu/memory"
            )

        min_cpu = _parse_cpu_millicores(cl["min"]["cpu"])
        max_cpu = _parse_cpu_millicores(cl["max"]["cpu"])
        min_mem = _parse_memory_mib(cl["min"]["memory"])
        max_mem = _parse_memory_mib(cl["max"]["memory"])

        for dep in [d for d in docs if d.get("kind") == "Deployment"]:
            for container in dep["spec"]["template"]["spec"]["containers"]:
                res = container.get("resources") or {}
                req = res.get("requests") or {}
                lim = res.get("limits") or {}
                assert min_cpu <= _parse_cpu_millicores(req["cpu"]) <= max_cpu
                assert min_cpu <= _parse_cpu_millicores(lim["cpu"]) <= max_cpu
                assert min_mem <= _parse_memory_mib(req["memory"]) <= max_mem
                assert min_mem <= _parse_memory_mib(lim["memory"]) <= max_mem


def test_service_account_token_not_mounted() -> None:
    """Verify api, frontend, worker (plus redis/SA), and portal disable automountServiceAccountToken."""
    for app in ("api", "frontend"):
        docs = _render_kustomize(f"k8s/gitops/apps/{app}")
        deps = [d for d in docs if d.get("kind") == "Deployment"]
        assert deps, f"Expected Deployment in apps/{app}"
        for dep in deps:
            assert dep["spec"]["template"]["spec"].get("automountServiceAccountToken") is False, (
                f"apps/{app} Deployment/{dep['metadata']['name']} must set automountServiceAccountToken: false"
            )

    worker_docs = _render_worker()
    worker_deps = [d for d in worker_docs if d.get("kind") == "Deployment"]
    worker_sas = [d for d in worker_docs if d.get("kind") == "ServiceAccount"]
    assert worker_deps and worker_sas
    for dep in worker_deps:
        assert dep["spec"]["template"]["spec"].get("automountServiceAccountToken") is False, (
            f"apps/worker Deployment/{dep['metadata']['name']} must set automountServiceAccountToken: false"
        )
    for sa in worker_sas:
        assert sa.get("automountServiceAccountToken") is False, (
            f"apps/worker ServiceAccount/{sa['metadata']['name']} must set automountServiceAccountToken: false"
        )

    portal_dep = REPO / "k8s/gitops/hub/portal/deployment.yaml"
    if portal_dep.is_file():
        for doc in load_all(portal_dep):
            if doc.get("kind") == "Deployment":
                assert doc["spec"]["template"]["spec"].get("automountServiceAccountToken") is False, (
                    "portal Deployment must set automountServiceAccountToken: false"
                )


APP_DEPLOYMENT_NAMES = {
    "api": "valinor-api",
    "frontend": "valinor-frontend",
    "worker": "valinor-worker",
}


def _app_bundles() -> dict[str, list[dict[str, Any]]]:
    """Return rendered manifests keyed by ephemeral app bundle name."""
    return {
        "api": _render_kustomize("k8s/gitops/apps/api"),
        "frontend": _render_kustomize("k8s/gitops/apps/frontend"),
        "worker": _render_worker(),
    }


def _has_shortcut_near_key(raw_text: str, key_pattern: str) -> bool:
    """Return True when every line matching key_pattern has a `# shortcut:` comment in its immediate block."""
    lines = raw_text.splitlines()
    indices = [idx for idx, line in enumerate(lines) if re.match(key_pattern, line)]
    if not indices:
        return False
    for idx in indices:
        window = lines[max(0, idx - 1) : min(len(lines), idx + 4)]
        if not any("# shortcut:" in line for line in window):
            return False
    return True


def _max_surge_pods(dep: dict[str, Any], base_replicas: int) -> int:
    """Calculate integer surge pod count for a Deployment's RollingUpdate strategy."""
    rolling = ((dep.get("spec") or {}).get("strategy") or {}).get("rollingUpdate") or {}
    surge = rolling.get("maxSurge", 1)
    if isinstance(surge, int):
        return surge
    surge_str = str(surge).strip()
    if surge_str.endswith("%"):
        pct = int(surge_str[:-1])
        return (base_replicas * pct + 99) // 100
    return int(surge_str)


def test_deployments_have_pdb_hpa() -> None:
    """Verify api, frontend, and worker ship PDB (minAvailable: 1) and HPA (2..4, 70% CPU) within quota."""
    bundles = _app_bundles()

    for bundle_name, docs in bundles.items():
        app_dep_name = APP_DEPLOYMENT_NAMES[bundle_name]
        deployments = {d["metadata"]["name"]: d for d in docs if d.get("kind") == "Deployment"}
        assert app_dep_name in deployments, f"{bundle_name} missing Deployment/{app_dep_name}"
        app_dep = deployments[app_dep_name]
        app_pod_labels = app_dep["spec"]["template"]["metadata"].get("labels") or {}

        pdbs = [d for d in docs if d.get("kind") == "PodDisruptionBudget"]
        assert len(pdbs) == 1, f"{bundle_name} must ship exactly 1 PodDisruptionBudget, found {len(pdbs)}"
        pdb = pdbs[0]
        assert pdb.get("apiVersion") == "policy/v1"
        assert "namespace" not in (pdb.get("metadata") or {}), (
            f"{bundle_name} PDB must omit metadata.namespace"
        )
        pdb_spec = pdb.get("spec") or {}
        assert pdb_spec.get("minAvailable") == 1, f"{bundle_name} PDB must set minAvailable: 1"
        assert "maxUnavailable" not in pdb_spec, f"{bundle_name} PDB must not combine minAvailable and maxUnavailable"
        pdb_match = ((pdb_spec.get("selector") or {}).get("matchLabels") or {})
        assert pdb_match and pdb_match.items() <= app_pod_labels.items(), (
            f"{bundle_name} PDB selector {pdb_match} must match {app_dep_name} pod labels {app_pod_labels}"
        )

        hpas = [d for d in docs if d.get("kind") == "HorizontalPodAutoscaler"]
        assert len(hpas) == 1, f"{bundle_name} must ship exactly 1 HorizontalPodAutoscaler, found {len(hpas)}"
        hpa = hpas[0]
        assert hpa.get("apiVersion") == "autoscaling/v2"
        assert "namespace" not in (hpa.get("metadata") or {}), (
            f"{bundle_name} HPA must omit metadata.namespace"
        )
        hpa_spec = hpa.get("spec") or {}
        assert hpa_spec.get("scaleTargetRef") == {
            "apiVersion": "apps/v1",
            "kind": "Deployment",
            "name": app_dep_name,
        }, f"{bundle_name} HPA scaleTargetRef mismatch: {hpa_spec.get('scaleTargetRef')}"
        assert hpa_spec.get("minReplicas") == 2, f"{bundle_name} HPA minReplicas must be 2"
        assert hpa_spec.get("maxReplicas") == 4, f"{bundle_name} HPA maxReplicas must be 4"

        cpu_metrics = [
            m
            for m in (hpa_spec.get("metrics") or [])
            if m.get("type") == "Resource" and (m.get("resource") or {}).get("name") == "cpu"
        ]
        assert cpu_metrics, f"{bundle_name} HPA must define CPU Resource metric"
        target = (cpu_metrics[0].get("resource") or {}).get("target") or {}
        assert target.get("type") == "Utilization"
        assert target.get("averageUtilization") == 70, (
            f"{bundle_name} HPA CPU averageUtilization must be 70, got {target}"
        )

        if bundle_name == "worker":
            redis_dep = deployments["valinor-worker-redis"]
            redis_labels = redis_dep["spec"]["template"]["metadata"].get("labels") or {}
            assert not (pdb_match.items() <= redis_labels.items()), (
                "worker PDB must not select single-replica valinor-worker-redis pods"
            )

        quota = next(d for d in docs if d.get("kind") == "ResourceQuota")
        hard = quota["spec"]["hard"]
        max_pods = 0
        max_req_cpu = 0
        max_req_mem = 0
        max_lim_cpu = 0
        max_lim_mem = 0
        for dep_name, dep in deployments.items():
            base_reps = hpa_spec["maxReplicas"] if dep_name == app_dep_name else int((dep.get("spec") or {}).get("replicas", 1))
            worst_pods = base_reps + _max_surge_pods(dep, base_reps)
            max_pods += worst_pods
            for container in dep["spec"]["template"]["spec"]["containers"]:
                res = container.get("resources") or {}
                max_req_cpu += worst_pods * _parse_cpu_millicores(res["requests"]["cpu"])
                max_req_mem += worst_pods * _parse_memory_mib(res["requests"]["memory"])
                max_lim_cpu += worst_pods * _parse_cpu_millicores(res["limits"]["cpu"])
                max_lim_mem += worst_pods * _parse_memory_mib(res["limits"]["memory"])

        assert max_pods <= int(str(hard["pods"])), f"{bundle_name} worst-case pods {max_pods} > quota {hard['pods']}"
        assert max_req_cpu <= _parse_cpu_millicores(hard["requests.cpu"]), (
            f"{bundle_name} worst-case req cpu {max_req_cpu}m > quota {hard['requests.cpu']}"
        )
        assert max_req_mem <= _parse_memory_mib(hard["requests.memory"]), (
            f"{bundle_name} worst-case req mem {max_req_mem}Mi > quota {hard['requests.memory']}"
        )
        assert max_lim_cpu <= _parse_cpu_millicores(hard["limits.cpu"]), (
            f"{bundle_name} worst-case lim cpu {max_lim_cpu}m > quota {hard['limits.cpu']}"
        )
        assert max_lim_mem <= _parse_memory_mib(hard["limits.memory"]), (
            f"{bundle_name} worst-case lim mem {max_lim_mem}Mi > quota {hard['limits.memory']}"
        )

    worker_values = load_all("k8s/gitops/apps/worker/values.yaml")[0]
    assert worker_values.get("pdb") == {"enabled": True, "minAvailable": 1}
    assert worker_values.get("autoscaling") == {
        "enabled": True,
        "minReplicas": 2,
        "maxReplicas": 4,
        "targetCPUUtilizationPercentage": 70,
    }

    disabled_docs = _render_worker("--set", "autoscaling.enabled=false", "--set", "pdb.enabled=false")
    assert not [d for d in disabled_docs if d.get("kind") in ("HorizontalPodAutoscaler", "PodDisruptionBudget")]
    disabled_worker = next(
        d for d in disabled_docs if d.get("kind") == "Deployment" and d["metadata"]["name"] == "valinor-worker"
    )
    assert disabled_worker["spec"].get("replicas") == 2

    tuned_docs = _render_worker(
        "--set", "autoscaling.maxReplicas=3", "--set", "autoscaling.targetCPUUtilizationPercentage=80"
    )
    tuned_hpa = next(d for d in tuned_docs if d.get("kind") == "HorizontalPodAutoscaler")
    assert tuned_hpa["spec"]["maxReplicas"] == 3
    assert tuned_hpa["spec"]["metrics"][0]["resource"]["target"]["averageUtilization"] == 80


def test_deployments_declare_strategy_and_spread() -> None:
    """Verify all app Deployments declare RollingUpdate (maxUnavailable: 0), revisionHistoryLimit, and spread."""
    for bundle_name, docs in _app_bundles().items():
        deployments = [d for d in docs if d.get("kind") == "Deployment"]
        assert deployments, f"Expected Deployments in {bundle_name}"
        for dep in deployments:
            dep_name = dep["metadata"]["name"]
            spec = dep["spec"]
            strategy = spec.get("strategy") or {}
            assert strategy.get("type") == "RollingUpdate", (
                f"{bundle_name} Deployment/{dep_name} must use RollingUpdate strategy"
            )
            rolling = strategy.get("rollingUpdate") or {}
            assert rolling.get("maxUnavailable") == 0, (
                f"{bundle_name} Deployment/{dep_name} must set rollingUpdate.maxUnavailable: 0"
            )
            assert rolling.get("maxSurge") is not None, (
                f"{bundle_name} Deployment/{dep_name} must set rollingUpdate.maxSurge"
            )

            rev_limit = spec.get("revisionHistoryLimit")
            assert isinstance(rev_limit, int) and 1 <= rev_limit <= 10, (
                f"{bundle_name} Deployment/{dep_name} must set bounded revisionHistoryLimit (1..10), got {rev_limit!r}"
            )

            pod_spec = spec["template"]["spec"]
            pod_labels = spec["template"]["metadata"].get("labels") or {}
            spreads = pod_spec.get("topologySpreadConstraints") or []
            assert spreads, f"{bundle_name} Deployment/{dep_name} must define topologySpreadConstraints"
            topology_keys = {c.get("topologyKey") for c in spreads}
            assert "kubernetes.io/hostname" in topology_keys, (
                f"{bundle_name} Deployment/{dep_name} topologySpreadConstraints must include kubernetes.io/hostname"
            )
            for constraint in spreads:
                assert constraint.get("maxSkew") == 1, (
                    f"{bundle_name} Deployment/{dep_name} spread constraint must set maxSkew: 1"
                )
                assert constraint.get("whenUnsatisfiable") in ("ScheduleAnyway", "DoNotSchedule"), (
                    f"{bundle_name} Deployment/{dep_name} unexpected whenUnsatisfiable: {constraint}"
                )
                match_labels = ((constraint.get("labelSelector") or {}).get("matchLabels") or {})
                assert match_labels and match_labels.items() <= pod_labels.items(), (
                    f"{bundle_name} Deployment/{dep_name} spread labelSelector {match_labels} must match {pod_labels}"
                )


def test_startup_probe_present() -> None:
    """Verify all app Deployment containers define startupProbe/livenessProbe/readinessProbe."""
    for bundle_name, docs in _app_bundles().items():
        for dep in [d for d in docs if d.get("kind") == "Deployment"]:
            dep_name = dep["metadata"]["name"]
            for container in dep["spec"]["template"]["spec"]["containers"]:
                cname = container["name"]
                for probe_name in ("startupProbe", "livenessProbe", "readinessProbe"):
                    assert container.get(probe_name), (
                        f"{bundle_name} Deployment/{dep_name} container {cname} missing {probe_name}"
                    )

                if dep_name == "valinor-frontend":
                    assert container["readinessProbe"]["httpGet"]["path"] == "/readyz"
                    assert container["livenessProbe"]["httpGet"]["path"] == "/healthz"
                    assert container["startupProbe"]["httpGet"]["path"] == "/healthz"
                elif dep_name == "valinor-api":
                    assert container["readinessProbe"]["httpGet"]["path"] == "/healthz"
                    assert container["livenessProbe"]["httpGet"]["path"] == "/healthz"
                    assert container["startupProbe"]["httpGet"]["path"] == "/healthz"
                elif dep_name == "valinor-worker":
                    for probe_name in ("startupProbe", "livenessProbe", "readinessProbe"):
                        assert "exec" in container[probe_name], (
                            f"valinor-worker {probe_name} must use exec probe when worker exposes no HTTP server"
                        )

    api_dep_raw = (REPO / "k8s/gitops/apps/api/deployment.yaml").read_text(encoding="utf-8")
    assert _has_shortcut_near_key(api_dep_raw, r"^\s*readinessProbe:\s*$"), (
        "k8s/gitops/apps/api/deployment.yaml must annotate readinessProbe /healthz reuse with '# shortcut:'"
    )
    worker_dep_raw = (REPO / "k8s/gitops/apps/worker/templates/deployment.yaml").read_text(encoding="utf-8")
    assert _has_shortcut_near_key(worker_dep_raw, r"^\s*readinessProbe:\s*$"), (
        "k8s/gitops/apps/worker/templates/deployment.yaml must annotate readinessProbe exec shortcut with '# shortcut:'"
    )


def test_reaper_egress_443_has_destination() -> None:
    """Verify valinor-reaper NetworkPolicy restricts 443/6443 egress to explicit private API server CIDRs."""
    np_path = REPO / "k8s/gitops/hub/reaper/networkpolicy.yaml"
    assert np_path.is_file(), f"Missing {np_path}"
    raw_text = np_path.read_text(encoding="utf-8")
    docs = load_all(np_path)
    assert len(docs) == 1
    pol = docs[0]

    assert pol.get("kind") == "NetworkPolicy"
    assert pol["metadata"]["name"] == "valinor-reaper"
    assert pol["metadata"]["namespace"] == "valinor-system"

    spec = pol.get("spec") or {}
    assert (spec.get("podSelector") or {}).get("matchLabels", {}).get("app.kubernetes.io/name") == "valinor-reaper"
    assert {"Ingress", "Egress"} <= set(spec.get("policyTypes") or [])
    assert spec.get("ingress") == []

    egress_rules = spec.get("egress") or []
    assert egress_rules, "valinor-reaper NetworkPolicy must define egress rules"

    imds_ip = ipaddress.ip_address("169.254.169.254")
    covered_ports: set[tuple[str | None, int | None]] = set()
    api_ports_found: set[int] = set()
    saw_ip_block = False

    for rule in egress_rules:
        rule_ports = {(p.get("protocol"), p.get("port")) for p in (rule.get("ports") or [])}
        covered_ports |= rule_ports
        to_peers = rule.get("to") or []
        assert to_peers, f"valinor-reaper egress rule must define explicit to: destinations: {rule}"

        if ("TCP", 443) in rule_ports or ("TCP", 6443) in rule_ports:
            for port in (443, 6443):
                if ("TCP", port) in rule_ports:
                    api_ports_found.add(port)
            for peer in to_peers:
                assert isinstance(peer, dict) and peer, f"Empty peer in valinor-reaper 443/6443 egress rule: {rule}"
                if "ipBlock" in peer:
                    saw_ip_block = True
                    ip_block = peer["ipBlock"]
                    cidr_raw = str(ip_block.get("cidr", ""))
                    assert cidr_raw and cidr_raw != "0.0.0.0/0", (
                        f"valinor-reaper 443/6443 egress must use bounded API server CIDRs, got {cidr_raw!r}"
                    )
                    net = ipaddress.ip_network(cidr_raw, strict=False)
                    assert net.is_private, (
                        f"valinor-reaper local API server ipBlock must be private RFC1918 CIDR, got {cidr_raw!r}"
                    )
                    except_nets = [
                        ipaddress.ip_network(str(exc), strict=False)
                        for exc in (ip_block.get("except") or [])
                    ]
                    imds_allowed = imds_ip in net and not any(imds_ip in exc for exc in except_nets)
                    assert not imds_allowed, f"valinor-reaper ipBlock {ip_block} must not permit IMDS {imds_ip}"
                else:
                    assert peer.get("namespaceSelector") or peer.get("podSelector"), (
                        f"valinor-reaper peer without ipBlock must specify selectors: {peer}"
                    )

    assert {443, 6443} <= api_ports_found, (
        f"valinor-reaper NetworkPolicy must allow TCP 443 and 6443 egress to API server, got {api_ports_found}"
    )
    assert saw_ip_block, "valinor-reaper 443/6443 egress rule must specify ipBlock destinations"
    assert {("UDP", 53), ("TCP", 53), ("TCP", 8080), ("TCP", 3100)} <= covered_ports, (
        f"valinor-reaper must retain DNS (53), Keycloak (8080), and Loki (3100) egress; got {covered_ports}"
    )

    lines = raw_text.splitlines()
    ipblock_indices = [idx for idx, line in enumerate(lines) if "ipBlock:" in line]
    assert ipblock_indices, "Expected ipBlock: entries in reaper/networkpolicy.yaml"
    first_ipblock_idx = ipblock_indices[0]
    window = lines[max(0, first_ipblock_idx - 3) : first_ipblock_idx + 1]
    assert any("# shortcut:" in line for line in window), (
        "k8s/gitops/hub/reaper/networkpolicy.yaml must document local API CIDR ipBlock with '# shortcut:'"
    )


def test_reaper_alert_rule_exists() -> None:
    """Verify valinor-observability-rules Application and PrometheusRule valinor-platform with ReaperNotRunning."""
    app_path = REPO / "k8s/gitops/hub/observability-rules/application.yaml"
    rules_path = REPO / "k8s/gitops/hub/observability-rules/rules.yaml"
    assert app_path.is_file(), f"Missing {app_path}"
    assert rules_path.is_file(), f"Missing {rules_path}"

    app_docs = load_all(app_path)
    assert len(app_docs) == 1
    app = app_docs[0]
    assert app.get("kind") == "Application"
    assert app["metadata"]["name"] == "valinor-observability-rules"
    assert app["metadata"]["namespace"] == "argocd"
    assert app["metadata"].get("annotations", {}).get("argocd.argoproj.io/sync-wave") == "0"

    app_spec = app["spec"]
    assert app_spec.get("project") == "hub"
    assert app_spec.get("destination") == {
        "server": "https://kubernetes.default.svc",
        "namespace": "monitoring",
    }
    src = app_spec.get("source") or {}
    assert src.get("repoURL") == GITHUB_REPO_URL
    assert src.get("path") == "k8s/gitops/hub/observability-rules"
    directory = src.get("directory") or {}
    assert directory.get("exclude") == "application.yaml" or directory.get("include") == "rules.yaml", (
        f"valinor-observability-rules must exclude application.yaml from self-sync, got {directory}"
    )
    sync_policy = app_spec.get("syncPolicy") or {}
    assert sync_policy.get("automated") == {"prune": True, "selfHeal": True}
    assert "SkipDryRunOnMissingResource=true" in (sync_policy.get("syncOptions") or [])

    prom_stack_app = load_all("k8s/gitops/hub/prometheus-stack/application.yaml")[0]
    prom_release_name = prom_stack_app["metadata"]["name"]
    prom_values = load_all("k8s/gitops/hub/prometheus-stack/values.yaml")[0]
    prom_spec_values = (prom_values.get("prometheus") or {}).get("prometheusSpec") or {}
    rule_selector_uses_helm_values = prom_spec_values.get("ruleSelectorNilUsesHelmValues", True)

    rule_docs = load_all(rules_path)
    assert len(rule_docs) == 1
    prom_rule = rule_docs[0]
    assert prom_rule.get("apiVersion") == "monitoring.coreos.com/v1"
    assert prom_rule.get("kind") == "PrometheusRule"
    assert prom_rule["metadata"]["name"] == "valinor-platform"
    assert prom_rule["metadata"]["namespace"] == "monitoring"
    rule_labels = prom_rule["metadata"].get("labels") or {}
    if rule_selector_uses_helm_values:
        assert rule_labels.get("release") == prom_release_name, (
            f"PrometheusRule must carry release={prom_release_name!r} to match Prometheus ruleSelector; got {rule_labels}"
        )

    reaper_alerts = [
        rule
        for group in (prom_rule.get("spec") or {}).get("groups") or []
        for rule in (group.get("rules") or [])
        if rule.get("alert") == "ReaperNotRunning"
    ]
    assert len(reaper_alerts) == 1, f"Expected single ReaperNotRunning alert rule, got {reaper_alerts}"
    alert = reaper_alerts[0]
    assert alert.get("for") == "5m"

    expr = " ".join(str(alert.get("expr", "")).split())
    assert re.search(
        r'time\(\)\s*-\s*kube_cronjob_status_last_successful_time\{[^}]*cronjob="valinor-reaper"[^}]*\}\s*>\s*900\b',
        expr,
    ), f"Unexpected ReaperNotRunning PromQL expression: {expr!r}"
    assert (alert.get("labels") or {}).get("severity"), "ReaperNotRunning alert must declare severity label"
    annotations = alert.get("annotations") or {}
    assert annotations.get("summary") and annotations.get("description"), (
        f"ReaperNotRunning alert must define summary and description annotations, got {annotations}"
    )


EXPECTED_HUB_SYNC_WAVES = {
    "valinor-projects": "-3",
    "valinor-argocd": "-2",
    "valinor-kyverno": "-2",
    "valinor-velero": "-2",
    "valinor-prometheus-stack": "-2",
    "valinor-trivy-operator": "-2",
    "valinor-policies": "-1",
    "valinor-velero-schedule": "0",
    "valinor-observability-rules": "0",
    "valinor-keycloak": "0",
    "valinor-keycloak-grant": "0",
    "valinor-loki": "0",
    "valinor-grafana": "0",
    "valinor-reaper": "0",
    "valinor-spokes-applicationset": "0",
}
OPTIONAL_ON_DISK_SYNC_WAVES = {
    "valinor-backstage": "0",
    "valinor-portal": "0",
}


def test_applications_declare_sync_wave() -> None:
    """Verify every Hub Application declares an explicit argocd.argoproj.io/sync-wave in tier order."""
    discovered_waves: dict[str, str] = {}
    for app_path in hub_apps():
        for doc in load_all(app_path):
            if doc.get("kind") != "Application":
                continue
            name = doc["metadata"]["name"]
            annotations = doc["metadata"].get("annotations") or {}
            wave = annotations.get("argocd.argoproj.io/sync-wave")
            assert isinstance(wave, str) and wave.strip(), (
                f"{app_path.relative_to(REPO)} ({name}) missing argocd.argoproj.io/sync-wave annotation"
            )
            try:
                int(wave)
            except ValueError as exc:
                raise AssertionError(
                    f"{app_path.relative_to(REPO)} ({name}) sync-wave must be integer string, got {wave!r}"
                ) from exc
            discovered_waves[name] = wave

    missing_apps = set(EXPECTED_HUB_SYNC_WAVES) - set(discovered_waves)
    assert not missing_apps, f"Missing expected Hub Applications: {sorted(missing_apps)}"

    expected_combined = {**EXPECTED_HUB_SYNC_WAVES, **OPTIONAL_ON_DISK_SYNC_WAVES}
    unexpected_apps = set(discovered_waves) - set(expected_combined)
    assert not unexpected_apps, (
        f"Unexpected Hub Applications without documented sync-wave expectation: {sorted(unexpected_apps)}"
    )

    for app_name, actual_wave in discovered_waves.items():
        expected_wave = expected_combined[app_name]
        assert actual_wave == expected_wave, (
            f"Application {app_name} expected sync-wave {expected_wave!r}, got {actual_wave!r}"
        )

    assert int(discovered_waves["valinor-projects"]) < int(discovered_waves["valinor-kyverno"])
    assert int(discovered_waves["valinor-kyverno"]) < int(discovered_waves["valinor-policies"])
    assert int(discovered_waves["valinor-policies"]) < int(discovered_waves["valinor-reaper"])

    for proj_path in sorted((REPO / "k8s/gitops/hub/projects").glob("appproject-*.yaml")):
        proj = load_all(proj_path)[0]
        assert (proj["metadata"].get("annotations") or {}).get("argocd.argoproj.io/sync-wave") == "-3"


def test_target_revision_is_not_head_in_prod_overlay() -> None:
    """Verify bootstrap Kustomize overlays keep HEAD in local and pin a release tag in prod."""
    base_kustomization = REPO / "k8s/gitops/bootstrap/kustomization.yaml"
    bootstrap_base_kustomization = REPO / "k8s/gitops/bootstrap/base/kustomization.yaml"
    bootstrap_base_root = REPO / "k8s/gitops/bootstrap/base/root-app.yaml"
    local_kustomization = REPO / "k8s/gitops/bootstrap/overlays/local/kustomization.yaml"
    prod_kustomization = REPO / "k8s/gitops/bootstrap/overlays/prod/kustomization.yaml"

    for path in (
        base_kustomization,
        bootstrap_base_kustomization,
        bootstrap_base_root,
        local_kustomization,
        prod_kustomization,
    ):
        assert path.is_file(), f"Missing bootstrap Kustomize file: {path.relative_to(REPO)}"

    base_root_raw = (REPO / "k8s/gitops/bootstrap/root-app.yaml").read_text(encoding="utf-8")
    base_root = load_all("k8s/gitops/bootstrap/root-app.yaml")[0]
    assert base_root["spec"]["source"].get("targetRevision") == "HEAD", (
        "Base root-app.yaml must retain targetRevision: HEAD for the local profile"
    )
    assert "# shortcut:" in base_root_raw, (
        "Base root-app.yaml must document local targetRevision: HEAD with '# shortcut:'"
    )

    local_docs = _render_kustomize("k8s/gitops/bootstrap/overlays/local")
    local_root = next(
        d for d in local_docs if d.get("kind") == "Application" and d["metadata"]["name"] == "valinor-hub-root"
    )
    assert local_root["spec"]["source"].get("targetRevision") == "HEAD"
    assert local_root["spec"]["source"].get("repoURL") == "https://github.com/valinor-platform/valinor.git"

    prod_docs = _render_kustomize("k8s/gitops/bootstrap/overlays/prod")
    prod_root = next(
        d for d in prod_docs if d.get("kind") == "Application" and d["metadata"]["name"] == "valinor-hub-root"
    )
    prod_rev = str(prod_root["spec"]["source"].get("targetRevision", ""))
    assert prod_rev and prod_rev not in {"HEAD", "main", "master"}, (
        f"Prod overlay must pin targetRevision to a release tag instead of {prod_rev!r}"
    )
    assert re.match(r"^v\d+\.\d+\.\d+$", prod_rev), (
        f"Prod overlay targetRevision must be a pinned semver tag (e.g. v0.1.0), got {prod_rev!r}"
    )
    assert prod_root["spec"]["source"].get("repoURL") == GITHUB_REPO_URL


def test_gitops_hygiene_no_root_gitkeep_and_pytest_cache_ignored() -> None:
    """Verify k8s/gitops/.gitkeep is removed and .pytest_cache is ignored and untracked."""
    assert not (REPO / "k8s/gitops/.gitkeep").exists(), (
        "k8s/gitops/.gitkeep is obsolete and must be removed"
    )
    gitignore = (REPO / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert ".pytest_cache/" in gitignore, ".gitignore must ignore .pytest_cache/"

    tracked = subprocess.run(
        ["git", "-C", str(REPO), "ls-files", "--", "*pytest_cache*"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert not tracked.stdout.strip(), (
        f".pytest_cache files must not be tracked in git index: {tracked.stdout.strip()}"
    )


def _expand_argocd_glob(pattern: str) -> list[str]:
    """Expand simple Argo CD directory glob brace groups such as '{a,b}'."""
    match = re.search(r"\{([^{}]+)\}", pattern)
    if not match:
        return [pattern]
    prefix = pattern[: match.start()]
    suffix = pattern[match.end() :]
    expanded: list[str] = []
    for option in match.group(1).split(","):
        expanded.extend(_expand_argocd_glob(f"{prefix}{option.strip()}{suffix}"))
    return expanded


def test_argocd_cm_defines_application_health_check() -> None:
    """Verify Argo CD Helm values configure argoproj.io_Application Lua health check so sync-wave gating works."""
    argocd_app = load_all("k8s/gitops/hub/argocd/application.yaml")[0]
    sources = argocd_app["spec"]["sources"]
    assert sources[0]["chart"] == "argo-cd"
    assert sources[0]["repoURL"] == "https://argoproj.github.io/argo-helm"
    assert "$values/k8s/gitops/hub/argocd/values.yaml" in sources[0]["helm"]["valueFiles"]

    values = load_all("k8s/gitops/hub/argocd/values.yaml")[0]
    cm_data = (values.get("configs") or {}).get("cm") or {}
    assert cm_data.get("create") is True, "configs.cm.create must be true in k8s/gitops/hub/argocd/values.yaml"

    health_key = "resource.customizations.health.argoproj.io_Application"
    health_lua = cm_data.get(health_key)
    assert isinstance(health_lua, str) and health_lua.strip(), (
        f"argocd values configs.cm must define {health_key} for Argo CD sync-wave health gating"
    )
    for expected_token in (
        'hs.status = "Progressing"',
        "obj.status.health",
        "hs.status = obj.status.health.status",
        "return hs",
    ):
        assert expected_token in health_lua, (
            f"argocd values configs.cm {health_key} missing expected Lua health logic {expected_token!r}"
        )


def test_directory_hub_apps_exclude_application_yaml() -> None:
    """Verify directory-based Hub Applications targeting their own parent directory exclude application.yaml."""
    checked_apps: set[str] = set()
    violations: list[str] = []

    for app_path in hub_apps():
        parent_rel = app_path.parent.relative_to(REPO).as_posix()
        for doc in load_all(app_path):
            if doc.get("kind") != "Application":
                continue
            source = (doc.get("spec") or {}).get("source")
            if not isinstance(source, dict):
                continue
            source_path = str(source.get("path", "")).rstrip("/")
            if source_path != parent_rel:
                continue

            app_name = doc["metadata"]["name"]
            checked_apps.add(app_name)
            directory = source.get("directory") or {}
            exclude_pat = str(directory.get("exclude") or "").strip()
            include_pat = str(directory.get("include") or "").strip()

            excluded = bool(exclude_pat) and any(
                fnmatch.fnmatchcase("application.yaml", pat)
                for pat in _expand_argocd_glob(exclude_pat)
            )
            included_excludes_app = bool(include_pat) and not any(
                fnmatch.fnmatchcase("application.yaml", pat)
                for pat in _expand_argocd_glob(include_pat)
            )
            if not (excluded or included_excludes_app):
                violations.append(
                    f"{app_path.relative_to(REPO)} ({app_name}) targets {source_path} without excluding application.yaml (directory={directory})"
                )

    assert {"valinor-reaper", "valinor-keycloak-grant"} <= checked_apps
    assert not violations, "Directory-based Hub Applications risk self-sync:\n" + "\n".join(violations)


