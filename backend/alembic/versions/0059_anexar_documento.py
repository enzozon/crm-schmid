"""Anexo pelo CRM, cota compartilhada com o portal e marca de expurgo."""

import os
from pathlib import Path

import sqlalchemy as sa

from alembic import op, util

revision = "0059"
down_revision = "0058"
branch_labels = None
depends_on = None

PASTA = str(Path(__file__).parent)
m22 = util.load_python_file(PASTA, "0022_publico_documentos.py")
m27 = util.load_python_file(PASTA, "0027_importador_historico.py")


def _anterior(nome: str) -> str:
    inicio = m22.FUNCOES.index(f"CREATE FUNCTION public.{nome}(")
    fim = m22.FUNCOES.index("$$;", inicio) + 3
    return str(m22.FUNCOES[inicio:fim]).replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)


VAGA = _anterior("cadastro_documento_vaga").replace("v_total >= 20", "v_total >= 40")
EXPURGO = _anterior("cadastro_expurgar_documentos").replace(m27.ABANDONO_ANTIGO, m27.ABANDONO_NOVO)
# A parte que mede a cota da 0053 passa inteira para a função interna.
DECLARACOES = VAGA[VAGA.index("    v_max integer;") : VAGA.index("BEGIN")]
MEDIR = VAGA[VAGA.index("    SELECT d.maximo") : VAGA.index("\nEND;")]
SD = "SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp"
COTA = "cadastro_documento_cota(uuid, uuid, text, bigint)"
LISTAR = "cadastro_documentos_oferecidos(uuid)"
PREPARAR = "cadastro_preparar_anexo(uuid, text, uuid, bigint)"
ANEXAR = "cadastro_anexar_documento(uuid, text, text, text, bigint, bytea, uuid)"

FUNCOES = f"""
CREATE FUNCTION public.cadastro_documento_cota(
    tenant uuid, pedido uuid, p_tipo text, p_tamanho bigint)
RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
{DECLARACOES}
BEGIN
{MEDIR}
END;
$$;

CREATE FUNCTION public.cadastro_documentos_oferecidos(p_pedido uuid)
RETURNS TABLE(tipo text, max integer, usados integer) LANGUAGE plpgsql STABLE {SD} AS $$
DECLARE
    t uuid := public.app_current_tenant();
BEGIN
    IF (public.app_current_papel() IN ('gestor', 'administrativo')) IS NOT TRUE THEN
        RAISE insufficient_privilege;
    END IF;
    IF NOT EXISTS (SELECT FROM public.pedidos_cadastro WHERE tenant_id=t AND id=p_pedido) THEN
        RAISE no_data_found;
    END IF;
    RETURN QUERY
        SELECT x.tipo, x.maximo, count(d.id)::integer
          FROM public.cadastro_documento_tipos(t, p_pedido) x
          LEFT JOIN public.pedido_documentos d
            ON d.tenant_id=t AND d.pedido_id=p_pedido AND d.tipo=x.tipo
         WHERE x.tipo <> 'comprovante_endereco'
           AND (x.tipo NOT IN ('socio_rg','socio_cpf','socio_susep') OR EXISTS (
               SELECT FROM public.pedido_socios s WHERE s.tenant_id=t AND s.pedido_id=p_pedido
                 AND (x.tipo <> 'socio_susep' OR s.tipo <> 'sem_susep')))
         GROUP BY x.tipo, x.maximo ORDER BY count(d.id) > 0, x.tipo;
END;
$$;

CREATE FUNCTION public.cadastro_preparar_anexo(p_pedido uuid, p_tipo text, p_socio uuid,
                                                p_tamanho bigint)
RETURNS uuid LANGUAGE plpgsql {SD} AS $$
DECLARE
    t uuid := public.app_current_tenant();
    v_expurgado boolean;
    v_socio uuid;
BEGIN
    IF (public.app_current_papel() IN ('gestor', 'administrativo')) IS NOT TRUE THEN
        RAISE insufficient_privilege;
    END IF;
    SELECT documentos_expurgados_em IS NOT NULL OR socios_expurgados_em IS NOT NULL
      INTO v_expurgado FROM public.pedidos_cadastro WHERE tenant_id=t AND id=p_pedido;
    IF NOT FOUND THEN RAISE no_data_found; END IF;
    IF v_expurgado OR NOT EXISTS (
        SELECT FROM public.pedido_seguradoras WHERE tenant_id=t AND pedido_id=p_pedido
           AND status NOT IN ('concluido','recusado','cancelado')) THEN
        RAISE EXCEPTION 'pedido_encerrado';
    END IF;
    IF p_tipo = 'comprovante_endereco' THEN
        RAISE EXCEPTION 'pedido_invalido' USING DETAIL='tipo';
    END IF;
    PERFORM public.cadastro_documento_cota(t, p_pedido, p_tipo, p_tamanho);
    IF (p_tipo IN ('socio_rg','socio_cpf','socio_susep')) <> (p_socio IS NOT NULL) THEN
        RAISE EXCEPTION 'pedido_invalido' USING DETAIL='socio';
    END IF;
    IF p_socio IS NOT NULL THEN
        SELECT s.id INTO v_socio FROM public.pedido_socios s
         WHERE s.tenant_id=t AND s.pedido_id=p_pedido AND s.id=p_socio
           AND (p_tipo <> 'socio_susep' OR s.tipo <> 'sem_susep');
        IF NOT FOUND THEN RAISE EXCEPTION 'pedido_invalido' USING DETAIL='socio'; END IF;
        IF (SELECT count(*) FROM public.pedido_documentos
             WHERE tenant_id=t AND socio_id=v_socio AND tipo=p_tipo)
           >= (CASE WHEN p_tipo='socio_rg' THEN 2 ELSE 1 END) THEN
            RAISE EXCEPTION 'pedido_invalido' USING DETAIL='cota';
        END IF;
    END IF;
    RETURN v_socio;
END;
$$;

CREATE FUNCTION public.cadastro_anexar_documento(p_pedido uuid, p_tipo text, p_chave text,
    p_mime text, p_tamanho bigint, p_sha256 bytea, p_socio uuid)
RETURNS uuid LANGUAGE plpgsql {SD} AS $$
DECLARE
    t uuid := public.app_current_tenant();
    u uuid := public.app_current_usuario();
    v_cnpj text;
    v_socio uuid;
    v_id uuid;
BEGIN
    IF (public.app_current_papel() IN ('gestor', 'administrativo')) IS NOT TRUE THEN
        RAISE insufficient_privilege;
    END IF;
    SELECT cnpj INTO v_cnpj FROM public.pedidos_cadastro WHERE tenant_id=t AND id=p_pedido;
    IF NOT FOUND THEN RAISE no_data_found; END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended(format('cadastro:%s:%s', t, v_cnpj), 0));
    PERFORM FROM public.pedidos_cadastro WHERE tenant_id=t AND id=p_pedido FOR UPDATE;
    v_socio := public.cadastro_preparar_anexo(p_pedido, p_tipo, p_socio, p_tamanho);
    IF p_tamanho < 1 OR p_mime IS NULL OR p_mime NOT IN ('application/pdf','image/jpeg','image/png')
       OR octet_length(p_sha256) IS DISTINCT FROM 32
       OR p_chave IS NULL OR p_chave !~ ('^' || t::text || '/{m22.UUID4}$') THEN
        RAISE EXCEPTION 'pedido_invalido' USING DETAIL='arquivo';
    END IF;
    INSERT INTO public.pedido_documentos
        (tenant_id,pedido_id,tipo,storage_chave,mime,tamanho,sha256,situacao,socio_id)
    VALUES (t,p_pedido,p_tipo,p_chave,p_mime,p_tamanho,p_sha256,'ok',v_socio)
    RETURNING id INTO v_id;
    INSERT INTO public.pedido_historico (tenant_id,par_id,de,para,usuario_id,origem,observacao)
    SELECT t,id,status,status,u,'interno','Documento anexado: ' || p_tipo
      FROM public.pedido_seguradoras WHERE tenant_id=t AND pedido_id=p_pedido;
    -- A ação de edição já existe na 0058: a auditoria sobrevive à descida.
    INSERT INTO public.auditoria_cadastro (tenant_id,usuario_id,acao,pedido_id,campos)
    VALUES (t,u,'editar_pedido',p_pedido,ARRAY['anexar_documento',p_tipo]);
    RETURN v_id;
END;
$$;
"""


