"""Metas C3: ponto, banco de horas, espelho mensal e anonimização (spec 021c, #193)

Revision ID: 0040
Revises: 0038
Create Date: 2026-12-10

- ponto_jornadas: uma por membro e data_trabalho (data local da entrada), quatro instantes,
  versão otimista e origem (batida, manual, correcao, legado_migrado). O gatilho impede o
  titular sem editor de gravar instante diferente do relógio do banco (now()).
- ponto_eventos: trilha auditada (versão, origem, ator, antes/depois, motivo) e deduplicação por
  (ator, request_id) com o hash do pedido.
- ponto_jornadas_referencia: horários presumidos (C4), só exibidos onde falta ponto real.
- ponto_saldo_ancora: saldo consolidado por membro até a semana `desde` (exclusive).
- ponto_fechamentos: espelho por membro/competência/revisão; documento imutável; aceite só do
  titular; reaberto_em marca a revisão pendente de nova emissão após correção retroativa.
- ponto_semanas(): banco de horas encadeado (semana ISO, meta 42 h nos dias úteis vigentes a
  partir de max(início do ponto, active_from)); invoker, então a RLS vale.
- ponto_anonimizar_vencidos(): só crm_owner (CLI anonimizar-ponto), competências fechadas há
  mais de 5 anos.
- RLS SELECT de crm_app em todas: tenant e (titular ou editor de metas/ponto).
"""

from alembic import op

revision = "0040"
down_revision = "0038"
branch_labels = None
depends_on = None

TENANT = "tenant_id = (SELECT app_current_tenant())"
DONO_OU_EDITOR = (
    "(usuario_id = (SELECT app_current_usuario()) OR (SELECT app_current_editor_metas()))"
)
EDITOR = "(SELECT app_current_editor_metas())"

