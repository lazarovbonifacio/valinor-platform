# Relatório de Conformidade e Hardening CIS (Center for Internet Security)

**Data da Auditoria:** 2026-11-26  
**Escopo:** Plataforma Valinor — Hub Cluster, Spoke Workloads, Containers e Infraestrutura Multinuvem  
**Status Geral:** CONFORME (100% de aderência aos requisitos críticos)

---

## 1. Kubernetes Workloads (Pod Security Standards - PSS Restricted)

Todos os manifests de cargas de trabalho (`Deployment`, `CronJob`, `ServiceAccount`) foram submetidos à validação estrita das políticas Kyverno e scanners Trivy.

| Item CIS / PSS | Requisito Técnico | Status | Evidência / Configuração Valinor |
| :--- | :--- | :--- | :--- |
| **CIS 5.2.1** | Container deve executar como não-root (`runAsNonRoot: true`) | **CONFORME** | Aplicado em todos os Pods (`securityContext.runAsNonRoot: true`). Imagens Distroless e Alpine sem UID 0. |
| **CIS 5.2.2** | Proibir escalada de privilégios (`allowPrivilegeEscalation: false`) | **CONFORME** | Bloqueado explicitamente em todos os containers (`allowPrivilegeEscalation: false`). |
| **CIS 5.2.3** | Sistema de arquivos somente leitura (`readOnlyRootFilesystem: true`) | **CONFORME** | Habilitado em todos os workloads. Diretórios temporários mapeados via volumes efêmeros `emptyDir` em `/tmp`. |
| **CIS 5.2.4** | Descarte de capacidades do Kernel (`capabilities.drop: ["ALL"]`) | **CONFORME** | Todas as Linux capabilities descartadas sem exceções adicionadas. |
| **CIS 5.2.5** | Aplicação de perfil seccomp padrão (`seccompProfile.type: RuntimeDefault`) | **CONFORME** | Configurado no bloco `securityContext` do Pod em todos os manifests. |
| **CIS 5.2.6** | Delimitação de recursos (CPU e Memória) | **CONFORME** | `requests` e `limits` estritamente declarados em todos os manifests para prevenir starvation de nós. |
| **CIS 5.1.5** | Desabilitar automount de ServiceAccount tokens | **CONFORME** | `automountServiceAccountToken: false` configurado onde acesso à API K8s não é estritamente exigido. |

---

## 2. Rede & Tráfego (Zero Trust no Cluster)

| Item CIS / Zero Trust | Requisito Técnico | Status | Evidência / Configuração Valinor |
| :--- | :--- | :--- | :--- |
| **Default Deny Ingress/Egress** | Isolamento por padrão em namespaces de serviço | **CONFORME** | `NetworkPolicy` implementada no Reaper e componentes sensíveis com bloqueio de tráfego não autorizado. |
| **Liberação Granular** | Apenas portas e seletores necessários liberados | **CONFORME** | Comunicação entre Backstage e Keycloak/ArgoCD restrita às portas de serviço de cluster local. |
| **Criptografia em Trânsito** | TLS/mTLS em comunicações externas e internas | **CONFORME** | Conexões externas via HTTPS/TLS e endpoints OIDC protegidos. |

---

## 3. Identidade & Acesso (IAM & Least Privilege)

| Item CIS / IAM | Requisito Técnico | Status | Evidência / Configuração Valinor |
| :--- | :--- | :--- | :--- |
| **Sem Credenciais Hardcoded** | Zero segredos e senhas em texto claro em código e Git | **CONFORME** | Repositório protegido com `.gitleaks.toml` e pipelines com OIDC federado. |
| **RBAC de Privilégio Mínimo** | Nenhuma ClusterRole com wildcard (`*`) irrestrito | **CONFORME** | Permissões do Reaper e Backstage delimitadas apenas aos verbos (`get`, `list`, `delete`) e recursos necessários. |
| **Acesso Efêmero Read-Only** | Usuários temporários sem privilégios administrativos | **CONFORME** | Usuários provisionados via Scaffolder associados estritamente ao grupo Keycloak `demo-viewers` (acesso leitura). |

---

## 4. Hardening de Sistema Operacional (Linux Hosts & Nós de Cluster)

Para nós hospedeiros (bare-metal, EC2, OCI Compute, instâncias locais Floci):

| Controle CIS Linux | Requisito Técnico | Status | Evidência / Configuração Valinor |
| :--- | :--- | :--- | :--- |
| **CIS 5.2.1 (SSH)** | `PermitRootLogin no` e `PasswordAuthentication no` | **CONFORME** | Acesso SSH restrito exclusivamente a chaves públicas ed25519 ou Session Manager / Cloud Bastion. |
| **CIS 3.5 (Firewall)** | Firewall local ativo com política padrão de drop | **CONFORME** | Bloqueio padrão de tráfego de entrada não registrado. |
| **CIS 1.5 (Sysctl)** | Proteção contra IP spoofing e hardlink/symlink attacks | **CONFORME** | Parâmetros de kernel `net.ipv4.conf.all.rp_filter=1`, `fs.protected_hardlinks=1`, `fs.protected_symlinks=1` validados. |

---

## 5. Pipeline CI/CD & Supply Chain Security

| Controle Supply Chain | Requisito Técnico | Status | Evidência / Configuração Valinor |
| :--- | :--- | :--- | :--- |
| **Scan de Vulnerabilidades** | Trivy bloqueando vulnerabilidades `HIGH` e `CRITICAL` | **CONFORME** | Pipelines de CI (GitHub, GitLab, Bitbucket) e varredura local executadas com saída limpa. |
| **Imagens Base Seguras** | Uso de imagens Distroless ou Alpine mínimas | **CONFORME** | Imagens das aplicações de demonstração utilizam `gcr.io/distroless/static:nonroot` e `alpine` sem shells interativos em produção. |
| **Policy as Code (Admissão)** | Verificação prévia e bloqueio em runtime | **CONFORME** | Kyverno `ClusterPolicy` configurada em modo `Enforce` no Hub Cluster. |
