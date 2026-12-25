"""Portal: documento que a Youse vai usar na retomada não sai (#522)

publico_remover_documento ganha a recusa que a 0094 deu à equipe, com a mesma condição: par em
faltam_documentos sem reconciliação e documento anexado até a aprovação da prévia. Falha com
pedido_invalido, DETAIL `remocao_indisponivel`: quem está no portal não fica sabendo o motivo.

A função vigente (0049, alterada pela 0074) é mudada por troca exata de trechos, como na 0094:
dono, SECURITY DEFINER, search_path e permissões não mudam, e se a base mudou a migração falha.
"""

from sqlalchemy import text

from alembic import op

revision = "0104"
down_revision = "0094"
branch_labels = None
depends_on = None

FUNCAO = "publico_remover_documento(bytea,uuid)"
TROCAS = [
    ("    v_tipo text;\nBEGIN\n", "    v_tipo text;\n    v_criado timestamptz;\nBEGIN\n"),
    (
        "RETURNING d.storage_chave, d.tipo INTO v_chave, v_tipo;\n",
        "RETURNING d.storage_chave, d.tipo, d.criado_em INTO v_chave, v_tipo, v_criado;\n",
    ),
    (
        "DETAIL = 'documento';\n    END IF;\n",
        """\
DETAIL = 'documento';
    END IF;
    -- Youse à espera de retomada: ela só anexa se a lista for a mesma que foi aprovada.
    -- Só depois de achar o documento, e a recusa desfaz o DELETE acima.
    IF EXISTS (
        SELECT 1 FROM public.robo_execucoes e
          JOIN public.pedido_seguradoras s ON s.tenant_id = e.tenant_id AND s.id = e.par_id
         WHERE s.tenant_id = v_tenant AND s.pedido_id = v_pedido
           AND e.situacao = 'faltam_documentos' AND e.reconciliada_em IS NULL
           AND v_criado <= coalesce(e.aprovada_em, 'infinity')) THEN
        RAISE EXCEPTION 'pedido_invalido'
            USING ERRCODE = 'P0001', DETAIL = 'remocao_indisponivel';
    END IF;
""",
    ),
]


def _aplicar(*, descer: bool) -> None:
    conn = op.get_bind()
    corpo = str(
        conn.execute(
            text("SELECT pg_get_functiondef(to_regprocedure('public.' || :f))"), {"f": FUNCAO}
        ).scalar_one()
    )
    for antes, depois in TROCAS:
        de, para = (depois, antes) if descer else (antes, depois)
        if corpo.count(de) != 1:
            raise RuntimeError(f"{FUNCAO} mudou; revisar a migração 0104")
        corpo = corpo.replace(de, para)
    conn.exec_driver_sql(corpo.replace("%", "%%"))


def upgrade() -> None:
    _aplicar(descer=False)


def downgrade() -> None:
    _aplicar(descer=True)
