"""Localização das corretoras, posição no ranking e contador de aberturas do mapa (spec 049)

Revision ID: 0097
Revises: 0092
Create Date: 2026-12-23

- corretor_localizacao: uma coordenada por corretor, gravada só pelo operador (crm_owner). A
  leitura segue a carteira. O gatilho recusa precisão 1 a 3 para CPF e corretor anonimizado.
- Mudou endereço ou tipo de pessoa, ou anonimizou: a coordenada sai na mesma transação.
- producao_posicoes: posição geral e na região, só das corretoras que a sessão pode ver.
- mapa_aberturas e mapa_abrir(): até 300 aberturas por dia, com incremento atômico. O dia é o da
  cota do Google, que reinicia à meia-noite do Pacífico.
- A descida apaga as duas tabelas: a coordenada é recalculável e o contador vale por um dia.
"""

from alembic import op

revision = "0097"
down_revision = "0092"
branch_labels = None
depends_on = None

TENANT = "tenant_id = (SELECT app_current_tenant())"
PAPEL = "(SELECT app_current_papel())"
DA_CARTEIRA = (
    f"({PAPEL} IN ('gestor', 'administrativo')"
    f" OR ({PAPEL} = 'comercial' AND c.responsavel_id = (SELECT app_current_usuario())))"
)
ENDERECO = (
    "tipo",
    "cep",
    "logradouro",
    "numero",
    "bairro",
    "cidade",
    "uf",
    "bairro_receita",
    "municipio_receita",
    "uf_receita",
    "anonimizado_em",
)

