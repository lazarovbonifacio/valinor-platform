# Plataforma Valinor — Internal Developer Platform (IDP)

Plataforma de engenharia interna (IDP) multinuvem com arquitetura **Hub-and-Spoke** orientada a **GitOps**, provisionamento sob demanda via **Portal Valinor (Go)**, acesso efêmero federado via **Keycloak** e controle estrito de **FinOps (TTL de 60 minutos)**.

Especificação completa em [Arquitetura da Solução_ Plataforma Valinor.md](docs/Arquitetura%20da%20Solu%C3%A7%C3%A3o_%20Plataforma%20Valinor.md).

---

## Matriz de Componentes e Governança de Software

Sinalização explícita de governança e licenciamento conforme diretrizes de fundação neutra (CNCF / Linux Foundation) vs. licenças restritivas ou proprietárias:

| Camada | Tecnologia Selecionada | Modelo de Governança / Licença | Sinalização de Licença | Papel no Ecossistema |
| :--- | :--- | :--- | :--- | :--- |
| **Portal & Autosserviço** | Valinor Portal (Go stdlib) | Interno / BSD-style (Go) | Neutra / Permissiva | Portal enxuto do desenvolvedor (binário único distroless), catálogo de software e provisionamento efêmero. |
| **Identity & Acesso** | Keycloak | CNCF (Incubating) / Apache 2.0 | Neutra / Permissiva | Autenticação federada (OIDC) e emissão de credenciais temporárias (`demo-viewers`, read-only). |
| **IaC & Landing Zone** | OpenTofu + Terragrunt | Linux Foundation (MPL 2.0) / Gruntwork (MIT) | Neutra / Permissiva | Gerenciamento declarativo da fundação multinuvem (AWS, GCP, Azure, OCI) e orquestração DRY. |
| **GitOps Hub** | Argo CD | CNCF (Graduated) / Apache 2.0 | Neutra / Permissiva | Reconciliação contínua dos clusters Hub e Spokes a partir dos manifestos GitOps. |
| **Métricas & Alertas** | Prometheus Operator + Grafana | CNCF (Graduated) / Grafana Labs (**AGPLv3**) | **Atenção (AGPLv3 no Grafana)** | Coleta (Prometheus, Apache 2.0) e visualização centralizada de telemetria (Grafana, copyleft forte de rede). |
| **Agregação de Logs** | Grafana Loki | Grafana Labs (**AGPLv3**) | **Atenção (AGPLv3)** | Ingestão e consulta de logs das cargas de trabalho efêmeras e auditoria do Reaper (copyleft forte de rede). |
| **Segurança & Compliance** | Trivy Operator | Aqua Security / Apache 2.0 | Permissiva | Varredura contínua de vulnerabilidades de imagens e configurações em runtime. |
| **VCS & CI (App 1 — API Go)** | GitHub + Actions | **Proprietário** (Microsoft) | **Proprietário** | Repositório e pipeline CI com OIDC, `golangci-lint` e `trivy-action`. |
| **VCS & CI (App 2 — Frontend Next.js)** | GitLab + GitLab CI | **Open Core** / GitLab Inc. (CE MIT / EE Proprietária) | **Open Core / Híbrida** | Repositório e pipeline em estágios (`lint`, `test`, `build`, `security`) com JWT OIDC. |
| **VCS & CI (App 3 — Worker Python)** | Bitbucket + Pipelines | **Proprietário** (Atlassian) | **Proprietário** | Repositório e pipeline com *service container* Redis, Trivy Pipe e OIDC role assumption. |

> [!IMPORTANT]
> **Licenças Restritivas/Proprietárias & Perfil Local:** Grafana e Grafana Loki utilizam **AGPLv3** (exige disponibilização do código-fonte caso o software modificado seja exposto como serviço em rede). GitHub, Bitbucket e recursos Enterprise do GitLab são **proprietários / Open Core**; optou-se por mantê-los estritamente na camada de demonstração transversal de CI/CD das aplicações de exemplo, mantendo o plano de controle (Portal Go, Keycloak, OpenTofu, Argo CD, Prometheus) sob licenças permissivas de fundações neutras.

