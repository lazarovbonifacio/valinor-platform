# Plataforma Valinor Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Entregar a IDP Valinor: Landing Zone multinuvem (Day 0), Hub cluster GitOps, 3 apps demo com CI em 3 VCS, portal Backstage com acesso efêmero via Keycloak e Reaper de TTL de 60 min.

**Architecture:** Hub-and-spoke. Hub permanente (Backstage, Keycloak, Argo CD, Prometheus/Loki/Grafana, Reaper) gerenciado por Argo CD; spokes efêmeros (K8s ou serverless) criados pelo Scaffolder e destruídos pelo Reaper. Lógica testável (Reaper, cliente Keycloak) em Python puro com injeção de dependências; infra validada por `tofu validate`/`terragrunt`, `kubeconform`, `kyverno`/`trivy config`.

**Ambiente e Testes Locais:**
- **Floci (`floci-gcp` / `floci` CLI):** Utilizado obrigatoriamente para emulação e testes locais da infraestrutura e clusters (`k3s` em Docker, Secret Manager e endpoints cloud emulados).
- Execução local orientada pelo script `scripts/bootstrap-hub.sh` e testes automatizados em `infra/test/run.sh` e `k8s/test/validate.sh`.

**Tech Stack:** OpenTofu + Terragrunt, Floci (emulação local), Kubernetes, Argo CD (ApplicationSets), Backstage, Keycloak, Prometheus Operator, Grafana, Loki, Trivy Operator, Python 3 (venv, pytest), Go, Next.js, GitHub Actions / GitLab CI / Bitbucket Pipelines.

**Spec:** `docs/Arquitetura da Solução_ Plataforma Valinor.md`

> **Diretrizes Específicas de Execução:**
> - **Fase A (Fundação & IaC):** Utilizar ferramentas MCP (`terraform`), skills `terraform-skill` e `terraform-module-library`, priorizando **módulos comunitários consolidados e seguros** (ex: `terraform-aws-modules/vpc`, `terraform-google-modules/network/google`, `Azure/vnet/azurerm`, `oracle-terraform-modules/vcn/oci`). Validações locais executadas via emulador **Floci**.
> - **Fase B (Aplicações & CI):** Utilizar as skills do **ponytail** (`ponytail`, `ponytail-review`, `ponytail-debt`, `ponytail-audit`), aplicando minimalismo de código (YAGNI/lean), sem sobre-engenharia nas apps de demonstração, pipelines limpos e objetivos, sinalizando atalhos/dívidas com `shortcut:`.

## Global Constraints

- TTL máximo: `TTLMinutes: "60"`; Reaper roda a cada 5 minutos (CronJob Python no Hub).
- Tags compulsórias em todo recurso efêmero: `OwnerEmail`, `CreatedAt` (ISO-8601 UTC, ex. `2026-09-06T10:00:00Z`), `TTLMinutes`, `Environment: "ephemeral-demo"`.
- Reaper expira quando `(CurrentTime - CreatedAt) > 60 minutos` (estritamente maior).
- Provedores: AWS, GCP, Azure, OCI. Computação: Kubernetes gerenciado (EKS/GKE/AKS/OKE) ou Serverless (ECS Fargate/Cloud Run/Container Apps/OCI Container Instances).
- Keycloak: grupo `demo-viewers`, perfil estritamente Read-Only para Argo CD e Grafana.
- State backends: S3+DynamoDB+KMS (AWS), GCS+CMEK (GCP), Azure Storage+Blob Leases (Azure), OCI Object Storage (OCI).
- Emulação de desenvolvimento/testes locais: **Floci** (`floci-gcp` porta 4588, clusters k3s Docker).
- Apps: Go API → GitHub Actions (OIDC, golangci-lint, trivy-action); Next.js → GitLab CI (stages lint/test/build/security, JWT OIDC); Python worker → Bitbucket Pipelines (service container Redis, Trivy pipe, OIDC role assumption).
- Diretórios: `infra/live`, `k8s/gitops`, `k8s/setup/backstage`, `apps/api/src`, `apps/frontend/src`, `apps/worker/src`.
- Licenças AGPLv3 (Grafana, Loki) e proprietárias (GitHub, Bitbucket) documentadas explicitamente no README.
- Regras do repo: manifests K8s com PSS Restricted (`runAsNonRoot`, `readOnlyRootFilesystem`, `capabilities.drop: [ALL]`); sem credenciais hardcoded; Python sempre em `.venv`; Bash com `set -euo pipefail`; toda mudança atualiza README/AGENTS.md; DR com RPO/RTO documentado; mudanças em produção via pipeline.

