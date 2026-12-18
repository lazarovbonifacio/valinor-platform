# K8s GitOps Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fechar as lacunas da revisão de `k8s/`: policies/Velero/Kyverno realmente implantados via GitOps, isolamento (AppProject, NetworkPolicy, quotas), resiliência (PDB/HPA) e observabilidade mínima.

**Architecture:** Cada melhoria vira manifest declarativo em `k8s/gitops/**`, coberto por um teste estático pytest (`tests/conformance/test_k8s_hardening.py`, PyYAML) e, quando aplicável, por `kyverno test` / `kubeconform -strict`. Ordenação de implantação via `argocd.argoproj.io/sync-wave`. Perfil local (`valinor-local`) não pode quebrar: `scripts/verify-local.sh` continua passando.

**Tech Stack:** Argo CD, Kustomize, Helm, Kyverno, Velero, Prometheus Operator, pytest, kubeconform, trivy, gitleaks.

**Spec:** não há documento de spec separado; a fonte é a revisão de `k8s/` desta sessão (achados 1–5 de alta prioridade + segurança/confiabilidade/GitOps/observabilidade), com `AGENTS.md` como guardrail.

## Global Constraints

- Todo manifest segue PSS Restricted: `runAsNonRoot: true`, `seccompProfile: RuntimeDefault`, `allowPrivilegeEscalation: false`, `readOnlyRootFilesystem: true`, `capabilities.drop: ["ALL"]`.
- FinOps: tags/annotations `OwnerEmail`, `CreatedAt`, `TTLMinutes` (≤ "60"), `Environment: "ephemeral-demo"`; `OwnerEmail`/`CreatedAt` só em annotations, nunca em labels.
- Reaper nunca toca recursos sem `Environment: ephemeral-demo`.
- Zero segredos em texto claro; `gitleaks` limpo.
- Shell: `#!/usr/bin/env bash` + `set -euo pipefail`; Python só em `.venv`.
- Alterações em arquitetura exigem atualizar `README.md` e/ou `AGENTS.md` na mesma task.
- Perfil local: `repoURL` continua reescrito por `scripts/gitops-local.sh push`; não introduzir URLs que o rewrite não cubra.
- Ferramentas só se necessárias; nada instalado globalmente.

## Review Focus

- Pod com 2 containers onde só o 2º viola (`readOnlyRootFilesystem`): a policy deve falhar (hoje só valida o 1º).
- Pod com `initContainer` root: deve falhar.
- Namespace de sistema (`kube-system`, `argocd`, `monitoring`, `velero`): policy não pode bloqueá-los.
- `ApplicationSet` `valinor-spoke-apps` com AppProject restrito: o destino `ephemeral-*` em `valinor-spoke-local` deve continuar permitido.
- Application do Velero/Kyverno aplicado antes dos CRDs: sync deve ordenar por wave, sem erro de dry-run.

## File Structure

- Create `tests/conformance/test_k8s_hardening.py` — testes estáticos de todas as tasks.
- Create `k8s/gitops/hub/projects/{appproject-hub,appproject-spokes}.yaml` + `application.yaml`
- Create `k8s/gitops/hub/kyverno/{application.yaml,values.yaml}`
- Create `k8s/gitops/hub/policies/application.yaml`; Modify `pss-restricted.yaml`, `tests/*`
- Create `k8s/gitops/hub/velero/{application.yaml,values.yaml}`; mover `hub/backup/velero.yaml` para `hub/velero/schedule.yaml`
- Modify `k8s/gitops/apps/{api,frontend}/` (PDB, HPA, NetworkPolicy, SA token, strategy) e `apps/worker/templates/`
- Create `k8s/gitops/spokes/spoke-template/{resourcequota,limitrange,networkpolicy}.yaml`
- Create `k8s/gitops/hub/observability-rules/{application.yaml,rules.yaml}`
- Modify `k8s/gitops/hub/reaper/networkpolicy.yaml`

---

### Task 1: Rede de segurança de testes estáticos

**Files:**
- Create: `tests/conformance/test_k8s_hardening.py`

**Interfaces:**
- Produces: helpers `load_all(path: str) -> list[dict]` (multi-doc YAML) e `hub_apps() -> list[Path]` (todos `k8s/gitops/hub/*/application.yaml`), reutilizados pelas tasks 2–7.

