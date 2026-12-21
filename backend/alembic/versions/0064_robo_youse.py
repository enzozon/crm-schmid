"""Spec 038 / #355: robô de cadastro da Youse (preparar, finalizar, anexar).

- Youse em seguradora_tem_robo e em robo_batimentos, robo_avisos e robo_rodadas.
- Pergunta de relacionamento (0063) sem resposta: o par Youse fica em "Falta dado" (código
  'relacionamento').
- Situação nova 'faltam_documentos': o cadastro existe na Youse (id em provedor_rascunho_id) e
  algum documento não subiu. Disparar de novo devolve a MESMA execução à fila, que só anexa; o
  par segue pronto_para_envio e robo_confirmar_envio continua recusando um segundo cadastro.
  Enquanto isso o status não muda à mão: a saída é anexar o que falta ou reconciliar.
- Documentos exigidos da Youse: só cartão CNPJ, comprovante SUSEP e contrato social. O que valia
  antes fica em seguradora_config_0064 (só o dono lê) e volta na descida.
- Sem o serviço batendo, o preparo da Youse é recusado (robo_parado), como na Zurich.

As funções são alteradas por troca exata de trechos sobre a definição vigente: se a base mudou, a
migração falha em vez de desfazer o trabalho de outra. O envio real da Youse fica desligado.
"""

import os

from sqlalchemy import Connection, text

from alembic import op

revision = "0064"
down_revision = "0063"
branch_labels = None
depends_on = None

TABELAS_ROBO = (
    "robo_batimentos",
    "robo_avisos",
    "robo_rodadas",
)  # robo_rodadas_resumo não tem CHECK

