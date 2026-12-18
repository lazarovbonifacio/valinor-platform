---
name: cis-hardening
description: Auditoria de hardening CIS (Linux, Kubernetes, AWS/OCI) e Pod Security Standards Restricted antes de concluir uma entrega de infraestrutura. Use ao revisar manifests, hosts ou clusters.
---

# Gate CIS e Hardening

## Passos
1. Verifique cada manifest contra PSS Restricted (`runAsNonRoot`, `readOnlyRootFilesystem`, `drop: ["ALL"]`).
2. Percorra o [checklist CIS](./references/cis-k8s-linux-checklist.md) e marque itens atendidos, não atendidos e N/A.
3. Rode scanners de secrets e CVEs (Gitleaks, Trivy) quando disponíveis.
4. Reporte lacunas com correção sugerida; só considere a entrega pronta com o gate aprovado.
