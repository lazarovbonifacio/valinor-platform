#!/usr/bin/env bash
set -euo pipefail

# End-to-end local conformance acceptance check (Checks 1-7) for Valinor Hub + Spoke.
# Assumes scripts/bootstrap-hub.sh and scripts/gitops-local.sh push have already run.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HUB_KUBECONFIG="${HUB_KUBECONFIG:-.kube/hub.yaml}"
SPOKE_KUBECONFIG="${SPOKE_KUBECONFIG:-.kube/spoke.yaml}"

if [[ ! -e "${HUB_KUBECONFIG}" && -e "${ROOT_DIR}/${HUB_KUBECONFIG}" ]]; then
  HUB_KUBECONFIG="${ROOT_DIR}/${HUB_KUBECONFIG}"
fi
if [[ ! -e "${SPOKE_KUBECONFIG}" && -e "${ROOT_DIR}/${SPOKE_KUBECONFIG}" ]]; then
  SPOKE_KUBECONFIG="${ROOT_DIR}/${SPOKE_KUBECONFIG}"
fi

PORTAL_PORT="${VALINOR_VERIFY_PORTAL_PORT:-17007}"
KEYCLOAK_PORT="${VALINOR_VERIFY_KEYCLOAK_PORT:-18080}"
LOKI_PORT="${VALINOR_VERIFY_LOKI_PORT:-13100}"

ARGOCD_WAIT_SECONDS="${VALINOR_ARGOCD_WAIT_SECONDS:-300}"
SCAFFOLDER_WAIT_SECONDS="${VALINOR_SCAFFOLDER_WAIT_SECONDS:-120}"
SPOKE_WAIT_SECONDS="${VALINOR_SPOKE_WAIT_SECONDS:-240}"
REAPER_WAIT_SECONDS="${VALINOR_REAPER_WAIT_SECONDS:-120}"
PORT_FORWARD_WAIT_SECONDS="${VALINOR_PORT_FORWARD_WAIT_SECONDS:-30}"
# Pod scheduling takes ~5-15s before reaper calls datetime.now(timezone.utc); subtracting
# this slack keeps elapsed age <= 60:00 at pod execution time (set 0 for frozen-clock runs).
REAPER_BOUNDARY_SLACK_SECONDS="${VALINOR_REAPER_BOUNDARY_SLACK_SECONDS:-30}"

TEST_EMAIL="${VALINOR_VERIFY_EMAIL:-teste@example.com}"
TEST_PROVIDER="${VALINOR_VERIFY_PROVIDER:-aws}"
TEST_COMPUTE="${VALINOR_VERIFY_COMPUTE:-kubernetes}"
TEST_APM="${VALINOR_VERIFY_APM:-none}"
TEST_APP="${VALINOR_VERIFY_APP:-api}"

# Explicit allowlist of Hub Argo CD Application names permitted to remain non-Synced or
# non-Healthy in constrained local environments. Keep empty by default so any unexpected
# OutOfSync or Degraded Application fails Check 1. Document any temporary entry inline, e.g.:
#   ALLOWED_DEGRADED_APPS=("valinor-trivy-operator")
ALLOWED_DEGRADED_APPS=()

PF_PIDS=()
TMP_DIRS=()
CREATED_REAPER_JOBS=()
TMP_DIR=""
EPHEMERAL_NS=""
FIRST_SUBMIT_OK=0
PORTAL_PF_STARTED=0
KEYCLOAK_PF_STARTED=0
LOKI_PF_STARTED=0
PASSED_CHECKS=0
FAILED_CHECKS=0

cleanup() {
  local pid dir job
  for pid in "${PF_PIDS[@]+"${PF_PIDS[@]}"}"; do
    if [[ -n "${pid}" ]] && kill -0 "${pid}" 2>/dev/null; then
      kill "${pid}" 2>/dev/null || true
      wait "${pid}" 2>/dev/null || true
    fi
  done

  if [[ -n "${HUB_KUBECONFIG}" && -s "${HUB_KUBECONFIG}" ]] && command -v kubectl >/dev/null 2>&1; then
    for job in "${CREATED_REAPER_JOBS[@]+"${CREATED_REAPER_JOBS[@]}"}"; do
      if [[ -n "${job}" ]]; then
        kubectl --kubeconfig "${HUB_KUBECONFIG}" -n valinor-system delete job "${job}" --ignore-not-found >/dev/null 2>&1 || true
      fi
    done
  fi

  for dir in "${TMP_DIRS[@]+"${TMP_DIRS[@]}"}"; do
    if [[ -n "${dir}" && -d "${dir}" ]]; then
      rm -rf "${dir}"
    fi
  done
}
trap cleanup EXIT

