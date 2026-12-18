"""Conformance tests for Keycloak OIDC federation and read-only RBAC on Argo CD and Grafana."""

from __future__ import annotations

import csv
import io
import json
import re
import shlex
from typing import Any

import yaml

from conftest import REPO, load_yaml_docs

KEYCLOAK_REALM_PREFIX = "http://valinor-keycloak.keycloak.svc:8080/realms/valinor"
OIDC_ENDPOINT_PREFIX = f"{KEYCLOAK_REALM_PREFIX}/protocol/openid-connect/"
PRIVILEGED_ARGOCD_VERBS = {
    "create",
    "update",
    "delete",
    "sync",
    "action",
    "override",
    "*",
}
SECRET_VAR_RE = re.compile(
    r"(\$\{?(?:value|backend_secret|grant_secret|argocd_oidc_secret|grafana_oidc_secret|"
    r"admin_password|db_password|postgres_password)\}?|\$\(random_secret\))",
    re.IGNORECASE,
)


def _load_argocd_configmaps() -> dict[str, dict[str, Any]]:
    values = load_yaml_docs("k8s/gitops/hub/argocd/values.yaml")[0]
    configs = values.get("configs") or {}
    return {
        "argocd-cm": {"data": configs.get("cm") or {}},
        "argocd-rbac-cm": {"data": configs.get("rbac") or {}},
    }


def _load_keycloak_realm() -> dict[str, Any]:
    docs = load_yaml_docs("k8s/gitops/hub/keycloak/realm-valinor.yaml")
    cm = next(
        doc
        for doc in docs
        if doc.get("kind") == "ConfigMap"
        and doc.get("metadata", {}).get("name") == "keycloak-realm-valinor"
    )
    return json.loads(cm["data"]["realm-valinor.json"])


def _grafana_destination_namespace() -> str:
    app_doc = load_yaml_docs("k8s/gitops/hub/grafana/application.yaml")[0]
    return str(app_doc["spec"]["destination"]["namespace"])


def _extract_sync_shared_secret_calls(script_text: str) -> list[tuple[str, ...]]:
    """Extract normalized argument tuples (excluding tmp_file) for sync_shared_secret calls."""
    joined = re.sub(r"\\\n\s*", " ", script_text)
    calls: list[tuple[str, ...]] = []
    for line in joined.splitlines():
        stripped = line.strip()
        if not stripped.startswith("sync_shared_secret "):
            continue
        tokens = shlex.split(stripped)
        # tokens = ["sync_shared_secret", tmp_file, ns1, name1, key1, label1, ns2, name2, key2]
        assert len(tokens) == 9, f"Unexpected sync_shared_secret signature: {tokens}"
        calls.append(tuple(tokens[2:]))
    return calls


def test_grafana_generic_oauth_points_to_valinor_realm() -> None:
    """Verify Grafana generic_oauth targets Keycloak valinor realm with Viewer-only RBAC and Secret ref."""
    docs = load_yaml_docs("k8s/gitops/hub/grafana/values.yaml")
    assert len(docs) == 1, "Expected single YAML document in k8s/gitops/hub/grafana/values.yaml"
    values = docs[0]

    ini = values.get("grafana.ini", {})
    server = ini.get("server", {})
    assert server.get("domain") == "localhost", (
        "Grafana server.domain must be explicitly set to 'localhost' so root_url renders http://localhost:3000/"
    )
    assert server.get("serve_from_sub_path") is False, (
        "Grafana serve_from_sub_path must be false so localhost:3000/login/generic_oauth and /d/* work"
    )
    assert "/grafana" not in str(server.get("root_url", "")), (
        f"Grafana root_url must not force /grafana subpath: {server.get('root_url')!r}"
    )

    users = ini.get("users", {})
    assert users.get("auto_assign_org") is True
    assert users.get("auto_assign_org_role") == "Viewer"

    oauth = ini.get("auth.generic_oauth", {})
    assert oauth.get("enabled") is True
    assert oauth.get("client_id") == "grafana"
    assert oauth.get("allow_assign_grafana_admin") is False

    assert oauth.get("auth_url") == f"{OIDC_ENDPOINT_PREFIX}auth"
    assert oauth.get("token_url") == f"{OIDC_ENDPOINT_PREFIX}token"
    assert oauth.get("api_url") == f"{OIDC_ENDPOINT_PREFIX}userinfo"

    role_path = str(oauth.get("role_attribute_path", ""))
    assert "demo-viewers" in role_path
    assert "'Viewer'" in role_path
    for forbidden_role in ("Admin", "Editor", "GrafanaAdmin"):
        assert forbidden_role not in role_path, (
            f"Grafana role_attribute_path must never grant {forbidden_role!r}: {role_path!r}"
        )

    if "client_secret" in oauth:
        secret_expr = str(oauth["client_secret"])
        assert secret_expr.startswith(("$__env{", "$__file{")), (
            "Grafana auth.generic_oauth.client_secret must never be a literal secret; "
            f"got {secret_expr!r}"
        )

    env_value_from = values.get("envValueFrom", {})
    secret_ref = env_value_from.get("GF_AUTH_GENERIC_OAUTH_CLIENT_SECRET", {}).get(
        "secretKeyRef", {}
    )
    assert secret_ref.get("name") == "grafana-oidc", (
        "Grafana must source GF_AUTH_GENERIC_OAUTH_CLIENT_SECRET from Kubernetes Secret 'grafana-oidc'"
    )
    assert secret_ref.get("key") == "client-secret"
    assert _grafana_destination_namespace() == "monitoring"