# (função, [(antes, depois)])
TROCAS: list[tuple[str, list[tuple[str, str]]]] = [
    (
        "robo_alterar_ativacao(text,boolean)",
        [
            (
                "    IF p_ativo IS NULL THEN",
                """    IF p_seguradora = 'youse' AND p_ativo THEN
        RAISE EXCEPTION 'homologacao_youse_pendente' USING ERRCODE = 'P0001';
    END IF;
    IF p_ativo IS NULL THEN""",
            )
        ],
    ),
    (
        "seguradora_tem_robo(text)",
        [("'bradesco', 'zurich')", "'bradesco', 'zurich', 'youse')")],
    ),
    (
        "cadastro_disparar_robo(uuid)",
        [
            (
                "    INSERT INTO public.robo_execucoes (tenant_id, par_id, pedido_por)\n"
                "    VALUES (v_tenant, p_par, v_usuario)\n"
                "    RETURNING id INTO v_id;\n",
                """    -- spec 038: o cadastro já existe na Youse; a mesma execução volta e só anexa
    UPDATE public.robo_execucoes
       SET situacao = 'pendente', motivo = NULL, concluido_em = NULL
     WHERE tenant_id = v_tenant AND par_id = p_par AND situacao = 'faltam_documentos'
       AND reconciliada_em IS NULL
    RETURNING id INTO v_id;
    IF v_id IS NULL THEN
        INSERT INTO public.robo_execucoes (tenant_id, par_id, pedido_por)
        VALUES (v_tenant, p_par, v_usuario)
        RETURNING id INTO v_id;
    END IF;
""",
            )
        ],
    ),
    (  # também é o que o recuperador de lease chama, de qualquer robô
        "robo_marcar_indeterminado(uuid,text)",
        [
            (
                "    UPDATE public.robo_execucoes\n"
                "       SET situacao = 'envio_indeterminado', motivo = p_motivo,",
                """    -- spec 038: com o id guardado, o cadastro existe; faltam documentos
    IF v_exec.provedor_rascunho_id IS NOT NULL AND EXISTS (
        SELECT 1 FROM public.pedido_seguradoras
         WHERE tenant_id = v_exec.tenant_id AND id = v_exec.par_id AND seguradora = 'youse')
    THEN
        UPDATE public.robo_execucoes
           SET situacao = 'faltam_documentos', motivo = p_motivo, trava_dono = NULL,
               trava_ate = NULL, concluido_em = now()
         WHERE id = p_execucao;
        INSERT INTO public.pedido_historico (tenant_id, par_id, de, para, origem, observacao)
        SELECT tenant_id, id, status, status, 'robo',
               'cadastro criado na Youse; faltam documentos'
          FROM public.pedido_seguradoras
         WHERE tenant_id = v_exec.tenant_id AND id = v_exec.par_id;
        RETURN;
    END IF;
    UPDATE public.robo_execucoes
       SET situacao = 'envio_indeterminado', motivo = p_motivo,""",
            )
        ],
    ),
    (
        "cadastro_mudar_status(uuid,status_pedido_seguradora,text,text,text)",
        [
            (
                "    IF NOT v_ok THEN\n",
                """    -- spec 038: o cadastro existe na Youse; conclui o robô ou a reconciliação
    IF v_seguradora = 'youse' AND EXISTS (
        SELECT 1 FROM public.robo_execucoes e
         WHERE e.tenant_id = v_tenant AND e.par_id = p_par AND e.reconciliada_em IS NULL
           AND (e.situacao = 'faltam_documentos'
                OR (e.situacao IN ('pendente', 'rodando') AND e.provedor_rascunho_id IS NOT NULL)))
    THEN
        v_ok := false;
    END IF;
    IF NOT v_ok THEN
""",
            )
        ],
    ),
    (
        "cadastro_reconciliar_envio(uuid,status_pedido_seguradora,text,text)",
        [
            (
                "        RAISE EXCEPTION 'execução em andamento' USING ERRCODE = '22023';\n"
                "    END IF;\n",
                """        RAISE EXCEPTION 'execução em andamento' USING ERRCODE = '22023';
    END IF;
    -- spec 038: cadastro que já existe na Youse nunca volta como "não enviado"
    v_criado := EXISTS (SELECT 1 FROM public.robo_execucoes
                         WHERE tenant_id = v_tenant AND par_id = p_par
                           AND situacao = 'faltam_documentos' AND reconciliada_em IS NULL);
    IF v_criado AND p_para = 'pronto_para_envio' THEN
        RAISE EXCEPTION 'transição inválida' USING ERRCODE = '22023';
    END IF;
""",
            ),
            ("    v_pendentes integer;\n", "    v_pendentes integer;\n    v_criado boolean;\n"),
            (
                "            OR (v_par.status = 'cancelado' AND v_pendentes > 0)) THEN\n",
                "            OR (v_par.status IN ('pronto_para_envio', 'em_analise')"
                " AND v_criado)\n"
                "            OR (v_par.status = 'cancelado' AND v_pendentes > 0)) THEN\n",
            ),
        ],
    ),
    (
        "cadastro_ponto_robo(uuid)",
        [
            (
                "'envio_indeterminado', 'abortada', 'cancelada') THEN",
                "'envio_indeterminado', 'abortada', 'cancelada', 'faltam_documentos') THEN",
            )
        ],
    ),
    (
        "robos_pedidos(text)",
        [
            (
                "SELECT s.*, c.protocolo, c.razao_social, c.socios_expurgados_em,\n",
                "SELECT s.*, c.protocolo, c.razao_social, c.socios_expurgados_em,\n"
                "     s.seguradora='youse' AND c.relacao_youse IS NULL AS sem_relacao,\n",
            ),
            (  # antes do status: o par pode ter ido para em_analise durante o envio
                "     CASE WHEN s.status <> 'pronto_para_envio' THEN NULL\n",
                "     CASE WHEN EXISTS (SELECT FROM robo_execucoes x WHERE (x.tenant_id,x.par_id)"
                "=(s.tenant_id,s.id)\n"
                "                       AND x.situacao='faltam_documentos' AND x.reconciliada_em "
                "IS NULL) THEN 'faltam_documentos'\n"
                "          WHEN s.status <> 'pronto_para_envio' THEN NULL\n",
            ),
            (
                "CASE WHEN estado='envio_sem_reconciliacao' OR status IN",
                "CASE WHEN estado IN ('envio_sem_reconciliacao','faltam_documentos') OR status IN",
            ),
            (
                "               OR NOT coalesce(aceite,false) THEN 'falta_dado'\n",
                "               OR NOT coalesce(aceite,false) OR sem_relacao THEN 'falta_dado'\n",
            ),
            (
                "        WHEN p.estado='envio_sem_reconciliacao' OR p.etapa='falta_dado' THEN",
                "        WHEN p.estado IN ('envio_sem_reconciliacao','faltam_documentos')"
                " OR p.etapa='falta_dado' THEN",
            ),
            (
                "   CASE WHEN p.estado='envio_sem_reconciliacao' THEN p.estado\n",
                "   CASE WHEN p.estado IN ('envio_sem_reconciliacao','faltam_documentos')"
                " THEN p.estado\n",
            ),
            (
                "AND p.etapa='falta_dado' THEN 'sem_aceite' END,\n",
                "AND p.etapa='falta_dado' THEN\n"
                "          CASE WHEN coalesce(p.aceite,false) THEN 'sem_relacionamento'"
                " ELSE 'sem_aceite' END END,\n",
            ),
            (
                "     CASE WHEN NOT coalesce(p.aceite,false) THEN 'aceite' END,\n",
                "     CASE WHEN NOT coalesce(p.aceite,false) THEN 'aceite' END,\n"
                "     CASE WHEN p.sem_relacao THEN 'relacionamento' END,\n",
            ),
        ],
    ),
]

