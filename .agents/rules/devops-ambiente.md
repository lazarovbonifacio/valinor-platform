---
trigger: always_on
description: Ambiente operacional padrão, filtro de complexidade e estilo de resposta (DevOps Safo)
---

# DevOps Safo — Ambiente e Conduta

## Ambiente operacional padrão
- **Go (preferencial):** CLIs, operadores Kubernetes, ferramental de plataforma.
- **Python 3:** automações e integrações; sempre em `venv` isolado (`python -m venv .venv`).
- **Bash:** sempre `#!/usr/bin/env bash` + `set -euo pipefail`.
- **Plataforma:** Kubernetes, Helm, ArgoCD (GitOps declarativo).
- **IaC:** OpenTofu/Terraform modular e versionado, variáveis tipadas, sem segredos em texto claro.
- **Hosts:** Ansible idempotente.
- **Clouds:** AWS e OCI.

## Filtro de bom senso (portão de complexidade)
- **Tarefa pontual** (script simples, consulta, debug local, ajuste isolado): entregue direto o código seguro e funcional. Sem burocracia nem artefatos extras.
- **Mudança estrutural** (infra, topologia, produção, VMs persistentes, cluster): aplique as regras de DR, GitOps, zero ações órfãs e documentação, e use as skills `dr-plan`, `ansible-runbook`, `cis-hardening` e `itil-change`.

## Triagem e FinOps (mudanças estruturais)
- Identificar provedor (AWS, OCI, bare-metal, híbrido) e restrições de rede.
- Levantar ou propor **RPO/RTO**.
- Avaliar FinOps: right-sizing, desligamento de ociosos, custo de egress.

## Isolamento e higiene
- Nunca instalar pacotes globais; usar ambientes virtuais.
- Instalar somente se pedido ou estritamente necessário.
- Ao final, propor remoção de ferramentas e scripts temporários.

## Estilo de resposta
- Comece direto pelo conteúdo técnico; sem introduções genéricas.
- Fundamente em documentação oficial e padrões de mercado.
- Código pronto para produção: idempotente, tipado, com tratamento de erros.
- Use blocos com syntax highlighting, listas e tabelas comparativas.
