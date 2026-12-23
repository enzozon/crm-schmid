"""Justos: o mês fecha na primeira coleta conferida do primeiro dia útil (spec 045, regra 7, #488)

Revision ID: 0091
Revises: 0090
Create Date: 2026-12-23

- justos_fechamentos: a primeira competência aberta da Justos em cada tenant. Antes a abertura saía
  do calendário (o mês anterior fechava ao fim do dia 1); agora só avança com uma posição
  conferida, lida no primeiro dia útil do mês seguinte ou depois. O crm_app só lê.
- justos_fechar: chamada por justos_renda_publicar_meses, comum ao editor e à coleta. Automática
  suspensa não publica e, por isso, não fecha.
- justos_abertura: usada por publicar, despublicar, excluir manual e pela API. Sem posição no
  tenant, vale o calendário; a primeira posição guarda a abertura daquele dia.
- Dia útil: segunda a sexta fora de feriados_nacionais (0070), que inclui Carnaval e Corpus Christi.
- Só a Justos muda: janela_venda e o fechamento das outras seguradoras seguem iguais.
- justos_apolices.nunca_contou: a apólice sumiu do extrato com o mês da emissão aberto; não
  desconta depois que ele fechar.
- A subida guarda a abertura da regra antiga: mês já fechado não reabre. A descida devolve as
  funções anteriores, lidas dos arquivos delas; pelo calendário nenhum mês fica aberto por mais
  tempo do que o dia 1.
"""

import importlib.util
from pathlib import Path
from types import ModuleType

from alembic import op

revision = "0091"
down_revision = "0090"
branch_labels = None
depends_on = None


def _migracao(arquivo: str) -> ModuleType:
    caminho = Path(__file__).with_name(arquivo)
    spec = importlib.util.spec_from_file_location(f"migracao_{caminho.stem}", caminho)
    assert spec and spec.loader
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


M0083 = _migracao("0083_justos_exclusao_mes_a_mes.py")
M0085 = _migracao("0085_justos_automatica.py")
ABERTURA: str = M0083.ABERTURA
HOJE = "(now() AT TIME ZONE 'America/Sao_Paulo')::date"
TENANT = "tenant_id = (SELECT app_current_tenant())"