---

## Estrutura de Diretórios

```text
.
├── infra/
│   ├── modules/              # Módulos OpenTofu reutilizáveis (tags, network-*, hub-cluster)
│   └── live/                 # Composições Terragrunt DRY por provedor (aws, gcp, azure, oci)
├── k8s/
│   ├── gitops/               # Bootstrap Argo CD, stack do Hub (observabilidade, Keycloak, políticas, Portal) e ApplicationSets de Spokes
│   └── setup/
│       ├── portal/           # Portal enxuto em Go (net/http + html/template, distroless)
│       ├── keycloak-grant/   # Serviço HTTP Python de concessão temporária demo-viewers
│       └── reaper/           # CronJob Python de expiração TTL (60 min)
├── scripts/                  # Automação local: subida/destruição (local-up/down/ports.sh), bootstrap e aceite E2E
├── tests/
│   └── conformance/          # Suíte de conformidade estática e de perfil local (pytest)
├── docs/                     # Especificação de arquitetura, RFCs ITIL e relatórios CIS
│   ├── rfcs/                 # Registro formal de mudanças (RFC-001)
│   └── security/             # Auditoria de conformidade e hardening CIS
├── AGENTS.md                 # Convenções de código, PSS Restricted, FinOps tags e testes
└── .gitleaks.toml            # Política de detecção de segredos
```

---

## Guia de Execução Local (Testes Facilitados)

O ambiente de desenvolvimento e validação local utiliza clusters `k3s` em Docker (Hub + Spoke) conectados ao remoto de cada aplicação e, opcionalmente, o emulador **Floci** — AWS (`floci`, porta `4566`) para o backend S3 centralizado (`valinor-tofu-state-<cloud>`) e GCP (`floci-gcp`, porta `4588`) — sem custos em nuvem. As aplicações demo (`valinor-api`, `valinor-frontend` e `valinor-worker`) residem em seus respectivos repositórios remotos e têm suas imagens publicadas no Docker Hub (`lazarovbonifacio/valinor-*:latest`), sendo baixadas diretamente pelo cluster `k3s` Spoke.

### Início Rápido (Implantar, Expor, Validar e Destruir)

```bash
# 1. Implantar todo o ambiente local (Hub, Spoke, Secrets, imagens, Argo CD)
bash scripts/local-up.sh
# Dica: use "--clean" para recriar clusters antigos do zero, ou "--verify" para rodar o E2E ao final:
# bash scripts/local-up.sh --clean --verify

# 2. Expor todos os painéis em um único terminal (Portal, Argo CD, Grafana e Keycloak; Ctrl+C encerra todos)
bash scripts/local-ports.sh

# 3. (Em outro terminal) Rodar os 7 checks automatizados de aceite E2E
bash scripts/verify-local.sh

# 4. Destruir tudo de forma idempotente ao encerrar os testes
bash scripts/local-down.sh
# Para remover também Floci/persistência IaC e imagens locais construídas:
# bash scripts/local-down.sh --with-floci --prune-images
```

### Referência dos Scripts (`scripts/`)

