#!/usr/bin/env bash
set -euo pipefail

# One-command local teardown for the Valinor IDP (port-forwards,
# Hub/Spoke k3s clusters, Docker network, .kube/, and optional Floci/images).

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
KUBE_DIR="${ROOT_DIR}/.kube"
PID_FILE="${KUBE_DIR}/port-forwards.pids"

DOCKER_NETWORK="${VALINOR_DOCKER_NETWORK:-valinor-local}"
HUB_CONTAINER="${VALINOR_HUB_CONTAINER:-valinor-k3s-hub}"
SPOKE_CONTAINER="${VALINOR_SPOKE_CONTAINER:-valinor-k3s-spoke}"
FLOCI_PERSIST_DIR="${ROOT_DIR}/infra/test/floci/persistence"

WITH_FLOCI=0
PRUNE_IMAGES=0
DRY_RUN=0

LOCAL_IMAGES=(
  "valinor-portal:local"
  "valinor-keycloak-grant:local"
  "ghcr.io/valinor-platform/reaper:0.1.0"
)

usage() {
  cat <<'EOF'
Uso: bash scripts/local-down.sh [opções]

Remove de forma idempotente o ambiente local da Plataforma Valinor:
  1. Encerra port-forwards abertos por scripts/local-ports.sh
  2. Remove os clusters k3s locais (valinor-k3s-hub e valinor-k3s-spoke)
  3. Remove a rede Docker valinor-local
  4. Remove o diretório local .kube/ (kubeconfigs e pidfiles)

Opções:
  --with-floci    Também para/remove Floci (AWS/GCP), apaga infra/test/floci/persistence/
                  e limpa caches .terragrunt-cache/.terraform em infra/live
  --prune-images  Também remove as 3 imagens Docker locais da plataforma construídas pelo bootstrap
  --dry-run       Apenas imprime os comandos que seriam executados
  -h, --help      Exibe esta ajuda
EOF
}

log() {
  printf '[local-down] %s\n' "$*"
}

run_cmd() {
  if [[ "${DRY_RUN}" == "1" ]]; then
    printf '[local-down][dry-run] %s\n' "$*"
    return 0
  fi
  "$@"
}

run_cmd_quiet() {
  if [[ "${DRY_RUN}" == "1" ]]; then
    printf '[local-down][dry-run] %s\n' "$*"
    return 0
  fi
  "$@" >/dev/null 2>&1 || true
}

stop_port_forwards() {
  if [[ ! -f "${PID_FILE}" ]]; then
    return 0
  fi

  log "Encerrando port-forwards registrados em ${PID_FILE}..."
  if [[ "${DRY_RUN}" == "1" ]]; then
    printf '[local-down][dry-run] kill PIDs listed in %s\n' "${PID_FILE}"
    return 0
  fi

  local pid
  while IFS= read -r pid; do
    if [[ -n "${pid}" && "${pid}" =~ ^[0-9]+$ ]]; then
      kill "${pid}" 2>/dev/null || true
    fi
  done < "${PID_FILE}"
  rm -f "${PID_FILE}"
}

remove_docker_resources() {
  if [[ "${DRY_RUN}" != "1" ]] && ! command -v docker >/dev/null 2>&1; then
    log "docker não encontrado no PATH; pulando remoção de containers/rede."
    return 0
  fi

  log "Removendo containers k3s (${HUB_CONTAINER}, ${SPOKE_CONTAINER})..."
  run_cmd_quiet docker rm -f "${HUB_CONTAINER}" "${SPOKE_CONTAINER}"

  log "Removendo rede Docker (${DOCKER_NETWORK})..."
  run_cmd_quiet docker network rm "${DOCKER_NETWORK}"
}

remove_floci_and_iac_caches() {
  log "Parando emuladores Floci (AWS e GCP) e limpando persistência/caches IaC..."
  if [[ "${DRY_RUN}" == "1" ]] || command -v floci >/dev/null 2>&1; then
    run_cmd floci stop --remove || true
    run_cmd floci gcp stop --remove || true
  fi

  if [[ "${DRY_RUN}" == "1" || -d "${FLOCI_PERSIST_DIR}" ]]; then
    run_cmd rm -rf "${FLOCI_PERSIST_DIR}"
  fi

  if [[ "${DRY_RUN}" == "1" ]]; then
    printf '[local-down][dry-run] find %s/infra/live -type d ( .terragrunt-cache | .terraform ) -prune -exec rm -rf\n' "${ROOT_DIR}"
  elif [[ -d "${ROOT_DIR}/infra/live" ]]; then
    find "${ROOT_DIR}/infra/live" -type d \( -name ".terragrunt-cache" -o -name ".terraform" \) -prune -exec rm -rf {} +
  fi
}

prune_local_images() {
  if [[ "${DRY_RUN}" != "1" ]] && ! command -v docker >/dev/null 2>&1; then
    return 0
  fi

  log "Removendo imagens Docker locais da plataforma..."
  local img
  for img in "${LOCAL_IMAGES[@]}"; do
    run_cmd_quiet docker image rm -f "${img}"
  done
}

parse_args() {
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --with-floci)
        WITH_FLOCI=1
        ;;
      --prune-images)
        PRUNE_IMAGES=1
        ;;
      --dry-run)
        DRY_RUN=1
        ;;
      -h|--help)
        usage
        exit 0
        ;;
      *)
        printf '[local-down] ERROR: opção desconhecida: %s\n' "$1" >&2
        usage >&2
        exit 2
        ;;
    esac
    shift
  done
}

main() {
  parse_args "$@"

  stop_port_forwards
  remove_docker_resources

  log "Removendo diretório ${KUBE_DIR}..."
  run_cmd rm -rf "${KUBE_DIR}"

  if [[ "${WITH_FLOCI}" == "1" ]]; then
    remove_floci_and_iac_caches
  fi

  if [[ "${PRUNE_IMAGES}" == "1" ]]; then
    prune_local_images
  fi

  log "Ambiente local limpo."
}

main "$@"
