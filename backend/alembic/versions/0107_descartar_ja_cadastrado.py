"""Descarte da marca "já cadastrado" quando ela estiver errada (#546, spec 047).

- cadastro_marcas_descartadas: quem, quando, por quê e qual marca. O descarte fica preso à execução
  (id e conclusão) ou à sondagem (hora) que gerou a marca, comparadas por igualdade: qualquer
  resultado posterior volta a bloquear. A execução e a sondagem não são alteradas.
- cadastro_pares_ja_cadastrado(): continua sendo o único lugar que decide se há marca. Ignora a
  descartada e passa a devolver a identificação das marcas ativas.
- cadastro_descartar_ja_cadastrado(par, motivo): só gestor e administrativo.
- auditoria_cadastro ganha a ação 'descartar_ja_cadastrado', com a marca em `campos`, sem o motivo.

Revision ID: 0107
Revises: 0093
"""

import os
from pathlib import Path

from sqlalchemy import text

from alembic import op, util

revision = "0107"
down_revision = "0093"
branch_labels = None
depends_on = None

_PASTA = str(Path(__file__).parent)
_ANTES = "'conferir_disparo'::text"
_DEPOIS = _ANTES + ", 'descartar_ja_cadastrado'::text"

TABELA = """
CREATE TABLE public.cadastro_marcas_descartadas (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id uuid NOT NULL REFERENCES public.inquilinos (id),
    par_id uuid NOT NULL,
    execucao_id uuid,
    execucao_em timestamptz,
    sondagem_em timestamptz,
    usuario_id uuid NOT NULL,
    motivo text NOT NULL,
    criado_em timestamptz NOT NULL DEFAULT now(),
    CHECK ((execucao_id IS NULL) = (execucao_em IS NULL)),
    CHECK (execucao_id IS NOT NULL OR sondagem_em IS NOT NULL),
    FOREIGN KEY (tenant_id, par_id) REFERENCES public.pedido_seguradoras (tenant_id, id),
    -- o expurgo das execuções (12 meses) leva junto o texto livre do motivo
    FOREIGN KEY (tenant_id, execucao_id) REFERENCES public.robo_execucoes (tenant_id, id)
        ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, usuario_id) REFERENCES public.usuarios (tenant_id, id)
);
CREATE INDEX ON public.cadastro_marcas_descartadas (tenant_id, par_id);
CREATE INDEX ON public.cadastro_marcas_descartadas (tenant_id, execucao_id);
ALTER TABLE public.cadastro_marcas_descartadas ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.cadastro_marcas_descartadas FORCE ROW LEVEL SECURITY;
CREATE POLICY operador ON public.cadastro_marcas_descartadas
    TO crm_owner USING (true) WITH CHECK (true);
REVOKE ALL ON public.cadastro_marcas_descartadas FROM PUBLIC, crm_app, crm_publico;
REVOKE ALL ON SEQUENCE public.cadastro_marcas_descartadas_id_seq FROM PUBLIC, crm_app, crm_publico;
"""

LISTAR = """
CREATE FUNCTION public.cadastro_pares_ja_cadastrado()
RETURNS TABLE (
    par_id uuid,
    pedido_id uuid,
    protocolo text,
    razao_social text,
    cnpj text,
    seguradora text,
    status public.status_pedido_seguradora,
    origem_sinal text,
    detectado_em timestamptz,
    -- identificação das marcas ativas; nulo quando a origem não marca ou foi descartada
    execucao_id uuid,
    execucao_em timestamptz,
    sondagem_em timestamptz
)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    SELECT s.id, s.pedido_id, p.protocolo, p.razao_social, s.cnpj, s.seguradora, s.status,
           CASE WHEN e.id IS NULL THEN 'sondagem' ELSE 'robo' END,
           coalesce(e.em, s.sondagem_em, s.atualizado_em) AS detectado_em,
           e.id, e.em, m.em
      FROM public.pedido_seguradoras s
      JOIN public.pedidos_cadastro p ON (p.tenant_id, p.id) = (s.tenant_id, s.pedido_id)
      LEFT JOIN LATERAL (
          SELECT u.id, u.em
            FROM (SELECT r.id, r.situacao, r.motivo, coalesce(r.concluido_em, r.criado_em) AS em
                    FROM public.robo_execucoes r
                   WHERE r.tenant_id = s.tenant_id AND r.par_id = s.id
                   ORDER BY r.criado_em DESC, r.id DESC
                   LIMIT 1) u
           WHERE (u.situacao = 'ja_cadastrado' OR u.motivo = 'ja_cadastrado')
             AND NOT EXISTS (
                 SELECT FROM public.cadastro_marcas_descartadas d
                  WHERE d.tenant_id = s.tenant_id AND d.par_id = s.id
                    AND d.execucao_id = u.id AND d.execucao_em = u.em)
      ) e ON true
      LEFT JOIN LATERAL (
          SELECT v.em
            FROM (SELECT coalesce(s.sondagem_em, '-infinity') AS em) v
           WHERE s.sondagem_resultado = 'ja_cadastrado'
             AND NOT EXISTS (
                 SELECT FROM public.cadastro_marcas_descartadas d
                  WHERE d.tenant_id = s.tenant_id AND d.par_id = s.id AND d.sondagem_em = v.em)
      ) m ON true
     WHERE s.tenant_id = public.app_current_tenant()
       AND s.status NOT IN ('concluido', 'recusado', 'cancelado')
       AND (e.id IS NOT NULL OR m.em IS NOT NULL)
       AND public.app_current_papel() IN ('gestor', 'administrativo')
     ORDER BY detectado_em DESC, s.id
$$;
REVOKE ALL ON FUNCTION public.cadastro_pares_ja_cadastrado() FROM PUBLIC, crm_publico;
GRANT EXECUTE ON FUNCTION public.cadastro_pares_ja_cadastrado() TO crm_app;
"""

