#!/usr/bin/env bash
set -euo pipefail

# One-command local deployment for the Valinor IDP (Hub + Spoke k3s,
# Secrets, local Hub image builds/preloads, and Argo CD root-app).

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SCRIPTS_DIR="${ROOT_DIR}/scripts"

CLEAN=0
VERIFY=0
SKIP_FLOCI_FLAG="${SKIP_FLOCI:-0}"
DRY_RUN=0

usage() {
  cat <<'EOF'
Uso: bash scripts/local-up.sh [opções]

Sobe o ambiente local completo da Plataforma Valinor em um único comando:
  1. (Opcional --clean) Remove clusters antigos para início limpo
  2. Executa scripts/bootstrap-hub.sh (rede valinor-local, k3s Hub/Spoke,
     Secrets, build/import de imagens do Hub, Argo CD e registro do Spoke)
  3. (Opcional --verify) Executa scripts/verify-local.sh (7 checks E2E)

Opções:
  --clean        Executa scripts/local-down.sh antes de subir (recria k3s)
  --verify       Executa scripts/verify-local.sh automaticamente ao final
  --skip-floci   Define SKIP_FLOCI=1 (ignora emuladores Floci AWS/GCP)
  --dry-run      Apenas imprime os comandos que seriam executados
  -h, --help     Exibe esta ajuda

Variáveis de ambiente repassadas ao bootstrap:
  VALINOR_DOCKER_NETWORK, VALINOR_HUB_CONTAINER, VALINOR_SPOKE_CONTAINER,
  VALINOR_HUB_PORT, VALINOR_SPOKE_PORT, SKIP_FLOCI
EOF
}

log() {
  printf '[local-up] %s\n' "$*"
}

run_step() {
  if [[ "${DRY_RUN}" == "1" ]]; then
    printf '[local-up][dry-run] %s\n' "$*"
    return 0
  fi
  "$@"
}

require_prereqs() {
  local cmd
  for cmd in docker kubectl; do
    if ! command -v "${cmd}" >/dev/null 2>&1; then
      printf '[local-up] ERROR: comando obrigatório "%s" não encontrado no PATH.\n' "${cmd}" >&2
      exit 1
    fi
  done

  if ! docker info >/dev/null 2>&1; then
    printf '[local-up] ERROR: daemon Docker não está acessível. Inicie o Docker e tente novamente.\n' >&2
    exit 1
  fi
}

parse_args() {
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --clean)
        CLEAN=1
        ;;
      --verify)
        VERIFY=1
        ;;
      --skip-floci)
        SKIP_FLOCI_FLAG=1
        ;;
      --dry-run)
        DRY_RUN=1
        ;;
      -h|--help)
        usage
        exit 0
        ;;
      *)
        printf '[local-up] ERROR: opção desconhecida: %s\n' "$1" >&2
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
    require_prereqs
  fi

  if [[ "${CLEAN}" == "1" ]]; then
    log "Limpando ambiente local anterior (--clean)..."
    run_step bash "${SCRIPTS_DIR}/local-down.sh"
  fi

  log "Iniciando bootstrap do Hub, Spoke, Secrets e imagens..."
  run_step env SKIP_FLOCI="${SKIP_FLOCI_FLAG}" bash "${SCRIPTS_DIR}/bootstrap-hub.sh"

  if [[ "${VERIFY}" == "1" ]]; then
    log "Executando suíte de aceite E2E (scripts/verify-local.sh)..."
    run_step bash "${SCRIPTS_DIR}/verify-local.sh"
  fi

  cat <<'EOF'

[local-up] Ambiente local implantado com sucesso!
Próximos passos:
  - Expor todos os painéis (Portal, Argo CD, Grafana, Keycloak):
      bash scripts/local-ports.sh
  - Rodar os 7 checks automatizados de aceite E2E:
      bash scripts/verify-local.sh
  - Destruir tudo ao terminar:
      bash scripts/local-down.sh
EOF
}

main "$@"
