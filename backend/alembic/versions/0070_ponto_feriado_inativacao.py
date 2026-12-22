"""Ponto: feriado nacional sem hora devida e dia sem batida a justificar; aprovação de inativação
(specs 021c e 011, #388)

Revision ID: 0070
Revises: 0069
Create Date: 2026-12-22

- feriados_nacionais: catálogo público (só leitura para crm_app), semeado de
  app.base_corretores.dias_uteis.feriados_nacionais; ponto_semanas e a âncora da anonimização
  leem a mesma lista.
- ponto_dias_decisoes: decisão do editor sobre dia útil sem batida (abonado ou falta). Só
  INSERT: vale a última linha do dia e as anteriores são a trilha de auditoria.
- ponto_semanas: o dia útil vigente só gera 8h24 se tem jornada ou foi decidido como falta, e
  nunca em feriado nacional.
- ponto_dias_sem_batida(): dias úteis vigentes sem jornada, com a decisão vigente; invoker.
- ponto_anonimizar_vencidos(): também limpa motivo e autoria das decisões vencidas.
- solicitacoes_inativacao: quem decidiu, quando, motivo e etapa anterior do corretor. Só o
  gestor decide, em nome próprio, e a decisão é final (a política deixa de alcançar a linha).
"""

from alembic import op
from app.base_corretores.dias_uteis import feriados_nacionais

revision = "0070"
down_revision = "0069"
branch_labels = None
depends_on = None

# shortcut: catálogo até 2100; semear mais anos em outra migração se o sistema chegar lá.
ANOS = range(2015, 2101)

TENANT = "tenant_id = (SELECT app_current_tenant())"
PAPEL = "(SELECT app_current_papel())"
USUARIO = "(SELECT app_current_usuario())"
LEITURA = f"{TENANT} AND {PAPEL} IN ('gestor', 'administrativo', 'comercial')"
SO_GESTOR = f"{TENANT} AND {PAPEL} = 'gestor'"
DONO_OU_EDITOR = f"(usuario_id = {USUARIO} OR (SELECT app_current_editor_metas()))"

# Corpos da 0039; __DEVIDO__ e __DECISOES__ vazios reproduzem a versão original (downgrade).
SEMANAS = """
CREATE OR REPLACE FUNCTION public.ponto_semanas(p_tenant uuid, p_usuario uuid, p_ate date)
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
                                     WHERE sem.semana + k BETWEEN vig.de AND vig.ate)
__DEVIDO__))::bigint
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
"""
DEVIDO = """                        AND NOT EXISTS (SELECT 1 FROM feriados_nacionais f
                                         WHERE f.data = sem.semana + k)
                        AND (EXISTS (SELECT 1 FROM ponto_jornadas j
                                      WHERE j.tenant_id = p_tenant AND j.usuario_id = p_usuario
                                        AND j.data_trabalho = sem.semana + k)
                             OR (SELECT x.decisao FROM ponto_dias_decisoes x
                                  WHERE x.tenant_id = p_tenant AND x.usuario_id = p_usuario
                                    AND x.data = sem.semana + k
                                  ORDER BY x.id DESC LIMIT 1) = 'falta')"""

ANONIMIZAR = """
CREATE OR REPLACE FUNCTION public.ponto_anonimizar_vencidos(p_agora timestamptz DEFAULT now())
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

__DECISOES__    PERFORM 1 FROM ponto_fechamentos f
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
DECISOES = """    UPDATE ponto_dias_decisoes x SET motivo = NULL, decidido_por = NULL,
           anonimizado_em = p_agora
     WHERE x.data < v_corte AND x.anonimizado_em IS NULL;
    GET DIAGNOSTICS v_n = ROW_COUNT;
    v_total := v_total + v_n;

"""

PONTO = f"""
CREATE TABLE feriados_nacionais (data date PRIMARY KEY);
REVOKE ALL ON feriados_nacionais FROM PUBLIC, crm_app, crm_auth, crm_publico;
GRANT SELECT ON feriados_nacionais TO crm_app;

CREATE TABLE ponto_dias_decisoes (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    usuario_id uuid NOT NULL,
    data date NOT NULL,
    decisao text NOT NULL CHECK (decisao IN ('abonado', 'falta')),
    motivo text CHECK (motivo IS NULL OR length(motivo) BETWEEN 1 AND 500),
    decidido_por uuid,
    criado_em timestamptz NOT NULL DEFAULT now(),
    anonimizado_em timestamptz,
    FOREIGN KEY (tenant_id, usuario_id) REFERENCES usuarios (tenant_id, id),
    FOREIGN KEY (tenant_id, decidido_por) REFERENCES usuarios (tenant_id, id),
    CHECK (anonimizado_em IS NOT NULL OR (motivo IS NOT NULL AND decidido_por IS NOT NULL))
);
CREATE INDEX ponto_dias_decisoes_dia ON ponto_dias_decisoes (tenant_id, usuario_id, data, id);
ALTER TABLE ponto_dias_decisoes ENABLE ROW LEVEL SECURITY;
ALTER TABLE ponto_dias_decisoes FORCE ROW LEVEL SECURITY;
REVOKE ALL ON ponto_dias_decisoes FROM PUBLIC, crm_app, crm_auth, crm_publico;
REVOKE ALL ON SEQUENCE ponto_dias_decisoes_id_seq FROM crm_app;
CREATE POLICY ponto_dias_decisoes_funcoes ON ponto_dias_decisoes TO crm_owner
    USING (true) WITH CHECK (true);