- [ ] **Step 1:** Escrever `test_every_hub_dir_with_manifests_has_application` — para cada subdiretório de `k8s/gitops/hub/` que contém `.yaml` (exceto `tests/`), exige `application.yaml`. Deve **falhar** para `policies` e `backup`.
- [ ] **Step 2:** `python3 -m venv .venv && .venv/bin/pip install -r tests/conformance/requirements.txt` (adicionar `pyyaml` se faltar) e rodar `.venv/bin/pytest tests/conformance/test_k8s_hardening.py -v`. Esperado: FAIL listando `policies`, `backup`.
- [ ] **Step 3:** Commit `test(k8s): add hub application coverage test`.

### Task 2: Kyverno + policies implantados e corrigidos (achados 1, 2 + policy)

**Files:**
- Create: `k8s/gitops/hub/kyverno/application.yaml`, `values.yaml`, `k8s/gitops/hub/policies/application.yaml`
- Modify: `k8s/gitops/hub/policies/pss-restricted.yaml`, `policies/tests/{pod-fail,pod-pass,kyverno-test}.yaml`
- Test: `tests/conformance/test_k8s_hardening.py`, `kyverno test k8s/gitops/hub/policies/tests`

**Interfaces:**
- Produces: Application `valinor-kyverno` (sync-wave `-2`, ns `kyverno`) e `valinor-policies` (sync-wave `-1`, `SkipDryRunOnMissingResource=true`, `path: k8s/gitops/hub/policies`, `directory.exclude: tests/*`).

- [ ] **Step 1:** Adicionar testes: `test_policy_has_foreach_over_containers_and_init` (cada regra de container usa `foreach` sobre `request.object.spec.containers` e `initContainers`), `test_policy_excludes_system_namespaces` (`exclude` contém `kube-system, argocd, monitoring, velero, kyverno, trivy-system, valinor-system`) e `test_policy_starts_in_audit` (`validationFailureAction: Audit`).
- [ ] **Step 2:** Estender fixtures: `pod-fail-second-container.yaml` (2º container sem `readOnlyRootFilesystem`) e `pod-fail-init-root.yaml`; adicionar resultados `fail` esperados no `kyverno-test.yaml`. Rodar `kyverno test` → FAIL.
- [ ] **Step 3:** Reescrever as 5 regras de `pss-restricted.yaml` com `foreach` (containers + initContainers), `exclude` de namespaces de sistema, `validationFailureAction: Audit`. Anotar `# shortcut: Audit até relatório limpo, promover a Enforce`.
- [ ] **Step 4:** Criar os dois `application.yaml` (chart `kyverno` pinado, `targetRevision` explícito) seguindo o padrão de `hub/keycloak/application.yaml`, com `project: hub` (Task 3) e waves acima.
- [ ] **Step 5:** `pytest tests/conformance/test_k8s_hardening.py tests/conformance/test_spokes_gitops.py -v` e `kyverno test k8s/gitops/hub/policies/tests` → PASS.
- [ ] **Step 6:** Commit `feat(k8s): deploy kyverno and fix pss-restricted policy`.

### Task 3: AppProjects (achado 5)

**Files:**
- Create: `k8s/gitops/hub/projects/application.yaml`, `appproject-hub.yaml`, `appproject-spokes.yaml`
- Modify: todos `hub/*/application.yaml`, `spokes/applicationset.yaml`, `bootstrap/root-app.yaml` (`project:`)

**Interfaces:**
- Produces: AppProject `hub` (destino `https://kubernetes.default.svc`, qualquer ns) e `spokes` (destino cluster `valinor-spoke-local`, namespaces `ephemeral-*` e `valinor-apps`, `trivy-system`; `clusterResourceWhitelist` só `Namespace`; `namespaceResourceBlacklist` de `ResourceQuota`/`LimitRange` removida se Task 5 as aplicar por spoke-template). `sourceRepos` limitado ao repo Git do projeto + charts usados.

