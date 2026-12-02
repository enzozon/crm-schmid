"""base de corretores: revisão derivada no banco, desfazer decisão, unicidade da fila, ordem das
seguradoras e SUSEP ativa sem número

Revision ID: 0008a
Revises: 0008
Create Date: 2026-12-02

Spec 011 (Task 9). Cadeia: 0007 -> 0009 -> 0008 -> 0008a.

- revisao_gravar_vinculo(p_fila, p_corretor): status, código, fonte e "sobrescreve manual" vêm
  do item da fila (tipo, decisao, payload), nunca do chamador. match_nome: o corretor tem de ser
  o candidato que a decisão escolheu (aprovar = 1º pré-marcado, aprovar:<n>, trocar:<cnpj>);
  vínculo cadastrado, fonte manual, código do payload. divergencia_status: o corretor do item, o
  status verificado (ausente_na_fonte = sem_cadastro); manual só é sobrescrito em manual_diverge.
- Desfazer: revisao_registrar_estado(p_fila) grava, na transação da decisão, o estado lido do
  banco (antes na 1ª chamada, depois na 2ª) das linhas que o tipo pode mudar: vínculos da
  seguradora dos corretores possíveis, alias do código e campos do corretor (nome/cidade/bairro da
  Receita, susep). revisao_desfazer(p_fila) restaura `antes` só se o estado atual ainda for o
  `depois` (senão CR409 "alterado depois da decisão") e reabre o item; sem estado: CR409
  "decisão final". Nenhum valor vem do chamador: os dois instantâneos são lidos do banco.
- fila_revisao_chave: mesma chave de importador.inserir_revisao, para todo item (resolvidos
  contam). A anonimização passa a gravar {"anonimizado": <id do item>} em vez de '{}' (sem dado
  pessoal; o id mantém distintos os itens do mesmo corretor/tipo); o upgrade reescreve os '{}'
  dos corretores já anonimizados antes de conferir repetidos.
- crm_app lê seguradoras.ordem; CHECK corretores_ativo_susep aceita situação SUSEP ativa sem
  número (Q31).
- vinculo_gravar_manual(corretor, seguradora, status): tela de cadastro (spec 012); Q22 no
  banco (gestão em qualquer corretor, comercial só nos seus), fonte manual.
- _seguradoras_da_0008: códigos que o downgrade da 0008 pode apagar. Fica no downgrade desta
  migração (a 0008 a usa e derruba).
"""

import importlib.util
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType

from sqlalchemy import text

from alembic import op

revision: str = "0008a"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _migracao(nome: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        f"_migracao_{nome}", Path(__file__).with_name(f"{nome}.py")
    )
    assert spec and spec.loader
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


M08 = _migracao("0008_base_corretores")

DESFAZIVEIS = (
    "'match_nome', 'divergencia_status', 'divergencia_receita', 'divergencia_susep',"
    " 'susep_faltando'"
)

CHAVE_FILA = (
    "tenant_id, tipo, coalesce(corretor_id, '00000000-0000-0000-0000-000000000000'::uuid),"
    " md5(((payload - 'linha') - 'decisao_lote')::text)"
)
REPETIDOS_SQL = (
    "SELECT tipo::text, sum(n - 1) FROM (SELECT tipo, count(*) AS n FROM fila_revisao"
    f" GROUP BY {CHAVE_FILA} HAVING count(*) > 1) r GROUP BY tipo"
)

CHECK_SUSEP_0003 = "etapa <> 'ativo' OR susep IS NOT NULL OR anonimizado_em IS NOT NULL"
# Q31: SUSEP ativa no cadastro oficial basta (mesma normalização de estado.susep_alerta)
CHECK_SUSEP = (
    "etapa <> 'ativo' OR susep IS NOT NULL"
    " OR coalesce(upper(regexp_replace(susep_situacao, '\\s', '', 'g')) IN ('ATIVO', 'ATIVA'),"
    " false)"
    " OR anonimizado_em IS NOT NULL"
)

