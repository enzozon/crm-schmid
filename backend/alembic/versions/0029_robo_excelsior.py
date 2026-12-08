"""robô Excelsior até a prévia (spec 017i, F4a): fila com lease, prévia estruturada com hash

Revision ID: 0029
Revises: 0028
Create Date: 2026-12-08

- robo_execucoes: fila do worker (lease por trava_dono/trava_ate) e prévia estruturada.
  Uma execução ativa (pendente/rodando) por par. A prévia e os hashes são imutáveis depois de
  gravados (trigger). Só o operador (crm_owner) toca na tabela; o app só por função.
- robo_snapshot(uuid, uuid): o conjunto que entra no hash (dados do pedido, bancários,
  documentos ok, versão e valores fixos da config, último aceite). Sem EXECUTE para o app.
- robo_dados_sha256(uuid, uuid): sha256 do texto canônico (jsonb) do snapshot.
- cadastro_disparar_robo(uuid): gestor/administrativo; par Excelsior em pronto_para_envio com
  aceite que cobre a seguradora; audita 'disparar_robo'.
- cadastro_ler_previa(uuid): gestor/administrativo; última execução do par com 'invalidada'
  (hash dos dados mudou) e 'expirada' (24 h); audita 'ler_previa'.
"""

import os
from collections.abc import Sequence

from sqlalchemy import text

from alembic import op

revision: str = "0029"
down_revision: str | None = "0028"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# vigente após a 0028 (a 0027 acrescentou 'importar_historico')
ACOES_0028 = (
    "'ler_bancarios', 'ler_documento', 'mudar_status', 'salvar_config', 'promover_carteira',"
    " 'ler_extracao', 'revisar_extracao', 'importar_historico'"
)
ACOES = ACOES_0028 + ", 'disparar_robo', 'ler_previa'"
SNAPSHOT = "robo_snapshot(uuid, uuid)"
HASH = "robo_dados_sha256(uuid, uuid)"
DISPARAR = "cadastro_disparar_robo(uuid)"
LER = "cadastro_ler_previa(uuid)"
SITUACOES = (
    "'pendente', 'rodando', 'previa_pronta', 'ja_cadastrado', 'revisao_manual', 'bloqueado', 'erro'"
)

TABELA = f"""
CREATE TABLE robo_execucoes (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    par_id uuid NOT NULL,
    etapa text NOT NULL DEFAULT 'preparar' CHECK (etapa IN ('preparar', 'finalizar')),
    situacao text NOT NULL DEFAULT 'pendente' CHECK (situacao IN ({SITUACOES})),
    -- código curto, nunca texto livre: o motivo aparece na tela e no log
    motivo text CHECK (motivo ~ '^[a-z_]{{1,40}}$'),
    pedido_por uuid,
    tentativas integer NOT NULL DEFAULT 0 CHECK (tentativas >= 0),
    trava_dono uuid,
    trava_ate timestamptz,
    previa jsonb CHECK (jsonb_typeof(previa) = 'array'),
    dados_sha256 bytea CHECK (octet_length(dados_sha256) = 32),
    previa_sha256 bytea CHECK (octet_length(previa_sha256) = 32),
    config_versao integer,
    expira_em timestamptz,
    criado_em timestamptz NOT NULL DEFAULT now(),
    iniciado_em timestamptz,
    concluido_em timestamptz,
    FOREIGN KEY (tenant_id, par_id) REFERENCES pedido_seguradoras (tenant_id, id),
    FOREIGN KEY (tenant_id, pedido_por) REFERENCES usuarios (tenant_id, id),
    CHECK ((situacao = 'rodando') = (trava_dono IS NOT NULL AND trava_ate IS NOT NULL)),
    CHECK ((situacao = 'previa_pronta') = (previa IS NOT NULL AND dados_sha256 IS NOT NULL
        AND previa_sha256 IS NOT NULL AND config_versao IS NOT NULL AND expira_em IS NOT NULL))
);
CREATE UNIQUE INDEX robo_execucoes_ativa ON robo_execucoes (tenant_id, par_id)
    WHERE situacao IN ('pendente', 'rodando');
CREATE INDEX robo_execucoes_par ON robo_execucoes (tenant_id, par_id, criado_em);
CREATE INDEX robo_execucoes_fila ON robo_execucoes (criado_em)
    WHERE situacao IN ('pendente', 'rodando');

-- regra 12.3: o hash e a prévia gravados não mudam (só saem pelo expurgo)
CREATE FUNCTION public.robo_previa_imutavel() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF OLD.previa_sha256 IS NOT NULL AND (
        NEW.previa IS DISTINCT FROM OLD.previa
        OR NEW.dados_sha256 IS DISTINCT FROM OLD.dados_sha256
        OR NEW.previa_sha256 IS DISTINCT FROM OLD.previa_sha256
        OR NEW.config_versao IS DISTINCT FROM OLD.config_versao
        OR NEW.expira_em IS DISTINCT FROM OLD.expira_em) THEN
        RAISE EXCEPTION 'prévia imutável' USING ERRCODE = '55000';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER robo_previa_imutavel BEFORE UPDATE ON robo_execucoes
    FOR EACH ROW EXECUTE FUNCTION public.robo_previa_imutavel();
"""

