"""Spec 043 / #385: leitura automática dos portais para a base de corretores (entrega 1).

- origem_cadastro ganha 'portal'; tipo_revisao ganha 'novo_no_portal' e 'saiu_do_portal'.
  ADD VALUE roda fora da transação da migração: o valor novo não pode ser usado na mesma.
- leituras_portal: uma linha por leitura (situação, motivo, contagens). RLS por tenant; leitura
  só por gestor e administrativo, como os diagnósticos dos robôs. Uma só 'rodando' por
  seguradora e tenant.
- ausencias_portal: leituras completas seguidas, em dias diferentes, sem o corretor que estava
  cadastrado pelo portal (regra 11). RLS por tenant.
- robo_batimentos e robo_avisos aceitam o robô 'leitura_portais'.
- Revisão: revisao_gravar_vinculo liga o item novo_no_portal (como match_nome, fonte 'portal') e
  aplica saiu_do_portal (motivo ausente_na_fonte = sem_cadastro). saiu_do_portal é desfazível
  (revisao_estado e revisao_registrar_estado). revisao_portal_aplicar (SECURITY DEFINER, só
  gestor) cria o cadastro da decisão "nova", grava o corretor no item e apaga o CPF
  do item descartado. fila_revisao_expurgar também expira novo_no_portal aberto há mais de 1 ano
  e sem corretor (pode ter CPF e nome).

As funções são alteradas por troca exata de trechos sobre a definição vigente: se a base mudou, a
migração falha em vez de desfazer o trabalho de outra. A descida recusa se houver dado novo que
ela apagaria (CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 desce assim mesmo) e recria os dois tipos, o
índice fila_revisao_chave e as funções.
"""

import os

from sqlalchemy import Connection, text

from alembic import op

revision = "0075"
down_revision = "0074"
branch_labels = None
depends_on = None

ROBO = "leitura_portais"
TABELAS_ROBO = ("robo_batimentos", "robo_avisos")
ANCORA_ROBO = " OR (robo = 'youse'::text)"
NOVOS_TIPOS = ("novo_no_portal", "saiu_do_portal")

TROCAS: list[tuple[str, list[tuple[str, str]]]] = [
    (
        "fila_revisao_auditar()",
        [
            (
                "'fechado_regra_q31') THEN v_decisao",
                "'fechado_regra_q31', 'retornou_ao_portal') THEN v_decisao",
            ),
            ("'^trocar:[0-9]+$' THEN 'trocar'", "'^trocar:([0-9]+|[0-9a-f-]{36})$' THEN 'trocar'"),
        ],
    ),
    (
        "fila_revisao_expurgar()",
        [
            (
                "'contato_sem_corretor', 'duplicado')\n",
                "'contato_sem_corretor', 'duplicado', 'novo_no_portal')\n",
            )
        ],
    ),
    (
        "revisao_gravar_vinculo(bigint,uuid)",
        [
            (
                "            WHEN f.decisao ~ '^trocar:[0-9]+$'\n",
                "            -- pessoa física vai pelo id: o CPF não entra no texto da decisão\n"
                "            WHEN f.tipo = 'novo_no_portal'"
                " AND f.decisao ~ '^trocar:[0-9a-f-]{36}$'\n"
                "                THEN (SELECT c.id FROM public.corretores c"
                " WHERE c.tenant_id = v_tenant AND c.id = substr(f.decisao, 8)::uuid)\n"
                "            WHEN f.decisao ~ '^trocar:[0-9]+$'\n",
            ),
            (
                "       AND x.tipo IN ('match_nome', 'divergencia_status')\n",
                "       AND x.tipo IN ('match_nome', 'divergencia_status', 'novo_no_portal',"
                " 'saiu_do_portal')\n",
            ),
            (
                "    IF f.tipo = 'match_nome' THEN\n        -- o corretor que a decisão escolheu",
                "    IF f.tipo IN ('match_nome', 'novo_no_portal') THEN\n"
                "        -- o corretor que a decisão escolheu",
            ),
            (
                "        v_fonte := 'manual';\n",
                "        -- spec 043: ligar a corretora vista no portal mantém a fonte portal\n"
                "        v_fonte := CASE WHEN f.tipo = 'novo_no_portal' THEN 'portal'"
                " ELSE 'manual' END;\n",
            ),
            (
                "    IF f.tipo = 'match_nome' THEN\n"
                "        UPDATE public.fila_revisao x SET corretor_id = p_corretor",
                "    IF f.tipo IN ('match_nome', 'novo_no_portal') THEN\n"
                "        UPDATE public.fila_revisao x SET corretor_id = p_corretor",
            ),
        ],
    ),
    (
        "revisao_estado(bigint)",
        [
            (
                "    SELECT f.corretor_id AS id FROM f WHERE f.tipo = 'divergencia_status'\n",
                "    SELECT f.corretor_id AS id FROM f"
                " WHERE f.tipo IN ('divergencia_status', 'saiu_do_portal')\n",
            ),
        ],
    ),
    (
        "revisao_registrar_estado(bigint)",
        [
            (
                "'divergencia_susep', 'susep_faltando')\n",
                "'divergencia_susep', 'susep_faltando', 'saiu_do_portal')\n",
            ),
        ],
    ),
]

