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
