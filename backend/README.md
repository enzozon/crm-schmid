# Backend do CRM Schmid

Em `backend/`, com uv e Python 3.12:

```sh
uv sync --locked
uv run uvicorn app.main:app --reload --port 8000
```

A API publica `GET /health` e `GET /openapi.json`. A classe `Settings` lê
`APP_ENV` (padrão `development`) e `DATABASE_URL` (opcional) do ambiente.

Para regenerar o contrato versionado, execute em `backend/`:

```sh
uv run python -m scripts.export_openapi
```

## Banco e migrações

O app conecta como `crm_app` (`DATABASE_URL`, sujeito a RLS); as migrações rodam como
`crm_owner`. O `alembic/env.py` exige `MIGRATION_DATABASE_URL` (sem fallback) e recusa
`crm_app` ou papel que não seja dono do schema `public`. A engine do app recusa papel
superusuário, com BYPASSRLS ou dono do schema `public`.

```sh
mise exec -- uv run alembic upgrade head
mise exec -- uv run pytest -q   # testes de RLS precisam do banco migrado
```

Worktree novo: o `wt-db` procura `alembic.ini` no diretório atual, então crie o banco de
dentro de `backend/` (ele já exporta as URLs de `crm_owner` para a migração):

```sh
cd backend && wt-db create crm_schmid_<id>
# ou, da raiz do worktree:
WT_DB_MIGRATE="cd backend && uv run alembic upgrade head" wt-db create crm_schmid_<id>
```

Toda tabela com dado de cliente segue o modelo de `rls_probe` (migração `0001`):
`tenant_id uuid not null`, `ENABLE` + `FORCE ROW LEVEL SECURITY` e a política
`tenant_id = app_current_tenant()` em `USING` e `WITH CHECK`. No código, abra a transação
com `app.db.tenant_session(tenant_id)`, que faz `set_config('app.tenant', ..., true)`
(vale só na transação; a conexão volta ao pool sem inquilino).