log() {
  printf '[verify-local] %s\n' "$*"
}

require_cmd() {
  if ! command -v "$1" >/dev/null 2>&1; then
    printf '[verify-local] ERROR: required command "%s" not found in PATH.\n' "$1" >&2
    exit 1
  fi
}

report_ok() {
  local check_num="$1"
  local description="$2"
  PASSED_CHECKS=$((PASSED_CHECKS + 1))
  printf 'OK   [Check %s] %s\n' "${check_num}" "${description}"
}

report_fail() {
  local check_num="$1"
  local description="$2"
  local detail="${3:-}"
  FAILED_CHECKS=$((FAILED_CHECKS + 1))
  printf 'FAIL [Check %s] %s\n' "${check_num}" "${description}" >&2
  if [[ -n "${detail}" ]]; then
    printf '     Detail: %s\n' "${detail}" >&2
  fi
}

start_port_forward() {
  local ns="$1"
  local svc="$2"
  local local_port="$3"
  local remote_port="$4"
  local probe_url="$5"

  kubectl --kubeconfig "${HUB_KUBECONFIG}" -n "${ns}" port-forward \
    --address 127.0.0.1 "${svc}" "${local_port}:${remote_port}" >/dev/null 2>&1 &
  local pf_pid=$!
  PF_PIDS+=("${pf_pid}")

  local attempt=0
  while (( attempt < PORT_FORWARD_WAIT_SECONDS )); do
    if ! kill -0 "${pf_pid}" 2>/dev/null; then
      printf '[verify-local] Port-forward for %s/%s exited prematurely.\n' "${ns}" "${svc}" >&2
      return 1
    fi
    if curl -sS -o /dev/null --max-time 2 "${probe_url}" 2>/dev/null; then
      return 0
    fi
    attempt=$((attempt + 1))
    sleep 1
  done

  if kill -0 "${pf_pid}" 2>/dev/null; then
    kill "${pf_pid}" 2>/dev/null || true
    wait "${pf_pid}" 2>/dev/null || true
  fi
  printf '[verify-local] Timed out waiting for port-forward %s -> 127.0.0.1:%s.\n' "${svc}" "${local_port}" >&2
  return 1
}

ensure_portal_pf() {
  if (( PORTAL_PF_STARTED == 1 )); then
    return 0
  fi
  start_port_forward portal svc/valinor-portal "${PORTAL_PORT}" 7007 \
    "http://127.0.0.1:${PORTAL_PORT}/healthz" || return 1
  PORTAL_PF_STARTED=1
}

ensure_keycloak_pf() {
  if (( KEYCLOAK_PF_STARTED == 1 )); then
    return 0
  fi
  start_port_forward keycloak svc/valinor-keycloak "${KEYCLOAK_PORT}" 8080 \
    "http://127.0.0.1:${KEYCLOAK_PORT}/realms/valinor" || return 1
  KEYCLOAK_PF_STARTED=1
  fetch_keycloak_admin_pass || return 1
}

ensure_loki_pf() {
  if (( LOKI_PF_STARTED == 1 )); then
    return 0
  fi
  local loki_svc=""
  if kubectl --kubeconfig "${HUB_KUBECONFIG}" -n monitoring get svc valinor-loki >/dev/null 2>&1; then
    loki_svc="svc/valinor-loki"
  elif kubectl --kubeconfig "${HUB_KUBECONFIG}" -n monitoring get svc loki >/dev/null 2>&1; then
    loki_svc="svc/loki"
  else
    printf '[verify-local] Neither svc/valinor-loki nor svc/loki found in monitoring namespace.\n' >&2
    return 1
  fi
  start_port_forward monitoring "${loki_svc}" "${LOKI_PORT}" 3100 \
    "http://127.0.0.1:${LOKI_PORT}/ready" || return 1
  LOKI_PF_STARTED=1
}

