"""editar dados do pedido de cadastro no CRM (spec 017m)

Revision ID: 0033
Revises: 0032
Create Date: 2026-12-09

- auditoria_cadastro ganha `campos` (só os NOMES dos campos alterados) e as ações
  'editar_pedido' e 'editar_bancarios'.
- cadastro_editar_pedido / cadastro_editar_bancarios: SECURITY DEFINER, só gestor e
  administrativo; validam como publico_criar_pedido (0017), recusam CNPJ/razão social, bloqueiam
  com execução do robô pendente/rodando (a trava é a linha do par, a mesma do disparo) e auditam.
  A prévia pronta cai sozinha: robo_snapshot inclui pedido e bancários (dados_sha256 muda).
- cadastro_bancarios_mascarados: bancários atuais mascarados para o modal (sem auditoria).
"""

import importlib.util
import os
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType

from sqlalchemy import text

from alembic import op

revision: str = "0033"
down_revision: str | None = "0032"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _anterior() -> ModuleType:
    caminho = Path(__file__).with_name("0031_conciliar_base.py")
    spec = importlib.util.spec_from_file_location("migracao_0031", caminho)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


M0031 = _anterior()
ACOES = M0031.ACOES + ", 'editar_pedido', 'editar_bancarios'"

APP = (
    "cadastro_editar_pedido(uuid, jsonb)",
    "cadastro_editar_bancarios(uuid, jsonb)",
    "cadastro_bancarios_mascarados(uuid)",
)
INTERNAS = (
    "cadastro_travar_pedido(uuid, uuid)",
    "cadastro_mascarar(text)",
)

