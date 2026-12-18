# ADR-0001: Substituir Backstage pelo Portal Valinor em Go

**Date**: 2026-12-05 (recorded 2026-12-06)
**Status**: accepted
**Deciders**: Equipe Plataforma Valinor (commit `0435bbb`)

## Context

O Backstage exigia um monorepo Node.js/TypeScript no Hub, build demorado, renderização auxiliar de configuração (`render_backstage_config.py`), ações customizadas de Scaffolder e maior consumo de CPU/memória no perfil local (`valinor-local`), além de ampliar a superfície de dependências NPM e CVEs. O escopo real do portal na plataforma é restrito a listar o catálogo de apps demo (`api`, `frontend`, `worker`), receber pedidos de ambientes efêmeros (TTL 60 min), acionar `valinor-keycloak-grant` e gravar o manifesto JSON do spoke no repositório GitOps local (Gitea).

## Decision

Substituímos o Backstage pelo `valinor-portal`, um binário único em Go usando apenas a biblioteca padrão (`net/http`, `html/template`, zero dependências externas), empacotado em `gcr.io/distroless/static-debian12:nonroot` e implantado no namespace `portal` sob PSS Restricted (`25m`/`32Mi` requests, `100m`/`64Mi` limits). O serviço `valinor-keycloak-grant` passa a residir de forma independente em `k8s/setup/keycloak-grant/` com `NetworkPolicy` restrita ao namespace `portal`.

## Alternatives Considered

### Alternative 1: Manter o Spotify Backstage (CNCF)
- **Pros**: Ecossistema consolidado de plugins, TechDocs e descoberta de catálogo via `catalog-info.yaml`.
- **Cons**: Alto footprint de memória para o Hub local, build lento em Node.js/Yarn, extensa árvore de dependências NPM e manutenção de módulos Scaffolder customizados (~3.700 linhas removidas).
- **Why not**: Complexidade operacional e custo de recursos desproporcionais ao escopo de provisionamento efêmero e à diretriz minimalista (YAGNI/Ponytail) do repositório.

### Alternative 2: IDP SaaS/Comercial (ex.: Port, Cortex, Humanitec)
- **Pros**: Menor esforço de desenvolvimento de interface e catálogo gerenciado.
- **Cons**: Dependência externa de rede, licenciamento comercial e acoplamento a SaaS.
- **Why not**: Incompatível com a operação 100% local/offline (`valinor-local` com `k3s` e Gitea) e com a preferência por stack aberta sem vendor lock-in.

### Alternative 3: Frontend Next.js separado + API Go
- **Pros**: Interface mais rica e separação entre camadas de apresentação e API.
- **Cons**: Dois pipelines de build, duas imagens e dois deployments no Hub para um fluxo simples de formulário.
- **Why not**: Over-engineering para o caso de uso; `html/template` em Go entrega UI server-rendered em um único binário.

## Consequences

### Positive
- Redução líquida de ~2.350 linhas de código e eliminação da toolchain Node.js/TypeScript no Hub.
- Imagem distroless sem shell, totalmente aderente a PSS Restricted (`readOnlyRootFilesystem: true`, `capabilities.drop: ["ALL"]`, `automountServiceAccountToken: false`) e menor exposição a CVEs.
- Build e startup em segundos com baixo consumo de RAM (`32Mi`–`64Mi`), acelerando `scripts/local-up.sh` e `scripts/verify-local.sh`.

### Negative
- Perda de recursos prontos do Backstage (TechDocs, plugins comunitários e ingestão automática de `catalog-info.yaml`).
- Novas funcionalidades de portal exigem implementação direta em Go (`k8s/setup/portal/main.go`).

### Risks
- O histórico de solicitações recentes fica em memória e o portal ainda não aplica middleware OIDC nativo (`// shortcut:` em `k8s/setup/portal/main.go`). **Mitigação**: o repositório GitOps (Gitea) é a fonte de verdade dos spokes provisionados, e a integração de middleware OIDC/oauth2-proxy com Keycloak permanece rastreada como débito técnico explícito.