fetch_keycloak_admin_pass() {
  local pass_file="${TMP_DIR}/kc-admin-pass"
  local encoded=""
  encoded="$(kubectl --kubeconfig "${HUB_KUBECONFIG}" -n keycloak get secret keycloak-admin-secret -o jsonpath='{.data.admin-password}' 2>/dev/null || true)"
  if [[ -z "${encoded}" ]]; then
    printf '[verify-local] Missing keycloak/keycloak-admin-secret admin-password.\n' >&2
    return 1
  fi
  (
    umask 077
    printf '%s' "${encoded}" | base64 -d > "${pass_file}"
  ) || return 1
  chmod 600 "${pass_file}"
  if [[ ! -s "${pass_file}" ]]; then
    printf '[verify-local] Decoded Keycloak admin secret is empty.\n' >&2
    return 1
  fi
}

check_1_hub_argocd_apps() {
  log "Check 1: Verifying all Hub Argo CD Applications are Synced and Healthy..."
  kubectl --kubeconfig "${HUB_KUBECONFIG}" -n argocd annotate applications.argoproj.io \
    --all argocd.argoproj.io/refresh=normal --overwrite >/dev/null 2>&1 || true

  local allowlist_csv=""
  local old_ifs="${IFS}"
  IFS=","
  allowlist_csv="${ALLOWED_DEGRADED_APPS[*]+"${ALLOWED_DEGRADED_APPS[*]}"}"
  IFS="${old_ifs}"

  local deadline=$(( $(date +%s) + ARGOCD_WAIT_SECONDS ))
  local apps_json_file="${TMP_DIR}/argocd-apps.json"
  local last_err=""

  while true; do
    if kubectl --kubeconfig "${HUB_KUBECONFIG}" -n argocd get applications.argoproj.io -o json > "${apps_json_file}" 2>/dev/null; then
      if last_err="$(
        python3 - "${apps_json_file}" "${allowlist_csv}" <<'PY'
import json
import sys

json_path, allowlist_raw = sys.argv[1], sys.argv[2]
allowlist = {item.strip() for item in allowlist_raw.split(",") if item.strip()}
with open(json_path, "r", encoding="utf-8") as fh:
    data = json.load(fh)
items = data.get("items") or []
if not items:
    print("No Argo CD Application resources found in argocd namespace")
    sys.exit(1)

failing = []
allowlisted = []
for app in items:
    name = (app.get("metadata") or {}).get("name", "<unknown>")
    status = app.get("status") or {}
    sync = (status.get("sync") or {}).get("status", "Unknown")
    health = (status.get("health") or {}).get("status", "Unknown")
    if sync == "Synced" and health == "Healthy":
        continue
    if name in allowlist:
        allowlisted.append(f"{name}={sync}/{health}")
    else:
        failing.append(f"{name}={sync}/{health}")

if allowlisted:
    print(f"Allowlisted degraded apps: {', '.join(allowlisted)}", file=sys.stderr)

if failing:
    print(f"Non-converged Hub Applications: {', '.join(failing)}")
    sys.exit(1)
sys.exit(0)
PY
      )"; then
        return 0
      fi
    else
      last_err="kubectl failed querying Argo CD Applications"
    fi

    if (( $(date +%s) >= deadline )); then
      printf '%s\n' "${last_err}" >&2
      return 1
    fi
    sleep 5
  done
}

