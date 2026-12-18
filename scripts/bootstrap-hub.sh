#!/usr/bin/env bash
set -euo pipefail

# Bootstrap local Hub and Spoke k3s clusters (Floci/Docker), preload Hub images,
# prepare secrets, register Spoke, and apply Argo CD root-app.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
KUBE_DIR="${ROOT_DIR}/.kube"
HUB_KUBECONFIG="${KUBE_DIR}/hub.yaml"
SPOKE_KUBECONFIG="${KUBE_DIR}/spoke.yaml"

DOCKER_NETWORK="${VALINOR_DOCKER_NETWORK:-valinor-local}"
HUB_CONTAINER="${VALINOR_HUB_CONTAINER:-valinor-k3s-hub}"
SPOKE_CONTAINER="${VALINOR_SPOKE_CONTAINER:-valinor-k3s-spoke}"
HUB_PORT="${VALINOR_HUB_PORT:-6443}"
SPOKE_PORT="${VALINOR_SPOKE_PORT:-6444}"
K3S_IMAGE="${VALINOR_K3S_IMAGE:-rancher/k3s:latest}"
FLOCI_PERSIST_DIR="${ROOT_DIR}/infra/test/floci/persistence"

GITHUB_REPO_URL="https://github.com/valinor-platform/valinor.git"

TMP_DIRS=()

cleanup() {
  local dir
  for dir in "${TMP_DIRS[@]+"${TMP_DIRS[@]}"}"; do
    if [[ -n "${dir}" && -d "${dir}" ]]; then
      rm -rf "${dir}"
    fi
  done
}
trap cleanup EXIT

log() {
  printf '[bootstrap-hub] %s\n' "$*"
}

require_cmd() {
  if ! command -v "$1" >/dev/null 2>&1; then
    printf '[bootstrap-hub] ERROR: required command "%s" not found in PATH.\n' "$1" >&2
    exit 1
  fi
}

random_secret() {
  od -An -tx1 -N24 /dev/urandom | tr -d ' \n'
}

ensure_floci() {
  if [[ "${SKIP_FLOCI:-0}" == "1" ]]; then
    log "SKIP_FLOCI=1 set; skipping Floci emulator startup."
    return 0
  fi

  if ! command -v floci >/dev/null 2>&1; then
    log "floci CLI not found; proceeding with local Docker k3s clusters only."
    return 0
  fi

  mkdir -p "${FLOCI_PERSIST_DIR}/aws" "${FLOCI_PERSIST_DIR}/gcp"
  if ! floci status >/dev/null 2>&1; then
    log "Starting Floci AWS local emulator..."
    floci start --persist "${FLOCI_PERSIST_DIR}/aws" >/dev/null 2>&1 || true
  fi
  if ! floci gcp status >/dev/null 2>&1; then
    log "Starting Floci GCP local emulator..."
    floci gcp start --persist "${FLOCI_PERSIST_DIR}/gcp" >/dev/null 2>&1 || true
  fi

  if floci status >/dev/null 2>&1; then
    floci wait >/dev/null 2>&1 || true
    ensure_velero_bucket
  fi
}

ensure_velero_bucket() {
  local endpoint="http://127.0.0.1:4566"
  local bucket="valinor-velero-backups"

  if command -v aws >/dev/null 2>&1; then
    # shortcut: credenciais fictícias locais exclusivamente para o emulador Floci
    if ! AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test AWS_DEFAULT_REGION=us-east-1 \
        aws --endpoint-url "${endpoint}" s3api head-bucket --bucket "${bucket}" >/dev/null 2>&1; then
      log "Creating Floci S3 bucket ${bucket}..."
      AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test AWS_DEFAULT_REGION=us-east-1 \
        aws --endpoint-url "${endpoint}" s3 mb "s3://${bucket}" >/dev/null
    fi
    return 0
  fi

  if ! curl -sSfI "${endpoint}/${bucket}" >/dev/null 2>&1; then
    log "Creating Floci S3 bucket ${bucket}..."
    local http_code
    http_code="$(curl -sS -o /dev/null -w '%{http_code}' -X PUT "${endpoint}/${bucket}")"
    if [[ "${http_code}" != "200" && "${http_code}" != "409" ]]; then
      printf '[bootstrap-hub] ERROR: failed to create Floci S3 bucket %s (HTTP %s).\n' \
        "${bucket}" "${http_code}" >&2
      exit 1
    fi
  fi
}

