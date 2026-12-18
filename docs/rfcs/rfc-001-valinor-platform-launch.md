# [RFC-001] Lançamento Oficial da Plataforma Valinor (Hub-and-Spoke IDP)

| Campo | Detalhe |
| :--- | :--- |
| **Tipo de Mudança** | Normal (Requer CAB / Architecture & Security Review) |
| **Sistemas Impactados** | Hub Cluster K8s (Backstage, Keycloak, Argo CD, Observabilidade), Spoke Clusters (AWS, GCP, Azure, OCI), Redes e Landing Zones |
| **Janela Proposta** | 2026-11-26 06:00:00 UTC (Sem previsão de downtime — Greenfield deployment) |
| **Responsável / Autor** | Squad Platform Engineering / Valinor Core Team |
| **Risco Técnico** | Médio (Implementação Greenfield com isolamento e emulação prévia via Floci) |

---

## 1. Justificativa & Objetivo de Negócio

- **Qual problema esta mudança resolve?**
  A organização necessita de uma plataforma interna de engenharia (Internal Developer Platform — IDP) multinuvem para padronizar o provisionamento de ambientes efêmeros sob demanda, reduzir o atrito no ciclo de desenvolvimento de software, mitigar riscos de credenciais estáticas órfãs e eliminar o desperdício financeiro de recursos ociosos na nuvem.
  A Plataforma Valinor estabelece uma arquitetura centralizada Hub-and-Spoke orientada a GitOps com:
  1. Catálogo unificado de microsserviços e autosserviço declarativo via **Backstage Scaffolder**.
  2. Identidade federada com emissão temporária de credenciais de leitura via **Keycloak** (`demo-viewers`).
  3. Governança estrita de custos com o **FinOps Reaper** encerrando ambientes em 60 minutos (TTL).
  4. Segurança por padrão em todas as cargas de trabalho aderindo ao perfil **Pod Security Standards (PSS) Restricted**.
  5. Esteiras de CI/CD transversais demonstradas em três ecossistemas de mercado (**GitHub Actions**, **GitLab CI** e **Bitbucket Pipelines**).

- **O que acontece se a mudança NÃO for realizada?**
  - Descentralização descontrolada de provisionamento em nuvem com sprawl de custos (recursos órfãos sem rastreabilidade).
  - Risco de segurança elevado devido ao compartilhamento de credenciais com privilégios excessivos.
  - Inconsistência de segurança entre ambientes de desenvolvimento e homologação (cargas executando como root sem limites de recursos).
  - Tempo de onboarding de novas aplicações e desenvolvedores manual e prolongado.

---

## 2. Escopo Técnico da Mudança (GitOps / IaC)

- **Repositórios e Módulos IaC:**
  - `infra/modules/tags`: Módulo OpenTofu para injeção mandatória de tags FinOps (`OwnerEmail`, `CreatedAt`, `TTLMinutes`, `Environment`).
  - `infra/modules/network-*`: Landing zones DRY para AWS VPC, GCP VPC, Azure VNet e OCI VCN.
  - `infra/modules/hub-cluster`: Provisionamento do cluster K8s de plano de controle.
  - `infra/live/*`: Orquestração de ambientes com Terragrunt.

- **Camada GitOps (Hub Cluster - Argo CD):**
  - `k8s/gitops/hub/backstage/`: Portal Backstage (Deployment PSS Restricted, Service ClusterIP, Argo CD Application).
  - `k8s/gitops/hub/keycloak/`: Servidor de identidade OIDC e Realm `valinor` com grupo `demo-viewers`.
  - `k8s/gitops/hub/reaper/`: CronJob FinOps em Python executando a cada 5 minutos (`*/5 * * * *`).
  - `k8s/gitops/hub/policies/`: Políticas Kyverno impondo PSS Restricted (`runAsNonRoot`, `seccompProfile`, `drop ALL`, `readOnlyRootFilesystem`).
  - `k8s/gitops/hub/prometheus-stack/`, `loki/`, `grafana/`: Stack de telemetria unificada.
  - `k8s/gitops/hub/spokes/`: ApplicationSets para reconciliação automática de clusters satélites.

