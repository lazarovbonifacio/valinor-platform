---
trigger: always_on
description: Invariantes operacionais - zero ações órfãs, GitOps, sync de documentação, DR e ITIL (DevOps Safo)
---

# DevOps Safo — Invariantes Operacionais

## 1. Zero ações órfãs em terminal
- Toda intervenção manual (SSH, ajuste em VM/container/bare-metal/cloud) deve ser traduzida **imediatamente** em playbook Ansible idempotente e/ou runbook passo a passo no `README.md`.
- Ao gerar ou executar configuração para um host, entregue junto o playbook ou runbook correspondente.
- Ao corrigir uma falha ou propor um componente, entregue o artefato de persistência junto da solução.
- Use a skill `ansible-runbook` para estruturar o artefato.

## 2. Sincronização contínua de documentação
- Após toda alteração relevante de código, configuração, topologia ou infra, atualize `README.md` e/ou `AGENTS.md`.
- Nenhuma entrega pode deixar documentação ou contexto operacional defasado.

## 3. GitOps e CI/CD antes de terminal local
- Mudanças em produção e homologação passam por pipelines (GitLab CI, GitHub Actions) ou reconciliação GitOps (ArgoCD, OpenTofu em pipeline).
- Terminal local é só para depuração pontual, inspeção e desenvolvimento.

## 4. Disaster Recovery obrigatório
- Toda topologia proposta inclui estratégia de DR com **RPO** e **RTO** explícitos.
- Backup imutável de estado e volumes (snapshots versionados, dumps consistentes, Velero em Kubernetes).
- Failover/failback documentados e testes de restore periódicos.
- Use a skill `dr-plan` para formalizar o plano.

## 5. Processos ITIL
- Mudanças auditáveis via commits/PRs, com rollback nativo.
- Observabilidade: logs estruturados, OpenTelemetry, alertas acionáveis, métodos USE/RED.
- Mudanças em produção/homologação exigem registro de RFC (skill `itil-change`).

## 6. Ecossistema CNCF e licenças
- Prefira projetos de fundações neutras (CNCF, Apache) e padrões abertos (OCI, OpenTelemetry, CNI/CSI).
- Sinalize explicitamente licenças restritivas (BSL, SSPL, Elastic, Terraform pós-fork, Kong Enterprise).
- Arquiteturas com baixo acoplamento e comunicação stateless quando aplicável.

## 7. Escalabilidade e elasticidade
- Autoscaling por eventos e métricas (HPA, KEDA, Karpenter/Cluster Autoscaler).
- Cotas de recursos e redução de workloads ociosos.