ensure_docker_network() {
  if ! docker network inspect "${DOCKER_NETWORK}" >/dev/null 2>&1; then
    log "Creating Docker network: ${DOCKER_NETWORK}"
    docker network create "${DOCKER_NETWORK}" >/dev/null
  fi
}

ensure_k3s_cluster() {
  local container_name="$1"
  local host_port="$2"
  local kubeconfig_path="$3"

  if docker ps -a --format '{{.Names}}' | grep -qx "${container_name}"; then
    if ! docker ps --format '{{.Names}}' | grep -qx "${container_name}"; then
      log "Starting existing k3s container: ${container_name}"
      docker start "${container_name}" >/dev/null
    else
      log "Reusing running k3s container: ${container_name}"
    fi
    docker network connect "${DOCKER_NETWORK}" "${container_name}" >/dev/null 2>&1 || true
  else
    log "Launching k3s container ${container_name} on 127.0.0.1:${host_port} (network: ${DOCKER_NETWORK})..."
    docker run -d \
      --privileged \
      --name "${container_name}" \
      --network "${DOCKER_NETWORK}" \
      --add-host=host.docker.internal:host-gateway \
      --restart unless-stopped \
      --tmpfs /var/lib/rancher/k3s/server/db:rw,size=512m \
      -p "127.0.0.1:${host_port}:6443" \
      -e K3S_KUBECONFIG_MODE=644 \
      "${K3S_IMAGE}" \
      server \
      --disable=traefik \
      --tls-san=127.0.0.1 \
      --tls-san=localhost \
      --tls-san="${container_name}" >/dev/null
  fi

  local retries=30
  local count=0
  until docker exec "${container_name}" test -s /etc/rancher/k3s/k3s.yaml >/dev/null 2>&1; do
    count=$((count + 1))
    if (( count >= retries )); then
      printf '[bootstrap-hub] ERROR: timed out waiting for kubeconfig in %s.\n' "${container_name}" >&2
      exit 1
    fi
    sleep 2
  done

  (
    umask 077
    docker exec "${container_name}" cat /etc/rancher/k3s/k3s.yaml \
      | sed "s|https://127.0.0.1:6443|https://127.0.0.1:${host_port}|g" \
      > "${kubeconfig_path}"
  )
  chmod 600 "${kubeconfig_path}"

  count=0
  until kubectl --kubeconfig "${kubeconfig_path}" get nodes >/dev/null 2>&1; do
    count=$((count + 1))
    if (( count >= retries )); then
      printf '[bootstrap-hub] ERROR: Kubernetes API not ready for %s.\n' "${container_name}" >&2
      exit 1
    fi
    sleep 2
  done

  log "Cluster ${container_name} ready; kubeconfig written to ${kubeconfig_path}"
}

build_and_preload_images() {
  log "Building local Hub platform images..."
  docker build -t valinor-portal:local \
    -f "${ROOT_DIR}/k8s/setup/portal/Dockerfile" \
    "${ROOT_DIR}/k8s/setup/portal"
  docker build -t valinor-keycloak-grant:local \
    -f "${ROOT_DIR}/k8s/setup/keycloak-grant/Dockerfile" \
    "${ROOT_DIR}/k8s/setup/keycloak-grant"
  docker build -t ghcr.io/valinor-platform/reaper:0.1.0 \
    -f "${ROOT_DIR}/k8s/setup/reaper/Dockerfile" \
    "${ROOT_DIR}/k8s/setup/reaper"

  log "Importing Hub platform images into ${HUB_CONTAINER}..."
  docker save \
    valinor-portal:local \
    valinor-keycloak-grant:local \
    ghcr.io/valinor-platform/reaper:0.1.0 \
    | docker exec -i "${HUB_CONTAINER}" ctr -n k8s.io images import - >/dev/null
}