DDL = f"""
CREATE TABLE corretor_localizacao (
    corretor_id uuid PRIMARY KEY,
    tenant_id uuid NOT NULL,
    latitude numeric(9, 6) NOT NULL CHECK (latitude BETWEEN -90 AND 90),
    longitude numeric(9, 6) NOT NULL CHECK (longitude BETWEEN -180 AND 180),
    precisao smallint NOT NULL CHECK (precisao BETWEEN 1 AND 5),
    endereco_hash text NOT NULL CHECK (endereco_hash ~ '^[a-f0-9]{{64}}$'),
    calculado_em timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id, corretor_id) REFERENCES corretores (tenant_id, id) ON DELETE CASCADE
);
CREATE TABLE mapa_aberturas (
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    dia date NOT NULL,
    total integer NOT NULL CHECK (total BETWEEN 1 AND 300),
    PRIMARY KEY (tenant_id, dia)
);
ALTER TABLE corretor_localizacao ENABLE ROW LEVEL SECURITY;
ALTER TABLE corretor_localizacao FORCE ROW LEVEL SECURITY;
ALTER TABLE mapa_aberturas ENABLE ROW LEVEL SECURITY;
ALTER TABLE mapa_aberturas FORCE ROW LEVEL SECURITY;
CREATE POLICY corretor_localizacao_funcoes ON corretor_localizacao TO crm_owner
    USING (true) WITH CHECK (true);
CREATE POLICY mapa_aberturas_funcoes ON mapa_aberturas TO crm_owner
    USING (true) WITH CHECK (true);
CREATE POLICY corretor_localizacao_ver ON corretor_localizacao FOR SELECT TO crm_app
    USING ({TENANT} AND EXISTS (
        SELECT 1 FROM corretores c
         WHERE c.tenant_id = corretor_localizacao.tenant_id
           AND c.id = corretor_localizacao.corretor_id
           AND c.anonimizado_em IS NULL AND {DA_CARTEIRA}));
REVOKE ALL ON corretor_localizacao, mapa_aberturas FROM PUBLIC, crm_app, crm_auth, crm_publico;
GRANT SELECT (tenant_id, corretor_id, latitude, longitude, precisao, calculado_em)
    ON corretor_localizacao TO crm_app;

CREATE FUNCTION public.corretor_localizacao_conferir() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tipo public.tipo_pessoa;
BEGIN
    -- FOR SHARE: não corre com a troca de tipo nem com a anonimização
    SELECT c.tipo INTO v_tipo FROM public.corretores c
     WHERE c.tenant_id = NEW.tenant_id AND c.id = NEW.corretor_id AND c.anonimizado_em IS NULL
       FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'corretor indisponível para localização' USING ERRCODE = 'CR409';
    END IF;
    IF v_tipo = 'pf' AND NEW.precisao < 4 THEN
        RAISE EXCEPTION 'CPF só com localidade ou município' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER conferir BEFORE INSERT OR UPDATE ON corretor_localizacao
    FOR EACH ROW EXECUTE FUNCTION corretor_localizacao_conferir();

CREATE FUNCTION public.corretores_apagar_localizacao() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    DELETE FROM public.corretor_localizacao l
     WHERE l.tenant_id = OLD.tenant_id AND l.corretor_id = OLD.id;
    RETURN NULL;
END $$;
CREATE TRIGGER corretores_apagar_localizacao
    AFTER UPDATE OF {", ".join(ENDERECO)} ON corretores FOR EACH ROW
    WHEN (({", ".join(f"OLD.{c}" for c in ENDERECO)})
          IS DISTINCT FROM ({", ".join(f"NEW.{c}" for c in ENDERECO)}))
    EXECUTE FUNCTION corretores_apagar_localizacao();

-- Igual a normalizar_cidade do backend (teste de paridade em tests/producao/test_mapa_db.py).
CREATE FUNCTION public.cidade_chave(p_cidade text) RETURNS text
LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, public, pg_temp AS $$
    SELECT btrim(regexp_replace(lower(regexp_replace(normalize(
               regexp_replace(coalesce(p_cidade, ''), '[-/]\\s*ES\\s*$', '', 'i'), NFKD),
               '[\\u0300-\\u036f]', '', 'g')), '[^a-z0-9]+', ' ', 'g'))
$$;

-- Devolve só números e só das corretoras da sessão: nem total, nem valor, nem id das vizinhas.
-- Sem produção positiva não há posição: ela revelaria quantas corretoras produzem.
-- "dados" e "linhas" repetem producao_vigente (0004 e 0007) só para linha com corretor: a view
-- calcula todas as referências antes de filtrar. Mudou a view, mude aqui (há teste de paridade).
CREATE FUNCTION public.producao_posicoes(p_ref date, p_periodo text, p_produto text)
RETURNS TABLE (corretor_id uuid, geral integer, micro integer, intermediaria integer)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    WITH dados AS (
        SELECT c.corretor_id, c.produto, c.realizado, i.fonte, i.seguradora,
               count(*) OVER (PARTITION BY c.importacao_id, c.produto, c.corretor_id) AS ocorrencias
          FROM producao_corretor c
          JOIN importacoes_producao_ativas i
            ON (i.tenant_id, i.id) = (c.tenant_id, c.importacao_id)
         WHERE i.tenant_id = (SELECT app_current_tenant()) AND i.referencia = p_ref
           AND i.fonte IN ('mapa_pdf', 'bi_xlsx')
           AND c.periodo::text = p_periodo AND c.corretor_id IS NOT NULL
    ), linhas AS (
        SELECT v.*, bool_or(v.produto = 'total') OVER (PARTITION BY v.corretor_id) AS tem_total
          FROM (SELECT coalesce(m.corretor_id, b.corretor_id) AS corretor_id,
                       coalesce(m.realizado, b.realizado) AS realizado,
                       coalesce(m.produto, b.produto)::text AS produto
                  FROM (SELECT * FROM dados WHERE fonte = 'mapa_pdf') m
                  FULL JOIN (SELECT * FROM dados WHERE fonte = 'bi_xlsx') b
                    ON m.corretor_id = b.corretor_id AND m.produto = b.produto
                   AND m.seguradora = b.seguradora
                   AND m.ocorrencias = 1 AND b.ocorrencias = 1) v
    ), valores AS (
        SELECT l.corretor_id, sum(l.realizado) AS valor FROM linhas l
         WHERE CASE WHEN p_produto IS NOT NULL THEN l.produto = p_produto
                    ELSE l.produto = 'total' OR NOT l.tem_total END
         GROUP BY l.corretor_id HAVING sum(l.realizado) > 0
    ), locais AS (
        SELECT x.id, x.responsavel_id, v.valor, e.cidade, upper(btrim(e.uf)) AS uf
          FROM valores v
          JOIN corretores x ON x.tenant_id = (SELECT app_current_tenant()) AND x.id = v.corretor_id
         CROSS JOIN LATERAL (
               SELECT coalesce(btrim(x.municipio_receita), '') <> ''
                      AND coalesce(btrim(x.uf_receita), '') <> '' AS receita) r
         CROSS JOIN LATERAL (
               SELECT CASE WHEN r.receita THEN x.municipio_receita ELSE x.cidade END AS cidade,
                      coalesce(CASE WHEN r.receita THEN x.uf_receita ELSE x.uf END, '') AS uf) e
    ), areas AS (
        SELECT l.id, l.responsavel_id, l.valor,
               CASE WHEN l.uf NOT IN ('', 'ES') THEN 'fora' ELSE m.microrregiao END AS micro,
               CASE WHEN l.uf NOT IN ('', 'ES') THEN 'fora' ELSE m.intermediaria END AS intermed
          FROM locais l LEFT JOIN municipios_es m
            ON l.uf = 'ES' AND m.nome_normalizado = cidade_chave(l.cidade)
    ), posicoes AS (
        SELECT a.*, rank() OVER (ORDER BY a.valor DESC)::integer AS p_geral,
               rank() OVER (PARTITION BY a.micro ORDER BY a.valor DESC)::integer AS p_micro,
               rank() OVER (PARTITION BY a.intermed ORDER BY a.valor DESC)::integer AS p_inter
          FROM areas a
    )
    SELECT c.id, c.p_geral, CASE WHEN c.micro IS NOT NULL THEN c.p_micro END,
           CASE WHEN c.intermed IS NOT NULL THEN c.p_inter END
      FROM posicoes c WHERE {DA_CARTEIRA}
$$;

CREATE FUNCTION public.mapa_abrir() RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_papel public.papel_usuario := public.app_current_papel();
BEGIN
    IF v_papel IS NULL OR v_papel NOT IN ('gestor', 'administrativo', 'comercial') THEN
        RAISE EXCEPTION 'sem permissão' USING ERRCODE = '42501';
    END IF;
    INSERT INTO public.mapa_aberturas AS a (tenant_id, dia, total)
    VALUES (public.app_current_tenant(), (now() AT TIME ZONE 'America/Los_Angeles')::date, 1)
    ON CONFLICT (tenant_id, dia) DO UPDATE SET total = a.total + 1 WHERE a.total < 300;
    RETURN FOUND;
END $$;

REVOKE ALL ON FUNCTION public.corretor_localizacao_conferir(),
    public.corretores_apagar_localizacao(), public.cidade_chave(text),
    public.producao_posicoes(date, text, text), public.mapa_abrir()
    FROM PUBLIC, crm_app, crm_auth, crm_publico;
GRANT EXECUTE ON FUNCTION public.producao_posicoes(date, text, text), public.mapa_abrir()
    TO crm_app;
"""


def upgrade() -> None:
    # exec_driver_sql: o ":" do SQL não é parâmetro
    op.get_bind().exec_driver_sql(DDL)


def downgrade() -> None:
    op.execute("""
    DROP TRIGGER corretores_apagar_localizacao ON corretores;
    DROP FUNCTION public.mapa_abrir(), public.producao_posicoes(date, text, text),
        public.cidade_chave(text), public.corretores_apagar_localizacao();
    DROP TABLE mapa_aberturas, corretor_localizacao;
    DROP FUNCTION public.corretor_localizacao_conferir();
    """)