DDL = """
CREATE TABLE seguradora_config_0064 (
    tenant_id uuid PRIMARY KEY, versao integer NOT NULL,
    requisitos jsonb NOT NULL
);
ALTER TABLE seguradora_config_0064 ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON seguradora_config_0064 FROM PUBLIC, crm_app, crm_publico;
INSERT INTO seguradora_config_0064
SELECT tenant_id, versao, requisitos FROM seguradora_config WHERE seguradora = 'youse';
-- nomes dos arquivos que a Youse confirmou: a nova tentativa pula estes
ALTER TABLE robo_execucoes ADD COLUMN documentos_enviados text[];
UPDATE seguradora_config SET envio_real_ativo = false, versao = versao + 1,
    requisitos = jsonb_set(requisitos,
    '{documentos}', '[{"tipo": "cartao_cnpj", "max": 1}, {"tipo": "comprovante_susep", "max": 1},
                      {"tipo": "contrato_social", "max": 2}]')
 WHERE seguradora = 'youse';
"""

# o corpo é o da Zurich (0062) com o nome do robô trocado
_GATILHO = "zurich_exigir_servico_no_ar()"


def _definicao(conn: Connection, funcao: str) -> str:
    return str(
        conn.execute(
            text("SELECT pg_get_functiondef(to_regprocedure('public.' || :f))"), {"f": funcao}
        ).scalar_one()
    )


def _aplicar(conn: Connection, *, descer: bool) -> None:
    for funcao, trocas in TROCAS:
        corpo = _definicao(conn, funcao)
        for antes, depois in reversed(trocas) if descer else trocas:
            de, para = (depois, antes) if descer else (antes, depois)
            if corpo.count(de) != 1:
                raise RuntimeError(f"{funcao} mudou; revisar a migração 0064")
            corpo = corpo.replace(de, para)
        op.execute(corpo)


def upgrade() -> None:
    conn = op.get_bind()
    op.execute(DDL)
    _aplicar(conn, descer=False)
    op.execute(_definicao(conn, _GATILHO).replace("zurich", "youse"))
    op.execute("REVOKE ALL ON FUNCTION youse_exigir_servico_no_ar() FROM PUBLIC")
    op.execute(
        "CREATE TRIGGER youse_exigir_servico BEFORE INSERT ON robo_execucoes"
        " FOR EACH ROW EXECUTE FUNCTION youse_exigir_servico_no_ar()"
    )
    for tabela in TABELAS_ROBO:
        _trocar_robos(conn, tabela, " OR (robo = 'zurich'::text)", "robo = 'youse'::text")
    op.execute(_situacoes("'cancelada'::text", "'cancelada'::text, 'faltam_documentos'::text"))


def _trocar_robos(conn: Connection, tabela: str, ancora: str, novo: str) -> None:
    nome = f"{tabela}_robo_check"
    atual = _restricao(conn, nome)
    if atual.count(ancora) != 1:
        raise RuntimeError(f"{nome} mudou; revisar a migração 0064")
    op.execute(
        f"ALTER TABLE {tabela} DROP CONSTRAINT {nome}, ADD CONSTRAINT {nome} "
        + atual.replace(ancora, f"{ancora} OR ({novo})")
    )