## Review Focus

1. `CreatedAt` ausente/malformado/sem timezone em recurso com `Environment=ephemeral-demo` → Reaper não destrói às cegas nem quebra o ciclo; registra erro e segue (ou destrói por política explícita documentada).
2. Falha parcial na destruição (cloud OK, Keycloak falha) → próximo ciclo retenta; a conta de usuário nunca fica ativa após o recurso destruído.
3. Exatamente 60 min (borda) e relógio em fuso não UTC → não expira em 60:00; expira em 60:01.
4. E-mail duplicado/reenvio do formulário ou e-mail inválido → Scaffolder idempotente (reusa/renova usuário), rejeita inválido.
5. Recursos sem a tag `Environment` (ex.: Landing Zone, Hub) → Reaper jamais toca.

---

## Parte A — Fase 1: Fundação (MCP Terraform + Módulos Comunitários + Validação Floci)

### Task 1: Esqueleto do repositório e documentação base

**Files:**
- Create: `README.md`, `AGENTS.md`, `infra/live/.gitkeep`, `k8s/gitops/.gitkeep`, `k8s/setup/backstage/.gitkeep`, `apps/{api,frontend,worker}/README.md`, `.gitleaks.toml`
- Modify: `.github/workflows/*` (manter existentes)

**Interfaces:**
- Produces: árvore de diretórios da seção 7 da spec; `README.md` com matriz de componentes/licenças (seção 2), guia de execução local com Floci e RPO/RTO.

- [ ] **Step 1:** Criar a árvore e os READMEs de `apps/*` apontando para o repo externo de cada app (GitHub/GitLab/Bitbucket) e dizendo que `src` é não versionado (`.gitignore`: `apps/*/src/`).
- [ ] **Step 2:** `README.md` com matriz da seção 2, sinalização de licenças restritivas, guia de ambiente local com Floci, DR (Landing Zone: RPO 0 por ser código; Hub: RPO 24h via Velero, RTO 2h), e `AGENTS.md` com convenções (venv, PSS, tags).
- [ ] **Step 3:** Verificar: `git status --short` lista apenas arquivos esperados; `gitleaks detect --no-git` sem achados.
- [ ] **Step 4:** Commit `docs: scaffold repo structure and baseline docs`.

### Task 2: Módulo de tags obrigatórias (OpenTofu)

**Files:**
- Create: `infra/modules/tags/{main.tf,variables.tf,outputs.tf}`, `infra/modules/tags/tests/tags.tftest.hcl`

**Interfaces:**
- Produces: módulo `tags` com inputs `owner_email: string`, `created_at: string` (default `timestamp()` fixado no apply), `ttl_minutes: number = 60`; output `tags: map(string)` com chaves `OwnerEmail`, `CreatedAt`, `TTLMinutes`, `Environment="ephemeral-demo"`.

- [ ] **Step 1:** Escrever `tags.tftest.hcl` (`tofu test`) assertindo as 4 chaves, `TTLMinutes == "60"` e `Environment == "ephemeral-demo"`; validation rejeitando `owner_email` sem `@` e `ttl_minutes > 60`.
- [ ] **Step 2:** Run `tofu -chdir=infra/modules/tags test` → FAIL (módulo inexistente).
- [ ] **Step 3:** Implementar o módulo com `variable validation`.
- [ ] **Step 4:** Run `tofu test` → PASS.
- [ ] **Step 5:** Commit `feat(infra): add mandatory tags module`.

### Task 3: Landing Zone Multinuvem com Módulos Oficiais/Comunitários e Testes via Floci

**Guidelines:**
- Consultar registry via MCP Terraform (`get_latest_module_version`, `get_module_details`).
- Seguir `terraform-skill` e `terraform-module-library`.
- Priorizar módulos comunitários oficiais:
  - AWS: `terraform-aws-modules/vpc/aws` (v5.x/v6.x)
  - GCP: `terraform-google-modules/network/google`
  - Azure: `Azure/vnet/azurerm`
  - OCI: `oracle-terraform-modules/vcn/oci`
