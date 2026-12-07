"""Cadastro concluído vira corretora na carteira (spec 017c, regra 17 / D3 da 017).

- carteira_promover_pedido(par): cria o corretor (CNPJ novo) com procedência `cadastro`, ou
  manda as diferenças para a fila (corretor existente, sem tocar a procedência da spec 011);
  grava o vínculo conferido (cadastrado, manual) e liga pedidos_cadastro.corretor_id.
- cadastro_mudar_status chama a função ao ir para `concluido`, na mesma transação.
- auditoria_cadastro aceita a ação `promover_carteira`.
"""

import importlib.util
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType

from alembic import op

revision: str = "0018"
down_revision: str | None = "0017"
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


M17 = _migracao("0017_cadastro_seguradoras")

# texto da 0017, recriado com CREATE OR REPLACE (mantém dono e grants)
_INICIO = "CREATE FUNCTION public.cadastro_mudar_status("
_FIM = "-- Regra 15"
MUDAR_STATUS_0017 = (
    _INICIO.replace("CREATE", "CREATE OR REPLACE", 1)
    + M17.FUNCOES.split(_INICIO, 1)[1].split(_FIM, 1)[0]
)
_FIM_CORPO = "    VALUES (v_tenant, v_usuario, 'mudar_status', v_pedido, p_par);\n"
assert MUDAR_STATUS_0017.count(_FIM_CORPO) == 1
MUDAR_STATUS = MUDAR_STATUS_0017.replace(
    _FIM_CORPO,
    _FIM_CORPO + "    IF p_para = 'concluido' THEN\n"
    "        PERFORM public.carteira_promover_pedido(p_par);\n"
    "    END IF;\n",
)

ACOES_0017 = "'ler_bancarios', 'ler_documento', 'mudar_status', 'salvar_config'"
ACOES = ACOES_0017 + ", 'promover_carteira'"

