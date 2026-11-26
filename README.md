# CRM Schmid

CRM interno da Schmid. Backend **FastAPI** + **PostgreSQL 16** (com **RLS** e **pgvector**) + frontend **React**. Desenvolvido por Enzo e Lucas, com agentes de IA (Claude Code, OpenAI Codex e Antigravity) orquestrados pelo `/maestro`.

> Status: repositório recém-criado. A estrutura de `backend/` e `frontend/` nasce nas primeiras tarefas.

## Princípios

- **Multi-inquilino com RLS:** o app conecta como `crm_app` (sem superusuário, sem `BYPASSRLS`, não é dono das tabelas). Migrações rodam como `crm_owner`. O app nunca conecta como dono.
- **Dados pessoais (LGPD):** dados reais de clientes e corretoras nunca entram no repositório, em fixtures, logs, issues, PRs ou prompts. Use dados fictícios em `tests/fixtures/`.
- **Segredos:** nada de `.env` versionado. As variáveis vêm do `mise` (`mise.local.toml`), que carrega `~/.config/secrets/crm-schmid.env`.

## Ambiente de desenvolvimento (WSL2)

Pré-requisitos: [claude-config](https://github.com/enzozon/claude-config) (bootstrap do notebook) e [agentes-hub](https://github.com/enzozon/agentes-hub) (painel e orquestração).

```bash
crm-dev            # sessão tmux: claude | codex | agy | logs + janela "painel" (Alt+0)
pg-start           # Postgres local sob demanda (pg-stop ao terminar)
```

- `Alt+1..4` foca/amplia cada agente; `Alt+0` abre o painel ao vivo (uso das contas, o que cada agente roda, subagentes, worktrees).
- Banco por worktree: `wt-db create <nome>` imprime o bloco `[env]` para o `mise.local.toml` do worktree; `wt-db drop <nome>` apaga.

## Fluxo de tarefa

1. Issue no GitHub Projects.
2. No painel `claude`: `/maestro <descrição da tarefa>`. Ele classifica (pequena / média / crítica), escreve a spec em `docs/specs/`, delega ao Codex e ao agy em worktrees próprios, valida (lint, testes, gitleaks) e revisa com o Codex.
3. Commit e PR automáticos na branch `feat/<issue>-<slug>`, com `Closes #<issue>`.
4. Check `ci` + revisão do Codex no PR → merge automático (squash).
5. **Tarefas críticas** (autenticação, permissões/RLS, dados pessoais, comissão, migração de banco, integração externa) param duas vezes: aprovação da spec e ok para o merge.

## Estrutura

| Caminho | Conteúdo |
|---|---|
| `.claude/skills/maestro/` | Skill `/maestro` (fonte: agentes-hub) |
| `.claude/settings.json` | Modo de permissão do projeto (auto) e regras de `deny` |
| `docs/specs/` | Specs das tarefas (`_template.md`) |
| `AGENTS.md` / `CLAUDE.md` | Regras para os agentes |
