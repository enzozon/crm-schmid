"""Documento repetido no pedido de cadastro (#518)

- cadastro_remover_documento: o documento que já valeu para um par liberado pode sair se sobrar
  outro do mesmo tipo (e do mesmo sócio) com o mesmo sha256. A cópia que fica herda a data e a
  marca da equipe: sem isso, uma cópia anexada depois da liberação sairia em seguida e o pedido
  ficaria sem o documento. Com par em faltam_documentos (Youse), documento da lista aprovada não
  sai (`youse_aguarda_documentos`): a retomada compararia outra lista.
- cadastro_anexar_documento e publico_registrar_documento recusam o mesmo arquivo no mesmo tipo e
  sócio (pedido_invalido, DETAIL `duplicado`).

Sem índice único e sem tocar em linhas: os repetidos que já existem ficam até alguém removê-los.
As funções vigentes são alteradas por troca exata de trechos (como na 0074): dono, search_path e
permissões não mudam, e se a base mudou a migração falha em vez de desfazer o trabalho de outra.
"""

from sqlalchemy import text

from alembic import op

revision = "0094"
down_revision = "0095"
branch_labels = None
depends_on = None

_VIGENTE = "d.situacao = 'ok' AND (d.excluir_em IS NULL OR d.excluir_em > now())"

# (função, [(antes, depois)])
TROCAS: list[tuple[str, list[tuple[str, str]]]] = [
    (
        "cadastro_remover_documento(uuid,uuid)",
        [
            (
                "    v_doc public.pedido_documentos;\nBEGIN\n",
                "    v_doc public.pedido_documentos;\n    v_copia uuid;\nBEGIN\n",
            ),
            (
                "    SELECT d.* INTO v_doc FROM public.pedido_documentos d\n",
                "    PERFORM 1 FROM public.pedido_documentos d\n"
                "     WHERE d.tenant_id = v_tenant AND d.pedido_id = p_pedido"
                " ORDER BY d.id FOR UPDATE;\n"
                "    SELECT d.* INTO v_doc FROM public.pedido_documentos d\n",
            ),
            (
                "    -- anexado depois da liberação não valeu para ela:",
                """\
    -- Youse à espera de retomada: ela só anexa se a lista for a mesma que foi aprovada
    IF EXISTS (
        SELECT 1 FROM public.robo_execucoes e
          JOIN public.pedido_seguradoras s ON s.tenant_id = e.tenant_id AND s.id = e.par_id
         WHERE s.tenant_id = v_tenant AND s.pedido_id = p_pedido
           AND e.situacao = 'faltam_documentos' AND e.reconciliada_em IS NULL
           AND v_doc.criado_em <= coalesce(e.aprovada_em, 'infinity')) THEN
        RAISE EXCEPTION 'youse_aguarda_documentos' USING ERRCODE = 'P0001';
    END IF;
    -- anexado depois da liberação não valeu para ela:""",
            ),
            (
                "        RAISE EXCEPTION 'par_liberado' USING ERRCODE = 'P0001';\n",
                f"""\
        SELECT d.id INTO v_copia FROM public.pedido_documentos d
         WHERE d.tenant_id = v_tenant AND d.pedido_id = p_pedido AND d.id <> v_doc.id
           AND d.tipo = v_doc.tipo AND d.sha256 = v_doc.sha256
           AND d.socio_id IS NOT DISTINCT FROM v_doc.socio_id
           AND {_VIGENTE}
         ORDER BY d.criado_em, d.id LIMIT 1;
        IF v_copia IS NULL THEN
            RAISE EXCEPTION 'par_liberado' USING ERRCODE = 'P0001';
        END IF;
        -- a cópia que fica passa a ser a que valeu para a liberação, com a mesma proteção
        UPDATE public.pedido_documentos d
           SET criado_em = least(d.criado_em, v_doc.criado_em),
               da_equipe = d.da_equipe OR v_doc.da_equipe
         WHERE d.tenant_id = v_tenant AND d.id = v_copia;
""",
            ),
        ],
    ),
    (
        "cadastro_anexar_documento(uuid,text,text,text,bigint,bytea,uuid)",
        [
            (
                "    INSERT INTO public.pedido_documentos\n",
                f"""\
    IF EXISTS (SELECT 1 FROM public.pedido_documentos d
                WHERE d.tenant_id = t AND d.pedido_id = p_pedido AND d.tipo = p_tipo
                  AND d.sha256 = p_sha256 AND d.socio_id IS NOT DISTINCT FROM v_socio
                  AND {_VIGENTE}) THEN
        RAISE EXCEPTION 'pedido_invalido' USING DETAIL='duplicado';
    END IF;
    INSERT INTO public.pedido_documentos
""",
            ),
        ],
    ),
    (
        "publico_registrar_documento(bytea,text,text,text,bigint,bytea,integer)",
        [
            (
                "    IF p_socio IS NULL THEN\n        RETURN v_id;\n",
                f"""\
    -- a recusa desfaz o INSERT acima; a trava do pedido já foi tomada
    IF EXISTS (SELECT 1 FROM public.pedido_documentos n
                 JOIN public.pedido_documentos d
                   ON d.tenant_id = n.tenant_id AND d.pedido_id = n.pedido_id
                  AND d.tipo = n.tipo AND d.sha256 = n.sha256 AND d.id <> n.id
                WHERE n.id = v_id AND {_VIGENTE}
                  AND d.socio_id IS NOT DISTINCT FROM (
                      SELECT s.id FROM public.pedido_socios s
                       WHERE s.tenant_id = n.tenant_id AND s.pedido_id = n.pedido_id
                         AND s.ordem = p_socio)) THEN
        RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = 'duplicado';
    END IF;
    IF p_socio IS NULL THEN
        RETURN v_id;
""",
            ),
        ],
    ),
]


def _aplicar(*, descer: bool) -> None:
    conn = op.get_bind()
    for funcao, trocas in TROCAS:
        corpo = str(
            conn.execute(
                text("SELECT pg_get_functiondef(to_regprocedure('public.' || :f))"), {"f": funcao}
            ).scalar_one()
        )
        for antes, depois in reversed(trocas) if descer else trocas:
            de, para = (depois, antes) if descer else (antes, depois)
            if corpo.count(de) != 1:
                raise RuntimeError(f"{funcao} mudou; revisar a migração 0094")
            corpo = corpo.replace(de, para)
        conn.exec_driver_sql(corpo.replace("%", "%%"))


def upgrade() -> None:
    _aplicar(descer=False)


def downgrade() -> None:
    _aplicar(descer=True)