DDL = """
CREATE TABLE controle_leitura_portal (
    tenant_id uuid NOT NULL REFERENCES inquilinos(id),
    seguradora text NOT NULL REFERENCES seguradoras(codigo),
    aplicada_em timestamptz,
    dia_login date,
    PRIMARY KEY (tenant_id, seguradora)
);
ALTER TABLE controle_leitura_portal ENABLE ROW LEVEL SECURITY;
ALTER TABLE controle_leitura_portal FORCE ROW LEVEL SECURITY;
CREATE POLICY controle_owner ON controle_leitura_portal TO crm_owner USING (true);
REVOKE ALL ON controle_leitura_portal FROM crm_app;

-- Um marcador diferente identifica outra pessoa. PF legada sem marcador é inconclusiva.
CREATE FUNCTION portal_impedimento_pf(p_tenant uuid, p_doc text) RETURNS text
LANGUAGE sql STABLE SET search_path = pg_catalog, public, pg_temp AS $$
    WITH anonimos AS (
        SELECT id, tipo FROM public.corretores
        WHERE tenant_id = p_tenant AND anonimizado_em IS NOT NULL
    ), marcadores AS (
        SELECT corretor_id, codigo FROM public.aliases_seguradora
        WHERE tenant_id = p_tenant AND codigo ~ '^pf-[0-9a-f]{12}$'
        UNION ALL
        SELECT corretor_id, codigo_na_seguradora FROM public.vinculos_seguradora
        WHERE tenant_id = p_tenant AND codigo_na_seguradora ~ '^pf-[0-9a-f]{12}$'
    )
    SELECT CASE WHEN bool_or(m.codigo = 'pf-' || left(encode(sha256(convert_to(p_doc, 'UTF8')),
                      'hex'), 12)) THEN 'anonimizada'
                WHEN bool_or(a.tipo = 'pf' AND m.codigo IS NULL) THEN 'pf_sem_prova'
           END FROM anonimos a LEFT JOIN marcadores m ON a.id = m.corretor_id
$$;
REVOKE ALL ON FUNCTION portal_impedimento_pf(uuid,text) FROM PUBLIC;

CREATE FUNCTION portal_validar_saida() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    PERFORM 1 FROM public.ausencias_portal a
      JOIN public.seguradoras s ON s.codigo = a.seguradora
      JOIN public.vinculos_seguradora v USING (tenant_id, corretor_id, seguradora)
     WHERE a.tenant_id = OLD.tenant_id AND a.corretor_id = OLD.corretor_id
       AND s.nome = OLD.payload->>'seguradora' AND a.contagem >= 3
       AND a.ultima_leitura >= (OLD.payload->>'desde')::date
       AND v.status_verificado = 'cadastrado' AND v.fonte = 'portal'
       AND (v.verificado_em AT TIME ZONE 'America/Sao_Paulo')::date < a.ultima_leitura
       FOR UPDATE OF a, v;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'ausência superada' USING ERRCODE = 'CR409';
    END IF;
    RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION portal_validar_saida() FROM PUBLIC;
CREATE TRIGGER portal_validar_saida BEFORE UPDATE OF resolvido_em ON fila_revisao
    FOR EACH ROW WHEN (OLD.tipo = 'saiu_do_portal' AND OLD.resolvido_em IS NULL
        AND NEW.resolvido_em IS NOT NULL AND NEW.decisao IN ('aprovar','ignorar'))
    EXECUTE FUNCTION portal_validar_saida();

CREATE TABLE leituras_portal (
    tenant_id uuid NOT NULL REFERENCES inquilinos(id),
    id bigint GENERATED ALWAYS AS IDENTITY,
    seguradora text NOT NULL REFERENCES seguradoras(codigo),
    iniciada_em timestamptz NOT NULL DEFAULT now(),
    concluida_em timestamptz,
    situacao text NOT NULL CHECK (situacao IN
        ('rodando', 'concluida', 'falha', 'precisa_login', 'freio')),
    motivo text CHECK (motivo ~ '^[a-z0-9_]{1,60}$'),
    total_portal integer CHECK (total_portal >= 0),
    novos integer NOT NULL DEFAULT 0 CHECK (novos >= 0),
    revisao integer NOT NULL DEFAULT 0 CHECK (revisao >= 0),
    saidas integer NOT NULL DEFAULT 0 CHECK (saidas >= 0),
    PRIMARY KEY (tenant_id, id),
    CHECK ((situacao = 'rodando') = (concluida_em IS NULL))
);
CREATE UNIQUE INDEX leituras_portal_rodando ON leituras_portal (tenant_id, seguradora)
    WHERE situacao = 'rodando';
CREATE INDEX leituras_portal_ultima ON leituras_portal (tenant_id, seguradora, iniciada_em DESC);
ALTER TABLE leituras_portal ENABLE ROW LEVEL SECURITY;
ALTER TABLE leituras_portal FORCE ROW LEVEL SECURITY;
CREATE POLICY leituras_owner ON leituras_portal TO crm_owner USING (true);
CREATE POLICY leituras_leitura ON leituras_portal FOR SELECT TO crm_app USING (
    tenant_id = (SELECT app_current_tenant())
    AND (SELECT app_current_papel()) IN ('gestor', 'administrativo')
);
REVOKE ALL ON leituras_portal FROM crm_app;  -- o padrão da 0001 daria escrita
REVOKE ALL ON SEQUENCE leituras_portal_id_seq FROM crm_app;
GRANT SELECT ON leituras_portal TO crm_app;

CREATE TABLE ausencias_portal (
    tenant_id uuid NOT NULL,
    corretor_id uuid NOT NULL,
    seguradora text NOT NULL REFERENCES seguradoras(codigo),
    contagem integer NOT NULL CHECK (contagem > 0),
    ultima_leitura date NOT NULL,
    PRIMARY KEY (tenant_id, corretor_id, seguradora),
    FOREIGN KEY (tenant_id, corretor_id) REFERENCES corretores(tenant_id, id) ON DELETE CASCADE
);
ALTER TABLE ausencias_portal ENABLE ROW LEVEL SECURITY;
ALTER TABLE ausencias_portal FORCE ROW LEVEL SECURITY;
CREATE POLICY ausencias_owner ON ausencias_portal TO crm_owner USING (true);
CREATE POLICY ausencias_leitura ON ausencias_portal FOR SELECT TO crm_app USING (
    tenant_id = (SELECT app_current_tenant())
    AND (SELECT app_current_papel()) IN ('gestor', 'administrativo')
);
REVOKE ALL ON ausencias_portal FROM crm_app;
GRANT SELECT ON ausencias_portal TO crm_app;

-- Decisão de um item novo_no_portal, na transação da decisão (spec 043, ajuste 11):
-- "nova" cria o cadastro; qualquer decisão grava o corretor no item ou, sem corretor, apaga o
-- CPF (ajuste 10). Ligar a existente passa por revisao_gravar_vinculo.
CREATE FUNCTION public.revisao_portal_aplicar(p_fila bigint) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
    f public.fila_revisao%ROWTYPE;
    v_doc text;
    v_seg text;
    v_resp uuid;
    v_id uuid;
    v_valido boolean;
BEGIN
    IF v_usuario IS NULL
       OR public.app_current_papel() IS DISTINCT FROM 'gestor' THEN
        RAISE EXCEPTION 'sem permissão' USING ERRCODE = '42501';
    END IF;
    SELECT * INTO f FROM public.fila_revisao x
     WHERE x.tenant_id = v_tenant AND x.id = p_fila AND x.tipo = 'novo_no_portal'
       AND x.resolvido_por = v_usuario AND x.resolvido_em = now()
       FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'sem decisão nesta transação' USING ERRCODE = '42501';
    END IF;
    v_doc := f.payload->>'documento';
    v_id := f.corretor_id;
    IF f.decisao = 'nova' THEN
        PERFORM pg_advisory_xact_lock(hashtext('leitura_portal:' || v_tenant::text));
        v_valido := CASE length(v_doc) WHEN 11 THEN public.cpf_valido(v_doc)
                                       WHEN 14 THEN public.cnpj_valido(v_doc) ELSE false END;
        IF NOT coalesce(v_valido, false) THEN
            RAISE EXCEPTION 'sem documento' USING ERRCODE = 'CR409';
        END IF;
        SELECT s.codigo INTO v_seg FROM public.seguradoras s
         WHERE s.nome = f.payload->>'seguradora';
        IF v_seg IS NULL THEN
            RAISE EXCEPTION 'seguradora desconhecida' USING ERRCODE = 'CR409';
        END IF;
        -- anonimizado nunca renasce: documento_hash (PJ) ou o pf-<hash> do CPF (ajuste 3)
        IF EXISTS (SELECT 1 FROM public.corretores c
                    WHERE c.tenant_id = v_tenant AND (c.documento = v_doc
                       OR c.documento_hash = encode(sha256(convert_to(v_doc, 'UTF8')), 'hex')))
           OR (length(v_doc) = 11 AND public.portal_impedimento_pf(v_tenant,v_doc) IS NOT NULL)
        THEN
            RAISE EXCEPTION 'documento na base' USING ERRCODE = 'CR409';
        END IF;
        SELECT u.id INTO v_resp FROM public.usuarios u
         WHERE u.tenant_id = v_tenant AND u.sistema AND u.ativo AND u.nome = 'A distribuir'
         LIMIT 1;
        IF v_resp IS NULL THEN
            RAISE EXCEPTION 'sem responsável a distribuir' USING ERRCODE = 'CR409';
        END IF;
        -- sem SUSEP ativa o banco recusa 'ativo' (corretores_ativo_susep): nasce prospecto
        INSERT INTO public.corretores (tenant_id, tipo, nome, documento, susep, susep_situacao,
               susep_consultada_em, etapa, responsavel_id, origem)
        VALUES (v_tenant, CASE WHEN length(v_doc) = 11 THEN 'pf' ELSE 'pj' END::tipo_pessoa,
               f.payload->>'nome_na_seguradora', v_doc, f.payload->>'susep',
               f.payload->>'susep_situacao',
               CASE WHEN f.payload ? 'susep' THEN now() END,
               CASE WHEN f.payload->>'susep' IS NOT NULL THEN 'ativo' ELSE 'prospecto'
               END::etapa_corretor,
               v_resp, 'portal')
        RETURNING id INTO v_id;
        INSERT INTO public.vinculos_seguradora (tenant_id, corretor_id, seguradora,
               status_verificado, codigo_na_seguradora, fonte, verificado_em, verificado_por)
        VALUES (v_tenant, v_id, v_seg, 'cadastrado', f.payload->>'codigo', 'portal', now(),
                v_usuario);
        INSERT INTO public.aliases_seguradora (tenant_id, seguradora, codigo,
               nome_na_seguradora, corretor_id, confianca, status_revisao)
        VALUES (v_tenant, v_seg, f.payload->>'codigo', f.payload->>'nome_na_seguradora', v_id,
                100, 'aprovado')
        ON CONFLICT (tenant_id, seguradora, codigo) DO UPDATE
           SET corretor_id = EXCLUDED.corretor_id, status_revisao = 'aprovado'
         WHERE aliases_seguradora.status_revisao <> 'aprovado'
            OR aliases_seguradora.corretor_id IS NULL;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'código de outro corretor' USING ERRCODE = 'CR409';
        END IF;
    ELSIF v_id IS NOT NULL THEN
        -- ligar a existente (revisao_gravar_vinculo já gravou corretor e vínculo): o código
        -- do portal passa a apontar para ele; aprovado para outro corretor nunca é trocado
        SELECT s.codigo INTO v_seg FROM public.seguradoras s
         WHERE s.nome = f.payload->>'seguradora';
        INSERT INTO public.aliases_seguradora (tenant_id, seguradora, codigo,
               nome_na_seguradora, corretor_id, confianca, status_revisao)
        VALUES (v_tenant, v_seg, f.payload->>'codigo', f.payload->>'nome_na_seguradora', v_id,
                100, 'aprovado')
        ON CONFLICT (tenant_id, seguradora, codigo) DO UPDATE
           SET corretor_id = EXCLUDED.corretor_id, status_revisao = 'aprovado'
         WHERE aliases_seguradora.status_revisao <> 'aprovado'
            OR aliases_seguradora.corretor_id IS NULL
            OR aliases_seguradora.corretor_id = EXCLUDED.corretor_id;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'código de outro corretor' USING ERRCODE = 'CR409';
        END IF;
    END IF;
    UPDATE public.fila_revisao x
       SET corretor_id = v_id,
           payload = CASE WHEN v_id IS NULL AND length(v_doc) = 11
                          THEN x.payload - 'documento' ELSE x.payload END
     WHERE x.tenant_id = v_tenant AND x.id = p_fila;
    RETURN v_id;
END;
$$;
REVOKE ALL ON FUNCTION public.revisao_portal_aplicar(bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.revisao_portal_aplicar(bigint) TO crm_app;
"""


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
                raise RuntimeError(f"{funcao} mudou; revisar a migração 0075")
            corpo = corpo.replace(de, para)
        op.execute(corpo)