# antes/depois guardam nome/cidade/bairro: a anonimização os apaga junto com o payload, que vira
# uma marca sem dado pessoal (o id do item: itens do mesmo corretor/tipo seguem distintos no
# índice único)
MARCA_ANONIMIZADO = "jsonb_build_object('anonimizado', f.id)"
ANONIMIZAR_FILA_0008 = "UPDATE public.fila_revisao f SET payload = '{}'"
ANONIMIZAR_APAGAR = M08.ANONIMIZAR_APAGAR_0008.replace(
    ANONIMIZAR_FILA_0008,
    f"UPDATE public.fila_revisao f SET payload = {MARCA_ANONIMIZADO}, antes = NULL, depois = NULL",
)
REMARCAR_ANONIMIZADOS = (
    f"UPDATE fila_revisao f SET payload = {MARCA_ANONIMIZADO} WHERE f.payload = '{{}}'::jsonb"
    " AND EXISTS (SELECT 1 FROM corretores c WHERE c.tenant_id = f.tenant_id"
    " AND c.id = f.corretor_id AND c.anonimizado_em IS NOT NULL)"
)
assert ANONIMIZAR_APAGAR != M08.ANONIMIZAR_APAGAR_0008

ASSINATURA_GRAVAR = "public.revisao_gravar_vinculo(bigint, uuid)"
REVISAO_GRAVAR_VINCULO = f"""
CREATE FUNCTION public.revisao_gravar_vinculo(p_fila bigint, p_corretor uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
    f public.fila_revisao%ROWTYPE;
    v_seg text;
    v_motivo text;
    v_esperado uuid;
    v_status public.status_vinculo;
    v_fonte public.fonte_vinculo;
    v_sobrescrever boolean;
BEGIN
    IF v_usuario IS NULL OR public.app_current_papel() IS DISTINCT FROM 'gestor' THEN
        RAISE EXCEPTION 'sem permissão' USING ERRCODE = '42501';
    END IF;
    -- só o item resolvido nesta transação por este gestor
    SELECT * INTO f FROM public.fila_revisao x
     WHERE x.tenant_id = v_tenant AND x.id = p_fila
       AND x.tipo IN ('match_nome', 'divergencia_status')
       AND x.resolvido_por = v_usuario AND x.resolvido_em = now();
    IF NOT FOUND THEN
        RAISE EXCEPTION 'sem decisão nesta transação' USING ERRCODE = '42501';
    END IF;
    SELECT s.codigo INTO v_seg FROM public.seguradoras s WHERE s.nome = f.payload->>'seguradora';
    v_motivo := f.payload->>'motivo';
    IF f.tipo = 'match_nome' THEN
        -- o corretor que a decisão escolheu: 1º pré-marcado, n-ésimo candidato ou o do CNPJ
        v_esperado := CASE
            WHEN f.decisao = 'aprovar' AND f.payload->>'pre_aprovar' = 'true'
                THEN (f.payload->'candidatos'->0->>'corretor_id')::uuid
            WHEN f.decisao ~ '^aprovar:[1-9][0-9]{{0,5}}$'
                THEN (f.payload->'candidatos'->(substr(f.decisao, 9)::int - 1)
                      ->>'corretor_id')::uuid
            WHEN f.decisao ~ '^trocar:[0-9]+$'
                THEN (SELECT c.id FROM public.corretores c
                       WHERE c.tenant_id = v_tenant AND c.documento = substr(f.decisao, 8))
        END;
        v_status := 'cadastrado';
        v_fonte := 'manual';
        v_sobrescrever := false;
    ELSE
        IF f.decisao IS DISTINCT FROM 'aprovar'
           OR coalesce(v_motivo, 'status_desconhecido') = 'status_desconhecido' THEN
            RAISE EXCEPTION 'decisão sem efeito no vínculo' USING ERRCODE = '42501';
        END IF;
        v_esperado := f.corretor_id;
        v_status := CASE WHEN v_motivo = 'ausente_na_fonte' THEN 'sem_cadastro'
                         ELSE (f.payload->>'status_verificado')::public.status_vinculo END;
        -- espelha adapters.FONTES (ausente = portal); test_fontes_do_banco_batem_com_adapters
        v_fonte := CASE WHEN v_seg = 'mapfre' THEN 'csv' ELSE 'portal' END;
        v_sobrescrever := v_motivo = 'manual_diverge';
    END IF;
    IF v_seg IS NULL OR p_corretor IS NULL OR v_esperado IS DISTINCT FROM p_corretor THEN
        RAISE EXCEPTION 'corretor ou seguradora fora da decisão' USING ERRCODE = '42501';
    END IF;
    PERFORM 1 FROM public.corretores c
     WHERE c.tenant_id = v_tenant AND c.id = p_corretor AND c.anonimizado_em IS NULL
       FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'corretor indisponível' USING ERRCODE = 'CR409';
    END IF;
    IF NOT v_sobrescrever THEN
        -- vínculo manual mantém status e fonte; só ganha o código se não tinha
        UPDATE public.vinculos_seguradora v
           SET codigo_na_seguradora = coalesce(v.codigo_na_seguradora, f.payload->>'codigo')
         WHERE v.tenant_id = v_tenant AND v.corretor_id = p_corretor
           AND v.seguradora = v_seg AND v.fonte = 'manual';
        IF FOUND THEN
            RETURN;
        END IF;
    END IF;
    INSERT INTO public.vinculos_seguradora (tenant_id, corretor_id, seguradora,
           status_verificado, codigo_na_seguradora, fonte, verificado_em, verificado_por)
    VALUES (v_tenant, p_corretor, v_seg, v_status, f.payload->>'codigo', v_fonte, now(),
            v_usuario)
    ON CONFLICT (tenant_id, corretor_id, seguradora) DO UPDATE
       SET status_verificado = EXCLUDED.status_verificado,
           codigo_na_seguradora = coalesce(EXCLUDED.codigo_na_seguradora,
                                           vinculos_seguradora.codigo_na_seguradora),
           fonte = EXCLUDED.fonte, verificado_em = EXCLUDED.verificado_em,
           verificado_por = EXCLUDED.verificado_por;
END;
$$;
REVOKE ALL ON FUNCTION {ASSINATURA_GRAVAR} FROM PUBLIC;
GRANT EXECUTE ON FUNCTION {ASSINATURA_GRAVAR} TO crm_app;
"""

