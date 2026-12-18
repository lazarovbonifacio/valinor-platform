# AGENTS.md — Convenções e Guardrails da Plataforma Valinor

Este documento define as invariantes técnicas obrigatórias para desenvolvedores e agentes trabalhando neste repositório.

---

## 1. Convenções de Linguagem e Ambiente

- **Python 3:**
  - Sempre utilizar ambiente virtual isolado (`python3 -m venv .venv`). Nunca instalar pacotes globalmente no sistema.
  - Separar núcleo lógico puro/testável (sem I/O) dos adaptadores externos (`ports.py` / `adapters/`), com injeção de dependências e testes via `pytest`.
- **Bash:**
  - Todo script deve iniciar com `#!/usr/bin/env bash` e `set -euo pipefail`.
  - Todos os scripts devem passar sem erros no `shellcheck`.
- **Go e Apps Demo (Diretriz Ponytail):**
  - Manter código enxuto e minimalista (YAGNI), evitando frameworks desnecessários onde a biblioteca padrão resolve (ex.: `net/http` em Go no `k8s/setup/portal/`).
  - Simplificações intencionais ou débitos técnicos conhecidos devem ser anotados inline com `# shortcut: <limite>, <upgrade path>` (ou `// shortcut:` em Go).
  - As apps demo (`valinor-api`, `valinor-frontend`, `valinor-worker`) são mantidas em seus respectivos repositórios remotos com imagens publicadas no Docker Hub (`lazarovbonifacio/valinor-*:latest`) e baixadas diretamente pelo cluster `k3s` Spoke; apenas dependências locais e saídas de build (`.venv/`, `dist/`, etc.) são ignorados pelo `.gitignore`.

---

## 2. Infraestrutura como Código (OpenTofu + Terragrunt)

- **DRY & Módulos Comunitários:** Priorizar módulos comunitários consolidados (`terraform-aws-modules/vpc/aws`, `terraform-google-modules/network/google`, `Azure/vnet/azurerm`, `oracle-terraform-modules/vcn/oci`).
- **Validação e Testes:**
  - Variáveis sempre tipadas com blocos `validation` explícitos quando aplicável.
  - Todo módulo em `infra/modules/*` deve possuir testes em `tests/*.tftest.hcl` executáveis com `tofu test`.
  - Validar árvore completa com `terragrunt run --all --non-interactive validate` (usando `--backend-bootstrap` ou buckets `valinor-tofu-state-{aws,gcp,azure,oci}` pré-criados no Floci) e `trivy config infra/`.
- **Emulação Local:** Utilizar **Floci** (AWS em `floci start --persist ./infra/test/floci/persistence/aws`, porta `4566`, com `eval "$(floci env)"` para o backend S3; GCP em `floci gcp start`, porta `4588`; e clusters `k3s` locais) antes de qualquer execução em nuvem real.

---

## 3. Kubernetes & Pod Security Standards (PSS Restricted)

Todo manifest Kubernetes (Deployments, StatefulSets, Jobs, CronJobs, Pods) **deve** aderir ao perfil **PSS Restricted**:

```yaml
securityContext:
  runAsNonRoot: true
  seccompProfile:
    type: RuntimeDefault
containers:
  - name: app
    securityContext:
      allowPrivilegeEscalation: false
      readOnlyRootFilesystem: true
      capabilities:
        drop: ["ALL"]
```

- Políticas impostas via **Kyverno** em `k8s/gitops/hub/policies/` (`pss-restricted.yaml` usa `validate.foreach` em todos os `containers` e `initContainers`, exclui namespaces de sistema `kube-system`, `argocd`, `monitoring`, `velero`, `kyverno`, `trivy-system`, `valinor-system`, `keycloak` e inicia em `validationFailureAction: Audit` com `# shortcut:` antes de promover para `Enforce` após `PolicyReport` limpo) e validadas com `kyverno test`, `kubeconform -strict` e `trivy config k8s/`.
- Workloads efêmeros (`k8s/gitops/apps/{api,frontend,worker}`) e `k8s/gitops/spokes/spoke-template` devem manter `NetworkPolicy` (`default-deny` + DNS + peers explícitos), `ResourceQuota`, `LimitRange`, `automountServiceAccountToken: false`, `PodDisruptionBudget` (`minAvailable: 1`), `HorizontalPodAutoscaler` (`2..4`, CPU `70%`), `RollingUpdate` (`maxUnavailable: 0`), `topologySpreadConstraints` e `startupProbe`.
- Imagens de contêiner sem vulnerabilidades `HIGH`/`CRITICAL` não tratadas.

