<p align="center">
  <img src="docs/assets/banner.svg" alt="CRM Schmid — Plataforma de Gestão para Assessoria de Seguros" width="100%">
</p>

<p align="center">
  <a href="https://github.com/enzozon/crm-schmid/actions/workflows/ci.yml">
    <img src="https://github.com/enzozon/crm-schmid/actions/workflows/ci.yml/badge.svg" alt="CI">
  </a>
  <img src="https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.12">
  <img src="https://img.shields.io/badge/FastAPI-API-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI">
  <img src="https://img.shields.io/badge/PostgreSQL-16%20%2B%20RLS-4169E1?style=flat-square&logo=postgresql&logoColor=white" alt="PostgreSQL 16">
  <img src="https://img.shields.io/badge/React-19%20%2B%20Vite-61DAFB?style=flat-square&logo=react&logoColor=1E2430" alt="React 19">
  <img src="https://img.shields.io/badge/Next.js-16%20Portal-000000?style=flat-square&logo=nextdotjs&logoColor=white" alt="Next.js 16">
  <img src="https://img.shields.io/badge/Playwright-1.65-2EAD33?style=flat-square&logo=playwright&logoColor=white" alt="Playwright">
</p>

<p align="center">
  <strong>Plataforma operacional multi-inquilino para assessorias de seguros.</strong><br>
  Unifica gestão de carteira, acompanhamento de produção e metas, alertas, portal público e autenticado de corretores, fluxo de credenciamento em seguradoras e robôs auditáveis com aprovação por hash.
</p>

---

## Visão geral

O **CRM Schmid** substitui fluxos dispersos em planilhas e formulários genéricos por uma plataforma única, projetada para operar com isolamento rigoroso de dados (PostgreSQL Row-Level Security), rastreabilidade append-only e automação supervisionada.

### Módulos principais

| Módulo | O que entrega |
| --- | --- |
| **Carteira e Base de Corretores** | Cadastro unificado de corretoras parceiras, contatos, sócios, dados bancários, enriquecimento cadastral (Receita Federal / SUSEP / ViaCEP) e fila de revisão LGPD. |
| **Produção, Metas e Ponto** | Importação e consolidação de produção, visão comparativa por corretora e ramo, acompanhamento de ritmo de meta e espelho/gestão de metas da equipe. |
| **Alertas Operacionais** | Monitoramento de produção e desvios com limiares configuráveis por equipe e acompanhamento de ocorrências. |
| **Cadastros em Seguradoras** | Formulário dinâmico no portal público conforme as seguradoras escolhidas, funil de análise documental, conferência por IA com revisão humana e histórico imutável por par pedido × seguradora. |
| **Portal do Corretor** | Área autenticada isolada para o papel `corretor`, com aceite versionado de termo de uso e consulta a materiais de referência. |
| **Robôs e Coletores** | Workers Playwright independentes para preparação e envio de cadastros (Excelsior, MAPFRE, Suhai e Bradesco), coleta periódica de relatórios e diagnóstico assistido por IA com HTML saneado. |

### Para quem foi construído

- **Gestores:** visão consolidada da operação, configuração de limiares e regras por seguradora, auditoria, gestão de usuários e aprovação final (via hash) dos envios automatizados.
- **Equipe Administrativa:** triagem documental, análise de divergências apontadas pela extração de documentos, disparo de preparo nos robôs e conciliação de cadastros.
- **Equipe Comercial:** acompanhamento de carteira, produção das corretoras, ritmo de metas e evolução do funil de cadastros.
- **Corretores Parceiros:** envio estruturado de solicitações de credenciamento pelo portal público e acesso autenticado dedicado ao portal do corretor.

---

## Arquitetura

### Componentes e fronteiras de rede

O sistema separa a superfície pública de ingresso da aplicação interna e dos workers de automação. O proxy reverso (Caddy) garante que o host público alcance exclusivamente os arquivos estáticos do portal e os endpoints `/api/publico/*`, mantendo a SPA interna, as rotas autenticadas e os documentos privados isolados.

