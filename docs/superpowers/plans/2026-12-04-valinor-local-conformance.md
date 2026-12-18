# Valinor — Conformidade do Ambiente Local com a Especificação Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fazer o teste local (k3s Hub + Spoke) se comportar como a spec: o Backstage abre com a "árvore de decisão" (Scaffolder), nada aparece instalado antes do submit, e o submit cria Spoke efêmero (namespace) + usuário Keycloak read-only + links, destruídos pelo Reaper em 60 min.

**Architecture:** O Hub passa a ser 100% reconciliado pelo Argo CD a partir de um remoto Git local (Gitea no Docker), em vez de `kubectl apply` manual e de um GitHub inexistente. O Backstage vira uma imagem custom com 2 actions finas (`valinor:spoke:request`, `valinor:keycloak:grant`); o grant reaproveita a lógica Python já testada (`grant.py`) exposta como serviço HTTP no Hub. O Scaffolder grava `instances/kubernetes/<id>.json` no repo GitOps e um ApplicationSet (git files generator) cria `ephemeral-<id>` no Spoke.

**Tech Stack:** Backstage (Node/TS, jest), Python 3 (venv, pytest), Argo CD ApplicationSet, Kustomize/Helm, Gitea (só dev local), k3s em Docker, Keycloak, bash + shellcheck.

**Spec:** `docs/Arquitetura da Solução_ Plataforma Valinor.md` (seções 3.2, 4, 6.1, 6.2, 7)

## Estado verificado (gaps G1–G9)

> Análise estática do repo. O daemon Docker estava parado, então o estado do cluster vivo **não** foi inspecionado — a Task 9 faz essa verificação.
> **Correção à resposta anterior:** os CI das apps existem (`.github/workflows/{ci,api-ci}.yaml`, `apps/frontend/ci/.gitlab-ci.yml`, `apps/worker/ci/bitbucket-pipelines.yml`); eu os dei como ausentes por glob que ignora arquivos ocultos. Seção 5 da spec está atendida e fora deste plano.

| # | Gap | Evidência |
| :-- | :-- | :-- |
| G1 | Hub sobe só 3 `Component` `lifecycle: production`, nenhum `Template` | `k8s/gitops/hub/backstage/configmap.yaml` |
| G2 | Template/app-config de `k8s/setup/backstage/` nunca chegam ao pod | `deployment.yaml` monta só o ConfigMap |
| G3 | Imagem demo do Backstage não tem `valinor:keycloak:grant` | `deployment.yaml` (`ghcr.io/backstage/backstage:1.24.0`) |
| G4 | Template usa `publish:github` (cria **repositório novo**) e nenhum passo cria Spoke; links de repo errados (`apps-<app>` no GitHub para as 3 apps) | `template.yaml:83-111` |
| G5 | Auth `guest` em vez de Keycloak OIDC | `configmap.yaml:30-34` |
| G6 | Argo/ApplicationSets apontam para `github.com/valinor-platform/valinor.git`; Spoke k3s sobe mas não é registrado no Argo; `root-app` recursivo duplica a posse de manifests dos filhos | `root-app.yaml`, `applicationset.yaml`, `bootstrap-hub.sh` |
| G7 | Spoke só por `clusters` generator; não há unidade "ambiente" por solicitação; `kustomization.yaml` das apps fixa `namespace: valinor-apps` | `applicationset.yaml`, `apps/*/kustomization.yaml` |
| G8 | Imagens `ghcr.io/valinor-platform/{reaper,...}` não existem localmente; worker precisa de Redis no Spoke | `reaper/cronjob.yaml`, `apps/worker` |
| G9 | Serverless e provedores reais (EKS/GKE/AKS/OKE, Fargate etc.) não têm módulo IaC | `infra/modules/` |

**Fora de escopo (plano seguinte):** G9 — 8 módulos OpenTofu de Spoke (4 clouds × K8s/Serverless) e pipeline de apply. Localmente `compute=serverless` grava a instância em `instances/serverless/` (não reconciliada) e a tela de sucesso diz explicitamente que não foi provisionado localmente.

## Global Constraints