---

## 4. FinOps: Tags Obrigatórias e Ciclo de Vida (TTL 60 min)

Todo recurso provisionado sob demanda (Spokes K8s ou Serverless) deve receber obrigatoriamente as 4 tags abaixo:

| Chave | Formato / Valor | Regra |
| :--- | :--- | :--- |
| `OwnerEmail` | E-mail válido (contendo `@`) | Identificação do solicitante no Portal Valinor / Keycloak |
| `CreatedAt` | ISO-8601 UTC (ex.: `2026-09-06T10:00:00Z`) | Timestamp fixado no provisionamento |
| `TTLMinutes` | `"60"` (máximo permitido `60`) | Tempo máximo de vida do ambiente efêmero |
| `Environment` | `"ephemeral-demo"` | Marcador único observado pelo Reaper |

### Invariantes do FinOps Reaper

- Executa como CronJob a cada 5 minutos (`*/5 * * * *`, `concurrencyPolicy: Forbid`).
- **Nunca** toca em recursos sem `Environment: "ephemeral-demo"` (Landing Zone e Hub Cluster são protegidos).
- Expiração estrita: expira somente quando `(CurrentTime - CreatedAt) > 60 minutos` (não expira em `60:00`, expira a partir de `60:01`).
- Recursos com `CreatedAt` ausente, inválido ou sem timezone (*naive*) são reportados como inválidos e **não** destruídos às cegas.
- Ordem de encerramento: destruir infraestrutura → desabilitar usuário temporário no Keycloak (`demo-viewers`) → registrar evento `ttl_expired` no Loki. Se a destruição falhar, o usuário permanece habilitado para nova tentativa no próximo ciclo.

### Labels vs. Annotations em Namespaces Efêmeros (Kubernetes RFC 1123)

- Valores de *labels* Kubernetes aceitam apenas `[a-zA-Z0-9_.-]` (até 63 caracteres). Caracteres como `@` (`OwnerEmail`) e `:` (`CreatedAt` ISO-8601) são **inválidos em labels** e fariam a reconciliação do namespace falhar.
- Portanto, o `ApplicationSet` `valinor-spoke-apps` (`k8s/gitops/spokes/applicationset.yaml`) grava em `managedNamespaceMetadata.labels` **exclusivamente** `Environment: "{{environment}}"` (`ephemeral-demo`), `app.kubernetes.io/part-of: valinor` e os labels PSS Restricted (`pod-security.kubernetes.io/{enforce,audit,warn}: restricted`).
- `OwnerEmail`, `CreatedAt`, `TTLMinutes`, `Provider`, `Compute` e `App` devem ficar **obrigatoriamente** em `managedNamespaceMetadata.annotations`. O `KubernetesResourceProvider` do Reaper filtra por `label_selector="Environment=ephemeral-demo"` e mescla `{**labels, **annotations}` antes de validar o TTL.

---

## 5. GitOps, Segurança e Documentação Contínua