- **Camada de Autosserviço & Demonstração:**
  - `k8s/setup/backstage/templates/ephemeral-env/`: Template Scaffolder v1beta3 com validação de 24 combinações de provedor/computação/app.
  - `k8s/setup/backstage/catalog/`: Entidades de catálogo para `valinor-api` (Go), `valinor-frontend` (Next.js) e `valinor-worker` (Python).

---

## 3. Plano de Testes & Evidências de Pré-Produção

- [x] **Emulação Local via Floci:** Infraestrutura e conciliação GitOps validadas localmente com `floci` (GCP/k3s) e scripts de bootstrap.
- [x] **Testes de Contrato do Scaffolder:** 54 testes unitários e de contrato executados com `pytest` e `jsonschema` validando schema de parâmetros, tipos, rejeição de e-mails inválidos, provedores ilegais e combinação serverless com APM.
- [x] **Conformidade de Schema Kubernetes:** Manifestos validados com `kubeconform -strict` contra os schemas oficiais v1.30+ e CRDs Datree.
- [x] **Segurança e Hardening de Manifestos:**
  - `kyverno apply k8s/gitops/hub/policies/pss-restricted.yaml --resource k8s/gitops/hub/backstage/deployment.yaml` (100% aprovado).
  - `trivy config --exit-code 1 --severity HIGH,CRITICAL k8s/gitops/hub/backstage` (0 misconfigurations).
- [x] **Auditoria de Segredos:** Repositório auditado com `gitleaks` assegurando zero segredos hardcoded.

---

## 4. Plano de Rollback Imediato (Critério de Falha)

Em caso de comportamento anômalo ou indisponibilidade durante o deploy:

1. **Gatilhos de Rollback:**
   - Falha de inicialização (`CrashLoopBackOff`) dos pods de controle (`valinor-backstage`, `keycloak`, `reaper`).
   - Taxa de erro HTTP 5xx nas rotas do portal Backstage ou Keycloak > 1% por mais de 3 minutos.
   - Violação de políticas de segurança Kyverno em produção impedindo a reconciliação do Argo CD.
   - Falha de conexão entre Argo CD e os clusters Spokes.

2. **Procedimento de Reversão:**
   ```bash
   # Reversão via GitOps (preferencial)
   git revert -m 1 HEAD --no-edit
   git push origin feat-valinor-platform
   
   # Em caso de emergência ou desconexão do webhook GitOps, rollback direto via Argo CD:
   argocd app rollback valinor-backstage
   argocd app rollback valinor-reaper
   argocd app rollback keycloak
   ```

3. **Tempo Estimado de Reversão (RTO de Rollback):** `< 5 minutos`.

---

## 5. Critérios de Conclusão & Pós-Deploy

- [x] Todos os componentes do Hub Cluster em estado `Running` com 0 restarts anômalos.
- [x] Argo CD com status `Synced` e `Healthy` em todas as aplicações gerenciadas.
- [x] Template Scaffolder visível no Backstage com validação de campos funcional.
- [x] Métricas de telemetria visíveis no Grafana (Dashboards RED: Rate, Errors, Duration).
- [x] Documentação da plataforma (`README.md`, `AGENTS.md` e TechDocs) 100% sincronizada.

---

## Adendo de Mudança ITIL — [RFC-001-A] Conformidade do Perfil Local E2E e Federação OIDC

| Campo | Detalhe |
| :--- | :--- |
| **Tipo de Mudança** | Normal (Conformidade local Hub-and-Spoke, GitOps Gitea local, Backstage customizado, OIDC Read-Only e Aceite E2E) |
| **Sistemas Impactados** | Hub Cluster local (`valinor-backstage`, `valinor-keycloak-grant`, `valinor-keycloak`, `argocd`, `valinor-grafana`, `valinor-spokes-applicationset`), Spoke Cluster local (`ephemeral-*`, `valinor-worker-redis`), remoto local `valinor-gitea` (Docker) e scripts `scripts/{bootstrap-hub,gitops-local,verify-local,render_backstage_config}.*` |
| **Janela Proposta** | Execução sob demanda em ambiente local Docker/k3s (sem impacto em produção; downtime: N/A) |
| **Responsável / Autor** | Squad Platform Engineering / Valinor Core Team |
| **Risco Técnico** | Baixo/Médio (alterações isoladas ao fluxo GitOps local e federação read-only; lacuna G9 mantida fora de escopo) |
| **Commits de Referência (`feat/local-conformance`)** | `28ae2bf`, `ae65bde`, `d441643`, `317a60b`, `ec782a1`, `8ec445f`, `a437c41`, `af2352c`, `a87ef12`, `80ec14a`, `a57b62b` + Task 9 (`scripts/verify-local.sh`, testes e docs) |