check_2_portal_catalog_and_clean_spoke() {
  log "Check 2: Verifying Valinor Portal catalog and that Spoke has no ephemeral-* namespaces..."
  ensure_portal_pf || return 1

  local deadline=$(( $(date +%s) + 60 ))
  local found_catalog=0
  while true; do
    if python3 - "http://127.0.0.1:${PORTAL_PORT}" <<'PY'
import json
import sys
import urllib.request

base_url = sys.argv[1]
req = urllib.request.Request(
    f"{base_url}/api/catalog",
    headers={"Accept": "application/json"},
    method="GET",
)
with urllib.request.urlopen(req, timeout=10) as resp:
    items = json.loads(resp.read().decode("utf-8"))

names = {item.get("name") for item in items if isinstance(item, dict)}
required = {"valinor-api", "valinor-frontend", "valinor-worker"}
if not required.issubset(names):
    sys.stderr.write(f"Portal catalog missing expected components: {names}\n")
    sys.exit(1)
PY
    then
      found_catalog=1
      break
    fi

    if (( $(date +%s) >= deadline )); then
      break
    fi
    sleep 3
  done

  if (( found_catalog != 1 )); then
    return 1
  fi

  local ns_json_file="${TMP_DIR}/spoke-namespaces-check2.json"
  kubectl --kubeconfig "${SPOKE_KUBECONFIG}" get namespaces -o json > "${ns_json_file}" || return 1
  python3 - "${ns_json_file}" <<'PY'
import json
import sys

with open(sys.argv[1], "r", encoding="utf-8") as fh:
    data = json.load(fh)
ephemeral = [
    (ns.get("metadata") or {}).get("name", "")
    for ns in (data.get("items") or [])
    if ((ns.get("metadata") or {}).get("name") or "").startswith("ephemeral-")
]
if ephemeral:
    sys.stderr.write(f"Spoke cluster is not clean; found existing ephemeral-* namespaces: {ephemeral}\n")
    sys.exit(1)
PY
}

submit_portal_provision() {
  python3 - \
    "http://127.0.0.1:${PORTAL_PORT}" \
    "${TEST_EMAIL}" \
    "${TEST_PROVIDER}" \
    "${TEST_COMPUTE}" \
    "${TEST_APM}" \
    "${TEST_APP}" \
    "${SCAFFOLDER_WAIT_SECONDS}" <<'PY'
import json
import sys
import urllib.error
import urllib.request

base_url, email, provider, compute, apm, app, timeout_raw = sys.argv[1:8]
timeout = max(15, int(timeout_raw))

payload = {
    "email": email,
    "provider": provider,
    "compute": compute,
    "apm": apm,
    "app": app,
}
req = urllib.request.Request(
    f"{base_url}/api/environments",
    data=json.dumps(payload).encode("utf-8"),
    headers={"Content-Type": "application/json", "Accept": "application/json"},
    method="POST",
)
try:
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        created = json.loads(resp.read().decode("utf-8"))
except urllib.error.HTTPError as exc:
    body = exc.read().decode("utf-8", errors="replace")
    sys.stderr.write(f"POST /api/environments returned HTTP {exc.code}: {body[:400]}\n")
    sys.exit(1)

env_id = created.get("id")
if not isinstance(env_id, str) or not env_id.strip():
    sys.stderr.write(f"Unexpected portal response: {created}\n")
    sys.exit(1)
print(env_id)
PY
}

check_3_first_portal_submit() {
  log "Check 3: Provisioning ephemeral environment via Portal (${TEST_PROVIDER}/${TEST_COMPUTE}/${TEST_APP}, ${TEST_EMAIL})..."
  ensure_portal_pf || return 1
  local env_id=""
  env_id="$(submit_portal_provision)" || return 1
  FIRST_SUBMIT_OK=1
  log "First portal provision completed: ${env_id}"
}