- **Zero segredos em texto claro:** Credenciais nunca são versionadas; pipelines usam OIDC federado e clusters usam External Secrets / IRSA / Workload Identity. Validar com `gitleaks` e `trivy`.
- **Zero ações órfãs:** Toda mudança em produção/homologação passa por pipeline CI/CD e reconciliação GitOps (Argo CD).
- **Isolamento por `AppProject` e `sync-wave`:** Nenhuma `Application` de workload ou `ApplicationSet` usa `project: default` (exceto `valinor-hub-root` e `valinor-projects` no bootstrap com `# shortcut:`); usar `project: hub` e `project: spokes` (`k8s/gitops/hub/projects/`). Toda `Application` do Hub declara `argocd.argoproj.io/sync-wave`: `-3` (`valinor-projects`) → `-2` (operadores/CRDs: `valinor-kyverno`, `valinor-velero`, `valinor-prometheus-stack`, `valinor-trivy-operator`) → `-1` (`valinor-policies`) → `0` (workloads, `valinor-velero-schedule`, `valinor-observability-rules` e `valinor-spokes-applicationset`).
- **Bootstrap Overlays (`k8s/gitops/bootstrap/overlays/{local,prod}`):** Base (`k8s/gitops/bootstrap/base/` + symlink `root-app.yaml`) e overlay `local` preservam `targetRevision: HEAD` (`# shortcut:` local); `overlays/prod` fixa `targetRevision` em tag semver (ex.: `v0.1.0`, nunca `HEAD`).
- **Disaster Recovery (Velero) & Observabilidade:** `valinor-velero` (wave `-2`, PSS Restricted, `deployNodeAgent: false`, sem chaves literais) + `valinor-velero-schedule` (wave `0`, backup diário de `keycloak`, `monitoring`, `argocd`, `valinor-identity`, `portal`, RPO 24h / RTO 2h); alerta `ReaperNotRunning` (`PrometheusRule/valinor-platform` em `k8s/gitops/hub/observability-rules/`).
- **Documentação viva:** Alterações em arquitetura, componentes, topologia ou convenções exigem atualização síncrona de `README.md` e/ou `AGENTS.md`.

---

## 6. Convenções do Perfil Local (`valinor-local`)

- **Portal Valinor (`valinor-portal`, Go stdlib):**
  - Código-fonte em `k8s/setup/portal/` (binário único distroless `valinor-portal:local`, PSS Restricted, porta `7007`, zero dependências externas).
  - Ao submeter um ambiente efêmero (`POST /provision` ou `POST /api/environments`), aciona `valinor-keycloak-grant` (`VALINOR_GRANT_URL`).
  - O serviço Python `valinor-keycloak-grant` reside em `k8s/setup/keycloak-grant/` e aceita tráfego apenas do namespace `portal`.
- **Seletores de Clusters Spoke e Instâncias:**
  - O cluster Spoke local registrado em `argocd/valinor-spoke-local` recebe os labels `argocd.argoproj.io/secret-type: cluster` e `valinor.io/role: spoke` (via `scripts/bootstrap-hub.sh`).
  - `ApplicationSet`s de infraestrutura do cluster (`valinor-spoke-baseline`, `valinor-spoke-trivy-operator`) selecionam `valinor.io/role: spoke`. Ambientes efêmeros por solicitação são reconciliados por `valinor-spoke-apps` usando generator `git.files` exclusivamente sobre `k8s/gitops/spokes/instances/kubernetes/*.json`.
  - `compute=serverless` grava o JSON em `k8s/gitops/spokes/instances/serverless/<id>.json` (não reconciliado localmente) e retorna `provisioned: false`; a implementação dos módulos OpenTofu reais (G9) fica fora do perfil local.
- **OIDC Local & Ciclo de Vida:**
  - Para testar login OIDC no navegador do host sem colidir com Argo CD em `127.0.0.1:8080`, utilize `127.0.0.2 valinor-keycloak.keycloak.svc` apontando para `kubectl port-forward --address 127.0.0.2 -n keycloak svc/valinor-keycloak 8080:8080` (automatizado por `scripts/local-ports.sh`).
  - **Entrypoints do ciclo de vida local:** utilize `scripts/local-up.sh` (implantação completa: `bootstrap-hub.sh`), `scripts/local-ports.sh` (exposição dos painéis em um terminal), `scripts/verify-local.sh` (aceite E2E com 7 checks) e `scripts/local-down.sh` (destruição idempotente com `--with-floci` e `--prune-images` opcionais).