- Para testes locais integrados, usar o emulador **Floci** (`floci gcp start`, `floci gcp env`).

**Files:**
- Create: `infra/modules/network-{aws,gcp,azure,oci}/{main,variables,outputs}.tf`, `infra/live/root.hcl`, `infra/live/{aws,gcp,azure,oci}/network/terragrunt.hcl`, `infra/live/{aws,gcp,azure,oci}/state/terragrunt.hcl`

**Interfaces:**
- Produces: cada `network-*` encapsula os módulos comunitários de VPC/VNet/VCN expondo outputs padronizados: `vpc_id`/`network_id`, `private_subnet_ids: list(string)`, `public_subnet_ids: list(string)`; `root.hcl` define `remote_state` por provedor (backends da seção Global Constraints) e `generate "provider"`.

- [ ] **Step 1:** Por provedor, escrever `tests/*.tftest.hcl` assertindo outputs padronizados e topologia (subnets privadas/públicas, NAT sob demanda `enable_nat = false`).
- [ ] **Step 2:** Run `tofu test` em cada módulo → FAIL.
- [ ] **Step 3:** Implementar os 4 módulos instanciando os módulos comunitários consolidados e injetando tags corporativas.
- [ ] **Step 4:** Escrever `terragrunt.hcl` por provedor consumindo `root.hcl` (DRY) e o módulo de tags.
- [ ] **Step 5:** Teste estático e teste local com Floci:
  - Estático: `tofu test` + `terragrunt run-all validate --terragrunt-working-dir infra/live` + `trivy config infra/`
  - Local Floci: inicializar emulador local (`floci gcp start`) e validar plano/apply emulado em `infra/live/gcp`.
- [ ] **Step 6:** Commit `feat(infra): landing zone using community modules for 4 clouds with floci local test`.

### Task 4: Hub Cluster (módulo comunitário + bootstrap Argo CD e Floci)

**Guidelines:**
- Utilizar módulos comunitários consagrados (ex: `terraform-aws-modules/eks/aws` ou equivalente conforme cloud do Hub).
- No ambiente de testes locais, emular os clusters via **Floci** (k3s em Docker).

**Files:**
- Create: `infra/modules/hub-cluster/*.tf`, `infra/live/<cloud>/hub/terragrunt.hcl`, `k8s/gitops/bootstrap/{argocd-install.yaml,root-app.yaml}`

**Interfaces:**
- Consumes: outputs `private_subnet_ids` de Task 3.
- Produces: output `kubeconfig_ref: string`; `root-app` Argo CD (app-of-apps) apontando para `k8s/gitops/hub`.

- [ ] **Step 1:** `tftest` assertindo node pool mínimo (1 node, autoscaling 1–3) e ausência de endpoint público irrestrito.
- [ ] **Step 2:** Run → FAIL; implementar utilizando módulo comunitário seguro; run → PASS.
- [ ] **Step 3:** Testar bootstrap do hub localmente com Floci via script `bash scripts/bootstrap-hub.sh` gerando `.kube/hub.yaml` e `.kube/spoke.yaml`.
- [ ] **Step 4:** `kubeconform -strict k8s/gitops/bootstrap` → PASS.
- [ ] **Step 5:** Commit `feat(infra): hub cluster module, floci local bootstrap and argocd`.

### Task 5: Stack do Hub via GitOps (observabilidade, Trivy, Keycloak)

**Files:**
- Create: `k8s/gitops/hub/{prometheus-stack,loki,grafana,trivy-operator,keycloak}/` (Application + values), `k8s/gitops/hub/policies/pss-restricted.yaml` (Kyverno), `k8s/gitops/hub/backup/velero.yaml`

**Interfaces:**
- Produces: realm Keycloak `valinor` com grupo `demo-viewers` e clients `argocd`, `grafana`, `backstage`; roles read-only (`argocd: role:readonly`, Grafana `Viewer`).

- [ ] **Step 1:** Teste de política: `kyverno test k8s/gitops/hub/policies` com pod root → FAIL esperado (bloqueado), pod restrito → PASS.
- [ ] **Step 2:** Implementar Applications/values; todos com securityContext restrito.
- [ ] **Step 3:** `kubeconform` + `kyverno test` + `trivy config k8s/` → PASS.
- [ ] **Step 4:** Validar conciliação no cluster local Floci (`kubectl --kubeconfig .kube/hub.yaml -n argocd get applications`).
- [ ] **Step 5:** Commit `feat(gitops): hub observability, keycloak and policies`.