FUNCOES = """
CREATE FUNCTION public.cadastro_mascarar(p_valor text) RETURNS text
LANGUAGE sql IMMUTABLE SET search_path = pg_catalog AS $$
    SELECT CASE
        WHEN p_valor IS NULL OR p_valor = '' THEN p_valor
        WHEN position('@' IN p_valor) > 0
            THEN left(p_valor, 1) || '•••@' || substr(p_valor, position('@' IN p_valor) + 1)
        WHEN length(p_valor) > 2 THEN '•••' || right(p_valor, 2)
        ELSE '•••'
    END
$$;

-- Permissão, pedido no tenant, trava dos pares (a mesma linha que cadastro_disparar_robo trava)
-- e robô parado. Devolve o tenant.
CREATE FUNCTION public.cadastro_travar_pedido(p_pedido uuid, p_usuario uuid) RETURNS uuid
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_papel public.papel_usuario := public.app_current_papel();
BEGIN
    IF v_tenant IS NULL OR p_usuario IS NULL OR v_papel IS NULL
       OR v_papel NOT IN ('gestor', 'administrativo') THEN
        RAISE EXCEPTION 'sem permissão para editar o pedido' USING ERRCODE = '42501';
    END IF;
    PERFORM 1 FROM public.pedidos_cadastro
     WHERE tenant_id = v_tenant AND id = p_pedido FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'pedido não encontrado' USING ERRCODE = 'P0002';
    END IF;
    PERFORM 1 FROM public.pedido_seguradoras
     WHERE tenant_id = v_tenant AND pedido_id = p_pedido ORDER BY id FOR UPDATE;
    IF EXISTS (SELECT 1 FROM public.robo_execucoes e
                 JOIN public.pedido_seguradoras s
                   ON s.tenant_id = e.tenant_id AND s.id = e.par_id
                WHERE s.tenant_id = v_tenant AND s.pedido_id = p_pedido
                  AND e.situacao IN ('pendente', 'rodando')) THEN
        RAISE EXCEPTION 'robo_em_execucao' USING ERRCODE = 'P0001';
    END IF;
    RETURN v_tenant;
END;
$$;

-- Campos parciais; ausente não muda, null/vazio apaga. Regras de publico_criar_pedido (0017).
-- Toda falha de validação sai como P0001 'pedido_invalido' com DETAIL = campo, nunca o valor.
CREATE FUNCTION public.cadastro_editar_pedido(p_pedido uuid, p_dados jsonb)
RETURNS text[]
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_usuario uuid := public.app_current_usuario();
    v_tenant uuid;
    v_textos text[] := ARRAY['logradouro', 'numero', 'complemento', 'bairro', 'cidade',
                             'contato_nome', 'susep', 'inscricao_municipal'];
    v_editaveis text[] := v_textos || ARRAY['cep', 'uf', 'email', 'telefone', 'whatsapp',
                                            'simples', 'aliquota_iss'];
    v_atual public.pedidos_cadastro;
    v_novo public.pedidos_cadastro;
    v_patch jsonb := '{}';
    v_campo text := 'dados';
    v_texto text;
    v_iss numeric;
    v_alterados text[];
BEGIN
    v_tenant := public.cadastro_travar_pedido(p_pedido, v_usuario);
    BEGIN
        IF jsonb_typeof(p_dados) IS DISTINCT FROM 'object' THEN
            RAISE EXCEPTION 'valor';
        END IF;
        -- CNPJ, razão social e o resto ficam travados
        FOR v_campo IN SELECT k FROM jsonb_object_keys(p_dados) k ORDER BY k LOOP
            IF NOT v_campo = ANY (v_editaveis) THEN
                v_campo := 'dados';  -- a chave vem do cliente: não ecoar
                RAISE EXCEPTION 'valor';
            END IF;
            IF jsonb_typeof(p_dados -> v_campo) NOT IN ('null', CASE v_campo
                    WHEN 'simples' THEN 'boolean' WHEN 'aliquota_iss' THEN 'number'
                    ELSE 'string' END) THEN
                RAISE EXCEPTION 'valor';
            END IF;
            IF v_campo NOT IN ('simples', 'aliquota_iss') THEN
                v_texto := nullif(btrim(p_dados ->> v_campo), '');
                IF length(v_texto) > 200 THEN
                    RAISE EXCEPTION 'valor';
                END IF;
            END IF;
            IF v_campo = ANY (v_textos) THEN
                v_patch := v_patch || jsonb_build_object(v_campo, v_texto);
            ELSIF v_campo = 'cep' THEN
                IF v_texto !~ '^[0-9.-]+$' OR translate(v_texto, '.-', '') !~ '^[0-9]{8}$' THEN
                    RAISE EXCEPTION 'valor';
                END IF;
                v_patch := v_patch || jsonb_build_object('cep', translate(v_texto, '.-', ''));
            ELSIF v_campo = 'uf' THEN
                IF upper(v_texto) !~ '^[A-Z]{2}$' THEN
                    RAISE EXCEPTION 'valor';
                END IF;
                v_patch := v_patch || jsonb_build_object('uf', upper(v_texto));
            ELSIF v_campo = 'email' THEN
                IF v_texto !~ '^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$' THEN
                    RAISE EXCEPTION 'valor';
                END IF;
                v_patch := v_patch || jsonb_build_object('email', v_texto);
            ELSIF v_campo IN ('telefone', 'whatsapp') THEN
                IF v_texto !~ '^\\+?[0-9 ()-]+$'
                   OR length(regexp_replace(v_texto, '\\D', '', 'g')) NOT BETWEEN 10 AND 13 THEN
                    RAISE EXCEPTION 'valor';
                END IF;
                v_patch := v_patch || jsonb_build_object(v_campo, v_texto);
            ELSIF v_campo = 'simples' THEN
                v_patch := v_patch || jsonb_build_object('simples', p_dados -> 'simples');
            ELSE
                v_iss := (p_dados ->> 'aliquota_iss')::numeric;
                IF v_iss NOT BETWEEN 0.01 AND 5 THEN
                    RAISE EXCEPTION 'valor';
                END IF;
                v_patch := v_patch || jsonb_build_object('aliquota_iss', v_iss);
            END IF;
        END LOOP;
        SELECT * INTO v_atual FROM public.pedidos_cadastro
         WHERE tenant_id = v_tenant AND id = p_pedido;
        v_novo := jsonb_populate_record(v_atual, v_patch);
        -- D7: ISS só com Simples = sim
        v_campo := 'aliquota_iss';
        IF (v_patch ? 'simples' OR v_patch ? 'aliquota_iss')
           AND v_novo.aliquota_iss IS NOT NULL AND v_novo.simples IS NOT TRUE THEN
            RAISE EXCEPTION 'valor';
        END IF;
        v_alterados := ARRAY(
            SELECT k FROM jsonb_object_keys(v_patch) k
             WHERE to_jsonb(v_atual) -> k IS DISTINCT FROM to_jsonb(v_novo) -> k
             ORDER BY k);
        v_campo := 'pedido';
        IF cardinality(v_alterados) > 0 THEN
            UPDATE public.pedidos_cadastro
               SET cep = v_novo.cep, logradouro = v_novo.logradouro, numero = v_novo.numero,
                   complemento = v_novo.complemento, bairro = v_novo.bairro,
                   cidade = v_novo.cidade, uf = v_novo.uf, contato_nome = v_novo.contato_nome,
                   email = v_novo.email, telefone = v_novo.telefone, whatsapp = v_novo.whatsapp,
                   susep = v_novo.susep, inscricao_municipal = v_novo.inscricao_municipal,
                   simples = v_novo.simples, aliquota_iss = v_novo.aliquota_iss
             WHERE tenant_id = v_tenant AND id = p_pedido;
        END IF;
    EXCEPTION WHEN OTHERS THEN
        -- nunca repassar a mensagem original: cast e constraint trazem o valor
        RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = v_campo;
    END;
    IF cardinality(v_alterados) > 0 THEN
        INSERT INTO public.auditoria_cadastro (tenant_id, usuario_id, acao, pedido_id, campos)
        VALUES (v_tenant, v_usuario, 'editar_pedido', p_pedido, v_alterados);
    END IF;
    RETURN v_alterados;
END;
$$;

-- Substitui os bancários inteiros (regra 9 da 017f): conta completa ou PIX completo.
CREATE FUNCTION public.cadastro_editar_bancarios(p_pedido uuid, p_dados jsonb)
RETURNS text[]
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_usuario uuid := public.app_current_usuario();
    v_tenant uuid;
    v_colunas text[] := ARRAY['banco_codigo', 'agencia', 'conta', 'digito', 'pix_tipo',
                              'pix_chave'];
    v_limites integer[] := ARRAY[10, 20, 30, 5, 20, 100];
    v_atual jsonb;
    v_novo jsonb := '{}';
    v_campo text := 'bancario';
    v_texto text;
    v_pix_tipo text;
    v_pix text;
    v_alterados text[];
BEGIN
    v_tenant := public.cadastro_travar_pedido(p_pedido, v_usuario);
    BEGIN
        IF jsonb_typeof(p_dados) IS DISTINCT FROM 'object' THEN
            RAISE EXCEPTION 'valor';
        END IF;
        FOR v_campo IN SELECT k FROM jsonb_object_keys(p_dados) k ORDER BY k LOOP
            IF NOT v_campo = ANY (v_colunas) THEN
                v_campo := 'bancario';  -- a chave vem do cliente: não ecoar
                RAISE EXCEPTION 'valor';
            END IF;
            IF jsonb_typeof(p_dados -> v_campo) NOT IN ('null', 'string') THEN
                RAISE EXCEPTION 'valor';
            END IF;
        END LOOP;
        FOR i IN 1 .. cardinality(v_colunas) LOOP
            v_campo := v_colunas[i];
            v_texto := nullif(btrim(p_dados ->> v_campo), '');
            IF length(v_texto) > v_limites[i] THEN
                RAISE EXCEPTION 'valor';
            END IF;
            v_novo := v_novo || jsonb_build_object(v_campo, v_texto);
        END LOOP;
        v_campo := 'bancario';
        IF NOT ((v_novo ->> 'banco_codigo') IS NOT NULL AND (v_novo ->> 'agencia') IS NOT NULL
                AND (v_novo ->> 'conta') IS NOT NULL AND (v_novo ->> 'digito') IS NOT NULL
                OR (v_novo ->> 'pix_tipo') IS NOT NULL AND (v_novo ->> 'pix_chave') IS NOT NULL)
        THEN
            RAISE EXCEPTION 'valor';
        END IF;
        v_pix_tipo := v_novo ->> 'pix_tipo';
        v_pix := v_novo ->> 'pix_chave';
        v_campo := 'pix_tipo';
        IF (v_pix IS NOT NULL AND v_pix_tipo IS NULL)
           OR v_pix_tipo NOT IN ('cpf', 'cnpj', 'email', 'telefone', 'aleatoria') THEN
            RAISE EXCEPTION 'valor';
        END IF;
        v_campo := 'pix_chave';
        IF v_pix_tipo IS NOT NULL AND (v_pix IS NULL OR NOT CASE v_pix_tipo
            WHEN 'cpf' THEN v_pix ~ '^[0-9. -]+$'
                AND length(regexp_replace(v_pix, '\\D', '', 'g')) = 11
            WHEN 'cnpj' THEN v_pix ~ '^[0-9./ -]+$'
                AND length(regexp_replace(v_pix, '\\D', '', 'g')) = 14
            WHEN 'email' THEN v_pix ~ '^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$'
            WHEN 'telefone' THEN v_pix ~ '^\\+?[0-9 ()-]+$'
                AND length(regexp_replace(v_pix, '\\D', '', 'g')) BETWEEN 10 AND 13
            ELSE v_pix ~* '^[0-9a-f]{8}-([0-9a-f]{4}-){3}[0-9a-f]{12}$'
        END) THEN
            RAISE EXCEPTION 'valor';
        END IF;
        SELECT to_jsonb(b) INTO v_atual FROM public.pedido_dados_bancarios b
         WHERE b.tenant_id = v_tenant AND b.pedido_id = p_pedido;
        v_alterados := ARRAY(
            SELECT c FROM unnest(v_colunas) c
             WHERE coalesce(v_atual -> c, 'null') IS DISTINCT FROM v_novo -> c
             ORDER BY c);
        v_campo := 'bancario';
        IF cardinality(v_alterados) > 0 THEN
            INSERT INTO public.pedido_dados_bancarios (tenant_id, pedido_id, banco_codigo,
                agencia, conta, digito, pix_tipo, pix_chave)
            VALUES (v_tenant, p_pedido, v_novo ->> 'banco_codigo', v_novo ->> 'agencia',
                v_novo ->> 'conta', v_novo ->> 'digito', v_pix_tipo, v_pix)
            ON CONFLICT (tenant_id, pedido_id) DO UPDATE
               SET banco_codigo = EXCLUDED.banco_codigo, agencia = EXCLUDED.agencia,
                   conta = EXCLUDED.conta, digito = EXCLUDED.digito,
                   pix_tipo = EXCLUDED.pix_tipo, pix_chave = EXCLUDED.pix_chave;
        END IF;
    EXCEPTION WHEN OTHERS THEN
        RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = v_campo;
    END;
    IF cardinality(v_alterados) > 0 THEN
        INSERT INTO public.auditoria_cadastro (tenant_id, usuario_id, acao, pedido_id, campos)
        VALUES (v_tenant, v_usuario, 'editar_bancarios', p_pedido, v_alterados);
    END IF;
    RETURN v_alterados;
END;
$$;

-- Bancários atuais mascarados para o modal de edição: não expõe o dado, não é auditado.
CREATE FUNCTION public.cadastro_bancarios_mascarados(p_pedido uuid)
RETURNS TABLE (banco_codigo text, agencia text, conta text, digito text, pix_tipo text,
               pix_chave text)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
#variable_conflict use_column
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_papel public.papel_usuario := public.app_current_papel();
BEGIN
    IF v_papel IS NULL OR v_papel NOT IN ('gestor', 'administrativo') THEN
        RAISE EXCEPTION 'sem permissão para dados bancários' USING ERRCODE = '42501';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM public.pedidos_cadastro c
                    WHERE c.tenant_id = v_tenant AND c.id = p_pedido) THEN
        RAISE EXCEPTION 'pedido não encontrado' USING ERRCODE = 'P0002';
    END IF;
    RETURN QUERY
        SELECT b.banco_codigo, public.cadastro_mascarar(b.agencia),
               public.cadastro_mascarar(b.conta), public.cadastro_mascarar(b.digito),
               b.pix_tipo, public.cadastro_mascarar(b.pix_chave)
          FROM public.pedido_dados_bancarios b
         WHERE b.tenant_id = v_tenant AND b.pedido_id = p_pedido;
END;
$$;
"""


