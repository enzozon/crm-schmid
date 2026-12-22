"""Pausa segura a fila dos robôs; eventos, erros e avisos do canário levam a seguradora."""

from sqlalchemy import text

from alembic import op

revision = "0070"
down_revision = "0069"
branch_labels = None
depends_on = None

Trocas = tuple[tuple[str, str], ...]

EM_PAUSA = """
CREATE FUNCTION public.robo_em_pausa(p_tenant uuid, p_seguradora text) RETURNS boolean
LANGUAGE sql STABLE SET search_path = pg_catalog, public, pg_temp AS $$
    SELECT EXISTS (SELECT 1 FROM public.seguradora_config g
                    WHERE g.tenant_id = p_tenant AND g.seguradora = p_seguradora
                      AND g.robo_pausado_motivo IS NOT NULL)
$$;
REVOKE ALL ON FUNCTION public.robo_em_pausa(uuid, text) FROM PUBLIC;
"""

# Por último: recusa definitiva (hash, prazo, status) vence a pausa, que só faz esperar.
# robo_registrar_intencao_clique chama esta função depois do FOR SHARE em seguradora_config,
# a mesma linha que robo_pausar atualiza: pausar e clicar não se cruzam.
FINALIZAR: Trocas = (
    (
        "    RETURN NULL;\n",
        "    IF public.robo_em_pausa(p_tenant, v_seguradora) THEN\n"
        "        RETURN 'robo_pausado';\n"
        "    END IF;\n"
        "    RETURN NULL;\n",
    ),
)
EVENTOS: Trocas = (
    ("seletores_falhos text[])", "seletores_falhos text[], seguradora text)"),
    ("e.tentativas, NULL::text[]\n", "e.tentativas, NULL::text[], NULL::text\n"),
    (
        "situacao='ok',NULL,NULL,seletores_falhos\n",
        "situacao='ok',NULL,NULL,seletores_falhos,c.seguradora\n",
    ),
    (
        "situacao='concluida',NULL,b.tentativas,NULL\n",
        "situacao='concluida',NULL,b.tentativas,NULL,NULL\n",
    ),
    # o pedido de canário pela tela é sempre o da Excelsior (canario.consumir_pedido)
    (
        "'pedido_expirado',false,NULL,NULL,NULL\n",
        "'pedido_expirado',false,NULL,NULL,NULL,'excelsior'\n",
    ),
)
ERROS: Trocas = (
    ("corretora text)", "corretora text, seguradora text)"),
    (
        "SELECT robo,par_id,max(em) em FROM eventos WHERE sucesso GROUP BY robo,par_id\n",
        "SELECT robo,par_id,seguradora,max(em) em FROM eventos WHERE sucesso"
        " GROUP BY robo,par_id,seguradora\n",
    ),
    ("c.protocolo,c.razao_social\n", "c.protocolo,c.razao_social,e.seguradora\n"),
    (
        "e.par_id IS NOT DISTINCT FROM u.par_id\n",
        "e.par_id IS NOT DISTINCT FROM u.par_id"
        " AND e.seguradora IS NOT DISTINCT FROM u.seguradora\n",
    ),
)


def _trocar(assinatura: str, trocas: Trocas, descer: bool, recriar: bool = False) -> None:
    corpo = str(
        op.get_bind().scalar(
            text("SELECT pg_get_functiondef(CAST(:f AS regprocedure))"), {"f": assinatura}
        )
    )
    for antes, depois in trocas:
        de, para = (depois, antes) if descer else (antes, depois)
        if corpo.count(de) != 1:
            raise RuntimeError(f"{assinatura} mudou; revisar a migração {revision}")
        corpo = corpo.replace(de, para)
    if recriar:  # muda o tipo de retorno: CREATE OR REPLACE não basta e as permissões caem
        op.execute(f"DROP FUNCTION {assinatura}")
    op.execute(corpo)
    if recriar:
        op.execute(f"REVOKE ALL ON FUNCTION {assinatura} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {assinatura} TO crm_app")


def upgrade() -> None:
    op.execute(EM_PAUSA)
    _trocar("public.robo_motivo_finalizar(uuid,uuid,bytea)", FINALIZAR, descer=False)
    _trocar("public.robos_eventos()", EVENTOS, descer=False, recriar=True)
    _trocar("public.robos_erros(integer)", ERROS, descer=False, recriar=True)
    # feat/384 cria a mesma coluna: ao renumerar esta migração depois dela, retire o ADD e o DROP
    op.execute("ALTER TABLE robo_avisos ADD COLUMN chave text NOT NULL DEFAULT ''")


def downgrade() -> None:
    op.execute("ALTER TABLE robo_avisos DROP COLUMN chave")
    _trocar("public.robos_erros(integer)", ERROS, descer=True, recriar=True)
    _trocar("public.robos_eventos()", EVENTOS, descer=True, recriar=True)
    _trocar("public.robo_motivo_finalizar(uuid,uuid,bytea)", FINALIZAR, descer=True)
    op.execute("DROP FUNCTION public.robo_em_pausa(uuid, text)")