ASSINATURA = "public.carteira_promover_pedido(uuid)"
PROMOVER = f"""
CREATE FUNCTION public.carteira_promover_pedido(p_par uuid) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
    v_seg text;
    v_seg_nome text;
    p public.pedidos_cadastro%ROWTYPE;
    v_corretor uuid;
    v_resp uuid;
    v_campos jsonb;
    v_atual jsonb;
    v_campo text;
    v_novo jsonb;
    v_antes text;
    v_existia boolean;
BEGIN
    SELECT s.seguradora, g.nome INTO v_seg, v_seg_nome
      FROM public.pedido_seguradoras s JOIN public.seguradoras g ON g.codigo = s.seguradora
     WHERE s.tenant_id = v_tenant AND s.id = p_par AND s.status = 'concluido';
    IF NOT FOUND THEN
        RAISE EXCEPTION 'par não concluído' USING ERRCODE = 'P0002';
    END IF;
    SELECT d.* INTO p FROM public.pedidos_cadastro d JOIN public.pedido_seguradoras s
        ON s.tenant_id = d.tenant_id AND s.pedido_id = d.id
     WHERE s.tenant_id = v_tenant AND s.id = p_par FOR UPDATE OF d;
    -- regra 7 da 017c: dois pares do mesmo CNPJ não criam dois corretores
    PERFORM pg_advisory_xact_lock(
        hashtextextended(format('carteira:%s:%s', v_tenant, p.cnpj), 0));

    -- campos conferidos; nulo/vazio não grava nem diverge
    v_campos := jsonb_strip_nulls(jsonb_build_object(
        'nome', nullif(btrim(p.razao_social), ''),
        'susep', nullif(btrim(p.susep), ''),
        'email', nullif(lower(btrim(p.email)), ''),
        'telefone', nullif(btrim(p.telefone), ''),
        'whatsapp', nullif(btrim(p.whatsapp), ''),
        'cep', nullif(btrim(p.cep), ''),
        'logradouro', nullif(btrim(p.logradouro), ''),
        'numero', nullif(btrim(p.numero), ''),
        'complemento', nullif(btrim(p.complemento), ''),
        'bairro', nullif(btrim(p.bairro), ''),
        'cidade', nullif(btrim(p.cidade), ''),
        'uf', nullif(btrim(p.uf), ''),
        'multicalculo', nullif(array_to_string(p.multicalculo, ', '), '')));

    SELECT c.id INTO v_corretor FROM public.corretores c
     WHERE c.tenant_id = v_tenant AND c.documento = p.cnpj FOR UPDATE;
    IF NOT FOUND THEN
        -- responsável: o do pedido se for comercial ativo; senão "A distribuir" (importador)
        SELECT u.id INTO v_resp FROM public.usuarios u
         WHERE u.tenant_id = v_tenant AND u.id = p.responsavel_id
           AND u.papel = 'comercial' AND u.ativo AND NOT u.pendente;
        IF v_resp IS NULL THEN
            INSERT INTO public.usuarios (tenant_id, email, nome, papel, senha_hash, ativo,
                   sistema)
            VALUES (v_tenant, format('a-distribuir+%s@sistema.invalid', v_tenant),
                    'A distribuir', 'comercial', '!sem-login', true, true)
            ON CONFLICT (email) DO NOTHING;
            SELECT u.id INTO STRICT v_resp FROM public.usuarios u
             WHERE u.tenant_id = v_tenant
               AND u.email = format('a-distribuir+%s@sistema.invalid', v_tenant);
        END IF;
        INSERT INTO public.corretores (tenant_id, tipo, documento, etapa, responsavel_id,
               origem, nome, susep, email, telefone, whatsapp, cep, logradouro, numero,
               complemento, bairro, cidade, uf, multicalculo)
        VALUES (v_tenant, 'pj', p.cnpj,
                CASE WHEN v_campos ? 'susep' THEN 'ativo' ELSE 'prospecto' END::etapa_corretor,
                v_resp, 'forms', v_campos->>'nome', v_campos->>'susep', v_campos->>'email',
                v_campos->>'telefone', v_campos->>'whatsapp', v_campos->>'cep',
                v_campos->>'logradouro', v_campos->>'numero', v_campos->>'complemento',
                v_campos->>'bairro', v_campos->>'cidade', v_campos->>'uf',
                v_campos->>'multicalculo')
        RETURNING id INTO v_corretor;
        -- mesmo hash do importador (sha256 do JSON do valor) para texto ASCII
        INSERT INTO public.procedencia_campos (tenant_id, corretor_id, campo, valor_hash, fonte)
        SELECT v_tenant, v_corretor, e.key, encode(sha256(convert_to(e.value::text, 'UTF8')),
               'hex'), 'cadastro'
          FROM jsonb_each(v_campos) e;
    ELSE
        -- não pisa na procedência da spec 011: diferença vai para a fila
        SELECT to_jsonb(c) INTO v_atual FROM public.corretores c
         WHERE c.tenant_id = v_tenant AND c.id = v_corretor;
        FOR v_campo, v_novo IN SELECT e.key, e.value FROM jsonb_each(v_campos) e LOOP
            IF v_atual->v_campo IS DISTINCT FROM v_novo THEN
                INSERT INTO public.fila_revisao (tenant_id, tipo, corretor_id, payload)
                VALUES (v_tenant, 'divergencia_planilha', v_corretor, jsonb_build_object(
                    'campo', v_campo, 'planilha', v_novo,
                    'sistema', coalesce(v_atual->v_campo, 'null'::jsonb),
                    'origem', 'cadastro', 'protocolo', p.protocolo))
                ON CONFLICT DO NOTHING;
            END IF;
        END LOOP;
    END IF;

    -- vínculo: grava o conferido; status_planilha nunca muda
    SELECT coalesce(v.status_verificado::text,
                    nullif(v.status_planilha::text, 'nao_verificado')), true
      INTO v_antes, v_existia
      FROM public.vinculos_seguradora v
     WHERE v.tenant_id = v_tenant AND v.corretor_id = v_corretor AND v.seguradora = v_seg
       FOR UPDATE;
    INSERT INTO public.vinculos_seguradora (tenant_id, corretor_id, seguradora,
           status_verificado, fonte, verificado_em, verificado_por)
    VALUES (v_tenant, v_corretor, v_seg, 'cadastrado', 'manual', now(), v_usuario)
    ON CONFLICT (tenant_id, corretor_id, seguradora) DO UPDATE
       SET status_verificado = EXCLUDED.status_verificado, fonte = EXCLUDED.fonte,
           verificado_em = EXCLUDED.verificado_em, verificado_por = EXCLUDED.verificado_por;
    IF v_existia AND v_antes IS DISTINCT FROM 'cadastrado' AND v_antes IS NOT NULL THEN
        INSERT INTO public.fila_revisao (tenant_id, tipo, corretor_id, payload)
        VALUES (v_tenant, 'divergencia_status', v_corretor, jsonb_build_object(
            'seguradora', v_seg_nome, 'motivo', 'cadastro_concluido',
            'status_verificado', 'cadastrado', 'status_anterior', v_antes,
            'protocolo', p.protocolo))
        ON CONFLICT DO NOTHING;
    END IF;

    UPDATE public.pedidos_cadastro SET corretor_id = v_corretor
     WHERE tenant_id = v_tenant AND id = p.id;
    INSERT INTO public.auditoria_cadastro (tenant_id, usuario_id, acao, pedido_id, par_id,
           seguradora)
    VALUES (v_tenant, v_usuario, 'promover_carteira', p.id, p_par, v_seg);
    RETURN v_corretor;
END;
$$;
REVOKE ALL ON FUNCTION {ASSINATURA} FROM PUBLIC;
"""


def _check(acoes: str) -> str:
    return (
        "ALTER TABLE auditoria_cadastro DROP CONSTRAINT auditoria_cadastro_acao_check,"
        f" ADD CONSTRAINT auditoria_cadastro_acao_check CHECK (acao IN ({acoes}))"
    )


def upgrade() -> None:
    op.execute(_check(ACOES))
    op.execute(PROMOVER)
    op.execute(MUDAR_STATUS)


def downgrade() -> None:
    op.execute(MUDAR_STATUS_0017)
    op.execute(f"DROP FUNCTION {ASSINATURA}")
    op.execute("DELETE FROM auditoria_cadastro WHERE acao = 'promover_carteira'")
    op.execute(_check(ACOES_0017))