| Script | Função | Quando usar | Principais opções / variáveis |
| :--- | :--- | :--- | :--- |
| `scripts/local-up.sh` | **Orquestrador de implantação local (1 comando).** Valida pré-requisitos (`docker`, `kubectl`), opcionalmente limpa estado anterior, executa `bootstrap-hub.sh` e opcionalmente roda `verify-local.sh`. | Sempre que quiser subir o ambiente local completo rapidamente. | `--clean`, `--verify`, `--skip-floci`, `--dry-run`, `-h/--help` |
| `scripts/local-down.sh` | **Orquestrador de destruição local (1 comando, idempotente).** Encerra `port-forward`s abertos por `local-ports.sh`, remove `valinor-k3s-hub`, `valinor-k3s-spoke`, a rede `valinor-local` e `.kube/`. | Ao terminar os testes ou antes de recriar o ambiente do zero. | `--with-floci` (remove Floci e caches IaC), `--prune-images` (remove as 3 imagens locais do Hub), `--dry-run`, `-h/--help` |
| `scripts/local-ports.sh` | **Agregador de `port-forward` em um único terminal.** Expõe Portal (`7007`), Argo CD (`8080`), Grafana (`3000`) e Keycloak (`127.0.0.2:8080`) e limpa todos os processos filhos no `Ctrl+C`. | Para navegar nos painéis web após `local-up.sh`. | `--no-keycloak`, `--dry-run`, `VALINOR_*_PORT`, `-h/--help` |
| `scripts/bootstrap-hub.sh` | **Bootstrap de baixo nível dos clusters e Secrets.** Cria rede `valinor-local`, sobe `valinor-k3s-hub` e `valinor-k3s-spoke` com `--tls-san`, constrói e importa as 3 imagens locais do Hub no `k3s` (as apps demo são baixadas pelo Spoke via Docker Hub `lazarovbonifacio/valinor-*:latest`), cria Secrets (sem logar valores), aplica `realm-valinor.yaml`, instala Argo CD, registra o Spoke (`valinor.io/role: spoke`) e aplica `root-app.yaml`. | Chamado automaticamente por `local-up.sh`; use diretamente ao depurar apenas a etapa de provisionamento. | `SKIP_FLOCI=1`, `VALINOR_HUB_CONTAINER`, `VALINOR_SPOKE_CONTAINER`, `VALINOR_K3S_IMAGE` |
| `scripts/verify-local.sh` | **Suíte de aceite E2E (7 checks com saída `OK`/`FAIL`).** Valida Applications `Synced/Healthy`, catálogo do Portal Go sem `ephemeral-*`, provisionamento via `/api/environments`, namespace `ephemeral-api-*` no Spoke com label/annotations FinOps, usuário `demo-viewers` no Keycloak (e idempotência no 2º submit) e fronteira TTL 60m vs 61m do Reaper + evento `ttl_expired` no Loki. | Após `local-up.sh` para validar a aderência ponta a ponta do ambiente local. | `HUB_KUBECONFIG`, `SPOKE_KUBECONFIG`, `REAPER_BOUNDARY_SLACK_SECONDS` |

### Acesso ao Painel de Autosserviço (Portal Valinor) e Ferramentas OIDC

Após executar `bash scripts/local-up.sh` e a convergência do Argo CD no cluster Hub (`valinor-hub-root`), execute `bash scripts/local-ports.sh` (ou os `kubectl port-forward` individuais abaixo).

1. **Valinor Portal (Go `valinor-portal`, porta `7007`):**
   ```bash
   kubectl --kubeconfig .kube/hub.yaml -n portal port-forward svc/valinor-portal 7007:7007
   ```
   - Acesse `http://localhost:7007` (ou API JSON em `/healthz`, `/api/catalog` e `/api/environments`).
   - **Estado inicial limpo:** exibe os 3 componentes demo e o formulário de provisionamento efêmero (`provider` AWS/GCP/Azure/OCI, `compute` Kubernetes/Serverless, `apm`, `app` api/frontend/worker e `email`). **Nenhum** namespace `ephemeral-*` existe no Spoke antes do primeiro submit.
   - Ao submeter, o portal aciona `valinor-keycloak-grant` (cria/renova usuário em `demo-viewers`) e retorna os metadados do ambiente efêmero.