# Estado das linhas que a decisão do item pode mudar, lido do banco. Interna: só as funções
# abaixo (SECURITY DEFINER) a chamam; crm_app não executa.
REVISAO_ESTADO = """
CREATE FUNCTION public.revisao_estado(p_fila bigint) RETURNS jsonb
LANGUAGE sql STABLE SET search_path = pg_catalog, public, pg_temp AS $$
WITH f AS (
    SELECT x.*, s.codigo AS seg FROM public.fila_revisao x
      LEFT JOIN public.seguradoras s ON s.nome = x.payload->>'seguradora'
     WHERE x.tenant_id = public.app_current_tenant() AND x.id = p_fila
), alvos AS (  -- corretores cujo vínculo a decisão pode gravar
    SELECT f.corretor_id AS id FROM f WHERE f.tipo = 'divergencia_status'
    UNION
    SELECT (e->>'corretor_id')::uuid FROM f, jsonb_array_elements(
        CASE WHEN jsonb_typeof(f.payload->'candidatos') = 'array'
             THEN f.payload->'candidatos' ELSE '[]' END) e
     WHERE f.tipo = 'match_nome'
    UNION
    SELECT c.id FROM f JOIN public.corretores c ON c.tenant_id = f.tenant_id
       AND c.documento = substring(f.decisao FROM '^trocar:([0-9]+)$')
     WHERE f.tipo = 'match_nome'
)
SELECT jsonb_build_object(
    'corretor', (SELECT CASE
            WHEN f.tipo = 'divergencia_receita' THEN (
                SELECT jsonb_object_agg(k, to_jsonb(c)->k) FROM jsonb_object_keys(
                    CASE WHEN jsonb_typeof(f.payload->'campos') = 'object'
                         THEN f.payload->'campos' ELSE '{}' END) k
                 WHERE k IN ('nome', 'cidade', 'bairro'))
            WHEN f.tipo IN ('divergencia_susep', 'susep_faltando')
                THEN jsonb_build_object('susep', c.susep)
        END FROM public.corretores c WHERE c.tenant_id = f.tenant_id AND c.id = f.corretor_id),
    'alias', (SELECT jsonb_build_object('corretor_id', a.corretor_id,
                                        'status_revisao', a.status_revisao)
                FROM public.aliases_seguradora a
               WHERE f.tipo = 'match_nome' AND a.tenant_id = f.tenant_id
                 AND a.seguradora = f.seg AND a.codigo = f.payload->>'codigo'),
    'vinculos', (SELECT jsonb_object_agg(alvos.id, (
                    SELECT to_jsonb(v) FROM public.vinculos_seguradora v
                     WHERE v.tenant_id = f.tenant_id AND v.corretor_id = alvos.id
                       AND v.seguradora = f.seg))
                   FROM alvos WHERE alvos.id IS NOT NULL)
) FROM f
$$;
REVOKE ALL ON FUNCTION public.revisao_estado(bigint) FROM PUBLIC;
"""