DESCARTAR = """
CREATE FUNCTION public.cadastro_descartar_ja_cadastrado(p_par uuid, p_motivo text)
RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
    v_cnpj text;
    v_marca record;
BEGIN
    IF v_usuario IS NULL
       OR (public.app_current_papel() IN ('gestor', 'administrativo')) IS NOT TRUE THEN
        RAISE EXCEPTION 'sem_permissao' USING ERRCODE = '42501';
    END IF;
    -- conferido aqui, e não por CHECK: o DETAIL de um CHECK repetiria o texto livre
    IF p_motivo IS NULL OR p_motivo <> btrim(p_motivo, E' \\t\\r\\n')
       OR char_length(p_motivo) NOT BETWEEN 5 AND 300 THEN
        RAISE EXCEPTION 'motivo_invalido' USING ERRCODE = '22023';
    END IF;
    SELECT s.cnpj INTO v_cnpj FROM public.pedido_seguradoras s
     WHERE s.tenant_id = v_tenant AND s.id = p_par;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'par_nao_encontrado' USING ERRCODE = 'P0002';
    END IF;
    -- mesma ordem de cadastro_mudar_status: CNPJ antes do par
    PERFORM pg_advisory_xact_lock(
        hashtextextended(format('cadastro:%s:%s', v_tenant, v_cnpj), 0));
    PERFORM 1 FROM public.pedido_seguradoras
     WHERE tenant_id = v_tenant AND id = p_par FOR UPDATE;
    IF EXISTS (SELECT 1 FROM public.robo_execucoes
                WHERE tenant_id = v_tenant AND par_id = p_par
                  AND situacao IN ('pendente', 'rodando')) THEN
        RAISE EXCEPTION 'execucao_em_andamento' USING ERRCODE = 'P0001';
    END IF;
    SELECT * INTO v_marca FROM public.cadastro_pares_ja_cadastrado() j WHERE j.par_id = p_par;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'sem_marca_ja_cadastrado' USING ERRCODE = 'P0001';
    END IF;
    INSERT INTO public.cadastro_marcas_descartadas
        (tenant_id, par_id, execucao_id, execucao_em, sondagem_em, usuario_id, motivo)
    VALUES (v_tenant, p_par, v_marca.execucao_id, v_marca.execucao_em, v_marca.sondagem_em,
            v_usuario, p_motivo);
    INSERT INTO public.auditoria_cadastro
        (tenant_id, usuario_id, acao, pedido_id, par_id, seguradora, campos)
    VALUES (v_tenant, v_usuario, 'descartar_ja_cadastrado', v_marca.pedido_id, p_par,
            v_marca.seguradora,
            array_remove(ARRAY['execucao:' || v_marca.execucao_id,
                               'sondagem:' || (v_marca.sondagem_em AT TIME ZONE 'UTC')], NULL));
END;
$$;
REVOKE ALL ON FUNCTION public.cadastro_descartar_ja_cadastrado(uuid, text)
    FROM PUBLIC, crm_publico;
GRANT EXECUTE ON FUNCTION public.cadastro_descartar_ja_cadastrado(uuid, text) TO crm_app;
"""


def _acoes(antes: str, depois: str) -> None:
    definicao = str(
        op.get_bind().scalar(
            text("""
        SELECT pg_get_constraintdef(oid) FROM pg_constraint
         WHERE conrelid = 'public.auditoria_cadastro'::regclass
           AND conname = 'auditoria_cadastro_acao_check'
    """)
        )
    )
    if definicao.count(antes) != 1:
        raise RuntimeError("Restrição de auditoria incompatível com a revisão 0107")
    op.execute(
        "ALTER TABLE public.auditoria_cadastro DROP CONSTRAINT auditoria_cadastro_acao_check,"
        f" ADD CONSTRAINT auditoria_cadastro_acao_check {definicao.replace(antes, depois)}"
    )


def upgrade() -> None:
    _acoes(_ANTES, _DEPOIS)
    op.execute(TABELA)
    op.execute("DROP FUNCTION public.cadastro_pares_ja_cadastrado()")
    op.execute(LISTAR)
    op.execute(DESCARTAR)


def downgrade() -> None:
    com_dados = op.get_bind().scalar(
        text("""
        SELECT EXISTS (SELECT 1 FROM public.cadastro_marcas_descartadas)
            OR EXISTS (SELECT 1 FROM public.auditoria_cadastro
                        WHERE acao = 'descartar_ja_cadastrado')
    """)
    )
    if com_dados and os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1":
        raise RuntimeError(
            "Downgrade da 0107 apagaria os descartes de já cadastrado e a auditoria deles "
            "(CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para confirmar)"
        )
    op.execute("DROP FUNCTION public.cadastro_descartar_ja_cadastrado(uuid, text)")
    op.execute("DROP FUNCTION public.cadastro_pares_ja_cadastrado()")
    op.execute(util.load_python_file(_PASTA, "0077_acompanhamento_ja_cadastrado.py").DDL)
    op.execute("DROP TABLE public.cadastro_marcas_descartadas")
    op.execute("DELETE FROM public.auditoria_cadastro WHERE acao = 'descartar_ja_cadastrado'")
    _acoes(_DEPOIS, _ANTES)
