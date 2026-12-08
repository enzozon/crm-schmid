"""extração de documentos com IA (spec 017h, F3): extrações, orçamento mensal e revisão

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-08

- extracoes_documento: uma por documento; campos [{campo, valor, confianca, trecho}],
  divergências, tokens e custo. Sai junto com o documento (ON DELETE CASCADE: o expurgo da
  0022 alcança as extrações, regra 16).
- orcamento_ia: teto e reservado por tenant e mês. Só o operador (worker) toca.
- cadastro_ler_extracoes(uuid): gestor/administrativo; audita 'ler_extracao' (D4).
- cadastro_revisar_extracao(uuid): gestor/administrativo; audita 'revisar_extracao' e devolve o
  pedido.
"""

import os
from collections.abc import Sequence

from sqlalchemy import text

from alembic import op

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ACOES_0018 = (
    "'ler_bancarios', 'ler_documento', 'mudar_status', 'salvar_config', 'promover_carteira'"
)
ACOES = ACOES_0018 + ", 'ler_extracao', 'revisar_extracao'"
LER = "cadastro_ler_extracoes(uuid)"
REVISAR = "cadastro_revisar_extracao(uuid)"

TABELAS = """
CREATE TABLE extracoes_documento (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    pedido_id uuid NOT NULL,
    documento_id uuid NOT NULL UNIQUE REFERENCES pedido_documentos (id) ON DELETE CASCADE,
    situacao text NOT NULL DEFAULT 'processando'
        CHECK (situacao IN ('processando', 'concluida', 'revisao_manual', 'erro')),
    motivo text CHECK (motivo IN ('teto', 'esquema', 'recusa', 'api')),
    modelo text NOT NULL,
    campos jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(campos) = 'array'),
    divergencias jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(divergencias) = 'array'),
    tokens_entrada integer CHECK (tokens_entrada >= 0),
    tokens_saida integer CHECK (tokens_saida >= 0),
    custo_reservado numeric(12, 6) NOT NULL DEFAULT 0 CHECK (custo_reservado >= 0),
    custo numeric(12, 6) CHECK (custo >= 0),
    revisado_por uuid,
    revisado_em timestamptz,
    criado_em timestamptz NOT NULL DEFAULT now(),
    atualizado_em timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id, pedido_id) REFERENCES pedidos_cadastro (tenant_id, id),
    FOREIGN KEY (tenant_id, revisado_por) REFERENCES usuarios (tenant_id, id)
);
CREATE INDEX extracoes_documento_pedido ON extracoes_documento (tenant_id, pedido_id);

-- Regra 11: reserva atômica (UPDATE condicional) antes de cada chamada; acerto depois.
CREATE TABLE orcamento_ia (
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    mes date NOT NULL CHECK (mes = date_trunc('month', mes)::date),
    teto numeric(12, 6) NOT NULL CHECK (teto >= 0),
    reservado numeric(12, 6) NOT NULL DEFAULT 0 CHECK (reservado >= 0),
    PRIMARY KEY (tenant_id, mes)
);
"""

FUNCOES = """
CREATE FUNCTION public.cadastro_ler_extracoes(p_pedido uuid)
RETURNS TABLE (id uuid, documento_id uuid, tipo text, situacao text, motivo text,
               modelo text, campos jsonb, divergencias jsonb, revisado_por_nome text,
               revisado_em timestamptz, criado_em timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
#variable_conflict use_column
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
    v_papel public.papel_usuario := public.app_current_papel();
BEGIN
    IF v_papel IS NULL OR v_papel NOT IN ('gestor', 'administrativo') THEN
        RAISE EXCEPTION 'sem permissão para extrações' USING ERRCODE = '42501';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM public.pedidos_cadastro c
                    WHERE c.tenant_id = v_tenant AND c.id = p_pedido) THEN
        RAISE EXCEPTION 'pedido não encontrado' USING ERRCODE = 'P0002';
    END IF;
    INSERT INTO public.auditoria_cadastro (tenant_id, usuario_id, acao, pedido_id)
    VALUES (v_tenant, v_usuario, 'ler_extracao', p_pedido);
    RETURN QUERY
        SELECT e.id, e.documento_id, d.tipo, e.situacao, e.motivo, e.modelo, e.campos,
               e.divergencias, u.nome, e.revisado_em, e.criado_em
          FROM public.extracoes_documento e
          JOIN public.pedido_documentos d ON d.id = e.documento_id
          LEFT JOIN public.usuarios u ON u.tenant_id = e.tenant_id AND u.id = e.revisado_por
         WHERE e.tenant_id = v_tenant AND e.pedido_id = p_pedido
         ORDER BY e.criado_em, e.id;
END;
$$;

CREATE FUNCTION public.cadastro_revisar_extracao(p_extracao uuid)
RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
    v_papel public.papel_usuario := public.app_current_papel();
    v_pedido uuid;
BEGIN
    IF v_papel IS NULL OR v_papel NOT IN ('gestor', 'administrativo') THEN
        RAISE EXCEPTION 'sem permissão para revisar extração' USING ERRCODE = '42501';
    END IF;
    UPDATE public.extracoes_documento
       SET revisado_por = v_usuario, revisado_em = now(), atualizado_em = now()
     WHERE tenant_id = v_tenant AND id = p_extracao AND situacao <> 'processando'
    RETURNING pedido_id INTO v_pedido;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'extração não encontrada' USING ERRCODE = 'P0002';
    END IF;
    INSERT INTO public.auditoria_cadastro (tenant_id, usuario_id, acao, pedido_id)
    VALUES (v_tenant, v_usuario, 'revisar_extracao', v_pedido);
    RETURN v_pedido;
END;
$$;
"""


def _check(acoes: str) -> str:
    return (
        "ALTER TABLE auditoria_cadastro DROP CONSTRAINT auditoria_cadastro_acao_check,"
        f" ADD CONSTRAINT auditoria_cadastro_acao_check CHECK (acao IN ({acoes}))"
    )


def upgrade() -> None:
    op.execute(TABELAS)
    for tabela in ("extracoes_documento", "orcamento_ia"):
        op.execute(f"ALTER TABLE {tabela} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {tabela} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {tabela}_operador ON {tabela} TO crm_owner"
            " USING (true) WITH CHECK (true)"
        )
        # o default privileges da 0001 concede DML ao crm_app: só por função
        op.execute(f"REVOKE ALL ON {tabela} FROM crm_app")
    op.execute(_check(ACOES))
    op.execute(FUNCOES)
    for assinatura in (LER, REVISAR):
        op.execute(f"REVOKE EXECUTE ON FUNCTION public.{assinatura} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{assinatura} TO crm_app")


def downgrade() -> None:
    if (
        os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1"
        and op.get_bind()
        .execute(
            text(
                "SELECT EXISTS (SELECT 1 FROM extracoes_documento)"
                " OR EXISTS (SELECT 1 FROM auditoria_cadastro"
                " WHERE acao IN ('ler_extracao', 'revisar_extracao'))"
            )
        )
        .scalar_one()
    ):
        raise RuntimeError(
            "Downgrade da 0023 recusado: apagaria extrações e auditoria "
            "(CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para confirmar)"
        )
    for assinatura in (REVISAR, LER):
        op.execute(f"DROP FUNCTION public.{assinatura}")
    op.execute("DELETE FROM auditoria_cadastro WHERE acao IN ('ler_extracao', 'revisar_extracao')")
    op.execute(_check(ACOES_0018))
    op.execute("DROP TABLE orcamento_ia")
    op.execute("DROP TABLE extracoes_documento")