# TimeZone fixo: to_jsonb(timestamptz) depende dele e antes/depois são comparados como texto.
REVISAO_REGISTRAR = f"""
CREATE FUNCTION public.revisao_registrar_estado(p_fila bigint) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
SET TimeZone = 'UTC' AS $$
DECLARE
    v_usuario uuid := public.app_current_usuario();
BEGIN
    IF v_usuario IS NULL OR public.app_current_papel() IS DISTINCT FROM 'gestor' THEN
        RAISE EXCEPTION 'sem permissão' USING ERRCODE = '42501';
    END IF;
    -- 1ª chamada (antes do efeito) grava antes; a seguinte (depois do efeito), depois
    UPDATE public.fila_revisao x
       SET antes = coalesce(x.antes, e.estado),
           depois = CASE WHEN x.antes IS NULL THEN NULL ELSE e.estado END
      FROM (SELECT public.revisao_estado(p_fila) AS estado) e
     WHERE x.tenant_id = public.app_current_tenant() AND x.id = p_fila
       AND x.tipo IN ({DESFAZIVEIS})
       AND x.resolvido_por = v_usuario AND x.resolvido_em = now();
    IF NOT FOUND THEN
        RAISE EXCEPTION 'sem decisão nesta transação' USING ERRCODE = '42501';
    END IF;
END;
$$;
REVOKE ALL ON FUNCTION public.revisao_registrar_estado(bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.revisao_registrar_estado(bigint) TO crm_app;
"""