- TTL: `TTLMinutes: "60"` (máx.); Reaper `*/5 * * * *`, `concurrencyPolicy: Forbid`; expira só com `(now - CreatedAt) > 60 min`.
- Tags obrigatórias: `OwnerEmail`, `CreatedAt` (ISO-8601 UTC), `TTLMinutes`, `Environment: "ephemeral-demo"`.
- Keycloak: grupo `demo-viewers`, Argo CD `role:readonly`, Grafana `Viewer`; spec §6.1.
- Árvore de decisão (spec §4): provider ∈ {aws,gcp,azure,oci}; compute ∈ {kubernetes,serverless}; apm ∈ {none,datadog,dynatrace,newrelic,native} (só `none` em serverless); app ∈ {api,frontend,worker}; email obrigatório.
- Diretórios (spec §7): portal em `k8s/setup/backstage`, GitOps em `k8s/gitops`.
- Repo: PSS Restricted em todo manifest; sem segredo em texto claro; Python em `.venv`; Bash `#!/usr/bin/env bash` + `set -euo pipefail` + shellcheck limpo; `# shortcut:`/`// shortcut:` para atalhos; atualizar `README.md`/`AGENTS.md`.
- Gitea é MIT e não-CNCF: usar **somente** no perfil local e sinalizar no README.

## Review Focus

1. Mesmo e-mail enviado 2× → um só usuário Keycloak (renovado), duas instâncias com ids distintos (Tasks 3, 5).
2. `ttlMinutes ≠ 60` ou `compute=serverless` com `apm ≠ none` chamando a API do Scaffolder direto, sem passar pelo form → action rejeita (Task 4).
3. `CreatedAt` (`:`) e `OwnerEmail` (`@`) são inválidos como *label* → vão em *annotation*; só `Environment` é label (o Reaper filtra por ela) (Task 6).
4. Remoto GitOps indisponível ou push rejeitado (non-fast-forward por submits concorrentes) → retry com rebase, falha clara na UI, e `spoke:request` roda **antes** do grant para não deixar usuário ativo sem ambiente (Tasks 4, 5).
5. Backstage reinicia (DB `:memory:`) → Template e catálogo voltam do ConfigMap (location `file`), nada é perdido nem duplicado (Task 2).

---

## Parte A — Portal (G1, G2, G5)

### Task 1: Suíte de conformidade local (vermelha)

**Files:**
- Create: `tests/conformance/conftest.py`, `tests/conformance/test_hub_portal.py`, `tests/conformance/requirements.txt` (`pytest`, `pyyaml`)

**Interfaces:**
- Produces: `conftest.load_yaml_docs(path: str) -> list[dict]`, `conftest.REPO: Path`; fixture `hub_backstage_config -> dict` (o `app-config.local.yaml` parseado do ConfigMap).

- [ ] **Step 1:** Escrever `test_template_registered_in_hub_catalog` (algum `catalog.locations[*]` de `type: file` aponta para o `template.yaml` de `ephemeral-env`), `test_no_component_claims_production` (nenhum `Component` do catálogo do Hub com `spec.lifecycle == "production"`), `test_base_app_config_has_no_guest_provider` (`k8s/setup/backstage/app-config.yaml` sem `auth.providers.guest`).
- [ ] **Step 2:** `python3 -m venv .venv && .venv/bin/pip install -r tests/conformance/requirements.txt && .venv/bin/pytest tests/conformance -v` → os 2 primeiros FAIL (G1/G2), o 3º PASS.
- [ ] **Step 3:** Commit `test(conformance): add failing hub portal conformance suite`.

### Task 2: Config do Backstage com fonte única + perfil local

**Files:**
- Create: `scripts/render_backstage_config.py`, `k8s/setup/backstage/app-config.local.yaml`, `tests/conformance/test_backstage_render.py`
- Modify: `k8s/gitops/hub/backstage/configmap.yaml` (passa a ser **gerado**), `k8s/setup/backstage/catalog/{api,frontend,worker}.yaml` (`lifecycle: experimental`)

**Interfaces:**
- Consumes: Task 1 (`load_yaml_docs`).
- Produces: `render(repo: Path) -> str` (YAML do ConfigMap `valinor-backstage-config` com chaves `app-config.local.yaml`, `template-ephemeral-env.yaml`, `catalog-api.yaml`, `catalog-frontend.yaml`, `catalog-worker.yaml`); CLI `render_backstage_config.py [--check]` (`--check` sai ≠0 se `configmap.yaml` difere do render).

