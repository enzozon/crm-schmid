"""Fechamento mensal: marca de conferido por seguradora e mês (spec 053, #577)

Revision ID: 0116
Revises: 0117
Create Date: 2026-12-25

- conferencia_marcas: quem marcou, quando e a impressão (SHA-256) do que estava na tela. Cada marca
  grava uma linha por parte; vale a mais recente, e as anteriores ficam como histórico.
- As partes existem porque nem todos veem tudo: 'crm' é a conferência sem a comissão, 'metas' o
  valor das Metas e 'comissao' só o editor lê. Cada pessoa compara apenas as partes que enxerga.
- Leitura: Justos, o editor de Metas e o titular da posição vigente (0090 e 0103); as demais
  seguradoras, só o gestor. Grava só o editor de Metas que também lê a seguradora.
- justos_conferencia_antiga: só o booleano "houve coleta depois da conferência". Depende de
  justos_provas, que o titular comercial não lê (0102); a política dela não muda. Responde NULL a
  quem não lê a linha em conferencias (0103), e o tenant vem só da sessão.
- A marca não é lida por nenhuma publicação. Sem UPDATE nem DELETE para o crm_app.
- A descida apaga as marcas e recusa se houver alguma (CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 confirma).
"""

import os

from sqlalchemy import text

from alembic import op

revision = "0116"
down_revision = "0117"
branch_labels = None
depends_on = None

EDITOR = "(SELECT app_current_editor_metas())"
GESTOR = "(SELECT app_current_papel()) = 'gestor'"
TENANT = "tenant_id = (SELECT app_current_tenant())"

DDL = f"""
CREATE TABLE conferencia_marcas (
    tenant_id uuid NOT NULL DEFAULT app_current_tenant() REFERENCES inquilinos (id),
    seguradora text NOT NULL CHECK (seguradora ~ '^[a-z0-9_]{{1,40}}$'),
    mes date NOT NULL CHECK (extract(day FROM mes) = 1),
    marcada_em timestamptz NOT NULL DEFAULT now(),
    parte text NOT NULL CHECK (parte IN ('crm', 'metas', 'comissao')),
    impressao text NOT NULL CHECK (impressao ~ '^[0-9a-f]{{64}}$'),
    usuario_id uuid NOT NULL DEFAULT app_current_usuario(),
    PRIMARY KEY (tenant_id, seguradora, mes, marcada_em, parte),
    FOREIGN KEY (tenant_id, usuario_id) REFERENCES usuarios (tenant_id, id)
);
ALTER TABLE conferencia_marcas ENABLE ROW LEVEL SECURITY;
ALTER TABLE conferencia_marcas FORCE ROW LEVEL SECURITY;
CREATE POLICY operador ON conferencia_marcas TO crm_owner USING (true) WITH CHECK (true);
CREATE POLICY leitura ON conferencia_marcas FOR SELECT TO crm_app USING ({TENANT}
    AND CASE WHEN seguradora = 'justos' THEN
        {EDITOR} OR parte <> 'comissao' AND EXISTS (
            SELECT 1 FROM justos_renda_importacoes i
             WHERE i.tenant_id = (SELECT app_current_tenant()) AND i.ativa
               AND i.usuario_id = (SELECT app_current_usuario()))
    ELSE {GESTOR} AND ({EDITOR} OR parte = 'crm') END);
CREATE POLICY inserir ON conferencia_marcas FOR INSERT TO crm_app WITH CHECK ({TENANT}
    AND {EDITOR} AND usuario_id = (SELECT app_current_usuario())
    AND (seguradora = 'justos' OR {GESTOR}));
REVOKE ALL ON conferencia_marcas FROM PUBLIC, crm_app, crm_auth, crm_publico;
GRANT SELECT ON conferencia_marcas TO crm_app;
GRANT INSERT (seguradora, mes, parte, impressao) ON conferencia_marcas TO crm_app;

-- Com p_desde, só conta a coleta que também é posterior a ele (a marca).
CREATE FUNCTION public.justos_conferencia_antiga(
    p_mes date, p_medida text, p_desde timestamptz DEFAULT '-infinity'
) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    SELECT (ativa.id IS NULL OR c.conferida_em < lida.em)
           AND greatest(lida.em, (
               SELECT max(i.importado_em) FROM public.justos_renda_importacoes i
                WHERE i.tenant_id = c.tenant_id AND i.ativa)) >= p_desde
      FROM public.conferencias c
      LEFT JOIN public.justos_renda_importacoes ativa
        ON ativa.tenant_id = c.tenant_id AND ativa.id = c.importacao_id AND ativa.ativa
     CROSS JOIN LATERAL (SELECT coalesce(greatest(
               (SELECT max(p.lida_em) FROM public.justos_provas p
                 WHERE p.tenant_id = c.tenant_id),
               (SELECT max(a.vista_em) FROM public.justos_apolices a
                 WHERE a.tenant_id = c.tenant_id)), '-infinity') AS em) lida
     WHERE c.tenant_id = public.app_current_tenant() AND c.seguradora = 'justos'
       AND c.mes = p_mes AND c.medida = p_medida
       AND (public.app_current_editor_metas()
            OR p_medida <> 'comissao' AND EXISTS (
                SELECT 1 FROM public.justos_renda_importacoes t
                 WHERE t.tenant_id = c.tenant_id AND t.ativa
                   AND t.usuario_id = public.app_current_usuario()))
$$;
REVOKE ALL ON FUNCTION public.justos_conferencia_antiga(date, text, timestamptz)
    FROM PUBLIC, crm_app, crm_auth, crm_publico;
GRANT EXECUTE ON FUNCTION public.justos_conferencia_antiga(date, text, timestamptz) TO crm_app;
"""


def upgrade() -> None:
    op.execute(DDL)


def downgrade() -> None:
    com_dados = op.get_bind().scalar(text("SELECT EXISTS (SELECT 1 FROM conferencia_marcas)"))
    if com_dados and os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1":
        raise RuntimeError(
            "Downgrade da 0116 recusado: apagaria quem marcou cada mês como conferido "
            "(CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para confirmar)"
        )
    op.execute("DROP FUNCTION public.justos_conferencia_antiga(date, text, timestamptz)")
    op.execute("DROP TABLE conferencia_marcas")