```mermaid
flowchart LR
    subgraph Clientes["Camada de Acesso"]
        PortalExt["Portal Público (Next.js Static + Turnstile)"]
        SpaInt["App Interno e Portal do Corretor (React + Vite)"]
    end

    subgraph Borda["Ingresso e Proxy Reverso"]
        ProxyCaddy["Caddy (Roteamento isolado por host/prefixo)"]
    end

    subgraph Core["Núcleo da Plataforma"]
        ApiFastAPI["API FastAPI (Python 3.12 + Uvicorn)"]
        StoragePriv["Armazenamento Privado de Uploads (0700)"]
        BancoPG["PostgreSQL 16 (RLS Forçado)"]
    end

    subgraph Automacao["Workers e Coletores Desacoplados"]
        Workers["Workers Playwright (Excelsior, MAPFRE, Suhai, Bradesco)"]
        BotMapfre["Bot MAPFRE Independente (bots/mapfre)"]
        Coletor["Coletor de Relatórios e Canário (systemd timers)"]
        Backup["Backup Diário Cifrado (pg_dump + age)"]
    end

    subgraph Externos["Integrações Externas"]
        IA["API Anthropic (Extração e Diagnóstico Saneado)"]
        Consultas["Receita Federal / SUSEP / ViaCEP"]
        Seguradoras["Portais das Seguradoras"]
    end

    PortalExt -->|"/api/publico/*"| ProxyCaddy
    SpaInt -->|"/api/*"| ProxyCaddy
    ProxyCaddy --> ApiFastAPI
    ApiFastAPI --> BancoPG
    ApiFastAPI --> StoragePriv
    ApiFastAPI --> IA
    ApiFastAPI --> Consultas

    Workers -->|"Fila e Leases"| BancoPG
    Workers --> StoragePriv
    Workers --> Seguradoras
    Workers -->|"HTML saneado"| IA
    Coletor --> Seguradoras
    Coletor --> BancoPG
    BotMapfre -.->|"Contrato tipado"| Workers
    Backup --> BancoPG
```

### Fluxo do cadastro nas seguradoras

Cada solicitação enviada pelo portal gera um pedido e pares individuais (`pedido × seguradora`), com máquina de estados validada no servidor e histórico append-only. Nenhuma submissão anônima sobrescreve pedidos ativos: reenvios são sinalizados internamente para revisão e links de complemento operam com token de alta entropia via fragmento de URL (`#`).

```mermaid
flowchart TD
    Portal["1. Portal Público (Corretora seleciona seguradoras)"] --> Pedido["2. Ingestão Segura (crm_publico cria pedido e pares)"]
    Pedido --> Triagem["3. Análise Interna (Extração IA + revisão humana)"]
    Triagem -->|"pronto_para_envio"| Prepara["4. Worker Prepara (Playwright preenche sem finalizar)"]
    Prepara --> Previa["5. Prévia + Hash SHA-256 (Mascaramento por papel)"]
    Previa -->|"Aprovação vinculada ao hash (24h)"| Gestor["6. Portão do Gestor (Confirmar envio)"]
    Gestor --> Barreira["7. Barreira (Recalcula hash + grava intenção de clique)"]
    Barreira -->|"Protocolo lido"| Enviado["8. Concluído / Enviado (Evidência registrada)"]
    Barreira -->|"Sem protocolo ou queda"| Indet["envio_indeterminado (Reconciliação humana)"]
```

---

## Pipeline seguro dos robôs

Os robôs de cadastro rodam em processos worker independentes da API (via units `systemd` com trava por *lease* no PostgreSQL). O desenho impede envios acidentais ou duplicados por meio de duas barreiras: **prévia assinada por hash SHA-256** antes da aprovação do gestor e **gravação atômica de intenção de clique** antes do envio definitivo.

<p align="center">
  <img src="docs/assets/robot-pipeline.svg" alt="Pipeline seguro dos robôs de cadastro com prévia, aprovação por hash SHA-256, barreira de intenção e diagnóstico IA saneado" width="100%">
</p>

Pontos-chave de confiabilidade dos robôs e coletores:

- **Bloqueio de rede fora de produção:** `app/robos/previa.py` restringe destinos fora de produção ao loopback local e bloqueia rastreadores de terceiros durante a execução do Playwright.
- **Proteção contra sobrescrita:** antes de preparar ou finalizar, o robô verifica se a seguradora entrou em modo de atualização de cadastro já existente; em caso positivo, interrompe sem alterar dados.
- **Diagnóstico por IA supervisionado:** em falhas técnicas, `app/robos/saneador.py` remove dados pessoais do DOM antes de acionar a API da Anthropic; a sugestão de seletor CSS aparece apenas como recomendação ao gestor (nunca auto-aplicada), sujeita a teto diário controlado em banco.
- **Catálogo operacional de erros:** códigos estruturados em `app/robos/catalogo.py` distinguem falhas técnicas, inconsistências de dados e bloqueios de negócio, com orientação direta de correção.

---

## Modelo de segurança e conformidade (LGPD)

A segurança da aplicação é imposta na camada de banco de dados e validada automaticamente na inicialização da API (`lifespan` em [`backend/app/main.py`](backend/app/main.py)) e na suíte de testes de isolamento.