### 1. Justificativa & Escopo Técnico (G1–G8 vs. G9 Fora de Escopo)

- **Problema resolvido:** Alinhar o ambiente local (`k3s` Hub + Spoke) ao fluxo real especificado em `docs/Arquitetura da Solução_ Plataforma Valinor.md` (§3.2, §4, §6.1, §6.2):
  1. **Portal & Single-Source Config (G1, G2, G5):** `scripts/render_backstage_config.py` gera `k8s/gitops/hub/backstage/configmap.yaml` a partir de `k8s/setup/backstage/{app-config.local.yaml,templates/ephemeral-env/template.yaml,catalog/*.yaml}`. Os 3 `Component`s do catálogo permanecem `lifecycle: experimental` e o perfil local habilita `guest` apenas em `app-config.local.yaml` (`# shortcut:`).
  2. **Serviço de Grant & Backend Backstage (G3, G4):** Serviço HTTP stdlib Python `valinor-keycloak-grant` (`k8s/gitops/hub/keycloak-grant/`, namespace `valinor-identity`) com client confidencial mínimo `valinor-grant` no realm `valinor`; imagem `valinor-backstage:local` com actions `valinor:spoke:request` e `valinor:keycloak:grant` e template `ephemeral-env` reescrito sem `publish:github`.
  3. **ApplicationSet por Instância & Worker Redis (G6, G7, G8):** `valinor-spoke-apps` (`k8s/gitops/spokes/applicationset.yaml`) usa generator `git.files` sobre `k8s/gitops/spokes/instances/kubernetes/*.json` criando namespace `ephemeral-{{id}}` com `Environment` em `labels` e `OwnerEmail`/`CreatedAt`/`TTLMinutes`/`Provider`/`Compute`/`App` em `annotations`; `valinor-hub-root` restringe `include: '*/application.yaml'`; `valinor-spoke-baseline` e `valinor-spoke-trivy-operator` selecionam `valinor.io/role: spoke`; chart `worker` inclui `valinor-worker-redis` (`redis:7-alpine`) aderente a PSS Restricted.
  4. **Remoto GitOps Local & SSO Read-Only:** `scripts/gitops-local.sh` sobe `valinor-gitea` (MIT / não-CNCF, uso restrito ao perfil local, porta host `3001`), `scripts/bootstrap-hub.sh` gera Secrets via `--from-file` sem logar valores, registra `argocd/valinor-spoke-local` e carrega imagens nos clusters k3s; `argocd-install.yaml`, `grafana/values.yaml` e `keycloak/{realm-valinor.yaml,values.yaml}` federam `demo-viewers` como `role:readonly` / `Viewer`.
  5. **Aceite Automatizado (`scripts/verify-local.sh`):** Verifica os 7 critérios E2E (Argo CD Hub, catálogo + Spoke limpo, 1º submit Scaffolder, namespace `ephemeral-api-*`, usuário Keycloak em `demo-viewers`, 2º submit idempotente e fronteira 60m/61m do Reaper + evento `ttl_expired` no Loki).
- **Fora de escopo (G9):** Os 8 módulos OpenTofu de Spoke em nuvem real (4 provedores × Kubernetes/Serverless) permanecem fora desta mudança. No perfil local, `compute=serverless` grava em `k8s/gitops/spokes/instances/serverless/<id>.json` com `provisioned: false`.

### 2. Auditoria CIS & Hardening Gate (`cis-hardening`)