DDL = f"""
ALTER TABLE justos_apolices ADD COLUMN nunca_contou boolean NOT NULL DEFAULT false;

CREATE TABLE justos_fechamentos (
    tenant_id uuid PRIMARY KEY REFERENCES inquilinos (id),
    aberta_desde date NOT NULL CHECK (extract(day FROM aberta_desde) = 1),
    atualizado_em timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE justos_fechamentos ENABLE ROW LEVEL SECURITY;
ALTER TABLE justos_fechamentos FORCE ROW LEVEL SECURITY;
CREATE POLICY operador ON justos_fechamentos TO crm_owner USING (true) WITH CHECK (true);
CREATE POLICY leitura ON justos_fechamentos FOR SELECT TO crm_app USING ({TENANT});
REVOKE ALL ON justos_fechamentos FROM PUBLIC, crm_app, crm_auth, crm_publico;
GRANT SELECT ON justos_fechamentos TO crm_app;

INSERT INTO justos_fechamentos (tenant_id, aberta_desde)
SELECT DISTINCT tenant_id, {ABERTURA} FROM justos_renda_importacoes;

CREATE FUNCTION public.justos_primeiro_dia_util(p_mes date) RETURNS date
LANGUAGE sql STABLE SET search_path = pg_catalog, public, pg_temp AS $$
    SELECT min(d)::date
      FROM generate_series(p_mes::timestamp, p_mes + interval '14 days', interval '1 day') d
     WHERE extract(isodow FROM d) < 6
       AND NOT EXISTS (SELECT 1 FROM public.feriados_nacionais f WHERE f.data = d::date)
$$;

CREATE FUNCTION public.justos_abertura(p_tenant uuid) RETURNS date
LANGUAGE sql STABLE SET search_path = pg_catalog, public, pg_temp AS $$
    SELECT coalesce(
        (SELECT f.aberta_desde FROM public.justos_fechamentos f WHERE f.tenant_id = p_tenant),
        (SELECT (m.mes - CASE WHEN {HOJE} <= public.justos_primeiro_dia_util(m.mes)
                              THEN interval '1 month' ELSE interval '0' END)::date
           FROM (SELECT date_trunc('month', {HOJE})::date AS mes) m))
$$;

CREATE FUNCTION public.justos_guardar_abertura() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    INSERT INTO public.justos_fechamentos (tenant_id, aberta_desde)
    VALUES (NEW.tenant_id, public.justos_abertura(NEW.tenant_id))
    ON CONFLICT (tenant_id) DO NOTHING;
    RETURN NULL;
END $$;
CREATE TRIGGER justos_guardar_abertura AFTER INSERT ON justos_renda_importacoes
    FOR EACH ROW EXECUTE FUNCTION justos_guardar_abertura();

-- Quem chama já conferiu a permissão, a homologação e tem a trava do tenant.
CREATE FUNCTION public.justos_fechar(p_tenant uuid, p_id uuid, p_operador text) RETURNS void
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    r public.justos_renda_importacoes%ROWTYPE;
    v_dia date;
    v_antes date;
    v_mes date;
BEGIN
    SELECT * INTO STRICT r FROM public.justos_renda_importacoes
     WHERE id = p_id AND tenant_id = p_tenant;
    v_dia := least(r.fim, (r.gerado_em AT TIME ZONE 'America/Sao_Paulo')::date);
    v_mes := date_trunc('month', v_dia)::date;
    IF v_dia < public.justos_primeiro_dia_util(v_mes) THEN
        v_mes := (v_mes - interval '1 month')::date;
    END IF;
    v_antes := public.justos_abertura(p_tenant);
    -- Com apólices guardadas, só fecha o que saiu delas: a posição (arquivo nunca confere) e a que
    -- outro titular deixou publicada no mês. Senão o desconto ou o crédito voltaria em dobro.
    IF EXISTS (SELECT 1 FROM public.justos_apolices a WHERE a.tenant_id = p_tenant)
       AND (NOT r.com_apolices OR EXISTS (
            SELECT 1 FROM public.justos_renda_competencias c
              JOIN public.justos_renda_importacoes i
                ON i.tenant_id = c.tenant_id AND i.id = c.importacao_id
             WHERE c.tenant_id = p_tenant AND c.competencia >= v_antes
               AND c.competencia < v_mes AND NOT i.com_apolices)) THEN
        RETURN;
    END IF;
    -- A coleta não fecha mês sem publicação (nem a de zero) nem lançamento manual: fecharia vazio.
    IF p_operador = 'coleta-justos' AND EXISTS (
        SELECT 1 FROM generate_series(v_antes::timestamp, v_mes - interval '1 month',
                                      interval '1 month') g(m)
         WHERE NOT EXISTS (SELECT 1 FROM public.justos_renda_competencias c
                    WHERE c.tenant_id = p_tenant AND c.competencia = g.m::date)
           AND NOT EXISTS (SELECT 1 FROM public.metas_vendas v
                    WHERE v.tenant_id = p_tenant AND v.seguradora_codigo = 'justos'
                      AND date_trunc('month', v.data) = g.m)
           AND NOT EXISTS (SELECT 1 FROM public.metas_acumulados a
                    WHERE a.tenant_id = p_tenant AND a.seguradora_codigo = 'justos'
                      AND date_trunc('month', a.data) = g.m)) THEN
        RETURN;
    END IF;
    UPDATE public.justos_fechamentos SET aberta_desde = v_mes, atualizado_em = clock_timestamp()
     WHERE tenant_id = p_tenant AND aberta_desde < v_mes;
    IF FOUND THEN
        INSERT INTO public.auditoria_metas (tenant_id, alvo_id, operador, antes, depois)
        VALUES (p_tenant, r.usuario_id, p_operador,
                jsonb_build_object('justos_aberta_desde', v_antes),
                jsonb_build_object('justos_fechada',
                    jsonb_build_object('importacao', p_id, 'aberta_desde', v_mes)));
    END IF;
END $$;
REVOKE ALL ON FUNCTION public.justos_primeiro_dia_util(date), public.justos_abertura(uuid),
    public.justos_guardar_abertura(), public.justos_fechar(uuid, uuid, text)
    FROM PUBLIC, crm_app, crm_auth, crm_publico;
GRANT EXECUTE ON FUNCTION public.justos_primeiro_dia_util(date), public.justos_abertura(uuid)
    TO crm_app;
"""

FECHAR = """PERFORM public.justos_fechar(p_tenant, p_id,
            CASE WHEN p_automatica THEN 'coleta-justos' ELSE 'editor:' || p_usuario END);
        RETURN v_puladas;"""


def _anteriores() -> tuple[str, str, str]:
    """publicar_meses, despublicar e excluir manual como a 0090 as deixou."""

    def funcao(ddl: str, nome: str) -> str:
        inicio = ddl.index(f"FUNCTION public.{nome}(")
        fim = ddl.index("END $$;", inicio) + len("END $$;")
        return f"CREATE OR REPLACE {ddl[inicio:fim]}\n"

    funcoes = (
        funcao(M0085.DDL, "justos_renda_publicar_meses"),
        funcao(M0085.DDL, "justos_renda_despublicar"),
        funcao(M0083.DDL, "justos_manual_excluir"),
    )
    assert all(f.count(ABERTURA) == 1 for f in funcoes)
    return funcoes


def upgrade() -> None:
    publicar, *outras = _anteriores()
    assert publicar.count("RETURN v_puladas;") == 3
    publicar = publicar.replace(ABERTURA, "public.justos_abertura(p_tenant)").replace(
        "RETURN v_puladas;", FECHAR
    )
    op.execute(
        DDL
        + publicar
        + "".join(f.replace(ABERTURA, "public.justos_abertura(v_tenant)") for f in outras)
    )


def downgrade() -> None:
    op.execute(
        "".join(_anteriores())
        + """
    DROP TRIGGER justos_guardar_abertura ON justos_renda_importacoes;
    DROP FUNCTION public.justos_fechar(uuid, uuid, text), public.justos_guardar_abertura(),
        public.justos_abertura(uuid), public.justos_primeiro_dia_util(date);
    DROP TABLE justos_fechamentos;
    ALTER TABLE justos_apolices DROP COLUMN nunca_contou;
    """
    )