check_4_spoke_ephemeral_namespace() {
  log "Check 4: Waiting for ephemeral-${TEST_APP}-* namespace on Spoke with Environment=ephemeral-demo and FinOps annotations..."
  if (( FIRST_SUBMIT_OK != 1 )); then
    printf '[verify-local] Skipping Spoke namespace wait because Check 3 did not complete.\n' >&2
    return 1
  fi
  kubectl --kubeconfig "${HUB_KUBECONFIG}" -n argocd annotate application valinor-spokes-applicationset \
    argocd.argoproj.io/refresh=normal --overwrite >/dev/null 2>&1 || true

  local deadline=$(( $(date +%s) + SPOKE_WAIT_SECONDS ))
  local ns_json_file="${TMP_DIR}/spoke-namespaces-check4.json"
  local matched_ns=""

  while true; do
    kubectl --kubeconfig "${HUB_KUBECONFIG}" -n argocd annotate applications.argoproj.io \
      -l "app=${TEST_APP}" argocd.argoproj.io/refresh=normal --overwrite >/dev/null 2>&1 || true

    if kubectl --kubeconfig "${SPOKE_KUBECONFIG}" get namespaces -l Environment=ephemeral-demo -o json > "${ns_json_file}" 2>/dev/null; then
      if matched_ns="$(
        python3 - "${ns_json_file}" "${TEST_EMAIL}" "${TEST_PROVIDER}" "${TEST_COMPUTE}" "${TEST_APP}" <<'PY'
from datetime import datetime
import json
import sys

json_path, expected_email, expected_provider, expected_compute, expected_app = sys.argv[1:6]
with open(json_path, "r", encoding="utf-8") as fh:
    data = json.load(fh)
items = data.get("items") or []

candidates = [
    ns for ns in items
    if ((ns.get("metadata") or {}).get("name") or "").startswith(f"ephemeral-{expected_app}-")
    and ((ns.get("status") or {}).get("phase") or "Active") == "Active"
]

if not candidates:
    sys.exit(1)

for ns in candidates:
    meta = ns.get("metadata") or {}
    name = meta.get("name", "")
    labels = meta.get("labels") or {}
    annotations = meta.get("annotations") or {}

    if labels.get("Environment") != "ephemeral-demo":
        sys.stderr.write(f"Namespace {name} missing label Environment=ephemeral-demo\n")
        sys.exit(2)

    forbidden_labels = {"OwnerEmail", "CreatedAt", "TTLMinutes"} & set(labels.keys())
    if forbidden_labels:
        sys.stderr.write(f"Namespace {name} illegally placed {sorted(forbidden_labels)} in labels\n")
        sys.exit(2)

    if annotations.get("OwnerEmail") != expected_email:
        sys.stderr.write(f"Namespace {name} OwnerEmail={annotations.get('OwnerEmail')!r}, expected {expected_email!r}\n")
        sys.exit(2)
    if annotations.get("TTLMinutes") != "60":
        sys.stderr.write(f"Namespace {name} TTLMinutes={annotations.get('TTLMinutes')!r}, expected '60'\n")
        sys.exit(2)
    if annotations.get("Provider") != expected_provider:
        sys.stderr.write(f"Namespace {name} Provider={annotations.get('Provider')!r}, expected {expected_provider!r}\n")
        sys.exit(2)
    if annotations.get("Compute") != expected_compute:
        sys.stderr.write(f"Namespace {name} Compute={annotations.get('Compute')!r}, expected {expected_compute!r}\n")
        sys.exit(2)
    if annotations.get("App") != expected_app:
        sys.stderr.write(f"Namespace {name} App={annotations.get('App')!r}, expected {expected_app!r}\n")
        sys.exit(2)

    created_raw = annotations.get("CreatedAt", "")
    try:
        dt = datetime.fromisoformat(created_raw)
    except Exception as exc:
        sys.stderr.write(f"Namespace {name} has invalid CreatedAt={created_raw!r}: {exc}\n")
        sys.exit(2)
    if dt.tzinfo is None or dt.tzinfo.utcoffset(dt) is None:
        sys.stderr.write(f"Namespace {name} CreatedAt must be timezone-aware: {created_raw!r}\n")
        sys.exit(2)

    print(name)
    sys.exit(0)

sys.exit(1)
PY
      )"; then
        EPHEMERAL_NS="${matched_ns}"
        log "Verified Spoke ephemeral namespace: ${EPHEMERAL_NS}"
        return 0
      else
        local rc=$?
        if (( rc == 2 )); then
          return 1
        fi
      fi
    fi

    if (( $(date +%s) >= deadline )); then
      printf '[verify-local] Timed out waiting for ephemeral-%s-* namespace on Spoke.\n' "${TEST_APP}" >&2
      return 1
    fi
    sleep 5
  done
}

