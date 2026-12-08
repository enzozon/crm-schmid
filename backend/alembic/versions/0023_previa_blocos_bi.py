"""Agrupa a prévia do BI por ocorrência de corretora."""

from pathlib import Path

from alembic import op, util

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None

_M15 = util.load_python_file(str(Path(__file__).parent), "0015_vinculos_bi_pa.py")
_LINHA = "pc.linha_origem"
_BLOCO = "coalesce(pc.linha_origem_corretor, pc.linha_origem)"
_LINHA_BI = f"CASE WHEN v_imp.fonte = 'bi_xlsx' THEN {_BLOCO} ELSE {_LINHA} END"


def _previa_anterior() -> str:
    previa: str = _M15._previa_original()
    candidatos: str = _M15._CANDIDATOS_PREVIA
    inicio = previa.index("    FOR v_linha, v_chave, v_repetida IN")
    fim = previa.index("        SELECT v.corretor_id INTO", inicio)
    return (
        (previa[:inicio] + candidatos + previa[fim:])
        .replace("    v_depara uuid;", "    v_depara uuid;\n    v_automatico_pa boolean;")
        .replace(
            "SELECT v.corretor_id INTO v_depara",
            "SELECT v.corretor_id, v.automatico_pa INTO v_depara, v_automatico_pa",
        )
        .replace(
            "        IF v_repetida THEN\n",
            """        IF v_imp.fonte = 'bi_xlsx' AND cardinality(v_cands) > 1
           AND (v_repetida OR v_automatico_pa) THEN
            v_motivo := 'ambiguo';
        ELSIF v_repetida AND (v_imp.fonte <> 'bi_xlsx'
              OR (v_depara IS NULL AND cardinality(v_cands) = 0)) THEN
""",
        )
    )


def _publicar_anterior() -> str:
    publicar: str = _M15._PUBLICAR
    return (
        publicar.replace(
            "    v_imp public.importacoes_producao;",
            "    v_imp public.importacoes_producao;\n    v_vinculo_pa record;",
        )
        .replace(
            "                   criado_em = now();",
            "                   criado_em = now(), automatico_pa = false;",
        )
        .replace("    RETURN v_atual;", _M15._APRENDER + "    RETURN v_atual;")
    )


def upgrade() -> None:
    op.execute(
        _previa_anterior()
        .replace("    v_linha integer;", "    v_linha integer;\n    v_bloco integer;")
        .replace("FOR v_linha, v_chave", "FOR v_linha, v_bloco, v_chave")
        .replace(
            "SELECT pc.linha_origem, min(pc.chave_origem)",
            f"SELECT min(pc.linha_origem) AS linha_origem, {_LINHA_BI} AS bloco,"
            " min(pc.chave_origem)",
        )
        .replace(
            "AND o.linha_origem <> pc.linha_origem",
            f"AND ({_LINHA_BI.replace('pc.', 'o.')}) <> ({_LINHA_BI})",
        )
        .replace("GROUP BY pc.linha_origem", f"GROUP BY {_LINHA_BI}")
        .replace("SELECT l.linha_origem, l.chave", "SELECT l.linha_origem, l.bloco, l.chave")
        .replace("AND pc.linha_origem = v_linha;", f"AND ({_LINHA_BI}) = v_bloco;")
    )
    # A linha física também identifica o bloco em prévias emitidas antes desta revisão.
    op.execute(
        _publicar_anterior()
        .replace("    v_linha integer;", "    v_linha integer;\n    v_bloco integer;")
        .replace(
            "        UPDATE public.producao_corretor pc SET corretor_id = v_corretor",
            f"""        SELECT {_LINHA_BI}, pc.chave_origem INTO v_bloco, v_chave
          FROM public.producao_corretor pc
         WHERE pc.tenant_id = v_tenant AND pc.importacao_id = p_importacao
           AND pc.linha_origem = v_linha
         ORDER BY pc.chave_origem LIMIT 1;
        UPDATE public.producao_corretor pc SET corretor_id = v_corretor""",
        )
        .replace("AND pc.linha_origem = v_linha;", f"AND ({_LINHA_BI}) = v_bloco;")
        .replace(
            """        SELECT min(pc.chave_origem) INTO v_chave FROM public.producao_corretor pc
         WHERE pc.importacao_id = p_importacao AND pc.linha_origem = v_linha;
""",
            "",
        )
        .replace("count(DISTINCT pc.linha_origem)", f"count(DISTINCT {_LINHA_BI})")
    )


def downgrade() -> None:
    op.execute(_previa_anterior())
    op.execute(_publicar_anterior())