def test_argocd_oidc_and_default_policy_readonly() -> None:
    """Verify Argo CD OIDC references Keycloak + Secret and RBAC restricts demo-viewers to readonly."""
    configmaps = _load_argocd_configmaps()
    assert "argocd-cm" in configmaps
    assert "argocd-rbac-cm" in configmaps

    cm_data = configmaps["argocd-cm"].get("data", {})
    assert cm_data.get("users.anonymous.enabled") == "false"
    assert cm_data.get("url") == "http://localhost:8080"

    oidc_raw = cm_data.get("oidc.config")
    assert isinstance(oidc_raw, str) and oidc_raw.strip(), (
        "argocd-cm must define oidc.config"
    )
    oidc_cfg = yaml.safe_load(oidc_raw)
    assert isinstance(oidc_cfg, dict)
    assert oidc_cfg.get("issuer") == KEYCLOAK_REALM_PREFIX
    assert oidc_cfg.get("clientID") == "argocd"
    assert oidc_cfg.get("clientSecret") == "$argocd-oidc:clientSecret"

    requested_scopes = oidc_cfg.get("requestedScopes", [])
    assert {"openid", "profile", "email"} <= set(requested_scopes), (
        f"oidc.config.requestedScopes must request openid, profile, email; got {requested_scopes}"
    )

    rbac_data = configmaps["argocd-rbac-cm"].get("data", {})
    assert rbac_data.get("policy.default") == "role:readonly"
    scopes_str = str(rbac_data.get("scopes", ""))
    assert "groups" in scopes_str and "email" in scopes_str

    policy_csv = str(rbac_data.get("policy.csv", ""))
    rows = [
        [cell.strip() for cell in row]
        for row in csv.reader(io.StringIO(policy_csv))
        if row and not row[0].strip().startswith("#")
    ]

    group_bindings = [r for r in rows if r and r[0] == "g" and len(r) >= 3]
    demo_viewer_roles = [r[2] for r in group_bindings if r[1] == "demo-viewers"]
    assert demo_viewer_roles == ["role:readonly"], (
        f"demo-viewers must map exclusively to role:readonly, got {demo_viewer_roles}"
    )

    for row in rows:
        if row[0] == "p" and len(row) >= 5:
            subject, action = row[1], row[3].lower()
            effect = row[5].lower() if len(row) > 5 else "allow"
            if effect == "allow" and (subject in {"demo-viewers", "role:readonly"}):
                assert action not in PRIVILEGED_ARGOCD_VERBS, (
                    f"Argo CD RBAC must not grant write/admin verb {action!r} to {subject!r}: {row}"
                )


