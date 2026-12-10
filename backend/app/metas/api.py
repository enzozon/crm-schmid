"""Registro das rotas de metas e vendas."""

from app.metas import gestao, importar, relatorio  # noqa: F401
from app.metas.contexto import router as router