verify_keycloak_user_state() {
  local expected_enabled="$1"
  local expected_group="$2"
  ensure_keycloak_pf || return 1

  python3 - \
    "http://127.0.0.1:${KEYCLOAK_PORT}" \
    "${TMP_DIR}/kc-admin-pass" \
    "${TEST_EMAIL}" \
    "${expected_enabled}" \
    "${expected_group}" <<'PY'
import json
import sys
import urllib.parse
import urllib.request

base_url, pass_path, email, expected_enabled_str, expected_group = sys.argv[1:6]
expected_enabled = expected_enabled_str.lower() == "true"

with open(pass_path, "r", encoding="utf-8") as fh:
    admin_password = fh.read()

token_data = urllib.parse.urlencode(
    {
        "grant_type": "password",
        "client_id": "admin-cli",
        "username": "admin",
        "password": admin_password,
    }
).encode("utf-8")
token_req = urllib.request.Request(
    f"{base_url}/realms/master/protocol/openid-connect/token",
    data=token_data,
    headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
    method="POST",
)
with urllib.request.urlopen(token_req, timeout=10) as resp:
    tok_json = json.loads(resp.read().decode("utf-8"))
access_token = tok_json.get("access_token", "")
if not access_token:
    sys.stderr.write("Failed to obtain Keycloak admin access token\n")
    sys.exit(1)

auth_headers = {"Authorization": f"Bearer {access_token}", "Accept": "application/json"}
encoded_email = urllib.parse.quote(email, safe="")
users_req = urllib.request.Request(
    f"{base_url}/admin/realms/valinor/users?email={encoded_email}&exact=true",
    headers=auth_headers,
    method="GET",
)
with urllib.request.urlopen(users_req, timeout=10) as resp:
    users = json.loads(resp.read().decode("utf-8"))

if len(users) != 1:
    sys.stderr.write(f"Expected exactly 1 Keycloak user for {email}, found {len(users)}\n")
    sys.exit(1)

user = users[0]
actual_enabled = bool(user.get("enabled"))
if actual_enabled is not expected_enabled:
    sys.stderr.write(f"Expected Keycloak user enabled={expected_enabled}, got {actual_enabled}\n")
    sys.exit(1)

if expected_group:
    user_id = user.get("id")
    groups_req = urllib.request.Request(
        f"{base_url}/admin/realms/valinor/users/{user_id}/groups",
        headers=auth_headers,
        method="GET",
    )
    with urllib.request.urlopen(groups_req, timeout=10) as resp:
        groups = json.loads(resp.read().decode("utf-8"))
    group_names = [g.get("name") for g in groups if isinstance(g, dict)]
    if expected_group not in group_names:
        sys.stderr.write(f"Keycloak user {user_id} missing group {expected_group!r}; groups={group_names}\n")
        sys.exit(1)
PY
}

check_5_keycloak_viewer_user() {
  log "Check 5: Verifying Keycloak user for ${TEST_EMAIL} is enabled and belongs to demo-viewers..."
  verify_keycloak_user_state "true" "demo-viewers"
}

check_6_idempotent_second_submit() {
  log "Check 6: Submitting second Portal request with ${TEST_EMAIL} and verifying idempotent single Keycloak user..."
  ensure_portal_pf || return 1
  local env_id=""
  env_id="$(submit_portal_provision)" || return 1
  log "Second portal provision completed: ${env_id}"
  verify_keycloak_user_state "true" "demo-viewers"
}

list_test_ephemeral_namespaces() {
  local ns_json_file="${TMP_DIR}/spoke-namespaces-check7.json"
  kubectl --kubeconfig "${SPOKE_KUBECONFIG}" get namespaces -l Environment=ephemeral-demo -o json > "${ns_json_file}" || return 1
  python3 - "${ns_json_file}" "${TEST_EMAIL}" "${TEST_APP}" <<'PY'
import json
import sys

json_path, expected_email, expected_app = sys.argv[1:4]
with open(json_path, "r", encoding="utf-8") as fh:
    data = json.load(fh)
for ns in (data.get("items") or []):
    meta = ns.get("metadata") or {}
    name = meta.get("name") or ""
    annotations = meta.get("annotations") or {}
    if name.startswith(f"ephemeral-{expected_app}-") and annotations.get("OwnerEmail") == expected_email:
        print(name)
PY
}

trigger_reaper_job_and_wait() {
  local job_name="$1"
  kubectl --kubeconfig "${HUB_KUBECONFIG}" -n valinor-system create job "${job_name}" \
    --from=cronjob/valinor-reaper >/dev/null || return 1
  CREATED_REAPER_JOBS+=("${job_name}")

  if ! kubectl --kubeconfig "${HUB_KUBECONFIG}" -n valinor-system wait \
    --for=condition=complete "--timeout=${REAPER_WAIT_SECONDS}s" "job/${job_name}" >/dev/null 2>&1; then
    printf '[verify-local] Reaper job %s did not reach condition=complete within %ss.\n' \
      "${job_name}" "${REAPER_WAIT_SECONDS}" >&2
    return 1
  fi
}