CREATE POLICY ponto_dias_decisoes_ler ON ponto_dias_decisoes FOR SELECT TO crm_app
    USING ({TENANT} AND {DONO_OU_EDITOR});
CREATE POLICY ponto_dias_decisoes_inserir ON ponto_dias_decisoes FOR INSERT TO crm_app
    WITH CHECK ({TENANT} AND (SELECT app_current_editor_metas()) AND decidido_por = {USUARIO});
GRANT SELECT, INSERT (tenant_id, usuario_id, data, decisao, motivo, decidido_por)
    ON ponto_dias_decisoes TO crm_app;

CREATE FUNCTION public.ponto_dias_sem_batida(p_tenant uuid, p_usuario uuid, p_ate date)
RETURNS TABLE (data date, decisao text, motivo text)
LANGUAGE sql STABLE SET search_path = pg_catalog, public, pg_temp AS $$
    WITH anc AS (
        SELECT max(a.desde) AS desde FROM ponto_saldo_ancora a
         WHERE a.tenant_id = p_tenant AND a.usuario_id = p_usuario
    ), dias AS (
        SELECT DISTINCT g::date AS d
          FROM anc, public.ponto_vigencias(p_tenant, p_usuario) v,
               generate_series(greatest(v.de, coalesce(anc.desde, v.de)),
                               least(v.ate, p_ate), interval '1 day') g
    )
    SELECT dias.d, u.decisao, u.motivo
      FROM dias LEFT JOIN LATERAL (
           SELECT x.decisao, x.motivo FROM ponto_dias_decisoes x
            WHERE x.tenant_id = p_tenant AND x.usuario_id = p_usuario AND x.data = dias.d
            ORDER BY x.id DESC LIMIT 1) u ON true
     WHERE extract(isodow FROM dias.d) < 6
       AND NOT EXISTS (SELECT 1 FROM feriados_nacionais f WHERE f.data = dias.d)
       AND NOT EXISTS (SELECT 1 FROM ponto_jornadas j
                        WHERE j.tenant_id = p_tenant AND j.usuario_id = p_usuario
                          AND j.data_trabalho = dias.d)
     ORDER BY dias.d
$$;
REVOKE ALL ON FUNCTION public.ponto_dias_sem_batida(uuid, uuid, date)
    FROM PUBLIC, crm_auth, crm_publico;
GRANT EXECUTE ON FUNCTION public.ponto_dias_sem_batida(uuid, uuid, date) TO crm_app;
"""

INATIVACAO = f"""
ALTER TABLE solicitacoes_inativacao
    ADD COLUMN decidido_por uuid,
    ADD COLUMN decidido_em timestamptz,
    ADD COLUMN motivo_decisao text
        CHECK (motivo_decisao IS NULL OR length(btrim(motivo_decisao)) BETWEEN 1 AND 500),
    ADD COLUMN etapa_anterior etapa_corretor,
    ADD FOREIGN KEY (tenant_id, decidido_por) REFERENCES usuarios (tenant_id, id),
    -- NOT VALID: linha decidida antes desta migração não tem autor registrado
    ADD CONSTRAINT solicitacoes_inativacao_decisao CHECK (
        CASE status
            WHEN 'pendente' THEN num_nonnulls(decidido_por, decidido_em, motivo_decisao) = 0
            WHEN 'aprovada' THEN num_nonnulls(decidido_por, decidido_em) = 2
            ELSE num_nonnulls(decidido_por, decidido_em, motivo_decisao) = 3
        END) NOT VALID;
DROP POLICY solicitacoes_inativacao_aprovar ON solicitacoes_inativacao;
CREATE POLICY solicitacoes_inativacao_aprovar ON solicitacoes_inativacao FOR UPDATE
    USING ({LEITURA} AND status = 'pendente')
    WITH CHECK ({SO_GESTOR} AND status <> 'pendente' AND decidido_por = {USUARIO}
                AND decidido_em = now());
GRANT UPDATE (decidido_por, decidido_em, motivo_decisao, etapa_anterior)
    ON solicitacoes_inativacao TO crm_app;
"""

INATIVACAO_VOLTA = f"""
DROP POLICY solicitacoes_inativacao_aprovar ON solicitacoes_inativacao;
CREATE POLICY solicitacoes_inativacao_aprovar ON solicitacoes_inativacao FOR UPDATE
    USING ({LEITURA}) WITH CHECK ({SO_GESTOR});
ALTER TABLE solicitacoes_inativacao
    DROP CONSTRAINT solicitacoes_inativacao_decisao,
    DROP COLUMN decidido_por, DROP COLUMN decidido_em, DROP COLUMN motivo_decisao,
    DROP COLUMN etapa_anterior;
"""


def upgrade() -> None:
    op.execute(PONTO)
    dias = sorted(d for ano in ANOS for d in feriados_nacionais(ano))
    op.execute(
        "INSERT INTO feriados_nacionais VALUES " + ", ".join(f"('{d.isoformat()}')" for d in dias)
    )
    op.execute(SEMANAS.replace("__DEVIDO__", DEVIDO))
    op.execute(ANONIMIZAR.replace("__DECISOES__", DECISOES))
    op.execute(INATIVACAO)


def downgrade() -> None:
    op.execute(INATIVACAO_VOLTA)
    op.execute(ANONIMIZAR.replace("__DECISOES__", ""))
    op.execute(SEMANAS.replace("\n__DEVIDO__", ""))
    op.execute("DROP FUNCTION public.ponto_dias_sem_batida(uuid, uuid, date)")
    op.execute("DROP TABLE ponto_dias_decisoes, feriados_nacionais")
