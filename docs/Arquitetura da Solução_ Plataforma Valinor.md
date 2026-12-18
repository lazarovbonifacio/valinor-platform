# **Especificação de Arquitetura: Plataforma Valinor**

---

**Resumo Executivo:** Este documento descreve a especificação técnica e as decisões arquiteturais para a implementação de uma plataforma de engenharia interna (Internal Developer Platform \- IDP) modular de ponta a ponta. A solução permite que clientes e avaliadores provisionem ambientes sob demanda com seleção dinâmica de nuvem, tipo de computação, observabilidade e aplicações de teste, com governança de acesso efêmero e ciclo de vida estrito de 60 minutos (FinOps).

## **1\. Visão Geral e Princípios Arquiteturais**

A arquitetura foi concebida sob o paradigma de *Platform Engineering* e *GitOps*, garantindo separação rigorosa de responsabilidades entre infraestrutura fundamental (Day 0), orquestração de plataforma (Day 1\) e cargas de trabalho efêmeras (Day 2).

**Princípios Orientadores:**

* **Open Source & Governança Neutra:** Priorização mandatória de ferramentas geridas pela Cloud Native Computing Foundation (CNCF) e Linux Foundation (ex: OpenTofu, Backstage, Argo CD, Prometheus). Quando utilizadas soluções proprietárias ou sob licenças de código aberto geridas por empresas privadas (como Grafana Labs ou HashiCorp), sua natureza jurídica e operacional é explicitamente documentada.  
* **Desacoplamento de Infraestrutura Base:** A Landing Zone é tratada como pré-requisito estático (Day 0), eliminando custos e tempos mortos de provisionamento durante o autosserviço.  
* **Autosserviço Orientado a Produto:** O usuário interage com um portal unificado (Backstage) que orquestra recursos via API e GitOps sem expor comandos complexos de terminal.  
* **FinOps Rigoroso e Efemeridade:** Todo ambiente provisionado sob demanda possui tempo de vida útil máximo (TTL) de 60 minutos, garantido por um mecanismo automatizado de destruição e revogação de acessos.

## **2\. Matriz de Componentes e Governança de Software**

A tabela a seguir consolida todas as ferramentas utilizadas no ecossistema, categorizadas pelo modelo de governança e papel na arquitetura:

| Camada | Tecnologia Selecionada | Modelo de Governança / Licença | Papel no Ecossistema   |
| :---- | :---- | :---- | :---- |
| **Portal & Autosserviço** | Backstage | CNCF (Incubating) / Apache 2.0 | Portal do desenvolvedor, catálogo de software e formulários de provisionamento (Scaffolder). |
| **Identity & Acesso** | Keycloak | CNCF (Incubating) / Apache 2.0 | Autenticação federada (OIDC) e emissão de credenciais temporárias de visualização. |
| **IaC & Landing Zone** | OpenTofu \+ Terragrunt | Linux Foundation / Gruntwork (Open Source) | Gerenciamento declarativo da fundação multinuvem e orquestração DRY de módulos. |
| **GitOps Hub** | Argo CD | CNCF (Graduated) / Apache 2.0 | Reconciliação contínua do estado dos clusters a partir dos repositórios de manifestos. |
| **Métricas & Alertas** | Prometheus Operator \+ Grafana | CNCF (Graduated) / Grafana Labs (AGPLv3) | Coleta e visualização centralizada de telemetria no cluster de gerência. |
| **Agregação de Logs** | Grafana Loki | Grafana Labs (AGPLv3) | Ingestão e consulta de logs das cargas de trabalho efêmeras. |
| **Segurança & Compliance** | Trivy Operator | Aqua Security (Open Source / Apache 2.0) | Varredura contínua de vulnerabilidades de imagens e configurações em tempo de execução. |
| **VCS & CI (App 1\)** | GitHub \+ Actions | Proprietário (Microsoft) | Repositório e pipeline de CI para a API em Go. |
| **VCS & CI (App 2\)** | GitLab \+ GitLab CI | Open Core / GitLab Inc. | Repositório e pipeline de estágios para o Frontend Next.js. |
| **VCS & CI (App 3\)** | Bitbucket \+ Pipelines | Proprietário (Atlassian) | Repositório e pipeline com contêineres de serviço para o Worker Python. |

