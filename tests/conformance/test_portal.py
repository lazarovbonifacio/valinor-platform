"""Conformance checks for the Go Valinor Portal deployment and NetworkPolicy wiring."""

from __future__ import annotations

from conftest import load_yaml_docs


def test_portal_deployment_is_pss_restricted_and_wired_to_grant_and_gitops() -> None:
    dep = load_yaml_docs("k8s/gitops/hub/portal/deployment.yaml")[0]
    spec = dep["spec"]["template"]["spec"]
    assert spec.get("automountServiceAccountToken") is False
    pod_sc = spec.get("securityContext", {})
    assert pod_sc.get("runAsNonRoot") is True
    assert pod_sc.get("seccompProfile", {}).get("type") == "RuntimeDefault"

    container = spec["containers"][0]
    assert container["image"] == "valinor-portal:local"
    assert container["imagePullPolicy"] == "IfNotPresent"
    sc = container.get("securityContext", {})
    assert sc.get("allowPrivilegeEscalation") is False
    assert sc.get("readOnlyRootFilesystem") is True
    assert "ALL" in sc.get("capabilities", {}).get("drop", [])

    env = {e["name"]: e for e in container.get("env", [])}
    assert env["VALINOR_GRANT_URL"]["value"] == "http://valinor-keycloak-grant.valinor-identity.svc:8080"


def test_keycloak_grant_networkpolicy_allows_portal_namespace() -> None:
    docs = load_yaml_docs("k8s/gitops/hub/keycloak-grant/networkpolicy.yaml")
    grant_np = next(d for d in docs if d["metadata"]["name"] == "valinor-keycloak-grant")
    ns_names = [
        peer["namespaceSelector"]["matchLabels"]["kubernetes.io/metadata.name"]
        for rule in grant_np.get("spec", {}).get("ingress", [])
        for peer in rule.get("from", [])
        if "namespaceSelector" in peer
    ]
    assert ns_names == ["portal"]
