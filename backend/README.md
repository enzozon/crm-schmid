# Backend do CRM Schmid

Em `backend/`, com uv e Python 3.12:

```sh
uv sync --locked
uv run uvicorn app.main:app --reload --port 8000
```

A API publica `GET /health`, `GET /openapi.json`, `/auth/*` e `/usuarios/*` (spec 005).
A classe `Settings` lê do ambiente: `APP_ENV` (padrão `development`), `DATABASE_URL`,
`AUTH_SECRET` (HMAC do limite de tentativas), `FRONTEND_ORIGIN` (CSRF/CORS, origem exata) e
`TRUSTED_PROXY` (opcional; só com ele o `X-Forwarded-For` é lido). Nunca versione esses valores.

Para regenerar o contrato versionado, execute em `backend/`:

```sh
uv run python -m scripts.export_openapi
```

O log de acesso do Uvicorn (`uvicorn.access`) sai sem a query string: o `app.main` registra um
filtro que corta o `?…`, porque `GET /corretores?busca=` pode levar CPF/CNPJ. Proxies e
balanceadores à frente da API também não devem registrar a query.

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

## Autenticação (spec 005)

Primeiro gestor (uma única vez; a senha é pedida no terminal):

```sh
mise exec -- uv run python -m app.cli criar-gestor --email gestora@exemplo.test --nome "Gestora"
```

- Rotas protegidas usam `UsuarioAtualDep` / `exige_papel(...)` (`app/auth/deps.py`): a mesma
  transação da requisição valida a sessão, faz `set_config` de `app.tenant`, `app.usuario` e
  `app.papel` (SET LOCAL) e relê o usuário.
- `crm_app` não lê `senha_hash`, não cria usuário e não acessa `sessoes`/`convites`/
  `login_tentativas`: tudo passa pelas funções `auth_*` (SECURITY DEFINER, migração `0002`).
- Métodos não seguros exigem `Origin` igual a `FRONTEND_ORIGIN` e `X-Requested-With: crm`.
