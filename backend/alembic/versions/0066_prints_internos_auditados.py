"""Prints dos robôs para todos os papéis internos, com registro de quem abriu (#370, spec 031).

- cadastro_ler_prints e a leitura de robo_rodadas aceitam o papel comercial; corretor continua fora.
- cadastro_ver_print / robo_ver_print_rodada: conferem papel, tenant e print e gravam em
  auditoria_cadastro (print_de = execução ou rodada; print_n = número do print). A API só entrega
  a imagem depois do registro.
- robo_rodadas.prints passa de 5 para 21: os prints da prévia também vão ao histórico.

Downgrade: recusa se houver registro de print aberto (apagaria a trilha); as rodadas com mais de 5
prints ficam só com os 5 primeiros na lista.
"""

import os
from pathlib import Path

from sqlalchemy import text

from alembic import op, util

revision = "0066"
down_revision = "0065"
branch_labels = None
depends_on = None

_pasta = str(Path(__file__).parent)
_m53 = util.load_python_file(_pasta, "0053_socios_dados_cadastro.py")
_m61 = util.load_python_file(_pasta, "0061_robos_v4.py")
_m65 = util.load_python_file(_pasta, "0065_prints_bloqueio_erro.py")

ACOES_0061 = _m61._ACOES + ", 'robo_pausar','robo_retomar','pedido_gerar_link'"
ACOES = ACOES_0061 + ", 'ver_print_previa','ver_print_rodada'"
INTERNO = "(public.app_current_papel() IN ('gestor', 'administrativo', 'comercial')) IS NOT TRUE"
_SO_GESTOR = "public.app_current_papel() IS DISTINCT FROM 'gestor'"
assert _m65.DEPOIS.count(_SO_GESTOR) == 1
LER_PRINTS = _m65.DEPOIS.replace(_SO_GESTOR, INTERNO)

FUNCOES = ("cadastro_ver_print(uuid, integer)", "robo_ver_print_rodada(text, uuid, integer)")
DDL = f"""
CREATE FUNCTION public.cadastro_ver_print(p_execucao uuid, p_n integer) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    -- papel, tenant e validade: cadastro_ler_prints
    INSERT INTO public.auditoria_cadastro
        (tenant_id, usuario_id, acao, pedido_id, par_id, seguradora, print_de, print_n)
    SELECT e.tenant_id, public.app_current_usuario(), 'ver_print_previa', s.pedido_id, s.id,
           s.seguradora, e.id, p_n
      FROM public.robo_execucoes e
      JOIN public.pedido_seguradoras s ON (s.tenant_id, s.id) = (e.tenant_id, e.par_id)
     WHERE e.tenant_id = public.app_current_tenant() AND e.id = p_execucao
       AND p_n BETWEEN 1 AND cardinality(public.cadastro_ler_prints(p_execucao));
    RETURN FOUND;
END;
$$;

CREATE FUNCTION public.robo_ver_print_rodada(p_robo text, p_rodada uuid, p_n integer)
RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF {INTERNO} THEN
        RAISE EXCEPTION 'sem permissão para prints' USING ERRCODE = '42501';
    END IF;
    INSERT INTO public.auditoria_cadastro
        (tenant_id, usuario_id, acao, pedido_id, seguradora, print_de, print_n)
    SELECT r.tenant_id, public.app_current_usuario(), 'ver_print_rodada',
           (r.detalhe ->> 'pedido_id')::uuid, r.robo, r.id, p_n
      FROM public.robo_rodadas r
     WHERE r.tenant_id = public.app_current_tenant() AND r.id = p_rodada AND r.robo = p_robo
       AND r.terminada_em > now() - interval '30 days'
       AND p_n BETWEEN 1 AND cardinality(r.prints);
    RETURN FOUND;
END;
$$;
"""


def _politica(papeis: str) -> str:
    return (
        "ALTER POLICY rodadas_leitura ON robo_rodadas"
        " USING ((tenant_id IS NULL OR tenant_id = (SELECT app_current_tenant()))"
        f" AND (SELECT app_current_papel()) IN ({papeis}))"
    )


def _limite(maximo: int, numero: str) -> str:
    return (
        "ALTER TABLE robo_rodadas DROP CONSTRAINT robo_rodadas_prints_check,"
        f" ADD CONSTRAINT robo_rodadas_prints_check CHECK (cardinality(prints) <= {maximo}"
        f" AND array_to_string(prints, ',') ~ '^({numero}\\.png(,{numero}\\.png)*)?$')"
    )


def upgrade() -> None:
    op.execute(
        "ALTER TABLE auditoria_cadastro ADD COLUMN print_de uuid, ADD COLUMN print_n smallint"
    )
    op.execute(_m53.check_auditoria(ACOES))
    op.execute(LER_PRINTS)
    op.execute(_politica("'gestor','administrativo','comercial'"))
    op.execute(_limite(21, "([1-9]|1[0-9]|2[01])"))
    op.execute(DDL)
    for assinatura in FUNCOES:
        op.execute(f"REVOKE ALL ON FUNCTION public.{assinatura} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{assinatura} TO crm_app")


def downgrade() -> None:
    lidos = "acao IN ('ver_print_previa', 'ver_print_rodada')"
    com_dados = op.get_bind().scalar(
        text(f"SELECT EXISTS (SELECT 1 FROM auditoria_cadastro WHERE {lidos})")
    )
    if com_dados and os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1":
        raise RuntimeError(
            "Downgrade da 0066 recusado: apagaria o registro de quem abriu os prints "
            "(CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para confirmar)"
        )
    for assinatura in FUNCOES:
        op.execute(f"DROP FUNCTION public.{assinatura}")
    op.execute("UPDATE robo_rodadas SET prints = prints[1:5] WHERE cardinality(prints) > 5")
    op.execute(_limite(5, "[1-5]"))
    op.execute(_politica("'gestor','administrativo'"))
    op.execute(_m65.DEPOIS)
    op.execute(f"DELETE FROM auditoria_cadastro WHERE {lidos}")
    op.execute(_m53.check_auditoria(ACOES_0061))
    op.execute("ALTER TABLE auditoria_cadastro DROP COLUMN print_de, DROP COLUMN print_n")