REVISAO_DESFAZER = """
CREATE FUNCTION public.revisao_desfazer(p_fila bigint) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
SET TimeZone = 'UTC' AS $$
DECLARE
    v_tenant uuid := public.app_current_tenant();
    f public.fila_revisao%ROWTYPE;
    v_seg text;
    v_antes jsonb;
    v_depois jsonb;
    v_campos jsonb;
BEGIN
    IF public.app_current_usuario() IS NULL
       OR public.app_current_papel() IS DISTINCT FROM 'gestor' THEN
        RAISE EXCEPTION 'sem permissão' USING ERRCODE = '42501';
    END IF;
    SELECT * INTO f FROM public.fila_revisao x
     WHERE x.tenant_id = v_tenant AND x.id = p_fila FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'item não encontrado' USING ERRCODE = 'CR404';
    END IF;
    IF f.antes IS NULL OR f.depois IS NULL THEN
        RAISE EXCEPTION 'decisão final' USING ERRCODE = 'CR409';
    END IF;
    SELECT s.codigo INTO v_seg FROM public.seguradoras s WHERE s.nome = f.payload->>'seguradora';
    v_antes := CASE WHEN jsonb_typeof(f.antes->'vinculos') = 'object'
                    THEN f.antes->'vinculos' ELSE '{}' END;
    v_depois := CASE WHEN jsonb_typeof(f.depois->'vinculos') = 'object'
                     THEN f.depois->'vinculos' ELSE '{}' END;
    -- trava o que a decisão pode ter gravado antes de comparar
    PERFORM 1 FROM public.corretores c
     WHERE c.tenant_id = v_tenant AND c.id = f.corretor_id FOR UPDATE;
    PERFORM 1 FROM public.aliases_seguradora a
     WHERE f.tipo = 'match_nome' AND a.tenant_id = v_tenant AND a.seguradora = v_seg
       AND a.codigo = f.payload->>'codigo' FOR UPDATE;
    PERFORM 1 FROM public.vinculos_seguradora v
     WHERE v.tenant_id = v_tenant AND v.seguradora = v_seg
       AND v.corretor_id IN (SELECT k::uuid FROM jsonb_object_keys(v_depois) k) FOR UPDATE;
    IF public.revisao_estado(p_fila) IS DISTINCT FROM f.depois THEN
        RAISE EXCEPTION 'alterado depois da decisão' USING ERRCODE = 'CR409';
    END IF;
    -- restaura só o que a decisão mudou
    BEGIN
    IF f.antes->'corretor' IS DISTINCT FROM f.depois->'corretor'
       AND jsonb_typeof(f.antes->'corretor') = 'object' THEN
        v_campos := f.antes->'corretor';
        UPDATE public.corretores c
           SET nome = CASE WHEN v_campos ? 'nome' THEN v_campos->>'nome' ELSE c.nome END,
               cidade = CASE WHEN v_campos ? 'cidade' THEN v_campos->>'cidade' ELSE c.cidade END,
               bairro = CASE WHEN v_campos ? 'bairro' THEN v_campos->>'bairro' ELSE c.bairro END,
               susep = CASE WHEN v_campos ? 'susep' THEN v_campos->>'susep' ELSE c.susep END
         WHERE c.tenant_id = v_tenant AND c.id = f.corretor_id;
    END IF;
    IF f.antes->'alias' IS DISTINCT FROM f.depois->'alias'
       AND jsonb_typeof(f.antes->'alias') = 'object' THEN
        UPDATE public.aliases_seguradora a
           SET corretor_id = (f.antes->'alias'->>'corretor_id')::uuid,
               status_revisao = (f.antes->'alias'->>'status_revisao')::public.status_alias
         WHERE a.tenant_id = v_tenant AND a.seguradora = v_seg
           AND a.codigo = f.payload->>'codigo';
    END IF;
    DELETE FROM public.vinculos_seguradora v USING jsonb_each(v_antes) e
     WHERE e.value = 'null' AND e.value IS DISTINCT FROM v_depois->e.key
       AND v.tenant_id = v_tenant AND v.seguradora = v_seg AND v.corretor_id = e.key::uuid;
    INSERT INTO public.vinculos_seguradora
    SELECT r.* FROM jsonb_each(v_antes) e,
           jsonb_populate_record(NULL::public.vinculos_seguradora, nullif(e.value, 'null')) r
     WHERE e.value <> 'null' AND e.value IS DISTINCT FROM v_depois->e.key
       AND r.tenant_id = v_tenant AND r.seguradora = v_seg
    ON CONFLICT (tenant_id, corretor_id, seguradora) DO UPDATE
       SET status_planilha = EXCLUDED.status_planilha,
           status_verificado = EXCLUDED.status_verificado,
           codigo_na_seguradora = EXCLUDED.codigo_na_seguradora, fonte = EXCLUDED.fonte,
           verificado_em = EXCLUDED.verificado_em, verificado_por = EXCLUDED.verificado_por;
    EXCEPTION WHEN check_violation THEN
        -- o cadastro mudou depois (ex.: virou ativo e precisa da SUSEP que sairia)
        RAISE EXCEPTION 'alterado depois da decisão' USING ERRCODE = 'CR409';
    END;
    UPDATE public.fila_revisao x
       SET decisao = NULL, resolvido_por = NULL, resolvido_em = NULL, antes = NULL,
           depois = NULL
     WHERE x.tenant_id = v_tenant AND x.id = p_fila;
END;
$$;
REVOKE ALL ON FUNCTION public.revisao_desfazer(bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.revisao_desfazer(bigint) TO crm_app;
"""