def _restricao(conn: Connection, nome: str) -> str:
    return str(
        conn.execute(
            text("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = :n"),
            {"n": nome},
        ).scalar_one()
    )


def _trocar_check(conn: Connection, tabela: str, de: str, para: str) -> None:
    nome = f"{tabela}_robo_check"
    atual = _restricao(conn, nome)
    if atual.count(de) != 1:
        raise RuntimeError(f"{nome} mudou; revisar a migração 0075")
    op.execute(
        f"ALTER TABLE {tabela} DROP CONSTRAINT {nome}, ADD CONSTRAINT {nome} "
        + atual.replace(de, para)
    )


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE origem_cadastro ADD VALUE IF NOT EXISTS 'portal'")
        for tipo in NOVOS_TIPOS:
            op.execute(f"ALTER TYPE tipo_revisao ADD VALUE IF NOT EXISTS '{tipo}'")
    conn = op.get_bind()
    op.execute(DDL)
    for tabela in TABELAS_ROBO:
        _trocar_check(conn, tabela, ANCORA_ROBO, f"{ANCORA_ROBO} OR (robo = '{ROBO}'::text)")
    _aplicar(conn, descer=False)


def _recriar_enum(conn: Connection, tipo: str, remover: tuple[str, ...], colunas: str) -> None:
    """Recria o tipo sem os valores; `colunas`: 'tabela.coluna[:default]' separados por vírgula."""
    valores = [
        v
        for v in conn.execute(text(f"SELECT unnest(enum_range(NULL::{tipo}))::text")).scalars()
        if v not in remover
    ]
    op.execute(f"ALTER TYPE {tipo} RENAME TO {tipo}_0075")
    op.execute(f"CREATE TYPE {tipo} AS ENUM (" + ", ".join(f"'{v}'" for v in valores) + ")")
    for item in colunas.split(","):
        alvo, _, padrao = item.partition(":")
        tabela, coluna = alvo.split(".")
        if padrao:
            op.execute(f"ALTER TABLE {tabela} ALTER COLUMN {coluna} DROP DEFAULT")
        op.execute(
            f"ALTER TABLE {tabela} ALTER COLUMN {coluna} TYPE {tipo} USING {coluna}::text::{tipo}"
        )
        if padrao:
            op.execute(f"ALTER TABLE {tabela} ALTER COLUMN {coluna} SET DEFAULT '{padrao}'")
    op.execute(f"DROP TYPE {tipo}_0075")