2. **Argo CD e Grafana (Federação OIDC Read-Only com Keycloak):**
   - **Argo CD (`http://localhost:8080`):**
     ```bash
     kubectl --kubeconfig .kube/hub.yaml -n argocd port-forward svc/argocd-server 8080:80
     ```
     Autentica no realm `valinor` como `role:readonly` via grupo `demo-viewers`.
   - **Grafana (`http://localhost:3000`):**
     ```bash
     kubectl --kubeconfig .kube/hub.yaml -n monitoring port-forward svc/valinor-grafana 3000:80
     ```
     Autentica via `generic_oauth` no realm `valinor` como `Viewer` via grupo `demo-viewers`.
   - **Keycloak no navegador do host (sem colidir com Argo CD em `127.0.0.1:8080`):**
     Os manifests do Hub apontam para `http://valinor-keycloak.keycloak.svc:8080`. Para concluir o fluxo OIDC no navegador local sem alterar os manifests nem colidir com o `port-forward` do Argo CD em `127.0.0.1:8080`, adicione `127.0.0.2 valinor-keycloak.keycloak.svc` em `/etc/hosts` e exponha o Keycloak em `127.0.0.2`:
     ```bash
     kubectl --kubeconfig .kube/hub.yaml port-forward --address 127.0.0.2 -n keycloak svc/valinor-keycloak 8080:8080
     ```

3. **Escopo Declarado Fora do Perfil Local (G9 — Próxima Etapa):**
   - A lacuna **G9** (os 8 módulos OpenTofu de Spoke para 4 clouds × Kubernetes/Serverless e runtimes Serverless reais como ECS Fargate, Cloud Run, Azure Container Apps e OCI Container Instances) está **explicitamente fora de escopo** do perfil local.
   - No perfil local, escolher `compute=serverless` apenas registra `k8s/gitops/spokes/instances/serverless/<id>.json` (não reconciliado pelo `ApplicationSet` Kubernetes) e retorna `provisioned: false` na resposta do Portal.

### Pré-requisitos

- `docker`
- `floci` CLI (AWS na porta `4566` e GCP na porta `4588`)
- `aws` CLI (opcional, para criar/inspecionar buckets S3 no Floci)
- `tofu` (OpenTofu) e `terragrunt`
- `kubectl` e `helm`
- `python3` (sempre em ambiente virtual `.venv`) e `go` (`>= 1.22`, para o portal)
- `kubeconform`, `kyverno`, `trivy` e `shellcheck` (para validações estáticas locais)

### Passo a passo detalhado (incluindo IaC Landing Zone com Floci)

```bash
# 1. (Opcional — IaC Landing Zone) Inicia o Floci AWS/GCP e valida infra/live
floci start --persist ./infra/test/floci/persistence/aws
floci gcp start --persist ./infra/test/floci/persistence/gcp
eval "$(floci env)"
eval "$(floci gcp env)"

for b in valinor-tofu-state-aws valinor-tofu-state-gcp valinor-tofu-state-azure valinor-tofu-state-oci; do
  aws s3api head-bucket --bucket "$b" 2>/dev/null || aws s3 mb "s3://$b"
done

cd infra/live
terragrunt run --all --non-interactive validate
# Em ambiente limpo sem os buckets pré-criados:
# terragrunt run --all --non-interactive --backend-bootstrap validate
# terragrunt run --all --non-interactive apply -- -auto-approve </dev/null
cd -

# 2. Implantação completa em 1 comando (executa bootstrap-hub.sh)
bash scripts/local-up.sh

# 3. Exposição dos painéis (Portal, Argo CD, Grafana e Keycloak)
bash scripts/local-ports.sh

# 4. (Em outro terminal) Executa os 7 checks automatizados de aceite E2E
bash scripts/verify-local.sh
```

> [!NOTE]
> Os kubeconfigs locais e o registro de PIDs de port-forward são gravados em `.kube/` (`.kube/hub.yaml`, `.kube/spoke.yaml`, `.kube/port-forwards.pids`) e o estado persistido do emulador fica em `infra/test/floci/persistence/` (`aws/` e `gcp/`), todos ignorados pelo Git.

### Remoção / Destruição Completa (Teardown)

Use `scripts/local-down.sh` para encerrar e limpar o ambiente local com segurança e idempotência:

```bash
# Limpeza padrão: encerra port-forwards, remove clusters k3s (Hub/Spoke), rede valinor-local e .kube/
bash scripts/local-down.sh

# Limpeza total: inclui parada/remoção do Floci (AWS/GCP), persistência/caches IaC e imagens locais construídas
bash scripts/local-down.sh --with-floci --prune-images

# Simulação sem apagar nada:
bash scripts/local-down.sh --with-floci --prune-images --dry-run
```