- [ ] **Step 1:** Teste `test_configmap_is_in_sync_with_sources` (`render(REPO) == configmap.yaml` lido) e `test_local_profile_is_only_place_with_guest` (guest existe só em `app-config.local.yaml`, com `auth.environment: development` e comentário `# shortcut: guest só no perfil local; Keycloak OIDC exige DNS/redirect, upgrade: ingress + realm valinor`).
- [ ] **Step 2:** Rodar → FAIL.
- [ ] **Step 3:** Implementar `render()` concatenando as fontes de `k8s/setup/backstage/`; `app-config.local.yaml` com `baseUrl: http://localhost:7007`, `catalog.locations` do tipo `file` apontando para `/config/template-ephemeral-env.yaml` e `/config/catalog-*.yaml`, `scaffolder` com `valinor.gitops.repoUrl`/`valinor.grantUrl`/`valinor.links.{argocd,grafana}` vindos de env. Marcar os 3 Components como `experimental` e remover do `configmap.yaml` os blocos estáticos antigos.
- [ ] **Step 4:** `.venv/bin/python scripts/render_backstage_config.py > k8s/gitops/hub/backstage/configmap.yaml`; `.venv/bin/pytest tests/conformance -v` → Task 1 + Task 2 PASS.
- [ ] **Step 5:** Commit `feat(portal): render hub backstage config from single source and register template`.

---

## Parte B — Acesso efêmero (G3)

### Task 3: Serviço HTTP de grant (Python)

**Files:**
- Create: `k8s/setup/backstage/actions/keycloak-grant/{keycloak_http.py,server.py,Dockerfile}`, `.../tests/test_server.py`, `.../tests/test_keycloak_http.py`
- Modify: `k8s/setup/backstage/actions/keycloak-grant/pyproject.toml`, `k8s/gitops/hub/keycloak/realm-valinor.yaml` (client `valinor-grant`, service account com `manage-users`, **sem** outros papéis)
- Create: `k8s/gitops/hub/keycloak-grant/{application.yaml,deployment.yaml,service.yaml,networkpolicy.yaml}` (PSS Restricted; só o Backstage alcança a porta 8080)

**Interfaces:**
- Consumes: `grant.grant_viewer(email, session_id, client, now) -> GrantResult`, `grant.KeycloakAdmin` (já existem).
- Produces: `keycloak_http.KeycloakHttpAdmin(base_url: str, realm: str, token_provider: Callable[[], str])` implementando `KeycloakAdmin`; `server.build_handler(client: KeycloakAdmin, clock: Callable[[], datetime]) -> type[BaseHTTPRequestHandler]`; contrato `POST /grant {"email","sessionId"}` → `200 {"username","expiresAt"}` | `400` (e-mail inválido) | `403` (`SecurityError`) | `502` (Keycloak fora). Env: `KEYCLOAK_URL`, `KEYCLOAK_GRANT_CLIENT_ID`, `KEYCLOAK_GRANT_CLIENT_SECRET` (de Secret, nunca no manifest).

- [ ] **Step 1:** Testes em `test_server.py` com `KeycloakAdmin` fake: `test_grant_returns_username_and_expires_60_min_after_clock`, `test_invalid_email_is_400`, `test_privileged_role_is_403`, `test_same_email_twice_reuses_user` (Review Focus 1, `create_user` chamado 1×), `test_keycloak_failure_is_502`. Em `test_keycloak_http.py`: monta URLs de `/admin/realms/<realm>/users?email=` e `.../groups` usando um `urlopen` injetado.
- [ ] **Step 2:** `.venv/bin/pytest k8s/setup/backstage/actions/keycloak-grant -v` → FAIL.
- [ ] **Step 3:** Implementar os 2 módulos só com `http.server`/`urllib` (sem dependências novas, `# shortcut: single-thread, upgrade: uvicorn se houver carga`).
- [ ] **Step 4:** Rodar → PASS; `kubeconform -strict` + `kyverno test k8s/gitops/hub/policies/tests` + `trivy config k8s/gitops/hub/keycloak-grant` sem HIGH/CRITICAL.
- [ ] **Step 5:** Commit `feat(identity): add keycloak grant http service for scaffolder`.

---

## Parte C — Imagem custom do Backstage e Template (G3, G4)

### Task 4: Backend Backstage com as actions `valinor:*`

**Files:**
- Create: `k8s/setup/backstage/app/` (saída de `npx @backstage/create-app --skip-install`, versionar só o necessário), `.../packages/backend/src/modules/valinor/{spokeInstance.ts,spokeRequestAction.ts,grantAction.ts,module.ts}`, testes `*.test.ts` ao lado, `k8s/setup/backstage/Dockerfile`
- Modify: `.gitignore` (`node_modules/`, `dist/` já ignorados — conferir)

