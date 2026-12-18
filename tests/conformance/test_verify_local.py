"""Conformance tests for E2E verification script (verify-local.sh) and local documentation."""

from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
import shutil
import subprocess
import threading
import urllib.parse
from pathlib import Path

from conftest import REPO

VERIFY_SCRIPT = REPO / "scripts/verify-local.sh"
README_PATH = REPO / "README.md"
AGENTS_PATH = REPO / "AGENTS.md"
RFC_PATH = REPO / "docs/rfcs/rfc-001-valinor-platform-launch.md"


def test_verify_local_script_exists_is_executable_and_shellcheck_clean() -> None:
    """Verify scripts/verify-local.sh exists, is executable, and passes bash -n and shellcheck."""
    assert VERIFY_SCRIPT.is_file(), f"Missing script: {VERIFY_SCRIPT}"
    assert os.access(VERIFY_SCRIPT, os.X_OK), f"Script must be executable: {VERIFY_SCRIPT}"

    content = VERIFY_SCRIPT.read_text(encoding="utf-8")
    lines = content.splitlines()
    assert lines and lines[0] == "#!/usr/bin/env bash"
    assert "set -euo pipefail" in content
    assert "trap cleanup EXIT" in content

    bash_n = subprocess.run(
        ["bash", "-n", str(VERIFY_SCRIPT)],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert bash_n.returncode == 0, f"bash -n failed: {bash_n.stderr}"

    shellcheck = shutil.which("shellcheck")
    assert shellcheck is not None, "shellcheck must be installed in PATH"
    sc = subprocess.run(
        [shellcheck, str(VERIFY_SCRIPT)],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert sc.returncode == 0, f"shellcheck failed:\n{sc.stdout}\n{sc.stderr}"


def test_verify_local_script_implements_all_seven_checks_and_allowlist() -> None:
    """Verify scripts/verify-local.sh implements all 7 checks, allowlist, OK/FAIL output, and secret hygiene."""
    assert VERIFY_SCRIPT.is_file(), f"Missing script: {VERIFY_SCRIPT}"
    content = VERIFY_SCRIPT.read_text(encoding="utf-8")

    assert 'HUB_KUBECONFIG="${HUB_KUBECONFIG:-.kube/hub.yaml}"' in content
    assert 'SPOKE_KUBECONFIG="${SPOKE_KUBECONFIG:-.kube/spoke.yaml}"' in content

    # Explicit, commented allowlist for Hub Argo CD apps
    assert re.search(r"#.*\n\s*ALLOWED_DEGRADED_APPS=\(", content), (
        "ALLOWED_DEGRADED_APPS must be explicitly declared as a commented Bash array"
    )

    # OK/FAIL reporting and non-zero exit when missing kubeconfigs
    assert "OK" in content and "FAIL" in content
    assert "argocd.argoproj.io/refresh" in content
    assert "annotate application valinor-spokes-applicationset" in content
    assert "applicationset valinor-spokes-applicationset" not in content
    assert "Synced" in content and "Healthy" in content

    # Check 2 & 3 & 6: Portal catalog & environment provision endpoints
    assert "/api/catalog" in content
    assert "/api/environments" in content
    assert "teste@example.com" in content

    # Check 4: Spoke namespace labels and annotations
    assert "Environment=ephemeral-demo" in content
    for annotation in ("OwnerEmail", "CreatedAt", "TTLMinutes", "Provider", "Compute", "App"):
        assert annotation in content, f"Missing Spoke namespace annotation check for {annotation}"

    # Check 5 & 6: Keycloak user + demo-viewers + idempotency
    assert "demo-viewers" in content
    assert "/admin/realms/valinor/users" in content

    # Check 7: Reaper CronJob trigger + 60m / 61m TTL boundary + Loki ttl_expired
    assert "--from=cronjob/valinor-reaper" in content
    assert "minutes=60" in content
    assert "minutes=61" in content
    assert "ttl_expired" in content
    assert "/loki/api/v1/query_range" in content

    # Secret hygiene: never echo or print secret/token variables
    secret_var_re = re.compile(
        r"\$\{?(?:encoded|admin_pass|admin_password|kc_pass|kc_token|bs_token|password|secret)\b",
        re.IGNORECASE,
    )
    for line_no, raw_line in enumerate(content.splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if re.search(r"\b(echo|printf)\b", stripped) and secret_var_re.search(stripped):
            assert re.search(r'>\s*"\$\{pass_file\}"', stripped), (
                f"verify-local.sh:{line_no} must not print secret/token variables: {stripped}"
            )


def test_verify_local_exits_nonzero_when_kubeconfigs_missing(tmp_path: Path) -> None:
    """Verify verify-local.sh fails cleanly (non-zero) when kubeconfigs do not exist."""
    assert VERIFY_SCRIPT.is_file(), f"Missing script: {VERIFY_SCRIPT}"
    env = {
        **os.environ,
        "HUB_KUBECONFIG": str(tmp_path / "missing-hub.yaml"),
        "SPOKE_KUBECONFIG": str(tmp_path / "missing-spoke.yaml"),
    }
    proc = subprocess.run(
        ["bash", str(VERIFY_SCRIPT)],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0
    combined = proc.stdout + proc.stderr
    assert "FAIL" in combined or "ERROR" in combined


def test_docs_cover_local_flow_conventions_and_itil_cis_audit() -> None:
    """Verify README.md, AGENTS.md, and RFC-001 document the spec-conformant local flow and audit."""
    readme = README_PATH.read_text(encoding="utf-8")
    for required in (
        "scripts/bootstrap-hub.sh",
        "scripts/gitops-local.sh push",
        "scripts/verify-local.sh",
        "valinor-portal",
        "valinor-local",
        "3001",
        "127.0.0.2 valinor-keycloak.keycloak.svc",
        "G9",
    ):
        assert required in readme, f"README.md missing expected local documentation item: {required}"

    agents = AGENTS_PATH.read_text(encoding="utf-8")
    for required in (
        "valinor-portal",
        "Environment",
        "OwnerEmail",
        "CreatedAt",
        "TTLMinutes",
        "valinor.io/role: spoke",
    ):
        assert required in agents, f"AGENTS.md missing expected convention: {required}"

    rfc = RFC_PATH.read_text(encoding="utf-8")
    for required in (
        "Rollback",
        "Risco",
        "READONLY_ALLOWED_ROLES",
        "${env.",
        "yarn install",
        "redis:7-alpine",
        "readOnlyRootFilesystem",
        "127.0.0.2",
        "G9",
    ):
        assert required in rfc, f"RFC-001 missing expected ITIL/CIS/runtime checklist item: {required}"


def _run_mocked_verify_local(
    tmp_path: Path,
    *,
    argocd_apps: list[dict],
    reaper_60m_sets_terminating: bool = False,
) -> subprocess.CompletedProcess[str]:
    """Execute scripts/verify-local.sh end-to-end against mocked kubectl and local HTTP services."""
    hub_kube = tmp_path / "hub.yaml"
    spoke_kube = tmp_path / "spoke.yaml"
    hub_kube.write_text("apiVersion: v1\nkind: Config\n", encoding="utf-8")
    spoke_kube.write_text("apiVersion: v1\nkind: Config\n", encoding="utf-8")

    state_file = tmp_path / "state.json"
    state_file.write_text(
        json.dumps(
            {
                "apps": argocd_apps,
                "namespaces": [
                    {
                        "metadata": {"name": "default", "labels": {}, "annotations": {}},
                        "status": {"phase": "Active"},
                    }
                ],
                "users": {},
                "loki_logs": [],
                "task_counter": 0,
                "tasks": {},
            }
        ),
        encoding="utf-8",
    )
    lock = threading.Lock()

    def load_state() -> dict:
        return json.loads(state_file.read_text(encoding="utf-8"))

    def save_state(data: dict) -> None:
        state_file.write_text(json.dumps(data), encoding="utf-8")

    class MockHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

        def _send_json(self, status: int, body: object) -> None:
            raw = json.dumps(body).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path in ("/", "/healthz", "/ready", "/realms/valinor"):
                self._send_json(200, {"status": "ok"})
                return
            if parsed.path == "/api/catalog":
                self._send_json(
                    200,
                    [
                        {"name": "valinor-api"},
                        {"name": "valinor-frontend"},
                        {"name": "valinor-worker"},
                    ],
                )
                return
            if parsed.path == "/admin/realms/valinor/users":
                qs = urllib.parse.parse_qs(parsed.query)
                email = (qs.get("email") or [""])[0]
                with lock:
                    st = load_state()
                    user = st["users"].get(email)
                self._send_json(200, [user] if user else [])
                return
            if parsed.path.startswith("/admin/realms/valinor/users/") and parsed.path.endswith("/groups"):
                user_id = parsed.path.split("/")[-2]
                with lock:
                    st = load_state()
                    matched = [u for u in st["users"].values() if u.get("id") == user_id]
                groups = [{"name": g} for g in matched[0]["groups"]] if matched else []
                self._send_json(200, groups)
                return
            if parsed.path == "/loki/api/v1/query_range":
                with lock:
                    st = load_state()
                    logs = st["loki_logs"]
                self._send_json(
                    200,
                    {
                        "status": "success",
                        "data": {
                            "resultType": "streams",
                            "result": [{"stream": {"job": "valinor-reaper", "event": "ttl_expired"}, "values": logs}],
                        },
                    },
                )
                return
            self._send_json(404, {"error": f"unhandled GET {parsed.path}"})

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length") or 0)
            raw_body = self.rfile.read(length).decode("utf-8") if length else "{}"
            parsed = urllib.parse.urlparse(self.path)

            if parsed.path == "/realms/master/protocol/openid-connect/token":
                self._send_json(200, {"access_token": "mock-kc-admin-token", "expires_in": 300})
                return
            if parsed.path == "/api/environments":
                values = json.loads(raw_body)
                email = values["email"]
                with lock:
                    st = load_state()
                    st["task_counter"] += 1
                    idx = st["task_counter"]
                    env_id = f"{values['app']}-0000000{idx}"
                    ns_name = f"ephemeral-{env_id}"
                    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                    st["namespaces"].append(
                        {
                            "metadata": {
                                "name": ns_name,
                                "labels": {"Environment": "ephemeral-demo"},
                                "annotations": {
                                    "OwnerEmail": email,
                                    "CreatedAt": now_iso,
                                    "TTLMinutes": "60",
                                    "Provider": values["provider"],
                                    "Compute": values["compute"],
                                    "App": values["app"],
                                },
                            },
                            "status": {"phase": "Active"},
                        }
                    )
                    if email not in st["users"]:
                        st["users"][email] = {
                            "id": f"user-{idx}",
                            "username": email.split("@")[0],
                            "email": email,
                            "enabled": True,
                            "groups": ["demo-viewers"],
                        }
                    else:
                        st["users"][email]["enabled"] = True
                        if "demo-viewers" not in st["users"][email]["groups"]:
                            st["users"][email]["groups"].append("demo-viewers")
                    save_state(st)
                self._send_json(201, {"id": env_id, "namespace": ns_name})
                return
            self._send_json(404, {"error": f"unhandled POST {parsed.path}"})

    server = ThreadingHTTPServer(("127.0.0.1", 0), MockHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    mock_kubectl = bin_dir / "kubectl"
    encoded_pw = base64.b64encode(b"mock-admin-secret").decode("ascii")
    mock_kubectl.write_text(
        f"""#!/usr/bin/env python3
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

STATE_PATH = Path({json.dumps(str(state_file))})
args = sys.argv[1:]

def strip_flags(argv):
    out = []
    i = 0
    ns = ""
    output = ""
    selector = ""
    while i < len(argv):
        a = argv[i]
        if a in ("--kubeconfig", "-n", "--namespace", "-o", "--output", "-l", "--selector", "--address", "--for", "--timeout", "--from"):
            val = argv[i + 1] if i + 1 < len(argv) else ""
            if a in ("-n", "--namespace"):
                ns = val
            elif a in ("-o", "--output"):
                output = val
            elif a in ("-l", "--selector"):
                selector = val
            i += 2
            continue
        if a.startswith(("--kubeconfig=", "--timeout=", "--for=", "--from=", "--address=")):
            i += 1
            continue
        if a in ("--all", "--overwrite", "--ignore-not-found"):
            i += 1
            continue
        out.append(a)
        i += 1
    return out, ns, output, selector

pos, ns, output, selector = strip_flags(args)
cmd = pos[0] if pos else ""

if cmd == "port-forward":
    time.sleep(60)
    sys.exit(0)

if cmd == "annotate":
    if len(pos) >= 3 and pos[1] == "namespace":
        target_ns = pos[2]
        kv = pos[3]
        key, val = kv.split("=", 1)
        st = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        for item in st["namespaces"]:
            if item["metadata"]["name"] == target_ns:
                item["metadata"]["annotations"][key] = val
        STATE_PATH.write_text(json.dumps(st), encoding="utf-8")
    sys.exit(0)

if cmd == "get":
    kind = pos[1] if len(pos) > 1 else ""
    st = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    if kind.startswith("applications"):
        print(json.dumps({{"items": st["apps"]}}))
        sys.exit(0)
    if kind in ("namespaces", "namespace"):
        if len(pos) >= 3:
            target_ns = pos[2]
            matches = [n for n in st["namespaces"] if n["metadata"]["name"] == target_ns]
            if not matches:
                sys.exit(1)
            print(json.dumps(matches[0]))
            sys.exit(0)
        items = st["namespaces"]
        if selector == "Environment=ephemeral-demo":
            items = [n for n in items if n["metadata"].get("labels", {{}}).get("Environment") == "ephemeral-demo"]
        print(json.dumps({{"items": items}}))
        sys.exit(0)
    if kind == "secret" and len(pos) >= 3 and pos[2] == "keycloak-admin-secret":
        print({json.dumps(encoded_pw)}, end="")
        sys.exit(0)
    if kind == "svc" and len(pos) >= 3:
        if pos[2] == "valinor-loki":
            sys.exit(0)
        sys.exit(1)
    sys.exit(0)

if cmd == "create" and len(pos) >= 3 and pos[1] == "job":
    job_name = pos[2]
    st = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    now = datetime.now(timezone.utc)
    kept = []
    for item in st["namespaces"]:
        labels = item["metadata"].get("labels", {{}})
        ann = item["metadata"].get("annotations", {{}})
        if labels.get("Environment") == "ephemeral-demo":
            created = datetime.fromisoformat(ann["CreatedAt"])
            if (now - created) > timedelta(minutes=60):
                email = ann.get("OwnerEmail", "")
                if email in st["users"]:
                    st["users"][email]["enabled"] = False
                st["loki_logs"].append(
                    [str(time.time_ns()), json.dumps({{"event": "ttl_expired", "owner": email, "resource_id": item["metadata"]["name"]}})]
                )
                continue
            if {repr(reaper_60m_sets_terminating)} and "60m" in job_name:
                item["metadata"]["deletionTimestamp"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
                item["status"] = {{"phase": "Terminating"}}
        kept.append(item)
    st["namespaces"] = kept
    STATE_PATH.write_text(json.dumps(st), encoding="utf-8")
    sys.exit(0)

if cmd in ("wait", "delete"):
    sys.exit(0)

sys.exit(0)
""",
        encoding="utf-8",
    )
    mock_kubectl.chmod(0o755)

    env = {
        **os.environ,
        "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
        "HUB_KUBECONFIG": str(hub_kube),
        "SPOKE_KUBECONFIG": str(spoke_kube),
        "VALINOR_VERIFY_PORTAL_PORT": str(port),
        "VALINOR_VERIFY_KEYCLOAK_PORT": str(port),
        "VALINOR_VERIFY_LOKI_PORT": str(port),
        "VALINOR_ARGOCD_WAIT_SECONDS": "2",
        "VALINOR_SCAFFOLDER_WAIT_SECONDS": "5",
        "VALINOR_SPOKE_WAIT_SECONDS": "5",
        "VALINOR_REAPER_WAIT_SECONDS": "5",
    }

    try:
        return subprocess.run(
            ["bash", str(VERIFY_SCRIPT)],
            cwd=REPO,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
    finally:
        server.shutdown()
        server.server_close()


def test_verify_local_mocked_e2e_passes_all_seven_checks(tmp_path: Path) -> None:
    """Exercise all 7 checks of verify-local.sh against mocked kubectl and HTTP servers."""
    apps = [
        {
            "metadata": {"name": "valinor-hub-root"},
            "status": {"sync": {"status": "Synced"}, "health": {"status": "Healthy"}},
        },
        {
            "metadata": {"name": "valinor-portal"},
            "status": {"sync": {"status": "Synced"}, "health": {"status": "Healthy"}},
        },
    ]
    res = _run_mocked_verify_local(tmp_path, argocd_apps=apps)
    assert res.returncode == 0, f"stdout:\n{res.stdout}\nstderr:\n{res.stderr}"
    for check_num in range(1, 8):
        assert f"OK   [Check {check_num}]" in res.stdout, (
            f"Missing OK output for Check {check_num}:\n{res.stdout}"
        )


def test_verify_local_fails_check_1_on_unexpected_degraded_app(tmp_path: Path) -> None:
    """Verify Check 1 fails and script exits non-zero if a non-allowlisted Hub app is Degraded."""
    apps = [
        {
            "metadata": {"name": "valinor-keycloak"},
            "status": {"sync": {"status": "OutOfSync"}, "health": {"status": "Degraded"}},
        },
    ]
    res = _run_mocked_verify_local(tmp_path, argocd_apps=apps)
    assert res.returncode != 0
    assert "FAIL [Check 1]" in res.stderr


def test_verify_local_fails_check_7_when_namespace_terminating_at_60m(tmp_path: Path) -> None:
    """Verify Check 7 fails if the ephemeral namespace enters Terminating at the 60m boundary."""
    apps = [
        {
            "metadata": {"name": "valinor-hub-root"},
            "status": {"sync": {"status": "Synced"}, "health": {"status": "Healthy"}},
        },
    ]
    res = _run_mocked_verify_local(
        tmp_path,
        argocd_apps=apps,
        reaper_60m_sets_terminating=True,
    )
    assert res.returncode != 0
    assert "FAIL [Check 7]" in res.stderr


def test_verify_local_kills_port_forward_on_timeout(tmp_path: Path) -> None:
    """Verify start_port_forward kills and reaps the background kubectl process on timeout."""
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        closed_port = sock.getsockname()[1]

    hub_kube = tmp_path / "hub.yaml"
    spoke_kube = tmp_path / "spoke.yaml"
    hub_kube.write_text("apiVersion: v1\nkind: Config\n", encoding="utf-8")
    spoke_kube.write_text("apiVersion: v1\nkind: Config\n", encoding="utf-8")
    pids_file = tmp_path / "pf.pids"
    midrun_checks_file = tmp_path / "pf.midrun"

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    mock_kubectl = bin_dir / "kubectl"
    mock_kubectl.write_text(
        f"""#!/usr/bin/env python3
import json
import os
import sys
import time
from pathlib import Path

args = sys.argv[1:]
pids_path = Path({json.dumps(str(pids_file))})
midrun_path = Path({json.dumps(str(midrun_checks_file))})
if "port-forward" in args:
    if pids_path.exists():
        prev_pids = [int(p) for p in pids_path.read_text(encoding="utf-8").splitlines() if p.strip()]
        with midrun_path.open("a", encoding="utf-8") as mf:
            for prev_pid in prev_pids:
                try:
                    os.kill(prev_pid, 0)
                    mf.write(f"{{prev_pid}}:alive\\n")
                except ProcessLookupError:
                    mf.write(f"{{prev_pid}}:dead\\n")
    with pids_path.open("a", encoding="utf-8") as fh:
        fh.write(f"{{os.getpid()}}\\n")
    time.sleep(60)
    sys.exit(0)
if "get" in args and any(a.startswith("applications") for a in args):
    print(json.dumps({{"items": [{{"metadata": {{"name": "valinor-hub-root"}}, "status": {{"sync": {{"status": "Synced"}}, "health": {{"status": "Healthy"}}}}}}]}}))
sys.exit(0)
""",
        encoding="utf-8",
    )
    mock_kubectl.chmod(0o755)

    env = {
        **os.environ,
        "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
        "HUB_KUBECONFIG": str(hub_kube),
        "SPOKE_KUBECONFIG": str(spoke_kube),
        "VALINOR_VERIFY_PORTAL_PORT": str(closed_port),
        "VALINOR_VERIFY_KEYCLOAK_PORT": str(closed_port),
        "VALINOR_PORT_FORWARD_WAIT_SECONDS": "1",
        "VALINOR_ARGOCD_WAIT_SECONDS": "2",
    }
    res = subprocess.run(
        ["bash", str(VERIFY_SCRIPT)],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode != 0
    assert "Timed out waiting for port-forward" in res.stderr

    assert midrun_checks_file.is_file(), (
        "Expected subsequent port-forward call to verify earlier timed-out PID status mid-run"
    )
    midrun_statuses = [
        line.strip()
        for line in midrun_checks_file.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert midrun_statuses, "Expected at least one mid-run port-forward PID check"
    assert all(entry.endswith(":dead") for entry in midrun_statuses), (
        f"Timed-out port-forward process remained alive mid-run before EXIT trap: {midrun_statuses}"
    )

    recorded_pids = [
        int(line)
        for line in pids_file.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(recorded_pids) >= 2, "Expected multiple port-forward invocations across checks"
    for pid in recorded_pids:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            continue
        raise AssertionError(f"Port-forward process {pid} leaked after script exit")