check_7_reaper_ttl_boundary_and_loki() {
  log "Check 7: Verifying Reaper strict >60m TTL boundary (60:00 kept vs 61:00 destroyed), Keycloak disable, and Loki ttl_expired..."
  if [[ -z "${EPHEMERAL_NS}" ]]; then
    printf '[verify-local] No ephemeral namespace was recorded from Check 4.\n' >&2
    return 1
  fi

  local -a target_namespaces=()
  local ns_line=""
  while IFS= read -r ns_line; do
    if [[ -n "${ns_line}" ]]; then
      target_namespaces+=("${ns_line}")
    fi
  done < <(list_test_ephemeral_namespaces || true)

  if (( ${#target_namespaces[@]} == 0 )); then
    target_namespaces=("${EPHEMERAL_NS}")
  fi

  local run_id=""
  run_id="$(date +%s)"

  local ts_60m=""
  ts_60m="$(python3 -c 'import sys; from datetime import datetime, timedelta, timezone; slack=int(sys.argv[1]); print((datetime.now(timezone.utc) - timedelta(minutes=60) + timedelta(seconds=slack)).strftime("%Y-%m-%dT%H:%M:%SZ"))' "${REAPER_BOUNDARY_SLACK_SECONDS}")"
  for ns_line in "${target_namespaces[@]}"; do
    kubectl --kubeconfig "${SPOKE_KUBECONFIG}" annotate namespace "${ns_line}" \
      "CreatedAt=${ts_60m}" --overwrite >/dev/null || return 1
  done

  trigger_reaper_job_and_wait "verify-reaper-60m-${run_id}" || return 1

  local ns_status_file="${TMP_DIR}/spoke-ns-60m.json"
  for ns_line in "${target_namespaces[@]}"; do
    if ! kubectl --kubeconfig "${SPOKE_KUBECONFIG}" get namespace "${ns_line}" -o json > "${ns_status_file}" 2>/dev/null; then
      printf '[verify-local] Reaper prematurely destroyed namespace %s at exact 60:00 boundary.\n' "${ns_line}" >&2
      return 1
    fi
    if ! python3 - "${ns_status_file}" "${ns_line}" <<'PY'
import json
import sys

with open(sys.argv[1], "r", encoding="utf-8") as fh:
    ns = json.load(fh)
meta = ns.get("metadata") or {}
status = ns.get("status") or {}
phase = status.get("phase") or ""
deletion_ts = (meta.get("deletionTimestamp") or "").strip()
if phase != "Active" or deletion_ts:
    sys.stderr.write(
        f"Reaper initiated termination of namespace {sys.argv[2]} at 60:00 boundary "
        f"(phase={phase!r}, deletionTimestamp={deletion_ts!r}).\n"
    )
    sys.exit(1)
PY
    then
      return 1
    fi
  done

  local ts_61m=""
  ts_61m="$(python3 -c 'from datetime import datetime, timedelta, timezone; print((datetime.now(timezone.utc) - timedelta(minutes=61)).strftime("%Y-%m-%dT%H:%M:%SZ"))')"
  for ns_line in "${target_namespaces[@]}"; do
    kubectl --kubeconfig "${SPOKE_KUBECONFIG}" annotate namespace "${ns_line}" \
      "CreatedAt=${ts_61m}" --overwrite >/dev/null || return 1
  done

  trigger_reaper_job_and_wait "verify-reaper-61m-${run_id}" || return 1

  local deadline=$(( $(date +%s) + 60 ))
  local remaining=1
  while true; do
    remaining=0
    for ns_line in "${target_namespaces[@]}"; do
      if kubectl --kubeconfig "${SPOKE_KUBECONFIG}" get namespace "${ns_line}" >/dev/null 2>&1; then
        remaining=1
        break
      fi
    done
    if (( remaining == 0 )); then
      break
    fi
    if (( $(date +%s) >= deadline )); then
      printf '[verify-local] Expired ephemeral namespace(s) still present after 61m Reaper run.\n' >&2
      return 1
    fi
    sleep 3
  done

  verify_keycloak_user_state "false" "" || return 1

  ensure_loki_pf || return 1
  local loki_deadline=$(( $(date +%s) + 30 ))
  while true; do
    if python3 - "http://127.0.0.1:${LOKI_PORT}" "${TEST_EMAIL}" <<'PY'
import json
import sys
import time
import urllib.parse
import urllib.request

base_url, email = sys.argv[1], sys.argv[2]
end_ns = time.time_ns()
start_ns = end_ns - (15 * 60 * 1_000_000_000)
params = urllib.parse.urlencode(
    {
        "query": '{job="valinor-reaper",event="ttl_expired"}',
        "start": str(start_ns),
        "end": str(end_ns),
        "limit": "50",
    }
)
req = urllib.request.Request(
    f"{base_url}/loki/api/v1/query_range?{params}",
    headers={"Accept": "application/json"},
    method="GET",
)
with urllib.request.urlopen(req, timeout=10) as resp:
    data = json.loads(resp.read().decode("utf-8"))

if data.get("status") != "success":
    sys.stderr.write(f"Unexpected Loki query status: {data.get('status')}\n")
    sys.exit(1)

streams = (data.get("data") or {}).get("result") or []
lines = [
    entry[1]
    for stream in streams
    for entry in (stream.get("values") or [])
    if isinstance(entry, list) and len(entry) >= 2
]
if not any("ttl_expired" in line and email in line for line in lines):
    sys.stderr.write(f"Loki missing ttl_expired audit entry for {email}; lines={lines[:5]}\n")
    sys.exit(1)
PY
    then
      return 0
    fi
    if (( $(date +%s) >= loki_deadline )); then
      return 1
    fi
    sleep 3
  done
}

main() {
  require_cmd kubectl
  require_cmd curl
  require_cmd python3
  require_cmd base64

  if [[ ! -s "${HUB_KUBECONFIG}" ]]; then
    printf 'FAIL [Preflight] Missing or empty HUB_KUBECONFIG: %s\n' "${HUB_KUBECONFIG}" >&2
    exit 1
  fi
  if [[ ! -s "${SPOKE_KUBECONFIG}" ]]; then
    printf 'FAIL [Preflight] Missing or empty SPOKE_KUBECONFIG: %s\n' "${SPOKE_KUBECONFIG}" >&2
    exit 1
  fi

  TMP_DIR="$(umask 077 && mktemp -d)"
  TMP_DIRS+=("${TMP_DIR}")

  if check_1_hub_argocd_apps; then
    report_ok 1 "All Hub Argo CD Applications are Synced and Healthy"
  else
    report_fail 1 "Hub Argo CD Applications failed convergence check"
  fi

  if check_2_portal_catalog_and_clean_spoke; then
    report_ok 2 "Valinor Portal exposes software catalog and Spoke has no ephemeral-* namespaces"
  else
    report_fail 2 "Valinor Portal catalog or clean Spoke pre-condition failed"
  fi

  if check_3_first_portal_submit; then
    report_ok 3 "First Portal provision completed for ${TEST_EMAIL} (${TEST_PROVIDER}/${TEST_COMPUTE}/${TEST_APP})"
  else
    report_fail 3 "First Portal provision did not complete"
  fi

  if check_4_spoke_ephemeral_namespace; then
    report_ok 4 "Spoke namespace ${EPHEMERAL_NS} reconciled with Environment=ephemeral-demo and FinOps annotations"
  else
    report_fail 4 "Spoke ephemeral-${TEST_APP}-* namespace or FinOps metadata verification failed"
  fi

  if check_5_keycloak_viewer_user; then
    report_ok 5 "Keycloak user for ${TEST_EMAIL} is enabled and belongs to demo-viewers"
  else
    report_fail 5 "Keycloak viewer user check failed"
  fi

  if check_6_idempotent_second_submit; then
    report_ok 6 "Second Portal submit kept exactly 1 Keycloak user for ${TEST_EMAIL}"
  else
    report_fail 6 "Idempotent second Portal submit / single Keycloak user check failed"
  fi

  if check_7_reaper_ttl_boundary_and_loki; then
    report_ok 7 "Reaper preserved 60:00 boundary, destroyed 61:00 namespace, disabled Keycloak user, and logged ttl_expired in Loki"
  else
    report_fail 7 "Reaper TTL boundary (60m/61m), Keycloak disable, or Loki ttl_expired verification failed"
  fi

  log "Summary: ${PASSED_CHECKS} passed, ${FAILED_CHECKS} failed."
  if (( FAILED_CHECKS > 0 || PASSED_CHECKS != 7 )); then
    return 1
  fi
}

main "$@"