**Interfaces:**
- Produces:
  - `type SpokeInput = {provider:'aws'|'gcp'|'azure'|'oci'; compute:'kubernetes'|'serverless'; apm:'none'|'datadog'|'dynatrace'|'newrelic'|'native'; app:'api'|'frontend'|'worker'; email:string}`
  - `type SpokeInstance = {id:string; provider; compute; apm; app; ownerEmail:string; createdAt:string; ttlMinutes:'60'; environment:'ephemeral-demo'}`
  - `buildInstance(input: SpokeInput, now: Date, suffix: string): SpokeInstance` — `id = "<app>-<suffix>"` (`suffix`: 8 hex); lança em e-mail inválido ou `serverless` com `apm≠none`; `createdAt = now.toISOString()` sem milissegundos.
  - `instancePath(i: SpokeInstance): string` → `k8s/gitops/spokes/instances/<compute>/<id>.json`
  - `repoUrlFor(app): string` → api `https://github.com/valinor-platform/valinor-api`, frontend `https://gitlab.com/valinor-platform/valinor-frontend`, worker `https://bitbucket.org/valinor-platform/valinor-worker`
  - Action `valinor:spoke:request` (input = `SpokeInput`; output `{id, namespace, argocdUrl, grafanaUrl, repoUrl, provisioned: boolean}`; `provisioned=false` para serverless)
  - Action `valinor:keycloak:grant` (input `{email, ttlMinutes}`; output `{username, expiresAt}`; chama `POST ${valinor.grantUrl}/grant`; rejeita `ttlMinutes !== 60`)

- [ ] **Step 1:** Testes jest: `buildInstance` (campos fixos `ttlMinutes '60'`/`environment 'ephemeral-demo'`; e-mail `a@b` rejeitado; serverless+datadog rejeitado — Review Focus 2); `repoUrlFor` das 3 apps; `grantAction` rejeita `ttlMinutes: 90` e repassa 400/403/502 como erro legível; `spokeRequestAction` com git fake: caminho `instances/serverless/…` ⇒ `provisioned:false`, push rejeitado (non-fast-forward) ⇒ 1 retry com `pull --rebase` e depois erro claro (Review Focus 4).
- [ ] **Step 2:** `cd k8s/setup/backstage/app && yarn install --immutable && yarn workspace backend test` → FAIL.
- [ ] **Step 3:** Implementar. O commit no remoto GitOps usa o `git` da imagem com URL/token de `valinor.gitops.*` (token de Secret); registrar as 2 actions via `scaffolderActionsExtensionPoint` em `module.ts`.
- [ ] **Step 4:** Rodar testes → PASS; `docker build -t valinor-backstage:local -f k8s/setup/backstage/Dockerfile k8s/setup/backstage/app`; `trivy image` sem HIGH/CRITICAL.
- [ ] **Step 5:** Commit `feat(portal): custom backstage backend with spoke request and grant actions`.

### Task 5: Reescrever o Template

**Files:**
- Modify: `k8s/setup/backstage/templates/ephemeral-env/template.yaml`, `.../tests/test_template_schema.py`
- Modify: `k8s/gitops/hub/backstage/deployment.yaml` (imagem `valinor-backstage:local`, args do perfil local, `imagePullPolicy: Never` só no overlay local)

**Interfaces:**
- Consumes: actions da Task 4.

- [ ] **Step 1:** Estender `test_template_schema.py`: `test_steps_order` (`valinor:spoke:request` **antes** de `valinor:keycloak:grant`), `test_no_publish_github_step`, `test_output_links_use_action_outputs` (links `steps['spoke'].output.{argocdUrl,grafanaUrl,repoUrl}`), `test_ttl_is_60`.
- [ ] **Step 2:** Rodar → FAIL.
- [ ] **Step 3:** Substituir os steps por `spoke` (`valinor:spoke:request`, input dos 5 parâmetros) e `grant` (`valinor:keycloak:grant`, `email`, `ttlMinutes: 60`); `output.links` a partir dos outputs; `output.text` avisando quando `provisioned == false`. Reexecutar `render_backstage_config.py`.
- [ ] **Step 4:** `.venv/bin/pytest k8s/setup/backstage tests/conformance -v` → PASS.
- [ ] **Step 5:** Commit `feat(portal): scaffolder template creates gitops spoke instance and keycloak viewer`.

---

## Parte D — GitOps e Spoke (G6, G7, G8)