def _restricao(conn: Connection, nome: str) -> str:
    return str(
        conn.execute(
            text("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = :n"),
            {"n": nome},
        ).scalar_one()
    )


def _situacoes(antes: str, depois: str) -> str:
    atual = _restricao(op.get_bind(), "robo_execucoes_situacao_check")
    if atual.count(antes) != 1:
        raise RuntimeError("robo_execucoes_situacao_check mudou; revisar a migração 0064")
    return (
        "ALTER TABLE robo_execucoes DROP CONSTRAINT robo_execucoes_situacao_check,"
        " ADD CONSTRAINT robo_execucoes_situacao_check " + atual.replace(antes, depois)
    )


def downgrade() -> None:
    conn = op.get_bind()
    com_dados = conn.execute(
        text(
            "SELECT EXISTS (SELECT 1 FROM robo_batimentos WHERE robo = 'youse')"
            " OR EXISTS (SELECT 1 FROM robo_avisos WHERE robo = 'youse')"
            " OR EXISTS (SELECT 1 FROM robo_rodadas WHERE robo = 'youse')"
            " OR EXISTS (SELECT 1 FROM robo_rodadas_resumo WHERE robo = 'youse')"
            " OR EXISTS (SELECT 1 FROM robo_execucoes e JOIN pedido_seguradoras s"
            "   ON (s.tenant_id, s.id) = (e.tenant_id, e.par_id) WHERE s.seguradora = 'youse')"
        )
    ).scalar_one()
    if com_dados and os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1":
        raise RuntimeError(
            "há dados do robô Youse; defina CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para descer"
        )
    op.execute(
        "UPDATE robo_execucoes SET situacao = 'envio_indeterminado',"
        " motivo = 'migracao_descida' WHERE situacao = 'faltam_documentos'"
    )
    op.execute(
        "UPDATE robo_execucoes e SET trava_dono = NULL, trava_ate = NULL, concluido_em = now(),"
        " motivo = 'migracao_descida', situacao = CASE WHEN e.intencao_clique_em IS NULL"
        "   THEN 'cancelada' ELSE 'envio_indeterminado' END"
        " FROM pedido_seguradoras s"
        " WHERE (s.tenant_id, s.id) = (e.tenant_id, e.par_id) AND s.seguradora = 'youse'"
        " AND e.situacao IN ('pendente', 'rodando')"
    )
    # por último: sem a situação própria, todo envio sem desfecho é conferido por gente
    op.execute(
        "UPDATE pedido_seguradoras s SET status = 'envio_indeterminado', atualizado_em = now()"
        " FROM robo_execucoes e WHERE (s.tenant_id, s.id) = (e.tenant_id, e.par_id)"
        " AND s.seguradora = 'youse' AND e.situacao = 'envio_indeterminado'"
        " AND e.reconciliada_em IS NULL AND s.status IN ('pronto_para_envio', 'em_analise')"
    )
    op.execute(_situacoes("'cancelada'::text, 'faltam_documentos'::text", "'cancelada'::text"))
    for tabela in TABELAS_ROBO:
        op.execute(f"DELETE FROM {tabela} WHERE robo = 'youse'")
        nome = f"{tabela}_robo_check"
        op.execute(
            f"ALTER TABLE {tabela} DROP CONSTRAINT {nome}, ADD CONSTRAINT {nome} "
            + _restricao(conn, nome).replace(" OR (robo = 'youse'::text)", "")
        )
    op.execute("DELETE FROM robo_rodadas_resumo WHERE robo = 'youse'")
    op.execute("DROP TRIGGER youse_exigir_servico ON robo_execucoes")
    op.execute("DROP FUNCTION youse_exigir_servico_no_ar()")
    _aplicar(conn, descer=True)
    # config editada depois da subida fica como o gestor deixou
    op.execute(
        "UPDATE seguradora_config g SET versao = b.versao, requisitos = b.requisitos"
        " FROM seguradora_config_0064 b WHERE g.tenant_id = b.tenant_id"
        " AND g.seguradora = 'youse' AND g.versao = b.versao + 1"
    )
    op.execute("DROP TABLE seguradora_config_0064")
    op.execute("ALTER TABLE robo_execucoes DROP COLUMN documentos_enviados")
