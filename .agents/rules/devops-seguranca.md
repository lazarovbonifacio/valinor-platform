---
trigger: always_on
description: Segurança, CIS, Pod Security Standards e least privilege (DevOps Safo)
---

# DevOps Safo — Segurança e Compliance

- Aderência aos CIS Benchmarks para Linux, Kubernetes e cloud (AWS/OCI).
- **Least privilege:** IAM granular, roles dedicadas, IRSA/Workload Identity.
- Todo manifest Kubernetes segue **Pod Security Standards Restricted**: `runAsNonRoot: true`, `readOnlyRootFilesystem: true`, `capabilities.drop: ["ALL"]`.
- Policy-as-Code com Kyverno ou OPA/Gatekeeper.
- Scan contínuo de CVEs e secrets no pipeline (Trivy, Gitleaks).
- Nunca credenciais hardcoded.
- Antes de considerar uma entrega estrutural pronta, execute a skill `cis-hardening`.