def upgrade() -> None:
    op.execute("ALTER TABLE pedidos_cadastro ADD COLUMN documentos_expurgados_em timestamptz")
    op.execute(
        EXPURGO.replace(")\n    DELETE", "), apagados AS (\n    DELETE").replace(
            "RETURNING d.storage_chave;",
            """RETURNING d.tenant_id, d.pedido_id, d.storage_chave
        ), marcados AS (
            UPDATE public.pedidos_cadastro c SET documentos_expurgados_em = now()
             WHERE (c.tenant_id, c.id) IN (SELECT a.tenant_id, a.pedido_id FROM apagados a)
        ) SELECT a.storage_chave FROM apagados a;""",
        )
    )
    op.execute(FUNCOES)
    op.execute(
        VAGA.replace(DECLARACOES, "").replace(
            MEDIR, "    PERFORM public.cadastro_documento_cota(tenant, pedido, p_tipo, p_tamanho);"
        )
    )
    for assinatura in (COTA, LISTAR, PREPARAR, ANEXAR):
        op.execute(f"REVOKE ALL ON FUNCTION public.{assinatura} FROM PUBLIC")
    for assinatura in (LISTAR, PREPARAR, ANEXAR):
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{assinatura} TO crm_app")


def downgrade() -> None:
    marcas = op.get_bind().scalar(
        sa.text(
            "SELECT EXISTS (SELECT FROM pedidos_cadastro"
            " WHERE documentos_expurgados_em IS NOT NULL)"
        )
    )
    if marcas and os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1":
        raise RuntimeError(
            "Downgrade da 0059 recusado: apagaria a marca de documentos expurgados "
            "(CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para confirmar)"
        )
    op.execute(VAGA)
    op.execute(EXPURGO)
    for assinatura in (ANEXAR, PREPARAR, LISTAR, COTA):
        op.execute(f"DROP FUNCTION public.{assinatura}")
    op.execute("ALTER TABLE pedidos_cadastro DROP COLUMN documentos_expurgados_em")