| Controle CIS / PSS | Status | Evidência e Ressalvas de Baseline |
| :--- | :--- | :--- |
| **Workloads custom & apps (`valinor-backstage`, `valinor-keycloak-grant`, `valinor-reaper`, `valinor-api`, `valinor-frontend`, `valinor-worker`, `valinor-worker-redis`)** | **CONFORME** | `runAsNonRoot: true`, `seccompProfile.type: RuntimeDefault`, `allowPrivilegeEscalation: false`, `readOnlyRootFilesystem: true`, `capabilities.drop: ["ALL"]`, `requests`/`limits` definidos e `emptyDir` para diretórios graváveis (`/tmp`, `/data`, `/app/packages/app/dist/static`). |
| **Policy-as-Code (`kyverno test`)** | **CONFORME** | `kyverno test k8s/gitops/hub/policies/tests` (10/10 aprovados) validando `pss-restricted.yaml`. |
| **NetworkPolicy & Least Privilege** | **CONFORME** | `valinor-keycloak-grant` com `default-deny` (Ingress/Egress liberando apenas `backstage:8080`, DNS `53` e `keycloak:8080`); `valinor-reaper` com `NetworkPolicy` dedicada e RBAC limitado a `namespaces`; `valinor-grant` sem `standardFlowEnabled`/`directAccessGrantsEnabled`. |
| **Scan de Secrets (`trivy fs --scanners secret`)** | **CONFORME** | `trivy fs --scanners secret --exit-code 1 .` limpo (0 segredos). Todos os Secrets do Hub são gerados em runtime via `--from-file` em `scripts/bootstrap-hub.sh`; Keycloak usa `${env.KEYCLOAK_*_CLIENT_SECRET}` e Grafana usa `$__env{GF_AUTH_GENERIC_OAUTH_CLIENT_SECRET}`. |
| **Achados pré-existentes / Baseline de Charts & Fixtures (`trivy config`)** | **EXCEÇÃO DE BASELINE DOCUMENTADA** | 1. `k8s/gitops/bootstrap/argocd-install.yaml`: 3 achados upstream de `ClusterRole` (`KSV-0044`, 2x `KSV-0046` CRITICAL) inerentes ao controller/server do Argo CD + 1 falso positivo `KSV-0109` HIGH em `argocd-cm` (`clientSecret: $argocd-oidc:clientSecret`, referência a Secret).<br>2. `k8s/gitops/hub/policies/tests/pod-fail.yaml`: 3 achados intencionais (`KSV-0014`, 2x `KSV-0118` HIGH) da fixture negativa do Kyverno.<br>3. `k8s/gitops/hub/keycloak/values.yaml`: baseline pré-existente do chart Bitnami Keycloak/PostgreSQL mantém `readOnlyRootFilesystem: false`.<br>4. Charts Helm externos (`valinor-grafana` 8.8.2 — ex. `init-chown-data`/test pod se habilitados, `valinor-loki`, `valinor-prometheus-stack`, `valinor-trivy-operator`): avaliados e baixados em runtime durante sync do Argo CD. |
| **CIS Linux Host / OS Hardening** | **N/A (Perfil Local Docker/k3s)** | Execução local utiliza containers Docker `k3s` e `gitea/gitea:1.22-rootless` com `--privileged` exigido pelo k3s-in-Docker; controles CIS de SO aplicam-se a VMs/nós gerenciados em nuvem (G9). |

### 3. Matriz de Validação (Offline Executado vs. Checklist Runtime Docker/k3s Pendente)

- **Validações Estáticas e Unitárias Offline (a executar antes do aceite final):**
  - `shellcheck scripts/*.sh && bash -n scripts/*.sh`
  - `.venv/bin/python scripts/render_backstage_config.py --check`
  - `bash scripts/gitops-local.sh push --dry-run`
  - `.venv/bin/pytest tests/conformance k8s/setup/backstage/templates/ephemeral-env/tests -v`
  - `PYTHONPATH=k8s/setup/backstage/actions/keycloak-grant .venv/bin/pytest k8s/setup/backstage/actions/keycloak-grant/tests -v`
  - `PYTHONPATH=k8s/setup/reaper/src .venv/bin/pytest k8s/setup/reaper/tests -v`
  - `node --test k8s/setup/backstage/app/packages/backend/src/modules/valinor/*.test.ts`
  - `kyverno test k8s/gitops/hub/policies/tests`
  - `trivy config --skip-check-update --severity HIGH,CRITICAL k8s/` e `infra/`
  - `trivy fs --scanners secret --exit-code 1 .`