# Tela de cadastro (spec 012): status do corretor numa seguradora. Q22: gestão em qualquer
# corretor, comercial só nos seus; demais papéis, nada.
ASSINATURA_MANUAL = "public.vinculo_gravar_manual(uuid, text, public.status_vinculo)"
VINCULO_GRAVAR_MANUAL = f"""
CREATE FUNCTION public.vinculo_gravar_manual(
    p_corretor uuid, p_seguradora text, p_status public.status_vinculo
) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
    v_papel text := public.app_current_papel();
    v_responsavel uuid;
    v_anonimizado timestamptz;
BEGIN
    IF v_usuario IS NULL OR v_papel IS NULL
       OR v_papel NOT IN ('gestor', 'administrativo', 'comercial') THEN
        RAISE EXCEPTION 'sem permissão' USING ERRCODE = '42501';
    END IF;
    SELECT c.responsavel_id, c.anonimizado_em INTO v_responsavel, v_anonimizado
      FROM public.corretores c
     WHERE c.tenant_id = v_tenant AND c.id = p_corretor
       FOR SHARE;
    -- inexistente/outro tenant e "não é meu" dão o mesmo erro: não revela existência
    IF NOT FOUND OR (v_papel = 'comercial' AND v_responsavel IS DISTINCT FROM v_usuario) THEN
        RAISE EXCEPTION 'sem permissão' USING ERRCODE = '42501';
    END IF;
    IF v_anonimizado IS NOT NULL THEN
        RAISE EXCEPTION 'corretor anonimizado' USING ERRCODE = 'CR409';
    END IF;
    IF p_status IS NULL
       OR NOT EXISTS (SELECT 1 FROM public.seguradoras s WHERE s.codigo = p_seguradora) THEN
        RAISE EXCEPTION 'seguradora ou status inválido' USING ERRCODE = 'CR422';
    END IF;
    INSERT INTO public.vinculos_seguradora (tenant_id, corretor_id, seguradora,
           status_verificado, fonte, verificado_em, verificado_por)
    VALUES (v_tenant, p_corretor, p_seguradora, p_status, 'manual', now(), v_usuario)
    ON CONFLICT (tenant_id, corretor_id, seguradora) DO UPDATE
       SET status_verificado = EXCLUDED.status_verificado, fonte = EXCLUDED.fonte,
           verificado_em = EXCLUDED.verificado_em, verificado_por = EXCLUDED.verificado_por;
END;
$$;
REVOKE ALL ON FUNCTION {ASSINATURA_MANUAL} FROM PUBLIC;
GRANT EXECUTE ON FUNCTION {ASSINATURA_MANUAL} TO crm_app;
"""