def upgrade() -> None:
    op.execute("ALTER TABLE auditoria_cadastro ADD COLUMN campos text[]")
    op.execute(M0031.M0030._check(ACOES))
    op.execute(FUNCOES)
    for assinatura in INTERNAS:
        op.execute(f"REVOKE EXECUTE ON FUNCTION public.{assinatura} FROM PUBLIC")
    for assinatura in APP:
        op.execute(f"REVOKE EXECUTE ON FUNCTION public.{assinatura} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{assinatura} TO crm_app")


def downgrade() -> None:
    if (
        os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1"
        and op.get_bind()
        .execute(
            text(
                "SELECT EXISTS (SELECT 1 FROM auditoria_cadastro"
                " WHERE acao IN ('editar_pedido', 'editar_bancarios'))"
            )
        )
        .scalar_one()
    ):
        raise RuntimeError(
            "Downgrade da 0033 recusado: apagaria a auditoria de edição de pedidos "
            "(CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para confirmar)"
        )
    for assinatura in (*APP, *INTERNAS):
        op.execute(f"DROP FUNCTION public.{assinatura}")
    op.execute("DELETE FROM auditoria_cadastro WHERE acao IN ('editar_pedido', 'editar_bancarios')")
    op.execute(M0031.M0030._check(M0031.ACOES))
    op.execute("ALTER TABLE auditoria_cadastro DROP COLUMN campos")