configure_hub_coredns() {
  local spoke_ip
  spoke_ip="$(docker inspect -f "{{with index .NetworkSettings.Networks \"${DOCKER_NETWORK}\"}}{{.IPAddress}}{{end}}" "${SPOKE_CONTAINER}")"
  if [[ -z "${spoke_ip}" ]]; then
    printf '[bootstrap-hub] ERROR: failed to resolve container IP on %s (spoke=%s).\n' \
      "${DOCKER_NETWORK}" "${spoke_ip}" >&2
    exit 1
  fi

  log "Configuring Hub CoreDNS overrides (${SPOKE_CONTAINER}=${spoke_ip})..."
  kubectl --kubeconfig "${HUB_KUBECONFIG}" apply -f - >/dev/null <<EOF
apiVersion: v1
kind: ConfigMap
metadata:
  name: coredns-custom
  namespace: kube-system
data:
  valinor-local.server: |
    ${SPOKE_CONTAINER}:53 {
      errors
      hosts {
        ${spoke_ip} ${SPOKE_CONTAINER}
      }
    }
EOF
  kubectl --kubeconfig "${HUB_KUBECONFIG}" -n kube-system rollout restart deployment/coredns >/dev/null
  kubectl --kubeconfig "${HUB_KUBECONFIG}" -n kube-system rollout status deployment/coredns --timeout=60s >/dev/null
}

ensure_namespace() {
  local ns="$1"
  kubectl --kubeconfig "${HUB_KUBECONFIG}" create namespace "${ns}" --dry-run=client -o yaml \
    | kubectl --kubeconfig "${HUB_KUBECONFIG}" apply -f - >/dev/null
}

read_secret_key() {
  local ns="$1"
  local name="$2"
  local key="$3"
  local encoded
  if ! encoded="$(kubectl --kubeconfig "${HUB_KUBECONFIG}" -n "${ns}" get secret "${name}" -o "jsonpath={.data.${key}}" 2>/dev/null)"; then
    return 1
  fi
  if [[ -z "${encoded}" ]]; then
    return 1
  fi
  printf '%s' "${encoded}" | base64 -d
}

apply_secret_from_file() {
  local ns="$1"
  local name="$2"
  local key="$3"
  local file_path="$4"
  local label="${5:-}"
  if [[ -n "${label}" ]]; then
    kubectl --kubeconfig "${HUB_KUBECONFIG}" -n "${ns}" create secret generic "${name}" \
      --from-file="${key}=${file_path}" \
      --dry-run=client -o yaml \
      | kubectl label --local -f - "${label}" -o yaml \
      | kubectl --kubeconfig "${HUB_KUBECONFIG}" apply -f - >/dev/null
  else
    kubectl --kubeconfig "${HUB_KUBECONFIG}" -n "${ns}" create secret generic "${name}" \
      --from-file="${key}=${file_path}" \
      --dry-run=client -o yaml \
      | kubectl --kubeconfig "${HUB_KUBECONFIG}" apply -f - >/dev/null
  fi
}

sync_shared_secret() {
  local tmp_file="$1"
  local ns1="$2"
  local name1="$3"
  local key1="$4"
  local label1="$5"
  local ns2="$6"
  local name2="$7"
  local key2="$8"
  local value=""

  if ! value="$(read_secret_key "${ns1}" "${name1}" "${key1}")"; then
    if ! value="$(read_secret_key "${ns2}" "${name2}" "${key2}")"; then
      value="$(random_secret)"
    fi
  fi
  printf '%s' "${value}" > "${tmp_file}"
  apply_secret_from_file "${ns1}" "${name1}" "${key1}" "${tmp_file}" "${label1}"
  apply_secret_from_file "${ns2}" "${name2}" "${key2}" "${tmp_file}"
}

ensure_hub_secrets() {
  log "Ensuring Hub runtime Secrets without logging values..."
  local tmp_dir
  tmp_dir="$(umask 077 && mktemp -d)"
  TMP_DIRS+=("${tmp_dir}")

  ensure_namespace portal
  ensure_namespace valinor-identity
  ensure_namespace valinor-system
  ensure_namespace keycloak
  ensure_namespace argocd
  ensure_namespace monitoring
  ensure_namespace velero

  # shortcut: credenciais S3 locais fictícias apenas para o Floci; em produção usar External Secrets / IRSA
  printf '[default]\naws_access_key_id=test\naws_secret_access_key=test\n' > "${tmp_dir}/velero-cloud"
  apply_secret_from_file velero velero-s3-credentials cloud "${tmp_dir}/velero-cloud"

  sync_shared_secret "${tmp_dir}/grant-client-secret" \
    valinor-identity valinor-grant-client client-secret "" \
    keycloak valinor-grant-client client-secret
  apply_secret_from_file valinor-system valinor-grant-client client-secret "${tmp_dir}/grant-client-secret"
  sync_shared_secret "${tmp_dir}/argocd-client-secret" \
    argocd argocd-oidc clientSecret "app.kubernetes.io/part-of=argocd" \
    keycloak keycloak-argocd-client client-secret
  sync_shared_secret "${tmp_dir}/grafana-client-secret" \
    monitoring grafana-oidc client-secret "" \
    keycloak keycloak-grafana-client client-secret

  if ! kubectl --kubeconfig "${HUB_KUBECONFIG}" -n keycloak get secret keycloak-admin-secret >/dev/null 2>&1; then
    printf '%s' "$(random_secret)" > "${tmp_dir}/admin-password"
    apply_secret_from_file keycloak keycloak-admin-secret admin-password "${tmp_dir}/admin-password"
  fi

  if ! kubectl --kubeconfig "${HUB_KUBECONFIG}" -n keycloak get secret keycloak-db-secret >/dev/null 2>&1; then
    printf '%s' "$(random_secret)" > "${tmp_dir}/postgres-password"
    printf '%s' "$(random_secret)" > "${tmp_dir}/db-password"
    kubectl --kubeconfig "${HUB_KUBECONFIG}" -n keycloak create secret generic keycloak-db-secret \
      --from-file=postgres-password="${tmp_dir}/postgres-password" \
      --from-file=password="${tmp_dir}/db-password" \
      --dry-run=client -o yaml \
      | kubectl --kubeconfig "${HUB_KUBECONFIG}" apply -f - >/dev/null
  fi
}

ensure_keycloak_realm() {
  log "Applying Keycloak realm ConfigMap (keycloak-realm-valinor)..."
  kubectl --kubeconfig "${HUB_KUBECONFIG}" apply -f "${ROOT_DIR}/k8s/gitops/hub/keycloak/realm-valinor.yaml" >/dev/null
  # Host browser OIDC flow (documented in Task 9): keep valinor-keycloak.keycloak.svc:8080
  # consistent across Hub manifests and avoid port 8080 collision with Argo CD (127.0.0.1:8080)
  # by mapping "127.0.0.2 valinor-keycloak.keycloak.svc" and running:
  #   kubectl --kubeconfig .kube/hub.yaml port-forward --address 127.0.0.2 -n keycloak svc/valinor-keycloak 8080:8080
}

register_spoke_cluster() {
  log "Registering Spoke cluster (${SPOKE_CONTAINER}) in Argo CD..."
  local tmp_dir ca_data cert_data key_data
  tmp_dir="$(umask 077 && mktemp -d)"
  TMP_DIRS+=("${tmp_dir}")

  ca_data="$(kubectl config view --kubeconfig "${SPOKE_KUBECONFIG}" --raw -o jsonpath='{.clusters[0].cluster.certificate-authority-data}')"
  cert_data="$(kubectl config view --kubeconfig "${SPOKE_KUBECONFIG}" --raw -o jsonpath='{.users[0].user.client-certificate-data}')"
  key_data="$(kubectl config view --kubeconfig "${SPOKE_KUBECONFIG}" --raw -o jsonpath='{.users[0].user.client-key-data}')"

  if [[ -z "${ca_data}" || -z "${cert_data}" || -z "${key_data}" ]]; then
    printf '[bootstrap-hub] ERROR: failed to extract TLS material from %s.\n' "${SPOKE_KUBECONFIG}" >&2
    exit 1
  fi

  printf '%s' "${ca_data}" > "${tmp_dir}/ca-data"
  printf '%s' "${cert_data}" > "${tmp_dir}/cert-data"
  printf '%s' "${key_data}" > "${tmp_dir}/key-data"

  python3 - "${tmp_dir}" "${tmp_dir}/spoke-cluster-secret.yaml" <<'PY'
import json
import sys
from pathlib import Path

tmp_dir = Path(sys.argv[1])
out_path = Path(sys.argv[2])

config_json = json.dumps(
    {
        "tlsClientConfig": {
            "insecure": False,
            "caData": (tmp_dir / "ca-data").read_text(encoding="utf-8"),
            "certData": (tmp_dir / "cert-data").read_text(encoding="utf-8"),
            "keyData": (tmp_dir / "key-data").read_text(encoding="utf-8"),
        }
    },
    separators=(",", ":"),
)

secret_yaml = (
    "apiVersion: v1\n"
    "kind: Secret\n"
    "metadata:\n"
    "  name: valinor-spoke-local\n"
    "  namespace: argocd\n"
    "  labels:\n"
    "    argocd.argoproj.io/secret-type: cluster\n"
    "    valinor.io/role: spoke\n"
    "type: Opaque\n"
    "stringData:\n"
    "  name: valinor-spoke-local\n"
    "  server: https://valinor-k3s-spoke:6443\n"
    f"  config: {json.dumps(config_json)}\n"
)

out_path.write_text(secret_yaml, encoding="utf-8")
PY

  kubectl --kubeconfig "${HUB_KUBECONFIG}" apply -f "${tmp_dir}/spoke-cluster-secret.yaml" >/dev/null
}

bootstrap_argocd() {
  local chart_version="${ARGOCD_CHART_VERSION:-10.20.9}"
  log "Installing Argo CD via Helm chart (argo/argo-cd ${chart_version})..."
  helm repo add argo https://argoproj.github.io/argo-helm --force-update >/dev/null
  helm repo update argo >/dev/null

  if ! kubectl --kubeconfig "${HUB_KUBECONFIG}" -n argocd get secret argocd-secret >/dev/null 2>&1; then
    local tmp_dir
    tmp_dir="$(umask 077 && mktemp -d)"
    TMP_DIRS+=("${tmp_dir}")
    head -c 32 /dev/urandom | base64 | tr -d '\n' > "${tmp_dir}/server.secretkey"
    apply_secret_from_file argocd argocd-secret server.secretkey "${tmp_dir}/server.secretkey"
  fi

  helm upgrade --install argocd argo/argo-cd \
    --kubeconfig "${HUB_KUBECONFIG}" \
    --namespace argocd \
    --create-namespace \
    --version "${chart_version}" \
    --values "${ROOT_DIR}/k8s/gitops/hub/argocd/values.yaml" \
    --wait \
    --timeout 5m

  kubectl --kubeconfig "${HUB_KUBECONFIG}" wait --for=condition=Established --timeout=60s \
    crd/applications.argoproj.io \
    crd/appprojects.argoproj.io \
    crd/applicationsets.argoproj.io
}

apply_local_root_app() {
  log "Applying valinor-hub-root pointing to ${GITHUB_REPO_URL}..."
  kubectl --kubeconfig "${HUB_KUBECONFIG}" apply -f "${ROOT_DIR}/k8s/gitops/bootstrap/root-app.yaml"
  log "Argo CD bootstrap manifests applied (root-app: valinor-hub-root)."
}

main() {
  require_cmd docker
  require_cmd kubectl
  require_cmd helm
  require_cmd curl
  require_cmd python3
  mkdir -p "${KUBE_DIR}"

  ensure_floci
  ensure_docker_network
  ensure_k3s_cluster "${HUB_CONTAINER}" "${HUB_PORT}" "${HUB_KUBECONFIG}"
  ensure_k3s_cluster "${SPOKE_CONTAINER}" "${SPOKE_PORT}" "${SPOKE_KUBECONFIG}"
  build_and_preload_images
  configure_hub_coredns
  ensure_hub_secrets
  ensure_keycloak_realm
  bootstrap_argocd
  register_spoke_cluster
  apply_local_root_app

  log "Bootstrap complete."
  log "  Hub kubeconfig:   ${HUB_KUBECONFIG}"
  log "  Spoke kubeconfig: ${SPOKE_KUBECONFIG}"
}

main "$@"
