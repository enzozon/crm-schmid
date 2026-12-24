"""Portal: documento não sai enquanto o robô usa a lista do pedido (#529)

publico_remover_documento ganha a recusa de cadastro_travar_pedido (0033 e 0069): execução
pendente ou rodando, ou ação da MetLife viva, em qualquer par do pedido. Falha com
pedido_invalido, DETAIL `remocao_indisponivel`, a mesma resposta neutra da 0104.

A trava dos pares, na mesma ordem da equipe (pedido, depois pares por id), vem antes das
checagens: quem cria ou retoma execução trava o par, então nada nasce entre a checagem e o commit.
A recusa vem antes do DELETE porque nele o gatilho da MetLife (0069) responderia "repetir".

Troca exata de trechos sobre a 0104: dono, SECURITY DEFINER, search_path e permissões não mudam,
e se a base mudou a migração falha.
"""

from sqlalchemy import text

from alembic import op

revision = "0106"
down_revision = "0097"
branch_labels = None
depends_on = None

FUNCAO = "publico_remover_documento(bytea,uuid)"
FECHADO = """\
    IF EXISTS (SELECT 1 FROM public.pedido_seguradoras s
                WHERE s.tenant_id = v_tenant AND s.pedido_id = v_pedido
                  AND s.status IN ('enviado',"""
APAGAR = "    DELETE FROM public.pedido_documentos d\n"
TROCAS = [
    (
        FECHADO,
        """\
    -- quem cria execução trava o par: ela não nasce entre as checagens e o fim da remoção
    PERFORM 1 FROM public.pedido_seguradoras
     WHERE tenant_id = v_tenant AND pedido_id = v_pedido ORDER BY id FOR UPDATE;
"""
        + FECHADO,
    ),
    (
        APAGAR,
        """\
    -- Robô com a lista em uso (mesmas condições de cadastro_travar_pedido). Só para documento
    -- que o link enxerga: os outros seguem para a recusa 'documento' abaixo.
    IF EXISTS (
        SELECT 1 FROM public.pedido_documentos v
         WHERE v.tenant_id = v_tenant AND v.pedido_id = v_pedido AND v.id = p_documento
           AND NOT (v.da_equipe AND EXISTS (SELECT 1 FROM public.pedidos_cadastro c
                WHERE c.tenant_id = v_tenant AND c.id = v_pedido AND c.origem = 'equipe')))
       AND (EXISTS (
        SELECT 1 FROM public.robo_execucoes e
          JOIN public.pedido_seguradoras s ON s.tenant_id = e.tenant_id AND s.id = e.par_id
         WHERE s.tenant_id = v_tenant AND s.pedido_id = v_pedido
           AND e.situacao IN ('pendente', 'rodando'))
       OR EXISTS (
        SELECT 1 FROM public.metlife_acoes a
          JOIN public.pedido_seguradoras s ON s.tenant_id = a.tenant_id AND s.id = a.par_id
         WHERE s.tenant_id = v_tenant AND s.pedido_id = v_pedido
           AND ((a.situacao = 'pendente' AND a.criado_em >= now() - interval '24 hours')
             OR (a.situacao = 'rodando' AND a.trava_ate >= now())))) THEN
        RAISE EXCEPTION 'pedido_invalido'
            USING ERRCODE = 'P0001', DETAIL = 'remocao_indisponivel';
    END IF;
"""
        + APAGAR,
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
            raise RuntimeError(f"{FUNCAO} mudou; revisar a migração 0106")
        corpo = corpo.replace(de, para)
    conn.exec_driver_sql(corpo.replace("%", "%%"))


def upgrade() -> None:
    _aplicar(descer=False)


def downgrade() -> None:
    _aplicar(descer=True)