- [ ] **Step 1:** Testes: `test_no_application_uses_default_project` (nenhum Application/ApplicationSet/template com `project: default`) e `test_spoke_project_limits_destinations` (`spokes` não permite `kube-system`). Rodar → FAIL.
- [ ] **Step 2:** Criar projects (sync-wave `-3`, antes de tudo) e trocar `project:` nos manifests.
- [ ] **Step 3:** Pytest → PASS; rodar `scripts/verify-local.sh` num cluster local (7 checks) e confirmar que o ambiente efêmero continua sendo criado.
- [ ] **Step 4:** Commit `feat(k8s): add argocd appprojects`.

### Task 4: Velero completo (achados 1, 3)

**Files:**
- Create: `k8s/gitops/hub/velero/{application.yaml,values.yaml}`
- Move/Modify: `hub/backup/velero.yaml` → `hub/velero/schedule.yaml`

**Interfaces:**
- Produces: Application `valinor-velero` (chart `vmware-tanzu/velero` pinado, wave `-2`) + Schedule em app separado ou fonte adicional (wave `0`, `SkipDryRunOnMissingResource=true`).

- [ ] **Step 1:** Teste `test_velero_schedule_covers_stateful_namespaces` (`includedNamespaces` ⊇ `keycloak, monitoring, argocd, valinor-identity, portal`) e `test_velero_has_backup_location` (`BackupStorageLocation` com `credential` via Secret ref, sem chaves literais). → FAIL.
- [ ] **Step 2:** Implementar `values.yaml` (PSS Restricted nos pods do chart, `BackupStorageLocation` apontando ao bucket S3/Floci por variável, credenciais via External Secrets) e `schedule.yaml` atualizado.
- [ ] **Step 3:** Documentar RPO 24h / RTO e procedimento de restore em `README.md` (seção DR). `pytest` → PASS; `kubeconform -strict` com `-schema-location` dos CRDs → sem erros.
- [ ] **Step 4:** Commit `feat(k8s): deploy velero with full namespace coverage`.

### Task 5: Isolamento e quotas nos spokes/apps (NetworkPolicy, ResourceQuota, LimitRange)

**Files:**
- Create: `k8s/gitops/spokes/spoke-template/{resourcequota,limitrange,networkpolicy}.yaml`
- Modify: `k8s/gitops/apps/{api,frontend}/kustomization.yaml`; Create `apps/{api,frontend}/networkpolicy.yaml`; Modify `apps/worker/templates/` (+`networkpolicy.yaml`)

**Interfaces:**
- Consumes: AppProject `spokes` (Task 3) permite esses kinds.
- Produces: `default-deny` por namespace efêmero + allow `frontend→api:8080`, `worker→redis:6379`, DNS egress.

- [ ] **Step 1:** Testes: `test_each_app_ships_default_deny_and_allow`, `test_namespaces_have_quota_and_limitrange`, `test_service_account_token_not_mounted` (`automountServiceAccountToken: false` em api, frontend, worker, portal). → FAIL.
- [ ] **Step 2:** Implementar os manifests; quotas pequenas (ex.: `requests.cpu: "1"`, `requests.memory: 1Gi`, `pods: "10"`).
- [ ] **Step 3:** `kubectl kustomize k8s/gitops/apps/api`, `helm template k8s/gitops/apps/worker | kubeconform -strict` → PASS; pytest → PASS.
- [ ] **Step 4:** Commit `feat(k8s): network isolation and quotas for ephemeral apps`.

### Task 6: Resiliência dos apps (PDB, HPA, strategy, probes, spread)

**Files:**
- Create: `k8s/gitops/apps/{api,frontend}/{pdb,hpa}.yaml`; `apps/worker/templates/pdb.yaml`
- Modify: `apps/{api,frontend}/deployment.yaml`, `apps/worker/templates/deployment.yaml`, `worker/values.yaml`

**Interfaces:**
- Produces: PDB `minAvailable: 1`; HPA `minReplicas: 2`, `maxReplicas: 4`, CPU 70% (valores via `values.yaml` no worker).

- [ ] **Step 1:** Testes: `test_deployments_have_pdb_hpa`, `test_deployments_declare_strategy_and_spread` (`maxUnavailable: 0`, `revisionHistoryLimit`, `topologySpreadConstraints`), `test_startup_probe_present`. → FAIL.
- [ ] **Step 2:** Implementar. Separar `readinessProbe` em `/readyz` somente se `apps/*/src` expõe a rota; senão manter `/healthz` com `# shortcut: sem /readyz no app demo`.
- [ ] **Step 3:** kustomize/helm + kubeconform → PASS; pytest → PASS.
- [ ] **Step 4:** Commit `feat(k8s): add pdb, hpa and rollout strategy`.

