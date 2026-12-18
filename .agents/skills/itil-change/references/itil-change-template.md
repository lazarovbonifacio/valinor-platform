# Template de Habilitação de Mudanças (ITIL Change Enablement / RFC)

Utilize este modelo na descrição de Pull Requests de infraestrutura, issues de manutenção ou documentos RFC (Request for Change) para garantir compliance com o Pilar 7 da skill.

---

## [RFC-{{ ID }}] Resumo Executivo da Mudança

| Campo | Detalhe |
| :--- | :--- |
| **Tipo de Mudança** | Padrão (Pré-aprovada) / Normal (Requer CAB/Review) / Emergencial |
| **Sistemas Impactados** | *[Ex: Cluster EKS de Produção, RDS PostgreSQL, Ingress Controller]* |
| **Janela Proposta** | Data / Hora UTC (Indicar se há previsão de downtime) |
| **Responsável / Autor** | *[Nome / Squad / Contato]* |
| **Risco Técnico** | Baixo / Médio / Alto / Crítico |

---

## 1. Justificativa & Objetivo de Negócio
- **Qual problema esta mudança resolve?**
  *[Ex: Atualização do Ingress Controller NGINX para corrigir vulnerabilidade CVE-XXXX e habilitar suporte a gRPC.]*
- **O que acontece se a mudança NÃO for realizada?**
  *[Ex: Exposição a vulnerabilidade crítica ou bloqueio no roadmap do produto.]*

---

## 2. Escopo Técnico da Mudança (GitOps / IaC)
- **Repositórios e Branches:**
  - `gitops-infra/production/apps/ingress/`
- **Artefatos / Manifests Alterados:**
  - Helm Chart version bump: `4.7.1` -> `4.8.0`
  - Novos limites de recursos no `values.yaml`

---

## 3. Plano de Testes & Evidências de Pré-Produção
- [ ] Mudança testada em ambiente de Staging / Dev com sucesso.
- [ ] Testes de carga / regressão executados sem degradação de latência.
- [ ] Scan de segurança (Trivy / CIS) sem novas vulnerabilidades introduzidas.
- **Link para evidência/dashboard:** *[URL do Grafana ou log de CI]*

---

## 4. Plano de Rollback Imediato (Critério de Falha)
Em caso de falha durante a execução ou se os critérios de aceite forem violados nos primeiros 10 minutos pós-deploy:

1. **Gatilho de Rollback:**
   - Taxa de erro HTTP 5xx > 1% por 3 minutos consecutivos.
   - Latência p99 > 500ms.
2. **Procedimento de Reversão:**
   ```bash
   # Reversão via GitOps (preferencial)
   git revert HEAD -m "Rollback emergencial RFC-{{ ID }}"
   git push origin main
   
   # Ou rollback forçado no ArgoCD caso o pipeline falhe
   argocd app rollback ingress-controller <ID-DO-DEPLOY-ANTERIOR>
   ```
3. **Tempo estimado de reversão (RTO de Rollback):** `< 3 minutos`.

---

## 5. Critérios de Conclusão & Pós-Deploy
- [ ] Métricas de tráfego normais no Grafana (RED Method: Taxa de requisição, Erros e Duração).
- [ ] Pods em estado `Running` com 0 restarts anômalos.
- [ ] Documentação do repositório (`README.md` e `AGENTS.md`) sincronizada com o novo estado.