Se você executou `terragrunt run --all ... apply` contra o Floci e deseja destruir os recursos emulados e os buckets S3 antes de rodar `local-down.sh --with-floci`:

```bash
eval "$(floci env)"
eval "$(floci gcp env)"
cd infra/live
terragrunt run --all --non-interactive destroy </dev/null
cd -
for b in valinor-tofu-state-aws valinor-tofu-state-gcp valinor-tofu-state-azure valinor-tofu-state-oci; do
  aws s3 rb "s3://$b" --force 2>/dev/null || true
done
bash scripts/local-down.sh --with-floci
```

> [!WARNING]
> `--with-floci` remove `infra/test/floci/persistence/` e caches `.terragrunt-cache`/`.terraform`, apagando todo o estado emulado salvo localmente (incluindo `.tfstate` dos testes no Floci).

### Validações Estáticas e Testes

```bash
# Scripts shell
shellcheck scripts/*.sh && bash -n scripts/*.sh

# Testes de módulos OpenTofu
tofu -chdir=infra/modules/tags test

# Validação de manifestos e políticas Kubernetes
kubeconform -strict -ignore-missing-schemas -summary \
  -schema-location default \
  -schema-location 'https://raw.githubusercontent.com/datreeio/CRDs-catalog/main/{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json' \
  -ignore-filename-pattern '.*values\.yaml$' \
  -ignore-filename-pattern '.*kyverno-test\.yaml$' \
  -ignore-filename-pattern '.*apps/worker/.*' \
  k8s/gitops
kyverno test k8s/gitops/hub/policies/tests
kubectl kustomize k8s/gitops/bootstrap/overlays/local >/dev/null
kubectl kustomize k8s/gitops/bootstrap/overlays/prod >/dev/null
trivy config --skip-check-update --severity HIGH,CRITICAL k8s/
trivy config --skip-check-update --severity HIGH,CRITICAL infra/
trivy fs --scanners secret --exit-code 1 .

# Testes Go do Portal e Python (sempre em .venv)
(cd k8s/setup/portal && go test -race -v ./...)
.venv/bin/pytest tests/conformance -v
PYTHONPATH=k8s/setup/keycloak-grant .venv/bin/pytest k8s/setup/keycloak-grant/tests -v
PYTHONPATH=k8s/setup/reaper/src .venv/bin/pytest k8s/setup/reaper/tests -v

# Validação dos Portal Hub Manifests
kyverno apply k8s/gitops/hub/policies/pss-restricted.yaml --resource k8s/gitops/hub/portal/deployment.yaml
trivy config --exit-code 1 --severity HIGH,CRITICAL k8s/gitops/hub/portal
```

---

## Governança GitOps, Segurança e Hardening Kubernetes

### Bootstrap Overlays (`k8s/gitops/bootstrap/`) e Pinagem de Revisão

- **Base (`k8s/gitops/bootstrap/base/` + symlink `root-app.yaml`):** mantém `targetRevision: HEAD` (`# shortcut:` exclusivo para o perfil local `valinor-local`, preservando o fluxo de `scripts/bootstrap-hub.sh`; Argo CD é instalado via Helm chart `argo/argo-cd` usando `k8s/gitops/hub/argocd/values.yaml` e autogerenciado por `valinor-argocd`).
- **Overlay Local (`k8s/gitops/bootstrap/overlays/local`):** aponta `valinor-hub-root` para `https://github.com/valinor-platform/valinor.git` com `targetRevision: HEAD`.
- **Overlay Produção (`k8s/gitops/bootstrap/overlays/prod`):** fixa `repoURL: https://github.com/valinor-platform/valinor.git` e `targetRevision: v0.1.0` (tag semver pinada; nunca `HEAD`). Em releases de produção, alinhar também os manifests filhos e `ApplicationSet`s publicados na mesma tag de release.