# shortcut: a 0008 não registrou o que inseriu; aqui vale "código nosso sem produção importada"
# (seguradora do portal anterior à 0008 sem produção ainda sairia no downgrade). Exato só se a
# 0008 for refeita.
REGISTRAR_SEGURADORAS = f"""
CREATE TABLE IF NOT EXISTS _seguradoras_da_0008 (codigo text PRIMARY KEY);
REVOKE ALL ON _seguradoras_da_0008 FROM crm_app;
INSERT INTO _seguradoras_da_0008 (codigo)
SELECT s.codigo FROM seguradoras s
 WHERE s.codigo IN ({", ".join(map(repr, M08.NOSSOS_CODIGOS))})
   AND NOT EXISTS (SELECT 1 FROM importacoes_producao i WHERE i.seguradora = s.codigo)
ON CONFLICT DO NOTHING;
"""


def upgrade() -> None:
    op.execute(REMARCAR_ANONIMIZADOS)
    repetidos = op.get_bind().execute(text(REPETIDOS_SQL)).all()
    if repetidos:  # nunca apaga item de revisão: alguém decide qual fica
        raise RuntimeError(
            "Upgrade 0008a recusado: itens repetidos na fila_revisao (tipo: excedentes) "
            + ", ".join(f"{t}: {n}" for t, n in repetidos)
        )
    op.execute(f"CREATE UNIQUE INDEX fila_revisao_chave ON fila_revisao ({CHAVE_FILA})")
    op.execute("ALTER TABLE fila_revisao ADD COLUMN antes jsonb, ADD COLUMN depois jsonb")
    op.execute(f"DROP FUNCTION {M08.ASSINATURA_REVISAO_VINCULO}")
    for sql in (
        REVISAO_GRAVAR_VINCULO,
        REVISAO_ESTADO,
        REVISAO_REGISTRAR,
        REVISAO_DESFAZER,
        VINCULO_GRAVAR_MANUAL,
    ):
        op.execute(sql)
    op.execute(M08.ANONIMIZAR.format(apagar=ANONIMIZAR_APAGAR, colunas=M08.ANONIMIZAR_COLUNAS_0008))
    op.execute("GRANT SELECT (ordem) ON seguradoras TO crm_app")
    op.execute(
        "ALTER TABLE corretores DROP CONSTRAINT corretores_ativo_susep,"
        f" ADD CONSTRAINT corretores_ativo_susep CHECK ({CHECK_SUSEP})"
    )
    op.execute(REGISTRAR_SEGURADORAS)


def downgrade() -> None:
    # _seguradoras_da_0008 fica: é o downgrade da 0008 que a lê e derruba.
    # o CHECK antigo exige SUSEP em todo ativo: recusa antes de mudar qualquer coisa
    sem_numero = (
        op.get_bind()
        .execute(
            text(
                "SELECT count(*) FROM corretores WHERE etapa = 'ativo' AND susep IS NULL"
                " AND anonimizado_em IS NULL"
            )
        )
        .scalar_one()
    )
    if sem_numero:
        raise RuntimeError(
            f"Downgrade da 0008a recusado: {sem_numero} corretor(es) ativo(s) sem número SUSEP"
            " (o CHECK anterior não os aceita)"
        )
    op.execute(
        "ALTER TABLE corretores DROP CONSTRAINT corretores_ativo_susep,"
        f" ADD CONSTRAINT corretores_ativo_susep CHECK ({CHECK_SUSEP_0003})"
    )
    op.execute("REVOKE SELECT (ordem) ON seguradoras FROM crm_app")
    op.execute(
        M08.ANONIMIZAR.format(
            apagar=M08.ANONIMIZAR_APAGAR_0008, colunas=M08.ANONIMIZAR_COLUNAS_0008
        )
    )
    for assinatura in (
        ASSINATURA_MANUAL,
        "public.revisao_desfazer(bigint)",
        "public.revisao_registrar_estado(bigint)",
        "public.revisao_estado(bigint)",
        ASSINATURA_GRAVAR,
    ):
        op.execute(f"DROP FUNCTION {assinatura}")
    op.execute(M08.REVISAO_GRAVAR_VINCULO)
    op.execute("ALTER TABLE fila_revisao DROP COLUMN antes, DROP COLUMN depois")
    op.execute("DROP INDEX fila_revisao_chave")