```mermaid
flowchart TB
    subgraph Papeis["Segregação de Papéis no PostgreSQL 16"]
        Owner["crm_owner: Exclusivo para migrações Alembic"]
        App["crm_app: API interna (sem BYPASSRLS, não é dono do schema)"]
        Auth["crm_auth: NOINHERIT, restrito a funções auth_* (SECURITY DEFINER)"]
        Pub["crm_publico: Exclusivo do portal público (funções publico_*)"]
    end

    subgraph Transacao["Isolamento por Transação (RLS)"]
        Sessao["tenant_session() executa SET LOCAL app.tenant"]
        Politica["ENABLE + FORCE ROW LEVEL SECURITY em tabelas de clientes"]
        Pool["Conexão devolvida ao pool sem contexto de inquilino"]
    end

    subgraph Protecoes["Defesa em Profundidade e LGPD"]
        CSRF["CSRF: Verificação estrita de Origin + X-Requested-With"]
        RBAC["Escopo: ROTAS_CORRETOR isola papel corretor em /portal/*"]
        MFA["2FA: TOTP cifrado com chaveiro rotacionável"]
        Logs["Logs JSON: Corte de query string + máscara de CPF/CNPJ/e-mail/segredos"]
    end

    App --> Sessao
    Sessao --> Politica
    Politica --> Pool
```

### Controles aplicados

- **Validação estrita de papéis (`backend/app/db.py`):** a engine da API recusa conexão caso o papel seja superusuário, possua `BYPASSRLS`, seja dono do schema `public` ou pertença a `crm_auth`/`crm_owner`. As migrações Alembic exigem `MIGRATION_DATABASE_URL` com papel dono e recusam `crm_app`.
- **Autenticação isolada (`crm_auth`):** hashes de senha (`Argon2id`), sessões, convites e controle de tentativas (HMAC) não são acessíveis diretamente pelo `crm_app`; toda operação passa por funções `SECURITY DEFINER` com pool dedicado.
- **Sanitização de erros e logs (`backend/app/logs.py`):** `uvicorn.access` remove query strings para impedir registro de CPF/CNPJ em parâmetros de busca, engines SQLAlchemy rodam com `hide_parameters=True`, e respostas `422` passam por filtro anti-eco para nunca devolver valores sensíveis submetidos na requisição.
- **Extração documental isolada:** documentos enviados no portal são tratados como entrada não confiável — chamadas de extração por IA executam sem ferramentas, com orçamento reservado atomicamente e saída validada por schema Pydantic antes da revisão humana.

---

## Stack tecnológica

| Camada | Tecnologias e Versões |
| --- | --- |
| **Backend & API** | Python 3.12 (`>=3.12,<3.13`), FastAPI, Uvicorn, SQLAlchemy 2.1+, Alembic, Pydantic / `pydantic-settings`, `psycopg` 3 |
| **Banco de Dados** | PostgreSQL 16, Row-Level Security (`ENABLE` + `FORCE RLS`) |
| **Segurança & Cripto** | `argon2-cffi`, `cryptography`, `pyotp` (2FA TOTP), `gitleaks` |
| **Documentos & IA** | `anthropic`, `pypdf`, `openpyxl`, `xlrd`, `rapidfuzz` |
| **Frontend Interno** | React 19, TypeScript 5.8, Vite 8, ECharts 5, `qrcode.react`, `openapi-typescript` |
| **Portal Público** | Next.js 16 (`output: "export"`), React 19, Tailwind CSS 4, Radix UI, Lucide |
| **Automação & Bots** | Playwright `1.65.3` (Chromium headless nos workers de cadastro; coletores pelo Chrome via CDP), `bots/mapfre` (Python 3.12 + `pypdf`) |
| **Tooling & Infra** | `mise`, `uv`, `pnpm`, Caddy, `systemd`, `age` (backup cifrado), `lefthook`, GitHub Actions |

---

## Estrutura do repositório

| Caminho | Responsabilidade |
| --- | --- |
| [`backend/`](backend/) | API FastAPI, regras de domínio (`app/`), migrações Alembic (`alembic/`), CLI operacional, contrato [`openapi.json`](backend/openapi.json) e suíte `pytest`. |
| [`frontend/`](frontend/) | SPA interna (React + Vite + TypeScript) para gestão operacional e área autenticada do portal do corretor (`/portal/*`). |
| [`portal/`](portal/) | Site institucional e formulário público de parceria em Next.js com exportação estática, testes Vitest e suíte E2E com Playwright + Axe. |
| [`bots/mapfre/`](bots/mapfre/) | Pacote independente do robô MAPFRE com contrato tipado (`contrato_crm.py`), simulador local de webhook e testes próprios. |
| [`deploy/`](deploy/) | Scripts, unidades `systemd`, `Caddyfile` e automação de backup cifrado para operação local e provisionamento de staging. |
| [`docs/`](docs/) | Especificações técnicas ([`docs/specs/`](docs/specs/)), documentação de API, design, portais e recursos visuais ([`docs/assets/`](docs/assets/)). |
| [`.github/workflows/`](.github/workflows/) | Pipelines de [`ci.yml`](.github/workflows/ci.yml) (obrigatório em PRs), [`deploy.yml`](.github/workflows/deploy.yml) e automação de projeto. |
| [`mise.toml`](mise.toml) / [`lefthook.yml`](lefthook.yml) | Gerenciamento de runtimes (`node`, `pnpm`, `uv`) e hooks de pre-commit (`gitleaks`, `ruff`, `mypy`, `eslint`, `tsc`). |

