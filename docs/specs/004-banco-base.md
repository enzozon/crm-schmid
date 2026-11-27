# Spec 004 — Banco: migrações (Alembic), papéis e base de RLS

- **Status:** aprovada (2026-11-27)
- **Issue:** #12
- **Tamanho (/maestro):** crítica (RLS, migração de banco)
- **Autor / data:** orquestrador — 2026-11-27

## Objetivo
Criar a estrutura que toda tabela do CRM vai seguir, antes de existir tabela de negócio: migrações com Alembic, conexão do app como `crm_app`, convenção de inquilino (`tenant_id`) com RLS e testes que provam o isolamento. As regras finais de quem é inquilino (corretora, equipe) vêm da descoberta (#10); aqui só a base.

## Regras de negócio
- O app **nunca** conecta como dono do schema nem como superusuário. Migrações rodam como `crm_owner` (`MIGRATION_DATABASE_URL`); o app roda como `crm_app` (`DATABASE_URL`).
- Toda tabela com dado de cliente tem `tenant_id uuid not null`, `ENABLE` + `FORCE ROW LEVEL SECURITY` e a política padrão:
  `USING (tenant_id = current_setting('app.tenant', true)::uuid)` e o mesmo em `WITH CHECK`.
- Sem `app.tenant` definido na sessão → 0 linhas (falha fechada, nunca "vê tudo").
- O inquilino é definido por transação com `SET LOCAL app.tenant = '<uuid>'` (via `set_config(..., true)`), nunca por sessão, para não vazar entre conexões do pool.

## Modelo de dados
- `alembic/` em `backend/` com `env.py` lendo `MIGRATION_DATABASE_URL`; sem autogenerate de tabelas de negócio.
- Migração 0001: `CREATE EXTENSION IF NOT EXISTS vector`; função auxiliar `app_current_tenant()` (retorna o uuid ou NULL); `GRANT USAGE` no schema para `crm_app`; `ALTER DEFAULT PRIVILEGES` de `crm_owner` dando `SELECT/INSERT/UPDATE/DELETE` a `crm_app` nas tabelas futuras.
- Tabela de prova `rls_probe (id, tenant_id, valor)` com a política padrão — existe só para os testes de isolamento e serve de modelo copiável. (Removida quando a primeira tabela real existir.)
- `backend/app/db.py`: engine SQLAlchemy 2 (psycopg 3) com `DATABASE_URL` e um helper `tenant_session(tenant_id)` que abre transação e faz o `set_config`.

## Contrato da API
- Nenhuma rota nova. `/health` continua igual.

## Telas
- N/A.

## Casos de borda
- `app.tenant` vazio ou inválido → 0 linhas na leitura; `INSERT` falha pelo `WITH CHECK`.
- Conexão devolvida ao pool após transação com tenant A → próxima transação não herda A.
- `crm_app` tenta `CREATE TABLE`, `ALTER TABLE` ou `SET row_security = off` → erro de permissão.

## Permissões
- `crm_owner`: dono do schema e das tabelas; só usado por migrações.
- `crm_app`: só DML nas tabelas; sujeito a RLS (`FORCE`), sem `BYPASSRLS`.

## Dados pessoais envolvidos
- Nenhum. Testes usam só uuids e valores fictícios.

## Fonte de dados
- N/A.

## Critérios de aceite
- **Dado** um banco novo **quando** `alembic upgrade head`, `downgrade base` e `upgrade head` rodam como `crm_owner` **então** os três passam (local e no CI).
- **Dado** linhas de A e B em `rls_probe` **quando** `crm_app` lê sem tenant **então** recebe 0 linhas.
- **Dado** tenant A na transação **quando** `crm_app` lê **então** vê só as linhas de A; **e** inserir com `tenant_id` de B falha.
- **Dado** uma transação com A encerrada **quando** a mesma conexão do pool abre outra sem tenant **então** vê 0 linhas.
- **Dado** `crm_app` **quando** tenta `CREATE TABLE` **então** recebe erro de permissão.
- **Dado** `wt-db create crm_schmid_<id>` num worktree com `alembic.ini` **então** as migrações são aplicadas.

## Fora do escopo
- Tabelas de negócio (clientes, apólices, comissões) e o modelo final de inquilino (depende de #10).
- Autenticação e de onde vem o `tenant_id` do usuário (#13).

## Notas de implementação
- `app_current_tenant()` devolve NULL para `app.tenant` ausente, vazio ou não-uuid (captura o erro de cast), e a política usa essa função: falha fechada sem erro na leitura.
- `downgrade` da 0001 remove `rls_probe` e a função; mantém a extensão `vector` e os privilégios padrão, que também são aplicados pelo `wt-db`/CI.
- `app.db.sqlalchemy_url` converte `postgresql://` para `postgresql+psycopg://` (psycopg 3), usado pelo app, pelo Alembic e pelos testes.
- Testes (`tests/test_rls.py`) também cobrem `UPDATE` movendo linha para outro inquilino, `ALTER TABLE ... DISABLE/NO FORCE` e `SET row_security = off` como `crm_app`.
- Guardas (revisão do PR #24): `make_app_engine` (evento `connect`) recusa papel superusuário,
  com BYPASSRLS ou dono do schema `public`, e usa `hide_parameters=True`; o `alembic/env.py`
  exige `MIGRATION_DATABASE_URL` (sem fallback) e recusa `crm_app` ou papel que não seja dono
  do `public`. Testes em `backend/tests/test_db_guard.py`.