## **3\. Topologia de Infraestrutura e Redes**

### **3.1. Fundação Multinuvem (Landing Zone \- Day 0\)**

A Landing Zone permanece pré-provisionada via Terragrunt/OpenTofu para garantir prontidão imediata com custo quase nulo quando ociosa. A estrutura contempla quatro provedores:

* **AWS:** VPC estruturada em sub-redes públicas e privadas, Internet Gateway, NAT Gateway sob demanda, State Backend em S3 com bloqueio via DynamoDB e chaves KMS dedicadas.  
* **GCP:** VPC Custom-mode, subnets por região, Cloud Router com Cloud NAT e State Backend em Cloud Storage criptografado por CMEK.  
* **Azure:** Resource Groups organizados por escopo, Virtual Network (VNet), subnets delegadas, Network Security Groups (NSGs) e Azure Storage Account com Blob Leases.  
* **OCI (Oracle Cloud):** Virtual Cloud Network (VCN), Service Gateway, NAT Gateway e State Backend em OCI Object Storage.

### **3.2. Arquitetura Hub-and-Spoke de Computação**

O ambiente é dividido em dois tipos fundamentais de clusters:

* **Hub Cluster (Cluster de Gerência):** Cluster Kubernetes de execução permanente responsável por hospedar os planos de controle centrais:  
  * Backstage (Portal Web e Scaffolder Backend).  
  * Keycloak (Provedor OIDC para controle de acesso efêmero).  
  * Argo CD (Instância central com ApplicationSets apontando para Spokes).  
  * Prometheus Stack, Loki e Grafana (Instâncias centrais de observabilidade).  
  * FinOps Reaper Worker (CronJob de monitoramento e destruição).  
* **Spoke Workloads (Cargas de Trabalho Efêmeras):**  
  * *Opção Kubernetes:* Clusters gerenciados (EKS, GKE, AKS, OKE) ou Namespaces isolados provisionados sob demanda com Trivy Operator e exportadores locais de métricas e logs direcionados ao Hub.  
  * *Opção Serverless:* Instâncias nativas de execução de contêineres gerenciados (AWS ECS Fargate, GCP Cloud Run, Azure Container Apps ou OCI Container Instances) inseridas na respectiva VPC da Landing Zone.

## **4\. Árvore de Decisão do Autosserviço**

`[ Formulário Backstage Scaffolder ]`  
  `│`  
  `├── 1. Escolha do Provedor de Nuvem`  
  `│     ├── AWS`  
  `│     ├── GCP`  
  `│     ├── Azure`  
  `│     └── OCI`  
  `│`  
  `├── 2. Camada de Computação`  
  `│     ├── Kubernetes Gerenciado (EKS / GKE / AKS / OKE)`  
  `│     │     ├── Padrão: Argo CD + Prometheus + Loki + Trivy (no Hub)`  
  `│     │     └── Opcionais: APM Externo (Datadog, Dynatrace, New Relic) ou Nativo da Nuvem`  
  `│     │`  
  `│     └── Serverless (ECS Fargate / Cloud Run / Container Apps / OCI Instances)`  
  `│           └── Métricas e Logs gerenciados via runtime da Nuvem / OpenTelemetry`  
  `│`  
  `├── 3. Seleção da Aplicação de Demonstração`  
  `│     ├── REST API em Go (Hospedada no GitHub)`  
  `│     ├── Frontend Next.js (Hospedado no GitLab)`  
  `│     └── Background Worker Python (Hospedado no Bitbucket)`  
  `│`  
  `└── 4. Identificação do Solicitante`  
        `└── Endereço de e-mail corporativo (Gera usuário temporário no Keycloak)`


## **5\. Estratégia de CI/CD Multissistema e GitOps**

Cada uma das 3 aplicações de exemplo reside propositadamente em um provedor de Git diferente, demonstrando proficiência transversal em CI/CD:

### **5.1. Aplicação 1: REST API (Go) \- GitHub**