### Task 7: Reaper egress e observabilidade

**Files:**
- Modify: `k8s/gitops/hub/reaper/networkpolicy.yaml`
- Create: `k8s/gitops/hub/observability-rules/{application.yaml,rules.yaml}`

**Interfaces:**
- Produces: `PrometheusRule` `valinor-platform` com alerta `ReaperNotRunning` (`time() - kube_cronjob_status_last_successful_time{cronjob="valinor-reaper"} > 900`, `for: 5m`).

- [ ] **Step 1:** Testes: `test_reaper_egress_443_has_destination` (nenhuma regra egress de porta 443/6443 sem `to:`) e `test_reaper_alert_rule_exists`. → FAIL.
- [ ] **Step 2:** Restringir egress com `ipBlock` parametrizado (`# shortcut: CIDR do API server fixo no perfil local, usar CNI FQDN policy em cloud`) e criar a rule.
- [ ] **Step 3:** pytest e `scripts/verify-local.sh` → PASS (reaper ainda alcança API/Keycloak/Loki).
- [ ] **Step 4:** Commit `feat(k8s): restrict reaper egress and add alert`.

### Task 8: GitOps estrutural (sync waves, revisão fixa, higiene)

**Files:**
- Modify: `bootstrap/root-app.yaml`, `hub/*/application.yaml`, `spokes/applicationset.yaml`, `.gitignore`; Remove: `k8s/gitops/.gitkeep`, `k8s/setup/*/.pytest_cache`
- Modify: `README.md`, `AGENTS.md`

**Interfaces:**
- Consumes: todos os Applications das tasks 2–7.
- Produces: waves `-3 projects`, `-2 operadores (kyverno, velero)`, `-1 policies`, `0 apps`.

- [ ] **Step 1:** Testes: `test_applications_declare_sync_wave`; `test_target_revision_is_not_head_in_prod_overlay`. Decisão: `HEAD` fica no perfil local; base exige `targetRevision` via Kustomize patch `k8s/gitops/bootstrap/overlays/{local,prod}`.
- [ ] **Step 2:** Implementar overlays e waves; confirmar que `gitops-local.sh push` reescreve também os overlays (ajustar `tests/conformance/test_gitops_local.py` se necessário).
- [ ] **Step 3:** Garantir `.pytest_cache/` no `.gitignore`; remover do índice se versionado (`git rm -r --cached`).
- [ ] **Step 4:** Atualizar `README.md`/`AGENTS.md` (AppProjects, waves, DR, policies em Audit→Enforce).
- [ ] **Step 5:** Suíte completa: `.venv/bin/pytest tests/conformance -v`, `kyverno test`, `kubeconform -strict`, `trivy config k8s/`, `gitleaks detect` → todos PASS; `scripts/verify-local.sh` com 7 checks.
- [ ] **Step 6:** Commit `chore(k8s): sync waves, overlays and docs`.

### Task 9 (follow-up, fora do caminho crítico): Supply chain

Padronizar registry, pinagem por digest e policy `verifyImages` (cosign); mover imagens `:local` para overlay `local`. Depende de decisão sobre o registry e do pipeline de assinatura — **não executar sem essa decisão**.

---

## Self-Review

- **Cobertura:** alta prioridade 1–5 → Tasks 2, 3, 4, 8; segurança → 2, 5, 7; confiabilidade → 6; GitOps/estrutura → 8; observabilidade → 7; supply chain → 9. Não coberto: OpenTelemetry Collector, `/readyz` condicionado, Redis com PVC (decidir se é estado ou cache antes).
- **Consistência:** nomes de AppProject (`hub`, `spokes`) e waves usados igualmente nas Tasks 2–8.
- **Riscos:** a Task 3 pode quebrar o fluxo efêmero; por isso o gate é `verify-local.sh`. A Task 2 inicia em `Audit` para não bloquear workloads de terceiros.
- **Ordem:** 1 → 3 → 2 → 4 → 5 → 6 → 7 → 8 (Task 3 antes da 2 se os Applications já precisarem de `project: hub`).