def test_keycloak_realm_and_values_wire_oidc_clients_and_groups_claim() -> None:
    """Verify Keycloak realm defines OIDC/grant clients with ${env.*} secrets, --import-realm, and groups mapper."""
    realm = _load_keycloak_realm()
    assert realm.get("realm") == "valinor"
    assert realm.get("enabled") is True
    assert "clientScopes" not in realm, (
        "realm-valinor.json should not override built-in Keycloak 25+ clientScopes (basic/profile/email)"
    )

    clients = {c["clientId"]: c for c in realm.get("clients", []) if isinstance(c, dict)}
    for client_id, client in clients.items():
        secret_val = str(client.get("secret", ""))
        assert "$(env:" not in secret_val, (
            f"Client {client_id} must use ${{env.*}} placeholder syntax, not invalid $(env:...): {secret_val!r}"
        )

    oidc_clients = {
        "argocd": {
            "env_var": "KEYCLOAK_ARGOCD_CLIENT_SECRET",
            "redirect_uri": "http://localhost:8080/auth/callback",
            "secret_name": "keycloak-argocd-client",
        },
        "grafana": {
            "env_var": "KEYCLOAK_GRAFANA_CLIENT_SECRET",
            "redirect_uri": "http://localhost:3000/login/generic_oauth",
            "secret_name": "keycloak-grafana-client",
        },
    }

    for client_id, spec in oidc_clients.items():
        assert client_id in clients, f"Missing Keycloak client {client_id!r}"
        client = clients[client_id]
        expected_placeholder = f"${{env.{spec['env_var']}}}"
        assert client.get("enabled") is True
        assert client.get("publicClient") is False
        assert client.get("standardFlowEnabled") is True
        assert client.get("directAccessGrantsEnabled") is False
        assert client.get("clientAuthenticatorType") == "client-secret"
        assert client.get("secret") == expected_placeholder, (
            f"Client {client_id} must reference {expected_placeholder}, never a literal secret"
        )
        assert spec["redirect_uri"] in client.get("redirectUris", [])

        group_mappers = [
            m
            for m in client.get("protocolMappers", [])
            if m.get("protocolMapper") == "oidc-group-membership-mapper"
        ]
        assert group_mappers, f"Client {client_id} must expose groups via oidc-group-membership-mapper"
        cfg = group_mappers[0].get("config", {})
        assert cfg.get("claim.name") == "groups"
        assert cfg.get("full.path") == "false"
        assert cfg.get("id.token.claim") == "true"
        assert cfg.get("access.token.claim") == "true"
        assert cfg.get("userinfo.token.claim") == "true"

    assert "valinor-grant" in clients
    assert clients["valinor-grant"].get("secret") == "${env.KEYCLOAK_GRANT_CLIENT_SECRET}"

    groups = {g["name"]: g for g in realm.get("groups", []) if isinstance(g, dict)}
    assert "demo-viewers" in groups
    assert groups["demo-viewers"].get("clientRoles") == {
        "argocd": ["role:readonly"],
        "grafana": ["Viewer"],
        "portal": ["user"],
    }

    kc_values = load_yaml_docs("k8s/gitops/hub/keycloak/values.yaml")[0]
    assert kc_values.get("service", {}).get("ports", {}).get("http") == 8080
    assert "extraArgs" not in kc_values, (
        "bitnami/keycloak ignores extraArgs; use extraStartupArgs for Keycloak 26 Quarkus flags"
    )
    startup_args = str(kc_values.get("extraStartupArgs", ""))
    assert "--import-realm" in startup_args
    assert "-D" not in startup_args, (
        "Keycloak 26 Quarkus Picocli rejects -D JVM flags in extraStartupArgs; "
        "set JAVA_TOOL_OPTIONS in extraEnvVars instead"
    )

    mounts = kc_values.get("extraVolumeMounts", [])
    assert any(
        m.get("mountPath") == "/opt/bitnami/keycloak/data/import/realm-valinor.json"
        and m.get("name") == "realm-config"
        for m in mounts
    )
    volumes = kc_values.get("extraVolumes", [])
    assert any(
        v.get("name") == "realm-config"
        and v.get("configMap", {}).get("name") == "keycloak-realm-valinor"
        for v in volumes
    )

    raw_env_vars = {
        entry["name"]: entry
        for entry in kc_values.get("extraEnvVars", [])
        if isinstance(entry, dict) and entry.get("name")
    }
    assert "-Dkeycloak.migration.replace-placeholders=true" in str(
        raw_env_vars.get("JAVA_TOOL_OPTIONS", {}).get("value", "")
    )
    env_vars = {
        name: entry.get("valueFrom", {}).get("secretKeyRef", {})
        for name, entry in raw_env_vars.items()
    }
    for spec in oidc_clients.values():
        assert env_vars.get(spec["env_var"]) == {
            "name": spec["secret_name"],
            "key": "client-secret",
        }
    assert env_vars.get("KEYCLOAK_GRANT_CLIENT_SECRET") == {
        "name": "valinor-grant-client",
        "key": "client-secret",
    }


def test_bootstrap_hub_creates_oidc_secrets_without_cli_literals() -> None:
    """Verify bootstrap-hub.sh creates OIDC Secrets via files, pairs namespaces, and never logs secrets."""
    bootstrap = (REPO / "scripts/bootstrap-hub.sh").read_text(encoding="utf-8")

    assert "--from-literal" not in bootstrap, (
        "bootstrap-hub.sh must never pass secret values via --from-literal on the CLI"
    )
    assert "k8s/gitops/hub/keycloak/realm-valinor.yaml" in bootstrap

    grafana_ns = _grafana_destination_namespace()
    calls = _extract_sync_shared_secret_calls(bootstrap)
    expected_calls = {
        (
            "valinor-identity",
            "valinor-grant-client",
            "client-secret",
            "",
            "keycloak",
            "valinor-grant-client",
            "client-secret",
        ),
        (
            "argocd",
            "argocd-oidc",
            "clientSecret",
            "app.kubernetes.io/part-of=argocd",
            "keycloak",
            "keycloak-argocd-client",
            "client-secret",
        ),
        (
            grafana_ns,
            "grafana-oidc",
            "client-secret",
            "",
            "keycloak",
            "keycloak-grafana-client",
            "client-secret",
        ),
    }
    assert expected_calls <= set(calls), (
        f"Missing expected sync_shared_secret namespace/secret pairings; got {calls}"
    )

    for line_no, raw_line in enumerate(bootstrap.splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        assert not re.search(
            r"\becho\b.*(secret|password|token|random_secret|\$value)", stripped, re.IGNORECASE
        ), f"bootstrap-hub.sh:{line_no} must not echo secrets: {stripped}"

        if re.search(r"\b(printf|log)\b", stripped) and SECRET_VAR_RE.search(stripped):
            assert re.search(r'>\s*"\$\{tmp_(?:dir|file)', stripped), (
                f"bootstrap-hub.sh:{line_no} prints secret variable without temp-file redirection: {stripped}"
            )