def downgrade() -> None:
    conn = op.get_bind()
    tipos = "('novo_no_portal', 'saiu_do_portal')"
    tem_dados = conn.execute(
        text(
            "SELECT EXISTS (SELECT 1 FROM leituras_portal)"
            " OR EXISTS (SELECT 1 FROM ausencias_portal)"
            " OR EXISTS (SELECT 1 FROM controle_leitura_portal)"
            " OR EXISTS (SELECT 1 FROM robo_batimentos WHERE robo='leitura_portais')"
            " OR EXISTS (SELECT 1 FROM robo_avisos WHERE robo='leitura_portais')"
            " OR EXISTS (SELECT 1 FROM corretores WHERE origem::text = 'portal')"
            f" OR EXISTS (SELECT 1 FROM fila_revisao WHERE tipo::text IN {tipos})"
            f" OR EXISTS (SELECT 1 FROM auditoria_revisao WHERE tipo::text IN {tipos})"
        )
    ).scalar_one()
    if tem_dados and os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1":
        raise RuntimeError(
            "há leituras, ausências, cadastros vindos do portal ou itens de revisão novos; "
            "defina CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para descer"
        )
    _aplicar(conn, descer=True)
    op.execute("DROP FUNCTION public.revisao_portal_aplicar(bigint)")
    for tabela in TABELAS_ROBO:
        op.execute(f"DELETE FROM {tabela} WHERE robo = '{ROBO}'")
        _trocar_check(conn, tabela, f"{ANCORA_ROBO} OR (robo = '{ROBO}'::text)", ANCORA_ROBO)
    op.execute("DROP TRIGGER portal_validar_saida ON fila_revisao")
    op.execute("DROP FUNCTION portal_validar_saida()")
    op.execute("DROP FUNCTION portal_impedimento_pf(uuid,text)")
    op.execute("DROP TABLE controle_leitura_portal")
    op.execute("DROP TABLE ausencias_portal")
    op.execute("DROP TABLE leituras_portal")
    op.execute(f"DELETE FROM auditoria_revisao WHERE tipo::text IN {tipos}")
    op.execute(f"DELETE FROM fila_revisao WHERE tipo::text IN {tipos}")
    op.execute("UPDATE corretores SET origem = 'sistema' WHERE origem::text = 'portal'")
    indice = str(
        conn.execute(
            text("SELECT pg_get_indexdef(to_regclass('public.fila_revisao_chave'))")
        ).scalar_one()
    )
    op.execute("DROP INDEX fila_revisao_chave")
    _recriar_enum(conn, "tipo_revisao", NOVOS_TIPOS, "fila_revisao.tipo,auditoria_revisao.tipo")
    op.execute(indice)
    _recriar_enum(conn, "origem_cadastro", ("portal",), "corretores.origem:sistema")
