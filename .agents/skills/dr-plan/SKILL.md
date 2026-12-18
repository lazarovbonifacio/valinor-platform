---
name: dr-plan
description: Elabora e valida planos de Disaster Recovery com RPO/RTO, backup imutável, failover/failback e testes de restore. Use ao propor topologias de infraestrutura ou revisar continuidade de negócios.
---

# Plano de Disaster Recovery

## Passos
1. Levante criticidade, RPO e RTO de cada componente (ou proponha valores objetivos).
2. Defina estratégia de backup imutável: snapshots versionados, dumps lógicos consistentes, Velero para Kubernetes.
3. Descreva procedimentos de failover e failback.
4. Defina a periodicidade e o critério de sucesso dos testes de restore.
5. Preencha o [template](./references/dr-plan-template.md) e salve no repositório do projeto.