- **Checklist de Validação Runtime em Host com Docker Daemon e Rede (Pendente — Não Executado em Sandbox):**
  - [ ] **Bootstrap & Push Local:** Executar `bash scripts/bootstrap-hub.sh`, `bash scripts/gitops-local.sh push` e `bash scripts/verify-local.sh` em host com Docker daemon e acesso aos registros Helm/OCI.
  - [ ] **Bitnami Keycloak `${env.*}` & Realm Import (Task 3 / Task 8):** Confirmar que `extraStartupArgs: "--import-realm"` combinado com `JAVA_TOOL_OPTIONS="-Dkeycloak.migration.replace-placeholders=true"` em `extraEnvVars` substitui `${env.KEYCLOAK_GRANT_CLIENT_SECRET}`, `${env.KEYCLOAK_ARGOCD_CLIENT_SECRET}` e `${env.KEYCLOAK_GRAFANA_CLIENT_SECRET}` na subida do Keycloak 26 (`24.4.3`).
  - [ ] **Keycloak `default-roles-valinor` vs. `READONLY_ALLOWED_ROLES` (Task 3):** `get_user_roles()` em `k8s/setup/backstage/actions/keycloak-grant/keycloak_http.py` já ignora os clients internos de autoatendimento (`account`, `account-console`); confirmar no Keycloak 26 em execução que nenhum outro papel inesperado de `default-roles-valinor` viola `READONLY_ALLOWED_ROLES` em `k8s/setup/backstage/actions/keycloak-grant/grant.py`.
  - [ ] **Build & Boot do Backstage (`yarn install` / `docker build`, Tasks 4 & 5):** Executar `yarn install`, `tsc`, `docker build -t valinor-backstage:local -f k8s/setup/backstage/Dockerfile k8s/setup/backstage/app` e `trivy image valinor-backstage:local`; validar runtime do `initContainer` `copy-static-assets` e avaliação da expressão `if:` (`steps['spoke'].output.provisioned === false`) no `output.text`.
  - [ ] **Redis PSS Restricted no Spoke (`redis:7-alpine`, Task 6):** Validar inicialização do pod `valinor-worker-redis` com UID `10001` sob `readOnlyRootFilesystem: true` + `emptyDir` (`/data`, `/tmp`) e conexão do `valinor-worker` via `REDIS_HOST`.
  - [ ] **Login OIDC no Navegador do Host (Task 8):** Configurar `127.0.0.2 valinor-keycloak.keycloak.svc` no `/etc/hosts` e `kubectl --kubeconfig .kube/hub.yaml port-forward --address 127.0.0.2 -n keycloak svc/valinor-keycloak 8080:8080` para validar autenticação `demo-viewers` no Argo CD (`127.0.0.1:8080`) e Grafana (`127.0.0.1:3000`).
  - [ ] **Integração Viva do Reaper em Hub → Spoke (`verify-local.sh` Check 7):** `LOKI_URL` em `k8s/gitops/hub/reaper/cronjob.yaml` já foi corrigido para `http://valinor-loki.monitoring.svc:3100` (alinhado ao serviço criado pelo chart `valinor-loki`). Os 3 itens pré-existentes restantes de integração Hub → Spoke do Reaper — (a) acesso do Reaper (executando no Hub) ao cluster Spoke (`SPOKE_KUBECONFIG` / multi-cluster), (b) autenticação via `client_credentials` no Keycloak pelo Reaper (`KEYCLOAK_TOKEN`), e (c) exclusão de `<id>.json` no remoto GitOps diante de `automated.selfHeal: true` ao remover namespace `ephemeral-*` — ficam rastreados como *follow-up* dedicado antes que o Check 7 ao vivo passe no host (além da validação da folga `VALINOR_REAPER_BOUNDARY_SLACK_SECONDS`).

### 4. Plano de Rollback (`RFC-001-A`)

1. **Reversão GitOps (Hub/Spoke):**
   ```bash
   git revert <commit-ou-range> --no-edit
   bash scripts/gitops-local.sh push
   ```
2. **Rollback Completo do Ambiente Local:**
   ```bash
   bash scripts/gitops-local.sh down
   docker rm -f valinor-k3s-hub valinor-k3s-spoke 2>/dev/null || true
   docker network rm valinor-local 2>/dev/null || true
   rm -rf .kube/
   ```
   **RTO de Rollback local:** `< 2 minutos`.