### Isolamento por `AppProject` (`k8s/gitops/hub/projects/`)

- **`hub`:** restrito ao destino `https://kubernetes.default.svc` e aos `sourceRepos` explícitos do plano de controle (repositório do projeto e repositórios de charts Helm declarados).
- **`spokes`:** restrito ao cluster `valinor-spoke-local` e exclusivamente aos namespaces `ephemeral-*`, `valinor-apps` e `trivy-system` (bloqueando `kube-system` e namespaces administrativos), com `clusterResourceWhitelist` estrita (`Namespace`, `CustomResourceDefinition`, `ClusterRole`, `ClusterRoleBinding`, `ClusterComplianceReport`).
- **`default`:** proibido para cargas de trabalho; mantido apenas em `valinor-hub-root` e `valinor-projects` no bootstrap inicial (`# shortcut:` documentado).

### Ordem de Reconciliação (`argocd.argoproj.io/sync-wave`)

| Wave | Escopo | Applications |
| :--- | :--- | :--- |
| **`-3`** | Governança & Projetos | `valinor-projects` (`AppProject`s `hub` e `spokes`) |
| **`-2`** | Operadores & CRDs | `valinor-argocd`, `valinor-kyverno`, `valinor-velero`, `valinor-prometheus-stack`, `valinor-trivy-operator` |
| **`-1`** | Políticas de Admissão | `valinor-policies` (`SkipDryRunOnMissingResource=true`, exclui `application.yaml` e `tests/*`) |
| **`0`** | Workloads, Regras & Spokes | `valinor-keycloak`, `valinor-keycloak-grant`, `valinor-loki`, `valinor-grafana`, `valinor-reaper`, `valinor-portal`, `valinor-velero-schedule`, `valinor-observability-rules`, `valinor-spokes-applicationset` |

### Políticas Kyverno PSS Restricted (`Audit` → `Enforce`)

- A `ClusterPolicy/pss-restricted` (`k8s/gitops/hub/policies/pss-restricted.yaml`) itera via `validate.foreach` sobre **todos** os `containers` e `initContainers`, exclui namespaces de infraestrutura/sistema (`kube-system`, `argocd`, `monitoring`, `velero`, `kyverno`, `trivy-system`, `valinor-system`, `keycloak`) e inicia em `validationFailureAction: Audit` (`# shortcut:`) para não bloquear charts terceiros no bootstrap inicial.
- **Procedimento de promoção `Audit` → `Enforce`:**
  1. Validar `PolicyReport` / `ClusterPolicyReport` no cluster Hub após convergência de todas as waves (`kubectl get policyreport -A` e `kubectl get clusterpolicyreport`) confirmando zero violações em namespaces não excluídos.
  2. Alterar `spec.validationFailureAction` de `Audit` para `Enforce` em `k8s/gitops/hub/policies/pss-restricted.yaml`, remover o `# shortcut:` de modo `Audit` e atualizar o teste estático correspondente.
  3. Reexecutar `kyverno test k8s/gitops/hub/policies/tests` e aplicar via GitOps (Argo CD).

### Rede, Quotas, Resiliência e Alertas

- **Isolamento de rede e identidade:** `NetworkPolicy` `default-deny` (Ingress + Egress) + DNS `53` em `valinor-apps` e em todos os namespaces `ephemeral-*`, com regras explícitas (`frontend → api:8080`, `worker → redis:6379`, `trivy-operator`, `valinor-reaper` restrito a CIDRs privados RFC1918 sem IMDS `169.254.169.254/32`), `ResourceQuota`, `LimitRange` e `automountServiceAccountToken: false`.
- **Resiliência e alerta:** `PodDisruptionBudget` (`minAvailable: 1`), `HorizontalPodAutoscaler` (`minReplicas: 2`, `maxReplicas: 4`, CPU `70%`), `RollingUpdate` (`maxUnavailable: 0`), `topologySpreadConstraints`, `startupProbe` nas apps demo, e `PrometheusRule/valinor-platform` (`valinor-observability-rules`, wave `0`) disparando `ReaperNotRunning` se o CronJob `valinor-reaper` exceder `900s` sem sucesso (`for: 5m`).