### Task 6: ApplicationSet por instância, namespace efêmero com tags

**Files:**
- Modify: `k8s/gitops/spokes/applicationset.yaml`, `k8s/gitops/apps/{api,frontend}/kustomization.yaml`, `k8s/gitops/bootstrap/root-app.yaml`
- Create: `k8s/gitops/spokes/instances/kubernetes/.gitkeep`, `k8s/gitops/spokes/instances/serverless/.gitkeep`, `k8s/gitops/apps/worker/templates/redis.yaml` (gated por `redis.enabled`, default `true`), `tests/conformance/test_spokes_gitops.py`

**Interfaces:**
- Consumes: formato `SpokeInstance` (Task 4).

- [ ] **Step 1:** Testes: `test_appset_uses_git_files_generator_on_kubernetes_dir_only`; `test_namespace_metadata_labels_only_environment` (`managedNamespaceMetadata.labels` = `{Environment: ephemeral-demo}` + PSS; `OwnerEmail`/`CreatedAt`/`TTLMinutes` em `annotations`, Review Focus 3); `test_root_app_includes_only_application_manifests` (`directory.include` só `*/application.yaml`, evita dupla posse); `test_every_hub_subdir_has_application` (ou está em allowlist documentada: `policies`, `backup`); `test_cluster_appsets_select_spoke_role` (selector `valinor.io/role: spoke`, não `environment`).
- [ ] **Step 2:** Rodar → FAIL.
- [ ] **Step 3:** Substituir `valinor-spoke-apps` por AppSet com generator `git.files: instances/kubernetes/*.json`, `name: '{{id}}'`, destination `valinor-spoke-local` / namespace `ephemeral-{{id}}`, `source.path: k8s/gitops/apps/{{app}}`, `kustomize.namespace` para api/frontend (remover `namespace:` fixo se conflitar), `syncPolicy.automated` + `CreateNamespace=true` + `managedNamespaceMetadata`. Ajustar `root-app` e selectors dos outros dois AppSets.
- [ ] **Step 4:** `kubeconform -strict`, `kyverno test`, `helm lint k8s/gitops/apps/worker`, `pytest tests/conformance -v` → PASS.
- [ ] **Step 5:** Commit `feat(gitops): per-instance ephemeral namespace via git files applicationset`.

### Task 7: Remoto Git local (Gitea) e Argo sem GitHub

**Files:**
- Create: `scripts/gitops-local.sh`, `tests/conformance/test_gitops_local.py`
- Modify: `scripts/bootstrap-hub.sh`

**Interfaces:**
- Produces: `gitops-local.sh up|push|down`; remoto `http://valinor-gitea:3000/valinor/valinor.git` na rede Docker `valinor-local`; `push` publica `HEAD` reescrevendo `https://github.com/valinor-platform/valinor.git` → URL local **num commit temporário** (a working tree real não muda).

- [ ] **Step 1:** `test_push_dry_run_leaves_no_github_repo_url_under_k8s_gitops` (`gitops-local.sh push --dry-run` imprime o diff de reescrita; após aplicá-lo num tmp, `grep github.com/valinor-platform/valinor.git k8s/gitops` vazio) e `test_scripts_are_shellcheck_clean`.
- [ ] **Step 2:** Rodar → FAIL.
- [ ] **Step 3:** Implementar `gitops-local.sh`; em `bootstrap-hub.sh`: criar rede `valinor-local` e conectar Hub/Spoke/Gitea; gerar token Gitea e `Secret`s (`backstage-gitops-token`, `valinor-grant-client`) sem logar valores; **remover** `bootstrap_backstage` (Argo passa a ser dono); registrar o Spoke no Argo (`Secret argocd/valinor-spoke-local` com labels `argocd.argoproj.io/secret-type: cluster`, `valinor.io/role: spoke`, `server: https://valinor-k3s-spoke:6443`, TLS pelo kubeconfig); `docker save | docker exec -i <k3s> ctr images import -` para `valinor-backstage:local`, `valinor-keycloak-grant:local`, `reaper`, e as 3 apps; trocar o CronJob do Reaper para a imagem local via overlay local.
- [ ] **Step 4:** `shellcheck scripts/*.sh`; `pytest tests/conformance -v` → PASS.
- [ ] **Step 5:** Commit `feat(local): gitea gitops remote, spoke registration and image preload`.

---

## Parte E — Verificação ponta a ponta e docs

### Task 8: Argo CD e Grafana federados no Keycloak (spec §6.1)