---

## Como rodar localmente

### Pré-requisitos

- **Runtimes:** `mise`, `uv` e `pnpm` (gerenciados conforme [`mise.toml`](mise.toml)).
- **Banco de dados:** PostgreSQL 16 com papéis segregados (`crm_owner`, `crm_app`, `crm_auth`, `crm_publico`).
- **Segredos e configuração:** nunca são versionados no repositório. Em desenvolvimento, as variáveis locais ficam em `mise.local.toml` (gerado pela ferramenta interna de banco por worktree) e em arquivo local de segredos fora do controle de versão.

### 1. Configurar hooks e banco do worktree

```bash
# Instalar hooks de pre-commit (gitleaks, ruff, mypy, eslint, tsc)
lefthook install

# Criar um banco PostgreSQL 16 próprio e apontar DATABASE_URL (papel crm_app)
# e MIGRATION_DATABASE_URL (papel crm_owner) para ele
createdb crm_schmid_dev
```

### 2. Backend (FastAPI + Alembic)

```bash
cd backend
uv sync --locked
mise exec -- uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

Para criar o primeiro usuário gestor em ambiente local ou regenerar o schema OpenAPI versionado:

```bash
mise exec -- uv run python -m app.cli criar-gestor --email <email-gestor> --nome "<nome>"
uv run python -m scripts.export_openapi
```

### 3. Frontend interno (React + Vite)

```bash
cd frontend
pnpm install --frozen-lockfile
pnpm dev
```

Quando houver mudança de contrato na API, atualize os tipos TypeScript do cliente com:

```bash
cd frontend && pnpm gen:api
```

### 4. Portal público (Next.js)

```bash
cd portal
pnpm install --frozen-lockfile
pnpm dev
```

---

## Testes, qualidade e CI

O workflow [`ci.yml`](.github/workflows/ci.yml) é executado em pull requests e detecta automaticamente quais partes do monorepo foram alteradas, além de rodar `gitleaks` em todo o histórico Git.

### Comandos de verificação por módulo

```bash
# Backend: lint, formatação, tipagem estrita e testes (inclui RLS com Postgres 16)
cd backend
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest -q -n 4 --dist loadfile

# Frontend interno: lint, typecheck e testes unitários
cd frontend
pnpm lint
pnpm typecheck
pnpm test

# Portal público: lint, typecheck, unitários, build estático e E2E (Playwright + Axe)
cd portal
pnpm lint
pnpm typecheck
pnpm test
pnpm build
pnpm e2e

# Bot MAPFRE independente
cd bots/mapfre
python3 -m ruff check .
python3 -m mypy --config-file pyproject.toml contrato_crm.py
python3 -B -m unittest discover -v

# Auditoria de segredos no diretório de trabalho
gitleaks detect --no-git --source .
```

> Os testes de banco no backend utilizam `pytest-xdist` com criação de bancos temporários por worker a partir do banco migrado e validam tanto a subida quanto o rollback completo das migrações (`upgrade head` → `downgrade base` → `upgrade head`).

---

## Fluxo de contribuição

1. **Especificação técnica:** novas funcionalidades e mudanças relevantes partem de uma spec em [`docs/specs/`](docs/specs/) seguindo o modelo [`docs/specs/_template.md`](docs/specs/_template.md) (incluindo regras de negócio, modelo de dados, permissões/RLS, LGPD e critérios de aceite).
2. **Isolamento por tarefa:** cada tarefa é desenvolvida em worktree próprio na branch `feat/<issue>-<slug>`, com banco dedicado.
3. **Validação antes do PR:** garantir que lint, typecheck, testes unitários/E2E, ida e volta das migrações Alembic e varredura do `gitleaks` passem integralmente sem dados pessoais reais em código, fixtures ou logs.
4. **Pull Request:** abrir PR referenciando a issue (`Closes #<n>`) para validação automática pelo check obrigatório `ci`.