DDL = """
CREATE TABLE ponto_jornadas (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    usuario_id uuid NOT NULL,
    data_trabalho date NOT NULL,
    entrada_em timestamptz NOT NULL,
    almoco_saida_em timestamptz,
    almoco_volta_em timestamptz,
    saida_em timestamptz,
    -- regra de almoço da criação: sem intervalo registrado desconta 1 h
    almoco_fallback boolean NOT NULL DEFAULT true,
    versao integer NOT NULL DEFAULT 1 CHECK (versao >= 1),
    origem text NOT NULL CHECK (origem IN ('batida', 'manual', 'correcao', 'legado_migrado')),
    justificativa text CHECK (justificativa IS NULL OR length(justificativa) BETWEEN 1 AND 500),
    criado_por uuid,
    atualizado_por uuid,
    criado_em timestamptz NOT NULL DEFAULT now(),
    atualizado_em timestamptz NOT NULL DEFAULT now(),
    anonimizado_em timestamptz,
    FOREIGN KEY (tenant_id, usuario_id) REFERENCES usuarios (tenant_id, id),
    FOREIGN KEY (tenant_id, criado_por) REFERENCES usuarios (tenant_id, id),
    FOREIGN KEY (tenant_id, atualizado_por) REFERENCES usuarios (tenant_id, id),
    UNIQUE (tenant_id, usuario_id, data_trabalho),
    CHECK ((almoco_saida_em IS NULL) OR almoco_saida_em > entrada_em),
    CHECK ((almoco_volta_em IS NULL) OR (almoco_saida_em IS NOT NULL
                                         AND almoco_volta_em > almoco_saida_em)),
    CHECK ((saida_em IS NULL) OR (saida_em > coalesce(almoco_volta_em, almoco_saida_em, entrada_em)
                                  AND (almoco_saida_em IS NULL OR almoco_volta_em IS NOT NULL))),
    CHECK (anonimizado_em IS NOT NULL OR origem = 'legado_migrado' OR criado_por IS NOT NULL)
);
CREATE INDEX ponto_jornadas_abertas ON ponto_jornadas (tenant_id, usuario_id)
    WHERE saida_em IS NULL;

CREATE TABLE ponto_eventos (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    usuario_id uuid NOT NULL,
    jornada_id uuid NOT NULL REFERENCES ponto_jornadas (id),
    data_trabalho date NOT NULL,
    acao text NOT NULL CHECK (acao IN ('entrada', 'saida_almoco', 'volta_almoco', 'saida',
                                       'manual', 'correcao')),
    versao integer NOT NULL,
    origem text NOT NULL CHECK (origem IN ('batida', 'manual', 'correcao', 'legado_migrado')),
    ator_id uuid,
    request_id text CHECK (request_id IS NULL OR length(request_id) BETWEEN 8 AND 80),
    pedido_hash text,
    motivo text CHECK (motivo IS NULL OR length(motivo) BETWEEN 1 AND 500),
    antes jsonb,
    depois jsonb,
    em timestamptz NOT NULL DEFAULT now(),
    anonimizado_em timestamptz,
    FOREIGN KEY (tenant_id, usuario_id) REFERENCES usuarios (tenant_id, id),
    FOREIGN KEY (tenant_id, ator_id) REFERENCES usuarios (tenant_id, id),
    UNIQUE (tenant_id, ator_id, request_id),
    CHECK (anonimizado_em IS NOT NULL OR origem = 'legado_migrado'
           OR (ator_id IS NOT NULL AND request_id IS NOT NULL AND depois IS NOT NULL))
);
CREATE INDEX ponto_eventos_jornada ON ponto_eventos (jornada_id, versao);

CREATE TABLE ponto_jornadas_referencia (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    usuario_id uuid NOT NULL,
    data date NOT NULL,
    entrada time NOT NULL,
    almoco_saida time,
    almoco_volta time,
    saida time NOT NULL,
    FOREIGN KEY (tenant_id, usuario_id) REFERENCES usuarios (tenant_id, id),
    UNIQUE (tenant_id, usuario_id, data)
);

CREATE TABLE ponto_saldo_ancora (
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    usuario_id uuid NOT NULL,
    saldo_segundos bigint NOT NULL DEFAULT 0,
    desde date NOT NULL CHECK (extract(isodow FROM desde) = 1),  -- segunda-feira
    atualizado_em timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, usuario_id),
    FOREIGN KEY (tenant_id, usuario_id) REFERENCES usuarios (tenant_id, id)
);

CREATE TABLE ponto_fechamentos (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    usuario_id uuid,
    competencia date NOT NULL CHECK (extract(day FROM competencia) = 1),
    revisao integer NOT NULL CHECK (revisao >= 1),
    origem text NOT NULL DEFAULT 'crm' CHECK (origem IN ('crm', 'legado_migrado')),
    documento jsonb NOT NULL,
    segundos_trabalhados bigint NOT NULL,
    saldo_semanal_segundos bigint NOT NULL,
    solicitado_por uuid,
    solicitado_em timestamptz NOT NULL DEFAULT now(),
    assinado_por uuid,
    assinado_em timestamptz,
    reaberto_em timestamptz,
    anonimizado_em timestamptz,
    FOREIGN KEY (tenant_id, usuario_id) REFERENCES usuarios (tenant_id, id),
    FOREIGN KEY (tenant_id, solicitado_por) REFERENCES usuarios (tenant_id, id),
    FOREIGN KEY (tenant_id, assinado_por) REFERENCES usuarios (tenant_id, id),
    UNIQUE (tenant_id, usuario_id, competencia, revisao),
    CHECK (anonimizado_em IS NOT NULL OR (usuario_id IS NOT NULL
           AND (solicitado_por IS NOT NULL OR origem = 'legado_migrado'))),
    CHECK ((assinado_por IS NULL AND assinado_em IS NULL) OR assinado_em IS NOT NULL)
);

CREATE FUNCTION public.ponto_lock(p_tenant uuid, p_usuario uuid) RETURNS void
LANGUAGE sql SET search_path = pg_catalog, public, pg_temp AS $$
    SELECT pg_advisory_xact_lock(hashtextextended('ponto:' || p_tenant || ':' || p_usuario, 0))
$$;

-- Titular sem editor só grava instantes do relógio do banco; ninguém reescreve o passado
-- anonimizado nem muda dono/data de uma jornada.
CREATE FUNCTION public.ponto_jornadas_antes_gravar() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_editor boolean := coalesce(public.app_current_editor_metas(), false);
BEGIN
    IF current_user = 'crm_app' AND NOT v_editor THEN
        IF NEW.origem <> 'batida' OR NEW.justificativa IS NOT NULL
           OR (TG_OP = 'INSERT' AND NEW.entrada_em <> now())
           OR (TG_OP = 'UPDATE' AND (
                NEW.entrada_em <> OLD.entrada_em
             OR (NEW.almoco_saida_em IS DISTINCT FROM OLD.almoco_saida_em
                 AND (OLD.almoco_saida_em IS NOT NULL OR NEW.almoco_saida_em <> now()))
             OR (NEW.almoco_volta_em IS DISTINCT FROM OLD.almoco_volta_em
                 AND (OLD.almoco_volta_em IS NOT NULL OR NEW.almoco_volta_em <> now()))
             OR (NEW.saida_em IS DISTINCT FROM OLD.saida_em
                 AND (OLD.saida_em IS NOT NULL OR NEW.saida_em <> now())))) THEN
            RAISE EXCEPTION 'batida só com o relógio do banco' USING ERRCODE = 'CR403';
        END IF;
    END IF;
    IF TG_OP = 'UPDATE' AND (NEW.tenant_id, NEW.usuario_id) IS DISTINCT FROM
                            (OLD.tenant_id, OLD.usuario_id) THEN
        RAISE EXCEPTION 'jornada não muda de dono' USING ERRCODE = 'CR422';
    END IF;
    IF NEW.data_trabalho <> (NEW.entrada_em AT TIME ZONE 'America/Sao_Paulo')::date THEN
        RAISE EXCEPTION 'data de trabalho é a da entrada' USING ERRCODE = 'CR422';
    END IF;
    NEW.atualizado_em := now();
    RETURN NEW;
END;
$$;
CREATE TRIGGER ponto_jornadas_antes_gravar BEFORE INSERT OR UPDATE ON ponto_jornadas
FOR EACH ROW EXECUTE FUNCTION ponto_jornadas_antes_gravar();

-- Documento e totais imutáveis; aceite só pelo próprio titular; reabertura só pelo editor.
CREATE FUNCTION public.ponto_fechamentos_antes_alterar() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF current_user <> 'crm_app' THEN
        RETURN NEW;  -- crm_owner: anonimização e migração legada
    END IF;
    IF (NEW.id, NEW.tenant_id, NEW.usuario_id, NEW.competencia, NEW.revisao, NEW.origem,
        NEW.documento, NEW.segundos_trabalhados, NEW.saldo_semanal_segundos,
        NEW.solicitado_por, NEW.solicitado_em, NEW.anonimizado_em)
       IS DISTINCT FROM
       (OLD.id, OLD.tenant_id, OLD.usuario_id, OLD.competencia, OLD.revisao, OLD.origem,
        OLD.documento, OLD.segundos_trabalhados, OLD.saldo_semanal_segundos,
        OLD.solicitado_por, OLD.solicitado_em, OLD.anonimizado_em) THEN
        RAISE EXCEPTION 'espelho emitido é imutável' USING ERRCODE = 'CR409';
    END IF;
    IF (NEW.assinado_por, NEW.assinado_em) IS DISTINCT FROM (OLD.assinado_por, OLD.assinado_em)
       AND (OLD.assinado_em IS NOT NULL OR NEW.assinado_por IS DISTINCT FROM OLD.usuario_id
            OR NEW.assinado_por IS DISTINCT FROM public.app_current_usuario()) THEN
        RAISE EXCEPTION 'só o titular aceita o espelho' USING ERRCODE = 'CR403';
    END IF;
    IF NEW.reaberto_em IS DISTINCT FROM OLD.reaberto_em
       AND NOT coalesce(public.app_current_editor_metas(), false) THEN
        RAISE EXCEPTION 'só o editor reabre o espelho' USING ERRCODE = 'CR403';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER ponto_fechamentos_antes_alterar BEFORE UPDATE ON ponto_fechamentos
FOR EACH ROW EXECUTE FUNCTION ponto_fechamentos_antes_alterar();

-- Vigências efetivas de ponto: de = max(início do ponto, active_from). Definer porque a RLS de
-- metas_vigencias (C1) só mostra a quem tem código comercial ou é editor; a guarda repete a
-- regra do ponto (titular ou editor) para crm_app.
CREATE FUNCTION public.ponto_vigencias(p_tenant uuid, p_usuario uuid)
RETURNS TABLE (de date, ate date)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    WITH ini AS (
        SELECT coalesce(
            (SELECT d.valor FROM metas_programa_datas d
              WHERE d.tenant_id = p_tenant AND d.chave = 'inicio_ponto'
              ORDER BY d.id DESC LIMIT 1),
            (SELECT d.valor FROM metas_programa_datas d
              WHERE d.tenant_id = p_tenant AND d.chave = 'inicio_programa'
              ORDER BY d.id DESC LIMIT 1)) AS inicio
    )
    SELECT greatest(v.active_from, coalesce(ini.inicio, v.active_from)),
           coalesce(v.active_until, 'infinity'::date)
      FROM metas_vigencias v, ini
     WHERE v.tenant_id = p_tenant AND v.usuario_id = p_usuario AND v.tipo = 'ponto'
       AND (session_user <> 'crm_app'
            OR (p_tenant = public.app_current_tenant()
                AND (p_usuario = public.app_current_usuario()
                     OR coalesce(public.app_current_editor_metas(), false))))
     ORDER BY 1
$$;

-- Banco de horas encadeado até p_ate (inclusive). Esperado: 42 h/5 = 8h24 por dia útil
-- (seg-sex) vigente e <= p_ate; trabalhado: jornadas fechadas menos almoço real ou 1 h.
CREATE FUNCTION public.ponto_semanas(p_tenant uuid, p_usuario uuid, p_ate date)
RETURNS TABLE (semana date, trabalhado bigint, esperado bigint, delta bigint,
               saldo_abertura bigint, saldo_final bigint)
LANGUAGE sql STABLE SET search_path = pg_catalog, public, pg_temp AS $$
WITH anc AS (
    SELECT coalesce(max(a.saldo_segundos), 0) AS saldo, max(a.desde) AS desde
      FROM ponto_saldo_ancora a WHERE a.tenant_id = p_tenant AND a.usuario_id = p_usuario
), vig AS (
    SELECT v.de, v.ate FROM public.ponto_vigencias(p_tenant, p_usuario) v
), jor AS (
    SELECT j.data_trabalho AS d,
           greatest(0, extract(epoch FROM j.saida_em - j.entrada_em)::bigint
               - CASE WHEN j.almoco_volta_em IS NOT NULL
                      THEN extract(epoch FROM j.almoco_volta_em - j.almoco_saida_em)::bigint
                      WHEN j.almoco_fallback THEN 3600 ELSE 0 END) AS s
      FROM ponto_jornadas j
     WHERE j.tenant_id = p_tenant AND j.usuario_id = p_usuario AND j.saida_em IS NOT NULL
       AND j.data_trabalho <= p_ate
), lim AS (
    SELECT date_trunc('week', least((SELECT min(de) FROM vig WHERE de <= ate),
                                    (SELECT min(d) FROM jor)))::date AS primeira,
           date_trunc('week', p_ate)::date AS ultima, anc.desde, anc.saldo
      FROM anc
), sem AS (
    SELECT s::date AS semana
      FROM lim, generate_series(greatest(lim.primeira, coalesce(lim.desde, lim.primeira)),
                                lim.ultima, interval '1 week') s
     WHERE lim.primeira IS NOT NULL
), calc AS (
    SELECT sem.semana,
           coalesce((SELECT sum(jor.s) FROM jor
                      WHERE jor.d BETWEEN sem.semana AND sem.semana + 6), 0)::bigint AS trab,
           (30240 * (SELECT count(*) FROM generate_series(0, 4) k
                      WHERE sem.semana + k <= p_ate
                        AND EXISTS (SELECT 1 FROM vig
                                     WHERE sem.semana + k BETWEEN vig.de AND vig.ate)))::bigint
               AS esp
      FROM sem
)
SELECT c.semana, c.trab, c.esp, c.trab - c.esp,
       ((SELECT saldo FROM lim) + coalesce(sum(c.trab - c.esp) OVER (
           ORDER BY c.semana ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING), 0))::bigint,
       ((SELECT saldo FROM lim) + sum(c.trab - c.esp) OVER (
           ORDER BY c.semana ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW))::bigint
  FROM calc c ORDER BY c.semana
$$;

-- Retenção (spec 021, LGPD): competências fechadas há mais de 5 anos. Consolida o banco na
-- âncora (saldo corrente inalterado), limpa texto livre e autoria e esvazia espelhos.
CREATE FUNCTION public.ponto_anonimizar_vencidos(p_agora timestamptz DEFAULT now())
RETURNS integer
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_corte date := date_trunc('month', (p_agora AT TIME ZONE 'America/Sao_Paulo')::date
                                        - interval '5 years')::date;
    v_semana date := date_trunc('week', v_corte)::date;
    v_total integer := 0;
    v_n integer;
    r record;
    v_soma bigint;
BEGIN
    FOR r IN
        SELECT DISTINCT j.tenant_id, j.usuario_id FROM ponto_jornadas j
         WHERE j.data_trabalho < v_corte
        UNION
        SELECT v.tenant_id, v.usuario_id FROM metas_vigencias v
         WHERE v.tipo = 'ponto' AND v.active_from < v_corte
        ORDER BY 1, 2
    LOOP
        PERFORM public.ponto_lock(r.tenant_id, r.usuario_id);
        PERFORM 1 FROM ponto_saldo_ancora a
         WHERE a.tenant_id = r.tenant_id AND a.usuario_id = r.usuario_id FOR UPDATE;
        SELECT coalesce(sum(s.delta), 0) INTO v_soma
          FROM public.ponto_semanas(r.tenant_id, r.usuario_id, v_semana - 1) s;
        INSERT INTO ponto_saldo_ancora AS a (tenant_id, usuario_id, saldo_segundos, desde)
        VALUES (r.tenant_id, r.usuario_id, v_soma, v_semana)
        ON CONFLICT (tenant_id, usuario_id) DO UPDATE
           SET saldo_segundos = a.saldo_segundos + v_soma, desde = v_semana,
               atualizado_em = now()
         WHERE a.desde < v_semana;
    END LOOP;

    PERFORM 1 FROM ponto_jornadas j
     WHERE j.data_trabalho < v_corte AND j.anonimizado_em IS NULL
     ORDER BY j.tenant_id, j.usuario_id, j.id FOR UPDATE;
    UPDATE ponto_eventos e SET motivo = NULL, antes = NULL, depois = NULL, request_id = NULL,
           pedido_hash = NULL, ator_id = NULL, anonimizado_em = p_agora
     WHERE e.data_trabalho < v_corte AND e.anonimizado_em IS NULL;
    GET DIAGNOSTICS v_n = ROW_COUNT;
    v_total := v_total + v_n;
    UPDATE ponto_jornadas j SET justificativa = NULL, criado_por = NULL, atualizado_por = NULL,
           anonimizado_em = p_agora
     WHERE j.data_trabalho < v_corte AND j.anonimizado_em IS NULL;
    GET DIAGNOSTICS v_n = ROW_COUNT;
    v_total := v_total + v_n;

    PERFORM 1 FROM ponto_fechamentos f
     WHERE f.competencia < v_corte AND f.anonimizado_em IS NULL
     ORDER BY f.tenant_id, f.usuario_id, f.competencia, f.revisao FOR UPDATE;
    UPDATE ponto_fechamentos f SET documento = '{}'::jsonb, usuario_id = NULL,
           solicitado_por = NULL, assinado_por = NULL, anonimizado_em = p_agora
     WHERE f.competencia < v_corte AND f.anonimizado_em IS NULL;
    GET DIAGNOSTICS v_n = ROW_COUNT;
    RETURN v_total + v_n;
END;
$$;
"""

