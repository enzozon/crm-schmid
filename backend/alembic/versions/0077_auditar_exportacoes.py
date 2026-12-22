"""Exportar a base de corretores e a produção deixa registro: quem, com que filtro, quantas linhas

Revision ID: 0077
Revises: 0076
Create Date: 2026-12-22

- exportacao_auditar(alvo, filtros, linhas): base em auditoria_revisao, produção em
  auditoria_producao, ambas com a ação 'exportar'. O texto da busca
  nunca chega aqui (app.exportacoes manda só se houve busca).
- auditoria_revisao: fila_id e tipo passam a ser nulos só na exportação, que não tem item de fila.
"""

import os

from sqlalchemy import text

from alembic import op

revision = "0077"
down_revision = "0076"
branch_labels = None
depends_on = None

FUNCAO = "public.exportacao_auditar(text, jsonb, integer)"
REVISAO = ("decidir", "desfazer", "lote", "expirar")
PRODUCAO = (
    "publicar",
    "forcar",
    "descartar",
    "vincular",
    "revincular",
    "ler_parcelas",
    "anonimizar",
)

DDL = """
CREATE FUNCTION public.exportacao_auditar(p_alvo text, p_filtros jsonb, p_linhas integer)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_detalhe jsonb := jsonb_build_object('alvo', p_alvo, 'filtros', p_filtros,
                                          'linhas', p_linhas);
BEGIN
    IF (public.app_current_papel() IN ('gestor', 'administrativo', 'comercial')) IS NOT TRUE THEN
        RAISE EXCEPTION 'sem permissão para exportar' USING ERRCODE = '42501';
    END IF;
    IF p_alvo = 'base' THEN
        INSERT INTO public.auditoria_revisao (tenant_id, usuario_id, acao, detalhe)
        VALUES (public.app_current_tenant(), public.app_current_usuario(), 'exportar', v_detalhe);
    ELSIF p_alvo IN ('corretoras', 'comparativo', 'regioes') THEN
        INSERT INTO public.auditoria_producao (tenant_id, usuario_id, acao, detalhe)
        VALUES (public.app_current_tenant(), public.app_current_usuario(), 'exportar', v_detalhe);
    ELSE
        RAISE EXCEPTION 'exportação desconhecida' USING ERRCODE = 'CR422';
    END IF;
END;
$$
"""


def _acoes(tabela: str, acoes: tuple[str, ...]) -> None:
    lista = ", ".join(f"'{a}'" for a in acoes)
    op.execute(
        f"ALTER TABLE {tabela} DROP CONSTRAINT {tabela}_acao_check,"
        f" ADD CONSTRAINT {tabela}_acao_check CHECK (acao IN ({lista}))"
    )


def upgrade() -> None:
    _acoes("auditoria_producao", (*PRODUCAO, "exportar"))
    _acoes("auditoria_revisao", (*REVISAO, "exportar"))
    op.execute(
        "ALTER TABLE auditoria_revisao ADD COLUMN detalhe jsonb,"
        " ALTER COLUMN fila_id DROP NOT NULL, ALTER COLUMN tipo DROP NOT NULL,"
        " ADD CONSTRAINT auditoria_revisao_exportar_check CHECK (CASE WHEN acao = 'exportar'"
        " THEN usuario_id IS NOT NULL AND detalhe IS NOT NULL"
        " ELSE fila_id IS NOT NULL AND tipo IS NOT NULL END)"
    )
    op.execute(DDL)
    op.execute(f"REVOKE ALL ON FUNCTION {FUNCAO} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {FUNCAO} TO crm_app")


def downgrade() -> None:
    com_dados = op.get_bind().scalar(
        text(
            "SELECT EXISTS (SELECT 1 FROM auditoria_revisao WHERE acao = 'exportar')"
            " OR EXISTS (SELECT 1 FROM auditoria_producao WHERE acao = 'exportar')"
        )
    )
    if com_dados and os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1":
        raise RuntimeError(
            "Downgrade da 0077 recusado: apagaria o registro de quem exportou "
            "(CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para confirmar)"
        )
    op.execute(f"DROP FUNCTION {FUNCAO}")
    for tabela in ("auditoria_revisao", "auditoria_producao"):
        op.execute(f"DELETE FROM {tabela} WHERE acao = 'exportar'")
    op.execute(
        "ALTER TABLE auditoria_revisao DROP CONSTRAINT auditoria_revisao_exportar_check,"
        " DROP COLUMN detalhe,"
        " ALTER COLUMN fila_id SET NOT NULL, ALTER COLUMN tipo SET NOT NULL"
    )
    _acoes("auditoria_revisao", REVISAO)
    _acoes("auditoria_producao", PRODUCAO)