---

## Estratégia de Disaster Recovery (DR)

| Escopo | RPO | RTO | Mecanismo de Backup / Recuperação |
| :--- | :--- | :--- | :--- |
| **Landing Zone (Day 0 — Redes, IAM, Backends)** | **0** (infraestrutura declarativa versionada em Git) | **~30 min** (execução automatizada via pipeline CI/CD) | Código OpenTofu/Terragrunt versionado em Git; *remote state* centralizado e versionado em backend S3 com lock nativo S3 (`use_lockfile = true`) e criptografia KMS. |
| **Hub Cluster (Day 1 — Portal Go, Keycloak, Argo CD, LGTM)** | **24h** (snapshots diários imutáveis via Velero) | **2h** (reprovisionamento do cluster + restore Velero + sync Argo CD) | **Velero** (`valinor-velero` na wave `-2` + `valinor-velero-schedule` na wave `0`) realizando backup agendado diário (`0 2 * * *`, retenção `720h0m0s` / 30 dias, `snapshotVolumes: true`) dos namespaces `keycloak`, `monitoring`, `argocd`, `valinor-identity` e `portal` para o `BackupStorageLocation` `default` (`valinor-velero-backups`, credenciais via `Secret` `velero-s3-credentials` sem chaves literais em Git); reconciliação declarativa via Argo CD (`root-app`). |
| **Spokes Efêmeros (Day 2 — Workloads Demo)** | **N/A** (cargas efêmeras com TTL máximo de 60 min) | **< 5 min** (recriação sob demanda) | Não possuem estado persistente crítico; reprovisionados sob demanda pelo Portal Valinor e removidos automaticamente pelo FinOps Reaper. |

### Procedimento de Restore, Failback e Testes Periódicos (Velero)

1. **Perda da Landing Zone ou Estado:** Reaplicar módulos via pipeline OpenTofu/Terragrunt a partir da tag/commit estável no Git (ou restaurar versão anterior do `.tfstate` no bucket versionado).
2. **Perda do Hub Cluster (Restore com Velero — Meta RPO 24h / RTO 2h):**
   - Provisionar novo cluster Hub via Terragrunt (`infra/live/<cloud>/hub`) e instalar o bootstrap do Argo CD (`k8s/gitops/bootstrap`).
   - Garantir o `Secret` `velero-s3-credentials` (chave `cloud`) no namespace `velero` via External Secrets / Secret Manager (ou Floci em homologação local) e aguardar a sincronização de `valinor-velero` (wave `-2`).
   - Verificar disponibilidade do `BackupStorageLocation` e listar o último backup válido:
     ```bash
     velero backup-location get
     velero backup get --selector velero.io/schedule-name=hub-daily-backup
     ```
   - Executar o restore dos namespaces críticos e volumes persistentes e acompanhar a conclusão:
     ```bash
     velero restore create --from-backup <backup-id> \
       --include-namespaces keycloak,monitoring,argocd,valinor-identity,portal \
       --wait
     velero restore describe <restore-name> --details
     ```
   - Validar convergência de todas as `Application`s no Argo CD (`Synced/Healthy`) e saúde dos endpoints (`valinor-portal`, `valinor-keycloak`, `valinor-keycloak-grant`, `valinor-grafana`, `valinor-loki`).
3. **Failback:** Após estabilização do ambiente restaurado e revalidação de DNS/ingress e políticas Kyverno, restaurar o agendamento `hub-daily-backup` em modo ativo (`paused: false`) e confirmar a execução de um novo backup íntegro antes de encerrar o incidente.
4. **Testes periódicos de restore:** Simular mensalmente o restore de um backup do Velero (`hub-daily-backup`) em cluster de homologação/Floci validando integridade do realm `valinor` no Keycloak, dashboards/alertas no Grafana, dados do Loki e operação do `valinor-portal` / `valinor-keycloak-grant`.