TABELAS = (
    "ponto_jornadas",
    "ponto_eventos",
    "ponto_jornadas_referencia",
    "ponto_saldo_ancora",
    "ponto_fechamentos",
)

POLITICAS = f"""
CREATE POLICY ponto_jornadas_ler ON ponto_jornadas FOR SELECT TO crm_app
    USING ({TENANT} AND {DONO_OU_EDITOR});
CREATE POLICY ponto_jornadas_inserir ON ponto_jornadas FOR INSERT TO crm_app
    WITH CHECK ({TENANT} AND {DONO_OU_EDITOR});
CREATE POLICY ponto_jornadas_alterar ON ponto_jornadas FOR UPDATE TO crm_app
    USING ({TENANT} AND {DONO_OU_EDITOR}) WITH CHECK ({TENANT} AND {DONO_OU_EDITOR});
CREATE POLICY ponto_eventos_ler ON ponto_eventos FOR SELECT TO crm_app
    USING ({TENANT} AND {DONO_OU_EDITOR});
CREATE POLICY ponto_eventos_inserir ON ponto_eventos FOR INSERT TO crm_app
    WITH CHECK ({TENANT} AND {DONO_OU_EDITOR} AND ator_id = (SELECT app_current_usuario()));
CREATE POLICY ponto_referencia_ler ON ponto_jornadas_referencia FOR SELECT TO crm_app
    USING ({TENANT} AND {DONO_OU_EDITOR});
CREATE POLICY ponto_ancora_ler ON ponto_saldo_ancora FOR SELECT TO crm_app
    USING ({TENANT} AND {DONO_OU_EDITOR});
CREATE POLICY ponto_fechamentos_ler ON ponto_fechamentos FOR SELECT TO crm_app
    USING ({TENANT} AND {DONO_OU_EDITOR});
CREATE POLICY ponto_fechamentos_inserir ON ponto_fechamentos FOR INSERT TO crm_app
    WITH CHECK ({TENANT} AND {EDITOR} AND solicitado_por = (SELECT app_current_usuario()));
CREATE POLICY ponto_fechamentos_alterar ON ponto_fechamentos FOR UPDATE TO crm_app
    USING ({TENANT} AND {DONO_OU_EDITOR}) WITH CHECK ({TENANT} AND {DONO_OU_EDITOR});

GRANT SELECT ON ponto_jornadas, ponto_eventos, ponto_jornadas_referencia, ponto_saldo_ancora,
    ponto_fechamentos TO crm_app;
GRANT INSERT ON ponto_jornadas, ponto_eventos, ponto_fechamentos TO crm_app;
GRANT UPDATE (entrada_em, almoco_saida_em, almoco_volta_em, saida_em, versao, origem,
    justificativa, atualizado_por) ON ponto_jornadas TO crm_app;
GRANT UPDATE (assinado_por, assinado_em, reaberto_em) ON ponto_fechamentos TO crm_app;
REVOKE ALL ON SEQUENCE ponto_eventos_id_seq FROM crm_app;

REVOKE ALL ON FUNCTION public.ponto_anonimizar_vencidos(timestamptz)
    FROM PUBLIC, crm_app, crm_auth, crm_publico;
REVOKE ALL ON FUNCTION public.ponto_semanas(uuid, uuid, date), public.ponto_lock(uuid, uuid),
    public.ponto_vigencias(uuid, uuid) FROM PUBLIC, crm_auth, crm_publico;
GRANT EXECUTE ON FUNCTION public.ponto_semanas(uuid, uuid, date), public.ponto_lock(uuid, uuid),
    public.ponto_vigencias(uuid, uuid) TO crm_app;
"""


def upgrade() -> None:
    op.execute(DDL)
    for tabela in TABELAS:
        op.execute(f"ALTER TABLE {tabela} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {tabela} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {tabela}_funcoes ON {tabela} TO crm_owner"
            " USING (true) WITH CHECK (true)"
        )
        op.execute(f"REVOKE ALL ON {tabela} FROM PUBLIC, crm_app, crm_auth, crm_publico")
    op.execute(POLITICAS)


def downgrade() -> None:
    op.execute("DROP TABLE " + ", ".join(reversed(TABELAS)))
    op.execute(
        "DROP FUNCTION public.ponto_anonimizar_vencidos(timestamptz),"
        " public.ponto_semanas(uuid, uuid, date), public.ponto_lock(uuid, uuid),"
        " public.ponto_vigencias(uuid, uuid),"
        " public.ponto_jornadas_antes_gravar(), public.ponto_fechamentos_antes_alterar()"
    )
