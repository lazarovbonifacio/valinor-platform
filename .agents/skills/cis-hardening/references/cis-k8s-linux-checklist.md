# Checklist de Conformidade CIS Benchmarks & Hardening

Este checklist deve ser consultado e validado em qualquer entrega de infraestrutura, manifests Kubernetes, imagens de container ou configuração de sistemas operacionais (Pilar 2).

---

## 1. Kubernetes Workloads (Pod Security Standards - PSS)

Todo manifest (`Deployment`, `StatefulSet`, `DaemonSet`, `Job`) deve aderir ao perfil **Restricted** (ou no mínimo **Baseline** com justificativa técnica formal).

### Checklist de Manifests:
- [ ] **`runAsNonRoot: true`**: Container não executa como UID 0 (root).
- [ ] **`runAsUser` / `runAsGroup`**: UID e GID explicitamente definidos e > 10000.
- [ ] **`allowPrivilegeEscalation: false`**: Bloqueia escalada de privilégios (`setuid`/`setgid`).
- [ ] **`readOnlyRootFilesystem: true`**: Sistema de arquivos raiz é somente leitura (usar `emptyDir` para `/tmp` se necessário).
- [ ] **`capabilities.drop: ["ALL"]`**: Todas as capabilities do kernel descartadas. Adicionar apenas o estritamente necessário (ex: `NET_BIND_SERVICE`).
- [ ] **`resources.limits` e `resources.requests`**: CPU e memória obrigatoriamente declarados (evita starvation do nó).
- [ ] **`automountServiceAccountToken: false`**: Desabilitado a menos que o Pod precise se comunicar explicitamente com a API do Kubernetes.
- [ ] **`seccompProfile.type: RuntimeDefault`**: Aplicado no `securityContext` do Pod.

### Exemplo de Bloco de Segurança Padrão:
```yaml
securityContext:
  runAsNonRoot: true
  runAsUser: 10001
  runAsGroup: 10001
  seccompProfile:
    type: RuntimeDefault
containers:
  - name: app
    image: repo/app:1.0.0
    securityContext:
      allowPrivilegeEscalation: false
      readOnlyRootFilesystem: true
      capabilities:
        drop:
          - ALL
    resources:
      requests:
        cpu: "100m"
        memory: "128Mi"
      limits:
        cpu: "500m"
        memory: "256Mi"
```

---

## 2. Rede & Tráfego (Zero Trust no Cluster)

- [ ] **Default Deny NetworkPolicy:** Todo namespace de aplicação deve conter uma `NetworkPolicy` de bloqueio padrão de entrada e saída.
- [ ] **Liberação Granular:** Apenas rotas explicitamente necessárias de `ingress` e `egress` liberadas por seletor de labels e portas.
- [ ] **mTLS Ativo:** Caso haja Service Mesh (Istio / Linkerd), tráfego entre pods com criptografia mTLS estrita (`STRICT`).

---

## 3. Identidade & Acesso (IAM & Least Privilege)

- [ ] **Workload Identity / IRSA:** Workloads em cloud não utilizam Access Keys estáticas; utilizam Service Accounts vinculadas a IAM Roles (AWS IRSA / EKS Pod Identity ou OCI Workload Identity).
- [ ] **RBAC K8s Mínimo:** Nenhuma Role ou ClusterRole com wildcard (`*`). Permissões restritas aos verbos e recursos necessários.
- [ ] **Sem `cluster-admin` para aplicações:** Bloqueio total de bindings globais para service accounts de workloads comuns.

---

## 4. Hardening de Sistema Operacional (Linux Hosts / VMs)

Para servidores bare-metal ou instâncias EC2 / OCI Compute:

- [ ] **Acesso SSH:**
  - `PermitRootLogin no`
  - `PasswordAuthentication no`
  - Autenticação exclusivamente via chave pública moderna (ed25519) ou Session Manager / Cloud Bastion.
- [ ] **Firewall Local:** `ufw` ou `firewalld` ativo com política padrão de drop (`default deny incoming`).
- [ ] **Kernel Hardening (`/etc/sysctl.d/99-security.conf`):**
  - `net.ipv4.conf.all.rp_filter = 1` (Prevenção de IP spoofing)
  - `net.ipv4.conf.all.accept_redirects = 0` (Ignorar ICMP redirects)
  - `fs.protected_hardlinks = 1`
  - `fs.protected_symlinks = 1`
- [ ] **Auditoria e Logs:** `auditd` instalado e ativo com regras CIS monitorando `/etc/passwd`, `/etc/shadow` e `/var/log`.

---

## 5. Pipeline CI/CD & Supply Chain Security

- [ ] **Scan de Secrets:** `gitleaks` ou `trufflehog` executado no pré-commit ou etapa inicial de CI.
- [ ] **Scan de Vulnerabilidades de Imagem:** `trivy` ou `grype` bloqueando builds com CVEs de severidade `CRITICAL` ou `HIGH`.
- [ ] **Imagens Base Seguras:** Uso de imagens Distroless (`gcr.io/distroless/*`) ou Alpine/Chainguard mínimas, sem shells ou gerenciadores de pacotes em produção.
