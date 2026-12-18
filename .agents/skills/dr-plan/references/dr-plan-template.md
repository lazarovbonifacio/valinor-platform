# Template de Plano de Recuperação de Desastre (Disaster Recovery - DR)

Este documento serve como referência e template padronizado para elaboração de estratégias de continuidade de negócios e planos de Disaster Recovery (DR) em conformidade com o pilar 6 da skill `devops-architect`.

---

## 1. Identificação do Sistema & Metas de Continuidade

| Parâmetro | Definição / Alvo | Observações |
| :--- | :--- | :--- |
| **Workload / Sistema** | *[Nome do workload ou subsistema]* | *[Ex: API Core de Pagamentos]* |
| **Tier de Criticidade** | Tier 1 (Crítico) / Tier 2 (Alto) / Tier 3 (Médio) | Define a prioridade na fila de restauração |
| **RPO (Recovery Point Objective)** | *[Ex: <= 15 minutos]* | Tolerância máxima de perda de dados |
| **RTO (Recovery Time Objective)** | *[Ex: <= 1 hora]* | Tempo máximo tolerável de indisponibilidade |
| **Estratégia Adotada** | Backup & Restore / Pilot Light / Warm Standby / Multi-Region Active-Active | Selecionada com base em trade-off RTO x Custo (FinOps) |
| **Região Primária** | *[Ex: AWS us-east-1 ou OCI sa-saopaulo-1]* | Região operacional padrão |
| **Região de DR** | *[Ex: AWS us-west-2 ou OCI us-ashburn-1]* | Destino de chaveamento / replicação |

---

## 2. Inventário de Estado e Estratégia de Backup

Todo dado de estado deve possuir rotina de cópia imutável e versionada:

### 2.1. Bancos de Dados & Armazenamento de Dados (RDS, OCI Database, NoSQL)
- **Mecanismo de Replicação:** *[Ex: Read Replica cross-region / PITR habilitado]*
- **Frequência de Snapshots:** *[Ex: Snapshots automáticos a cada 1 hora com retenção de 30 dias]*
- **Imutabilidade / Vault:** *[Ex: AWS Backup com Vault Lock / OCI Object Storage WORM retention]*
- **RPO Efetivo do Componente:** *[Ex: ~5 minutos]*

### 2.2. Clusters Kubernetes (Workloads, Secrets, PVCs)
- **Ferramenta de Backup:** **Velero** com plugin específico do provedor (AWS/OCI).
- **Agendamento de Backup do Velero:**
  ```yaml
  apiVersion: velero.io/v1
  kind: Schedule
  metadata:
    name: cluster-state-backup-daily
    namespace: velero
  spec:
    schedule: "0 2 * * *"
    template:
      includedNamespaces:
        - "*"
      excludedNamespaces:
        - "kube-system"
        - "velero"
      snapshotVolumes: true
      storageLocation: default-bucket-dr
  ```
- **Segurança de Secrets:** SealedSecrets, HashiCorp Vault ou AWS/OCI Secret Manager (fonte primária rastreada em GitOps ou Secret Manager com replicação cross-region).

### 2.3. Objetos Estáticos & Armazenamento Bloqueado
- **Object Storage (S3 / OCI Bucket):** Cross-Region Replication (CRR) com Versioning ativo e política de Lifecycle.

---

## 3. Procedimento Operacional de Acionamento (Runbook)

### 3.1. Declaração do Desastre & Critérios de Chaveamento
- **Quem pode autorizar:** Incidente Commander / Tech Lead / Líder de Plataforma.
- **Condições de Gatilho:** Indisponibilidade total da região primária confirmada por > 15 minutos sem perspectiva de recuperação imediata.

### 3.2. Procedimento de Failover (Passo a Passo)

```mermaid
flowchart TD
    A[Declaração de Desastre] --> B[Congelar tráfego de entrada na Região Primária]
    B --> C[Promover Banco de Dados Réplica na Região de DR]
    C --> D[Subir/Promover Workloads via ArgoCD / GitOps]
    D --> E[Executar Smoke Tests Automatizados]
    E --> F[Atualizar DNS / Anycast / CDN para apontar para DR]
    F --> G[Validar Tráfego Real e Monitorar Métricas]
```

1. **Passo 1: Bloqueio do Tráfego Primário (Split-Brain Prevention)**
   - Desviar ou desabilitar rota na CDN / CloudFront / Cloudflare / DNS (Route 53 / OCI DNS).
2. **Passo 2: Promoção da Camada de Dados**
   - Promover a réplica do banco de dados na região de DR para instância de escrita primária.
   - Atualizar referências de endpoint (ou garantir que apontamento DNS interno / CNAME resolva para a nova instância).
3. **Passo 3: Aplicação de Workloads de Aplicação (GitOps)**
   - No ArgoCD do cluster de DR (ou cluster provisionado sob demanda via OpenTofu):
     ```bash
     # Sincronização forçada dos apps essenciais
     argocd app sync core-services --prune
     argocd app sync backend-apps --prune
     ```
4. **Passo 4: Validação de Integridade (Smoke Test)**
   - Executar bateria de testes automatizados de sanidade (Healthchecks de endpoints, consultas de leitura/escrita de teste).
5. **Passo 5: Virada de Tráfego (Cutover)**
   - Alterar pesos no Route 53 / Traffic Management para 100% no cluster de DR:
     ```bash
     # Exemplo de verificação de propagação de DNS
     dig +short app.dominio.com.br @1.1.1.1
     ```

---

## 4. Procedimento de Failback (Retorno à Região Primária)

O failback nunca deve ser executado com urgência precipitada. Deve ocorrer em janela planejada de manutenção.

1. **Validação da Região Primária:** Confirmar estabilidade por no mínimo 4 horas consecutivas.
2. **Sincronização Reversa de Dados:** Iniciar replicação reversa dos dados acumulados durante a operação em DR para a região primária.
3. **Janela de Manutenção Programada:** Notificar stakeholders.
4. **Breve Janela Read-Only:** Colocar o sistema em modo leitura por 2 a 5 minutos para zerar o delta de replicação.
5. **Promoção do Banco Primário e Virada de Tráfego:** Reverter pesos de DNS e restabelecer fluxo normal.
6. **Restauração da Replicação para o DR:** Reconfigurar o nó de DR como réplica de contingência.

---

## 5. Matriz de Testes & Validação Periódica

| Tipo de Teste | Frequência | Escopo | Evidência Exigida |
| :--- | :--- | :--- | :--- |
| **Teste de Restore de Backup (Velero / DB)** | Mensal | Restauração em namespace/ambiente isolado | Log de restore com sucesso e integridade dos dados validada |
| **Simulação de Failover de Dados** | Trimestral | Promoção de réplica de banco em staging | RTO real medido e comparado ao RTO alvo |
| **GameDay / Simulação de DR Completo** | Semestral | Chaveamento completo de ambiente homologação/DR | Relatório pós-incidente e atualização deste Runbook |