* **Pipeline:** GitHub Actions (.github/workflows/ci.yaml).  
* **Destaques Técnicos:** Cache nativo de módulos Go, linter com golangci-lint, análise de vulnerabilidades de dependências e imagem via trivy-action, e autenticação na nuvem através de OIDC nativo (sem chaves estáticas).  
* **Entrega:** Dispara commit de atualização de versão no repositório central de manifestos GitOps.

### **5.2. Aplicação 2: Frontend (Next.js) \- GitLab**

* **Pipeline:** GitLab CI (.gitlab-ci.yml).  
* **Destaques Técnicos:** Estrutura em estágios explícitos (lint, test, build, security), retenção de artefatos de build, varredura estática e push da imagem para o GitLab Container Registry utilizando autenticação temporária por JWT OIDC.  
* **Entrega:** Utiliza webhook e deploy key restrita para notificar o repositório GitOps.

### **5.3. Aplicação 3: Background Worker (Python) \- Bitbucket**

* **Pipeline:** Bitbucket Pipelines (bitbucket-pipelines.yml).  
* **Destaques Técnicos:** Uso de Service Containers (Redis temporário) para validação de testes de integração, scan de código com Trivy Pipe oficial e publicação de imagem via OIDC Role Assumption.  
* **Entrega:** Atualiza os values de Helm no repositório de gerência.

## **6\. Gestão de Identidade, Acesso e FinOps (TTL de 60 Minutos)**

### **6.1. Concessão de Acesso Sem Fricção**

1. O visitante submete o formulário informando seu e-mail.  
2. O Scaffolder do Backstage invoca a API REST do Keycloak e cria um usuário temporário no grupo demo-viewers com validade restrita.  
3. O Backstage renderiza na tela de sucesso os links diretos para o Argo CD e Grafana com autenticação federada (perfil estritamente *Read-Only*) e os links públicos dos repositórios no GitHub, GitLab e Bitbucket.

### **6.2. Rotina de Destruição Automatizada (Reaper)**

Para assegurar conformidade com os requisitos de FinOps e evitar despesas com recursos ociosos, todo elemento provisionado recebe tags compulsórias:

`OwnerEmail: "avaliador@empresa.com"`  
`CreatedAt: "2026-09-06T10:00:00Z"`  
`TTLMinutes: "60"`  
`Environment: "ephemeral-demo"`


**Mecanismo de Execução do Reaper:**

* Um CronJob em Python executa a cada 5 minutos no cluster Hub.  
* O script varre as APIs dos provedores de nuvem e a API do Kubernetes em busca de recursos com a tag Environment: ephemeral-demo.  
* Se (CurrentTime \- CreatedAt) \> 60 minutos:  
  1. Aciona a destruição controlada da infraestrutura efêmera e namespaces associados.  
  2. Invoca a API do Keycloak e desativa a conta do usuário solicitante.  
  3. Registra o log de auditoria no Loki indicando encerramento da sessão por expiração de TTL.

## **7\. Estrutura Recomendada de diretórios**

* infra/live: Código Terragrunt/OpenTofu para criação permanente das redes, políticas IAM e cluster Hub nas 4 nuvens.  
* k8s/gitops: Configurações do Argo CD (ApplicationSets, charts de observabilidade e definições de Spoke).  
* k8s/setup/backstage: Código-fonte do portal, catálogo unificado de serviços, TechDocs e templates do Scaffolder.  
* apps/api/src (golang): Documentação apontando pra repo + todo o código necessário (não versionado)
* apps/frontend/src (nextjs): Documentação apontando pra repo + todo o código necessário (não versionado)
* apps/worker/src (python): Documentação apontando pra repo + todo o código necessário (não versionado)

## **8\. Próximos Passos de Execução**

Com o escopo fechado, o projeto pode ser dividido em 3 fases de implementação:

* Fase 1 (Fundação): Módulos OpenTofu via Terragrunt para a Landing Zone base e setup do Cluster Hub com as ferramentas CNCF.  
* Fase 2 (Aplicações & CI): Pipelines das 3 aplicações convergindo na geração de imagens e manifests GitOps.  
* Fase 3 (Portal & Governança): Interface no Backstage, integração do Scaffolder com o Keycloak e o script de FinOps (TTL Reaper).