FUNCOES = """
CREATE FUNCTION public.robo_snapshot(p_tenant uuid, p_par uuid)
RETURNS jsonb
LANGUAGE sql STABLE SET search_path = pg_catalog, public, pg_temp AS $$
    SELECT jsonb_build_object(
        'par', jsonb_build_object('id', s.id, 'seguradora', s.seguradora, 'cnpj', s.cnpj),
        'pedido', to_jsonb(c) - 'token_hash' - 'token_expira_em' - 'token_revogado_em'
                  - 'responsavel_id' - 'corretor_id',
        'bancario', (SELECT to_jsonb(b) - 'tenant_id' - 'pedido_id'
                       FROM public.pedido_dados_bancarios b
                      WHERE b.tenant_id = s.tenant_id AND b.pedido_id = s.pedido_id),
        'documentos', coalesce((
            SELECT jsonb_agg(jsonb_build_object('id', d.id, 'tipo', d.tipo,
                                                'sha256', encode(d.sha256, 'hex'))
                             ORDER BY d.id)
              FROM public.pedido_documentos d
             WHERE d.tenant_id = s.tenant_id AND d.pedido_id = s.pedido_id
               AND d.situacao = 'ok'), '[]'::jsonb),
        'config', (SELECT jsonb_build_object('versao', g.versao, 'valores_fixos', g.valores_fixos)
                     FROM public.seguradora_config g
                    WHERE g.tenant_id = s.tenant_id AND g.seguradora = s.seguradora),
        'aceite', (SELECT jsonb_build_object(
                          'id', a.id, 'termo_versao', a.termo_versao, 'itens', a.itens,
                          'texto_sha256', encode(a.texto_sha256, 'hex'),
                          'ciencia', s.seguradora = ANY (a.seguradoras_ciencia))
                     FROM public.pedido_aceites a
                    WHERE a.tenant_id = s.tenant_id AND a.pedido_id = s.pedido_id
                    ORDER BY a.aceito_em DESC, a.id DESC
                    LIMIT 1))
      FROM public.pedido_seguradoras s
      JOIN public.pedidos_cadastro c ON c.tenant_id = s.tenant_id AND c.id = s.pedido_id
     WHERE s.tenant_id = p_tenant AND s.id = p_par
$$;

CREATE FUNCTION public.robo_dados_sha256(p_tenant uuid, p_par uuid)
RETURNS bytea
LANGUAGE sql STABLE SET search_path = pg_catalog, public, pg_temp AS $$
    SELECT sha256(convert_to(public.robo_snapshot(p_tenant, p_par)::text, 'UTF8'))
$$;

CREATE FUNCTION public.cadastro_disparar_robo(p_par uuid)
RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
    v_papel public.papel_usuario := public.app_current_papel();
    v_par public.pedido_seguradoras;
    v_id uuid;
BEGIN
    IF v_papel IS NULL OR v_papel NOT IN ('gestor', 'administrativo') THEN
        RAISE EXCEPTION 'sem permissão para disparar o robô' USING ERRCODE = '42501';
    END IF;
    SELECT * INTO v_par FROM public.pedido_seguradoras
     WHERE tenant_id = v_tenant AND id = p_par FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'par não encontrado' USING ERRCODE = 'P0002';
    END IF;
    IF v_par.seguradora <> 'excelsior' THEN
        RAISE EXCEPTION 'robo_indisponivel' USING ERRCODE = 'P0001';
    END IF;
    IF v_par.status <> 'pronto_para_envio' THEN
        RAISE EXCEPTION 'status_invalido' USING ERRCODE = 'P0001';
    END IF;
    -- regra 14: importado sem aceite (ou sem a Ciência da seguradora) fica bloqueado
    IF NOT coalesce((public.robo_snapshot(v_tenant, p_par) -> 'aceite' ->> 'ciencia')::boolean,
                    false) THEN
        RAISE EXCEPTION 'sem_aceite' USING ERRCODE = 'P0001';
    END IF;
    IF EXISTS (SELECT 1 FROM public.robo_execucoes
                WHERE tenant_id = v_tenant AND par_id = p_par
                  AND situacao IN ('pendente', 'rodando')) THEN
        RAISE EXCEPTION 'ja_na_fila' USING ERRCODE = 'P0001';
    END IF;
    INSERT INTO public.robo_execucoes (tenant_id, par_id, pedido_por)
    VALUES (v_tenant, p_par, v_usuario)
    RETURNING id INTO v_id;
    INSERT INTO public.auditoria_cadastro (tenant_id, usuario_id, acao, pedido_id, par_id,
                                           seguradora)
    VALUES (v_tenant, v_usuario, 'disparar_robo', v_par.pedido_id, p_par, v_par.seguradora);
    RETURN v_id;
END;
$$;

CREATE FUNCTION public.cadastro_ler_previa(p_par uuid)
RETURNS TABLE (id uuid, etapa text, situacao text, motivo text, previa jsonb,
               previa_sha256 text, config_versao integer, expira_em timestamptz,
               expirada boolean, invalidada boolean, pedido_por_nome text,
               criado_em timestamptz, concluido_em timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
#variable_conflict use_column
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
    v_papel public.papel_usuario := public.app_current_papel();
    v_par public.pedido_seguradoras;
BEGIN
    IF v_papel IS NULL OR v_papel NOT IN ('gestor', 'administrativo') THEN
        RAISE EXCEPTION 'sem permissão para prévias' USING ERRCODE = '42501';
    END IF;
    SELECT * INTO v_par FROM public.pedido_seguradoras
     WHERE tenant_id = v_tenant AND id = p_par;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'par não encontrado' USING ERRCODE = 'P0002';
    END IF;
    INSERT INTO public.auditoria_cadastro (tenant_id, usuario_id, acao, pedido_id, par_id,
                                           seguradora)
    VALUES (v_tenant, v_usuario, 'ler_previa', v_par.pedido_id, p_par, v_par.seguradora);
    RETURN QUERY
        SELECT e.id, e.etapa, e.situacao, e.motivo, e.previa, encode(e.previa_sha256, 'hex'),
               e.config_versao, e.expira_em,
               e.expira_em IS NOT NULL AND e.expira_em <= now(),
               -- regra 12.4: qualquer mudança nos dados invalida a prévia
               e.dados_sha256 IS NOT NULL
                   AND e.dados_sha256 IS DISTINCT FROM public.robo_dados_sha256(v_tenant, p_par),
               u.nome, e.criado_em, e.concluido_em
          FROM public.robo_execucoes e
          LEFT JOIN public.usuarios u ON u.tenant_id = e.tenant_id AND u.id = e.pedido_por
         WHERE e.tenant_id = v_tenant AND e.par_id = p_par
         ORDER BY e.criado_em DESC, e.id DESC
         LIMIT 1;
END;
$$;
"""