**Files:**
- Modify: `k8s/gitops/hub/grafana/values.yaml`, `k8s/gitops/bootstrap/argocd-install.yaml` (`argocd-cm` `oidc.config`, `argocd-rbac-cm` `role:readonly` para `demo-viewers`), `tests/conformance/test_sso.py`

- [ ] **Step 1:** Testes: `test_grafana_generic_oauth_points_to_valinor_realm` e `test_argocd_oidc_and_default_policy_readonly` (`policy.default: role:readonly`; nenhum papel de escrita para o grupo).
- [ ] **Step 2:** Rodar → FAIL (conferir antes se já existe; se PASS, só commitar o teste).
- [ ] **Step 3:** Configurar OIDC com `clientSecret` via `Secret` referenciado (`$argocd-oidc:clientSecret`), nunca literal; `gitleaks detect --no-git` limpo.
- [ ] **Step 4:** `pytest tests/conformance -v` → PASS. Commit `feat(identity): federate argocd and grafana with keycloak readonly`.

### Task 9: Aceite E2E local e documentação

**Files:**
- Create: `scripts/verify-local.sh`
- Modify: `README.md` (seção "Acesso ao Painel": fluxo correto, perfil local, Gitea), `AGENTS.md` (convenções do perfil local, labels vs annotations), `docs/rfcs/rfc-001-valinor-platform-launch.md` (nota de mudança) — usar skills `itil-change`/`cis-hardening` ao fechar

**Interfaces:**
- Produces: `verify-local.sh` retorna 0 só se todos os checks passam; imprime um `OK/FAIL` por check.

- [ ] **Step 1:** Escrever `verify-local.sh` com os checks: (1) todas as `Application` do Hub `Synced/Healthy` (falhas conhecidas numa allowlist **explícita e comentada**; qualquer outra falha entra como bug a corrigir nesta task); (2) Backstage `/api/catalog/entities?filter=kind=template` contém `ephemeral-env` e **nenhuma** instância/`ns ephemeral-*` existe; (3) `POST /api/scaffolder/v2/tasks` com template + `email=teste@example.com`, `provider=aws`, `compute=kubernetes`, `app=api` termina `completed`; (4) namespace `ephemeral-api-*` aparece no Spoke com `Environment=ephemeral-demo` e annotations; (5) usuário Keycloak em `demo-viewers`; (6) segundo submit com o mesmo e-mail mantém 1 usuário; (7) `kubectl create job --from=cronjob/valinor-reaper` com `CreatedAt` reescrita para 61 min atrás destrói o namespace, desabilita o usuário e registra `ttl_expired` no Loki; com 60:00 não destrói.
- [ ] **Step 2:** Subir o Docker, `bash scripts/bootstrap-hub.sh`, `bash scripts/gitops-local.sh push`, `bash scripts/verify-local.sh` → registrar falhas reais e corrigi-las com teste (cada correção = commit próprio via skill `commit`).
- [ ] **Step 3:** `shellcheck scripts/*.sh`, `.venv/bin/pytest tests/conformance k8s/setup -v`, `kubeconform -strict`, `kyverno test`, `trivy config k8s/ infra/`, `gitleaks detect --no-git` → todos limpos.
- [ ] **Step 4:** Atualizar README/AGENTS/RFC; Commit `docs(local): document spec-conformant local flow and verification`.

---

## Self-review

- **Cobertura da spec:** §4 árvore de decisão → Tasks 2, 5; §3.2 Hub/Spoke e ApplicationSets → 6, 7; §6.1 acesso sem fricção → 3, 4, 5, 8; §6.2 Reaper → 6 (tags), 7 (imagem), 9 (E2E); §7 diretórios → mantidos; §3.2 Serverless e clouds reais → **declarado fora de escopo (G9)**; §5 CI → já atendido.
- **Consistência de tipos:** `SpokeInstance` (Task 4) = campos do JSON lidos por `{{id}}`/`{{app}}` (Task 6); `valinor.grantUrl` (Task 2) = destino de `grantAction` (Task 4) = `Service` da Task 3; `valinor.io/role: spoke` igual nas Tasks 6 e 7.
- **Decisões que precisam do seu OK:** (a) manter os 3 Components no catálogo como `experimental` em vez de removê-los; (b) perfil local com `guest` (Keycloak OIDC no login do Backstage fica para quando houver ingress/DNS); (c) Gitea como remoto local; (d) serverless só registra a instância localmente.