---

## Parte B — Fase 2: Aplicações e CI (Ponytail Mode: Lean, Minimalista, Zero Bloat)

> **Diretrizes Ponytail:**
> - Código mínimo viável (YAGNI): as 3 aplicações são apenas demos funcionais para validar a esteira de CI/CD e GitOps.
> - Evitar frameworks pesados onde a stdlib resolve (ex: `net/http` em Go, worker Python sem libs infladas desnecessárias).
> - Se houver simplificações propositais ou limites conhecidos, anotar explicitamente com `# shortcut: <limite>, <upgrade path>`.
> - Executar revisões `ponytail-review` e checagem de débitos `ponytail-debt`.
> - Teste local das imagens e manifestos com o spoke emulado no Floci.

### Task 6: API Go + pipeline GitHub Actions (Ponytail)

**Files:**
- Create: `apps/api/README.md`, `apps/api/src/main.go`, `apps/api/src/main_test.go`, `.github/workflows/api-ci.yaml`, `k8s/gitops/apps/api/{deployment.yaml,service.yaml,kustomization.yaml}`

**Interfaces:**
- Produces: imagem `ghcr.io/<org>/valinor-api:<sha>`; step `update-manifest` que altera `images[0].newTag` em `k8s/gitops/apps/api/kustomization.yaml`.

- [ ] **Step 1:** Teste Go `TestHealthz` (`GET /healthz` → 200 `{"status":"ok"}`) → FAIL.
- [ ] **Step 2:** Implementar handler minimalista com `net/http` padrão (código lean sem routers complexos); PASS (`go test ./...`).
- [ ] **Step 3:** Workflow: cache de módulos, `golangci-lint`, `trivy-action` (fs+image, falha em HIGH), login cloud via OIDC (`id-token: write`), commit de bump no repo GitOps.
- [ ] **Step 4:** Teste local no spoke do Floci (`kubectl --kubeconfig .kube/spoke.yaml rollout status deploy/demo-api`); validar com `actionlint`; manifests com `kubeconform`; verificar ausência de bloat com `ponytail-review`.
- [ ] **Step 5:** Commit `feat(apps): go api, github actions ci and gitops manifests`.

### Task 7: Frontend Next.js + GitLab CI (Ponytail)

**Files:**
- Create: `apps/frontend/README.md`, `apps/frontend/ci/.gitlab-ci.yml`, `k8s/gitops/apps/frontend/*`

**Interfaces:**
- Produces: imagem no GitLab Container Registry; job `notify-gitops` com webhook + deploy key restrita.

- [ ] **Step 1:** Teste mínimo do componente raiz renderizando "Valinor" → FAIL; implementar frontend lean → PASS.
- [ ] **Step 2:** Pipeline enxuto com stages `lint, test, build, security`, `artifacts` com `expire_in`, `id_tokens` (JWT OIDC) para registry/cloud.
- [ ] **Step 3:** Validar com `glab ci lint` (ou `gitlab-ci-local --preview`) → PASS; revisar com `ponytail-review`.
- [ ] **Step 4:** Commit `feat(apps): nextjs frontend and gitlab ci`.

### Task 8: Worker Python + Bitbucket Pipelines (Ponytail)

**Files:**
- Create: `apps/worker/README.md`, `apps/worker/src/worker.py`, `apps/worker/src/test_worker.py`, `apps/worker/ci/bitbucket-pipelines.yml`, `k8s/gitops/apps/worker/{values.yaml,Chart.yaml}`

**Interfaces:**
- Produces: step que atualiza `image.tag` em `k8s/gitops/apps/worker/values.yaml`.

- [ ] **Step 1:** Teste pytest `test_worker_consumes_job` com Redis (service container) → FAIL.
- [ ] **Step 2:** Implementar worker lean em Python (usando cliente Redis padrão, lógica simples de fila/loop); PASS.
- [ ] **Step 3:** Pipeline: `services: redis`, `pipe: aquasecurity/trivy-pipe`, OIDC role assumption (`oidc: true`).
- [ ] **Step 4:** `helm lint` + validação da esteira; registrar dívidas/limites com `ponytail-debt`.
- [ ] **Step 5:** Commit `feat(apps): python worker and bitbucket pipelines`.