def _check(acoes: str) -> str:
    return (
        "ALTER TABLE auditoria_cadastro DROP CONSTRAINT auditoria_cadastro_acao_check,"
        f" ADD CONSTRAINT auditoria_cadastro_acao_check CHECK (acao IN ({acoes}))"
    )


def upgrade() -> None:
    op.execute(TABELA)
    op.execute("ALTER TABLE robo_execucoes ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE robo_execucoes FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY robo_execucoes_operador ON robo_execucoes TO crm_owner"
        " USING (true) WITH CHECK (true)"
    )
    # o default privileges da 0001 concede DML ao crm_app: só por função
    op.execute("REVOKE ALL ON robo_execucoes FROM crm_app")
    op.execute(_check(ACOES))
    op.execute(FUNCOES)
    op.execute("REVOKE EXECUTE ON FUNCTION public.robo_previa_imutavel() FROM PUBLIC")
    for assinatura in (SNAPSHOT, HASH):
        op.execute(f"REVOKE EXECUTE ON FUNCTION public.{assinatura} FROM PUBLIC")
    for assinatura in (DISPARAR, LER):
        op.execute(f"REVOKE EXECUTE ON FUNCTION public.{assinatura} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{assinatura} TO crm_app")


def downgrade() -> None:
    if (
        os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1"
        and op.get_bind()
        .execute(
            text(
                "SELECT EXISTS (SELECT 1 FROM robo_execucoes)"
                " OR EXISTS (SELECT 1 FROM auditoria_cadastro"
                " WHERE acao IN ('disparar_robo', 'ler_previa'))"
            )
        )
        .scalar_one()
    ):
        raise RuntimeError(
            "Downgrade da 0023 recusado: apagaria execuções do robô e auditoria "
            "(CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para confirmar)"
        )
    for assinatura in (LER, DISPARAR, HASH, SNAPSHOT):
        op.execute(f"DROP FUNCTION public.{assinatura}")
    op.execute("DELETE FROM auditoria_cadastro WHERE acao IN ('disparar_robo', 'ler_previa')")
    op.execute(_check(ACOES_0028))
    op.execute("DROP TABLE robo_execucoes")
    op.execute("DROP FUNCTION public.robo_previa_imutavel()")
