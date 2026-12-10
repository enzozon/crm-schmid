# CRM Schmid — regras para agentes (Claude, Codex, agy)

## Domínio e dados
- Banco PostgreSQL 16 com RLS. O app usa `crm_app` (nunca dono, nunca superusuário); migrações usam `crm_owner` (`MIGRATION_DATABASE_URL`).
- Toda tabela com dados de cliente tem política de RLS e teste que prova o isolamento.
- Dados pessoais (LGPD): só dados fictícios em testes/fixtures; nunca logar CPF, telefone, e-mail ou documentos sem mascarar.
- Dados reais de clientes/corretoras nunca entram no repositório nem em prompts. As pastas `dados-reais/` (fora do git) e `~/dados/ops-base-dados/` (dado real da CLI da base de corretores, fora do repositório) são proibidas para agentes.

## Segredos
- Nunca leia `.env*` nem `~/.config/secrets/**`. Variáveis vêm do `mise.local.toml` (gerado pelo `wt-db`).

## Fluxo
- Uma tarefa = branch `feat/<issue>-<slug>` em worktree próprio com banco próprio (`wt-db create crm_schmid_<id>`).
- Specs em `docs/specs/NNN-nome.md` a partir de `docs/specs/_template.md`.
- Antes do PR: lint, typecheck, testes, migração para cima e para baixo, `gitleaks`.
- Commit/PR/merge automáticos; tarefas críticas esperam ok do usuário para o merge. Nunca push na `main`, nunca `--force`, nunca `--admin`.
- Tarefas delegadas ao agy chegam por `.tasks/<Tn>.md`; ao terminar, crie `.tasks/<Tn>.done` com o resumo.

## Comandos
- (a definir nas primeiras tarefas: `backend/` com uv + pytest + ruff; `frontend/` com pnpm + vitest + eslint/tsc)