### Task 9: ApplicationSets de spokes

**Files:**
- Create: `k8s/gitops/spokes/{applicationset.yaml,spoke-template/}`

**Interfaces:**
- Consumes: Applications das Tasks 6–8.
- Produces: ApplicationSet com generator `clusters` (selector label `environment=ephemeral-demo`) que implanta a app escolhida (`app` label ∈ {api, frontend, worker}) + Trivy Operator + exporters para o Hub.

- [ ] **Step 1:** `kubeconform` com CRD schemas do Argo CD → FAIL (arquivo inexistente); implementar de forma limpa e modular; PASS.
- [ ] **Step 2:** Teste de conciliação no spoke emulado pelo Floci.
- [ ] **Step 3:** Commit `feat(gitops): spoke applicationset`.

---

## Parte C — Fase 3: Portal e Governança

### Task 10: Reaper — lógica de expiração (núcleo puro)

**Files:**
- Create: `k8s/setup/reaper/src/reaper/core.py`, `k8s/setup/reaper/tests/test_core.py`, `k8s/setup/reaper/pyproject.toml`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) Resource: id: str; kind: str; tags: Mapping[str,str]`
  - `is_expired(tags: Mapping[str,str], now: datetime) -> bool` — False se `Environment != "ephemeral-demo"`; `ValueError` se `CreatedAt` ausente/inválido/sem tz; usa `TTLMinutes` (default 60, nunca > 60).
  - `select_expired(resources: Iterable[Resource], now: datetime) -> tuple[list[Resource], list[tuple[Resource, str]]]` (expirados, inválidos com motivo).

- [ ] **Step 1:** Testes: `test_not_expired_at_exactly_60_minutes`, `test_expired_at_60m01s`, `test_non_utc_offset_handled` (`-03:00`), `test_ignores_resources_without_environment_tag`, `test_missing_created_at_reported_not_expired`, `test_naive_datetime_rejected`, `test_ttl_above_60_capped`.
- [ ] **Step 2:** `python -m venv .venv && .venv/bin/pip install -e 'k8s/setup/reaper[dev]' && .venv/bin/pytest k8s/setup/reaper -v` → FAIL.
- [ ] **Step 3:** Implementar `core.py` (sem I/O).
- [ ] **Step 4:** pytest → PASS.
- [ ] **Step 5:** Commit `feat(reaper): ttl expiration core`.

### Task 11: Reaper — adapters e orquestração

**Files:**
- Create: `reaper/ports.py`, `reaper/runner.py`, `reaper/adapters/{aws,gcp,azure,oci,kubernetes,keycloak,loki}.py`, `tests/test_runner.py`

**Interfaces:**
- Consumes: `Resource`, `select_expired` (Task 10).
- Produces: Protocols em `ports.py`:
  - `ResourceProvider.list_resources() -> list[Resource]`; `.destroy(r: Resource) -> None`
  - `IdentityPort.disable_user(email: str) -> None` (idempotente)
  - `AuditPort.log(event: str, **fields: str) -> None`
  - `run_once(providers: Sequence[ResourceProvider], identity: IdentityPort, audit: AuditPort, now: datetime) -> RunReport` (`destroyed`, `failed`, `invalid`).

- [ ] **Step 1:** Testes com fakes: `test_destroys_then_disables_user_then_audits_in_order`; `test_user_not_disabled_if_destroy_fails_and_retried_next_run`; `test_one_provider_failure_does_not_stop_others`; `test_disable_user_called_once_per_owner_when_multiple_resources`; `test_audit_event_is_ttl_expired` (campos `owner`, `resource_id`).
- [ ] **Step 2:** pytest → FAIL; implementar `run_once` (erro por recurso capturado em `failed`); PASS.
- [ ] **Step 3:** Adapters finos sobre SDKs oficiais (boto3, google-cloud, azure-mgmt, oci, kubernetes, Keycloak admin REST, Loki push); testes com `moto`/mocks HTTP para AWS, Keycloak e Loki.
- [ ] **Step 4:** Commit `feat(reaper): runner and provider adapters`.

### Task 12: Reaper — empacotamento e CronJob

**Files:**
- Create: `k8s/setup/reaper/Dockerfile`, `k8s/gitops/hub/reaper/{cronjob.yaml,serviceaccount.yaml,networkpolicy.yaml}`

**Interfaces:**
- Produces: CronJob `schedule: "*/5 * * * *"`, `concurrencyPolicy: Forbid`, PSS restricted, credenciais via IRSA/Workload Identity e Secret externo (sem hardcode).

- [ ] **Step 1:** `kyverno test` + `kubeconform` assertando schedule, `concurrencyPolicy: Forbid`, securityContext → FAIL; implementar; PASS.
- [ ] **Step 2:** `docker build` + `trivy image` sem HIGH.
- [ ] **Step 3:** Commit `feat(reaper): container and cronjob`.

### Task 13: Provisionamento de usuário temporário no Keycloak

**Files:**
- Create: `k8s/setup/backstage/actions/keycloak-grant/{grant.py,tests/test_grant.py}` (ou ação TS equivalente no Backstage conforme Task 14)

**Interfaces:**
- Produces: `grant_viewer(email: str, session_id: str, client: KeycloakAdmin, now: datetime) -> GrantResult(username: str, expires_at: datetime)`; cria/reativa usuário em `demo-viewers` com atributo `expiresAt = now + 60 min`.

- [ ] **Step 1:** Testes: `test_creates_user_in_demo_viewers_group`; `test_resubmit_same_email_reuses_user_and_resets_expiry`; `test_invalid_email_rejected`; `test_no_roles_beyond_readonly`.
- [ ] **Step 2:** pytest → FAIL; implementar; PASS.
- [ ] **Step 3:** Commit `feat(portal): keycloak temporary viewer grant`.

### Task 14: Template Backstage (Scaffolder)

**Files:**
- Create: `k8s/setup/backstage/templates/ephemeral-env/template.yaml`, `k8s/setup/backstage/catalog/{api,frontend,worker}.yaml`, `k8s/setup/backstage/docs/`, `k8s/setup/backstage/app-config.yaml`, `k8s/gitops/hub/backstage/`

**Interfaces:**
- Consumes: `grant_viewer` (Task 13), módulos de Landing Zone (Task 3), ApplicationSet (Task 9).
- Produces: template com parâmetros `provider ∈ {aws,gcp,azure,oci}`, `compute ∈ {kubernetes,serverless}`, `apm ∈ {none,datadog,dynatrace,newrelic,native}` (apenas se `kubernetes`), `app ∈ {api,frontend,worker}`, `email` (`format: email`); passos: grant Keycloak → PR/commit GitOps com tags → output com links Argo CD, Grafana e repos GitHub/GitLab/Bitbucket.

- [ ] **Step 1:** Teste de contrato (Jest/`ajv` sobre o YAML): rejeita provider inválido, `apm` com `serverless`, e-mail inválido; aceita as 4×2×3 combinações válidas.
- [ ] **Step 2:** Run → FAIL; implementar template; PASS.
- [ ] **Step 3:** Teste e2e local completo no cluster emulado Floci (`floci-gcp` + `scripts/bootstrap-hub.sh`): submeter formulário → usuário criado, Application criada no spoke, tags presentes; após simular +61 min, Reaper remove tudo e desativa usuário.
- [ ] **Step 4:** Atualizar README (runbook do Floci, DR, licenças), registrar RFC (skill `itil-change`) e rodar skill `cis-hardening`.
- [ ] **Step 5:** Commit `feat(portal): backstage ephemeral env template`.

---

## Self-Review

- **Cobertura:** seções 2 (T1,T5), 3.1 (T3), 3.2 (T4,T5,T9), 4 (T14), 5 (T6–8), 6.1 (T13,T14), 6.2 (T10–12), 7 (T1), 8 (Partes A–C). 
- **Floci integrado:** Estabelecido formalmente como o emulador padrão para testes locais da infraestrutura, clusters K8s (k3s) e conciliação GitOps no hub/spoke.
- **Fase A:** MCP Terraform + skills `terraform-skill`/`terraform-module-library` + módulos comunitários consolidados + validação via Floci.
- **Fase B:** Skills do `ponytail` (abordagem lean/YAGNI, sem bloat para as apps de demonstração, rastreamento de débitos via `shortcut:`).
- **Tipos & Contratos:** Interfaces de `Resource`, `select_expired`, `run_once` e `grant_viewer` alinhadas e preservadas.
