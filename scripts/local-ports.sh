#!/usr/bin/env bash
set -euo pipefail

# Open local kubectl port-forwards for Portal, Argo CD, Grafana, and
# optionally Keycloak (127.0.0.2:8080) in one terminal with clean Ctrl+C cleanup.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
KUBE_DIR="${ROOT_DIR}/.kube"
HUB_KUBECONFIG="${HUB_KUBECONFIG:-${KUBE_DIR}/hub.yaml}"
PID_FILE="${KUBE_DIR}/port-forwards.pids"

PORTAL_PORT="${VALINOR_PORTAL_PORT:-7007}"
ARGOCD_PORT="${VALINOR_ARGOCD_PORT:-8080}"
GRAFANA_PORT="${VALINOR_GRAFANA_PORT:-3000}"
KEYCLOAK_ADDR="${VALINOR_KEYCLOAK_ADDR:-127.0.0.2}"
KEYCLOAK_PORT="${VALINOR_KEYCLOAK_PORT:-8080}"

WITH_KEYCLOAK=1
DRY_RUN=0
PIDS=()

usage() {
  cat <<'EOF'
Uso: bash scripts/local-ports.sh [opções]

Abre em um único terminal os port-forwards dos painéis do Hub local e encerra
todos os processos filhos automaticamente ao pressionar Ctrl+C:
  - Portal:    http://localhost:7007  (portal/svc/valinor-portal)
  - Argo CD:   http://localhost:8080  (argocd/svc/argocd-server)
  - Grafana:   http://localhost:3000  (monitoring/svc/valinor-grafana)
  - Keycloak:  http://valinor-keycloak.keycloak.svc:8080 via 127.0.0.2:8080
               (requer "127.0.0.2 valinor-keycloak.keycloak.svc" em /etc/hosts)

Opções:
  --no-keycloak  Não abre port-forward do Keycloak em 127.0.0.2:8080
  --dry-run      Apenas imprime os comandos kubectl port-forward
  -h, --help     Exibe esta ajuda
EOF
}

log() {
  printf '[local-ports] %s\n' "$*"
}

cleanup() {
  local pid
  for pid in "${PIDS[@]+"${PIDS[@]}"}"; do
    if [[ -n "${pid}" ]]; then
      kill "${pid}" 2>/dev/null || true
      wait "${pid}" 2>/dev/null || true
    fi
  done
  rm -f "${PID_FILE}"
}
trap cleanup EXIT INT TERM

start_pf() {
  local label="$1"
  local ns="$2"
  local svc="$3"
  local mapping="$4"
  local addr="${5:-127.0.0.1}"

  local cmd=(
    kubectl --kubeconfig "${HUB_KUBECONFIG}"
    -n "${ns}" port-forward
    --address "${addr}"
    "svc/${svc}" "${mapping}"
  )

  if [[ "${DRY_RUN}" == "1" ]]; then
    printf '[local-ports][dry-run] (%s) %s\n' "${label}" "${cmd[*]}"
    return 0
  fi

  "${cmd[@]}" >/dev/null 2>&1 &
  local pid=$!
  PIDS+=("${pid}")
  printf '%s\n' "${pid}" >> "${PID_FILE}"
  log "${label}: PID ${pid} (${addr} -> ${ns}/${svc} ${mapping})"
}

parse_args() {
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --no-keycloak)
        WITH_KEYCLOAK=0
        ;;
      --dry-run)
        DRY_RUN=1
        ;;
      -h|--help)
        usage
        exit 0
        ;;
      *)
        printf '[local-ports] ERROR: opção desconhecida: %s\n' "$1" >&2
        usage >&2
        exit 2
        ;;
    esac
    shift
  done
}

main() {
  parse_args "$@"

  if [[ "${DRY_RUN}" != "1" ]]; then
    if ! command -v kubectl >/dev/null 2>&1; then
      printf '[local-ports] ERROR: kubectl não encontrado no PATH.\n' >&2
      exit 1
    fi
    if [[ ! -f "${HUB_KUBECONFIG}" ]]; then
      printf '[local-ports] ERROR: kubeconfig %s não encontrado. Execute "bash scripts/local-up.sh" primeiro.\n' "${HUB_KUBECONFIG}" >&2
      exit 1
    fi
    mkdir -p "${KUBE_DIR}"
    : > "${PID_FILE}"
  fi

  start_pf "Portal" "portal" "valinor-portal" "${PORTAL_PORT}:7007" "127.0.0.1"
  start_pf "Argo CD" "argocd" "argocd-server" "${ARGOCD_PORT}:80" "127.0.0.1"
  start_pf "Grafana" "monitoring" "valinor-grafana" "${GRAFANA_PORT}:80" "127.0.0.1"

  if [[ "${WITH_KEYCLOAK}" == "1" ]]; then
    start_pf "Keycloak" "keycloak" "valinor-keycloak" "${KEYCLOAK_PORT}:8080" "${KEYCLOAK_ADDR}"
  fi

  cat <<EOF

[local-ports] Painéis expostos:
  - Portal:    http://localhost:${PORTAL_PORT}
  - Argo CD:   http://localhost:${ARGOCD_PORT}
  - Grafana:   http://localhost:${GRAFANA_PORT}
EOF

  if [[ "${WITH_KEYCLOAK}" == "1" ]]; then
    cat <<EOF
  - Keycloak:  http://valinor-keycloak.keycloak.svc:${KEYCLOAK_PORT} (bind ${KEYCLOAK_ADDR}:${KEYCLOAK_PORT})
               (para login OIDC no navegador, garanta "${KEYCLOAK_ADDR} valinor-keycloak.keycloak.svc" em /etc/hosts)
EOF
  fi

  if [[ "${DRY_RUN}" == "1" ]]; then
    return 0
  fi

  log "Pressione Ctrl+C para encerrar todos os port-forwards."
  wait
}

main "$@"
