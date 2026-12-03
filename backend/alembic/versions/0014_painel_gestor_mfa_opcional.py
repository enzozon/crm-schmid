"""2FA opcional por inquilino; leituras do painel do gestor e da auditoria

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-03

Spec 015 (#74).
- inquilinos.mfa_exigido (padrão true = spec 013) e mfa_exigido_desde. O CORTE da 0011 passa a
  aceitar sessão sem segundo fator quando o inquilino não exige e o usuário não tem fator
  (auth_mfa_dispensado). Quem tem fator continua apresentando-o.
- auth_2fa_dispensar (crm_auth): com a política desligada, o desafio de cadastro vira sessão
  sem passar pelo cadastro; com a política ligada devolve NULL (segue o fluxo da 0011).
- auth_mfa_politica (operador, crm_owner): liga/desliga e grava mfa_politica_alterada; ao
  religar, contas sem fator ganham 7 dias de carência contados de mfa_exigido_desde.
- painel_gestor_* e auditoria_auth_listar (crm_app): conferem gestor ativo da sessão (CR403) e
  validam o filtro (CR422). auditoria_auth continua sem SELECT para crm_app.

Downgrade: devolve as funções da 0011 e remove funções e colunas.
"""

import importlib.util
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType

from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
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


M7, M11 = (_migracao(n) for n in ("0007_portal_corretor", "0011_2fa"))

CORTE = (
    "(s.mfa_verificado_em IS NOT NULL OR u.mfa_carencia_ate > now()"
    " OR public.auth_mfa_dispensado(s.tenant_id, s.usuario_id))"
)
# CREATE OR REPLACE mantém assinatura, dono e grants; o downgrade devolve as da 0011.
ANTERIORES = (M11.APP_CURRENT_USUARIO, M11.AUTH_SESSAO)
NOVAS = tuple(M7._troca(f, M11.CORTE, CORTE) for f in ANTERIORES)

EVENTOS_SEGURANCA = (
    "mfa_falha",
    "mfa_bloqueio",
    "acesso_revogado",
    "papel_alterado",
    "mfa_reset_operacional",
    "mfa_politica_alterada",
)
# Convite de usuário interno (0002) e de corretor, com a origem no sufixo (0007).
EVENTOS_CONVITE_CRIADO = ("convite_criado", "convite_criado:gestor")
EVENTOS = (
    "login_ok",
    "logout",
    *EVENTOS_CONVITE_CRIADO,
    "convite_reemitido",
    "convite_aceito",
    "acesso_redefinido",
    "ativado",
    "desativado",
    "mfa_ok",
    "mfa_adiado",
    "mfa_cadastrado",
    "mfa_trocado",
    "mfa_troca_iniciada",
    "mfa_recuperacao_usada",
    "mfa_resetado",
    "mfa_reset_feito",
    *EVENTOS_SEGURANCA,
)


def _lista(valores: Sequence[str]) -> str:
    return "ARRAY[" + ", ".join(f"'{v}'" for v in valores) + "]"


VALIDA_DIAS = """
    IF p_dias IS NULL OR p_dias NOT IN (7, 30) THEN
        RAISE EXCEPTION 'dias deve ser 7 ou 30' USING ERRCODE = 'CR422';
    END IF;"""

FUNCOES = f"""
-- Sessão sem segundo fator aceita: inquilino não exige e o usuário não tem fator.
CREATE FUNCTION public.auth_mfa_dispensado(p_tenant uuid, p_usuario uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    SELECT EXISTS (SELECT 1 FROM public.inquilinos i WHERE i.id = p_tenant AND NOT i.mfa_exigido)
       AND NOT EXISTS (SELECT 1 FROM public.auth_totp t
                        WHERE t.tenant_id = p_tenant AND t.usuario_id = p_usuario)
$$;

-- Política desligada: o desafio de cadastro (login sem fator) vira sessão sem 2FA, sem teto de
-- carência. Política ligada ou usuário com fator: NULL (o chamador segue a etapa da 0011).
CREATE FUNCTION public.auth_2fa_dispensar(
    p_desafio_hash bytea, p_sessao_hash bytea, p_sessao_anterior bytea, p_ip text, p_ua text
) RETURNS timestamptz
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_d public.auth_desafios_2fa;
BEGIN
    v_d := public.auth_2fa_desafio(p_desafio_hash, ARRAY['cadastro']);
    IF NOT public.auth_mfa_dispensado(v_d.tenant_id, v_d.usuario_id) THEN
        RETURN NULL;
    END IF;
    DELETE FROM public.auth_desafios_2fa d WHERE d.token_hash = v_d.token_hash;
    RETURN public.auth_2fa_emitir(v_d.tenant_id, v_d.usuario_id, p_sessao_hash,
                                  p_sessao_anterior, p_ip, p_ua, false, NULL);
END;
$$;

-- Operador (CLI, crm_owner). p_tenant NULL só com um único inquilino. Ao religar, contas ativas
-- sem fator recebem 7 dias a partir de mfa_exigido_desde. Sem mudança: nada grava.
CREATE FUNCTION public.auth_mfa_politica(p_exigido boolean, p_tenant uuid DEFAULT NULL)
RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := p_tenant;
    v_atual boolean;
    v_desde timestamptz;
BEGIN
    IF p_exigido IS NULL THEN
        RAISE EXCEPTION 'política inválida' USING ERRCODE = 'CR422';
    END IF;
    IF v_tenant IS NULL THEN
        IF (SELECT count(*) FROM public.inquilinos) <> 1 THEN
            RAISE EXCEPTION 'informe o inquilino' USING ERRCODE = 'CR409';
        END IF;
        SELECT i.id INTO v_tenant FROM public.inquilinos i;
    END IF;
    SELECT i.mfa_exigido INTO v_atual FROM public.inquilinos i WHERE i.id = v_tenant FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'inquilino não encontrado' USING ERRCODE = 'CR404';
    END IF;
    IF v_atual = p_exigido THEN
        RETURN v_tenant;
    END IF;
    v_desde := CASE WHEN p_exigido THEN now() END;
    UPDATE public.inquilinos i SET mfa_exigido = p_exigido, mfa_exigido_desde = v_desde
     WHERE i.id = v_tenant;
    IF p_exigido THEN
        UPDATE public.usuarios u SET mfa_carencia_ate = v_desde + interval '7 days',
               atualizado_em = now()
         WHERE u.tenant_id = v_tenant AND u.ativo AND u.senha_hash IS NOT NULL
           AND NOT EXISTS (SELECT 1 FROM public.auth_totp t
                            WHERE t.tenant_id = u.tenant_id AND t.usuario_id = u.id);
    END IF;
    INSERT INTO public.auditoria_auth (tenant_id, evento)
    VALUES (v_tenant, 'mfa_politica_alterada');
    RETURN v_tenant;
END;
$$;

-- Gestor ativo da sessão da requisição (crm_app); devolve o inquilino.
CREATE FUNCTION public.painel_exige_gestor() RETURNS uuid
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
BEGIN
    PERFORM 1 FROM public.usuarios u
     WHERE u.tenant_id = v_tenant AND u.id = v_usuario AND u.papel = 'gestor' AND u.ativo;
    IF v_usuario IS NULL OR NOT FOUND THEN
        RAISE EXCEPTION 'requer gestor' USING ERRCODE = 'CR403';
    END IF;
    RETURN v_tenant;
END;
$$;

-- Cards (janela now() - p_dias). usuarios_ativos = usuários distintos com login_ok na janela;
-- convites_pendentes = convites vivos agora (não dependem da janela).
CREATE FUNCTION public.painel_gestor_resumo(p_dias integer)
RETURNS TABLE (acessos bigint, usuarios_ativos bigint, convites_pendentes bigint,
               convites_criados bigint, eventos_seguranca bigint)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.painel_exige_gestor();
BEGIN
    {VALIDA_DIAS}
    RETURN QUERY
    SELECT count(*) FILTER (WHERE a.evento = 'login_ok'),
           count(DISTINCT a.usuario_id) FILTER (WHERE a.evento = 'login_ok'),
           (SELECT count(*) FROM public.convites c
             WHERE c.tenant_id = v_tenant AND c.usado_em IS NULL AND c.expira_em > now()),
           count(*) FILTER (WHERE a.evento = ANY ({_lista(EVENTOS_CONVITE_CRIADO)})),
           count(*) FILTER (WHERE a.evento = ANY ({_lista(EVENTOS_SEGURANCA)}))
      FROM public.auditoria_auth a
     WHERE a.tenant_id = v_tenant AND a.em > now() - make_interval(days => p_dias);
END;
$$;

-- Acessos (login_ok) por dia civil de São Paulo, hoje incluído, dias sem acesso com zero.
CREATE FUNCTION public.painel_gestor_acessos_por_dia(p_dias integer)
RETURNS TABLE (dia date, acessos bigint)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.painel_exige_gestor();
    v_hoje date := (now() AT TIME ZONE 'America/Sao_Paulo')::date;
BEGIN
    {VALIDA_DIAS}
    RETURN QUERY
    SELECT v_hoje - g.n, count(a.id)
      FROM generate_series(p_dias - 1, 0, -1) AS g(n)
      LEFT JOIN public.auditoria_auth a
        ON a.tenant_id = v_tenant AND a.evento = 'login_ok'
       AND (a.em AT TIME ZONE 'America/Sao_Paulo')::date = v_hoje - g.n
     GROUP BY g.n ORDER BY g.n DESC;
END;
$$;

-- Último login_ok de cada usuário do inquilino (sem os usuários de sistema).
CREATE FUNCTION public.painel_gestor_ultimo_acesso()
RETURNS TABLE (usuario_id uuid, email text, nome text, papel text,
               ultimo_acesso_em timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.painel_exige_gestor();
BEGIN
    RETURN QUERY
    SELECT u.id, u.email, u.nome, u.papel::text,
           (SELECT max(a.em) FROM public.auditoria_auth a
             WHERE a.tenant_id = u.tenant_id AND a.usuario_id = u.id AND a.evento = 'login_ok')
      FROM public.usuarios u
     WHERE u.tenant_id = v_tenant AND NOT u.sistema
     ORDER BY 5 DESC NULLS LAST, u.email;
END;
$$;

-- Auditoria (somente leitura), mais recente primeiro. Período padrão de 30 dias até agora, no
-- máximo 366; p_usuario filtra alvo ou ator. O e-mail do alvo é o mascarado gravado; o do ator,
-- mascarado do cadastro atual.
CREATE FUNCTION public.auditoria_auth_listar(
    p_de timestamptz, p_ate timestamptz, p_evento text, p_usuario uuid,
    p_limite integer, p_offset integer
) RETURNS TABLE (em timestamptz, evento text, ator_usuario_id uuid, ator_email_mascarado text,
                 usuario_id uuid, email_mascarado text, ip_truncado text)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.painel_exige_gestor();
    v_ate timestamptz := coalesce(p_ate, now());
    v_de timestamptz := coalesce(p_de, coalesce(p_ate, now()) - interval '30 days');
BEGIN
    IF v_de > v_ate OR v_ate - v_de > interval '366 days' THEN
        RAISE EXCEPTION 'período inválido' USING ERRCODE = 'CR422';
    END IF;
    IF p_evento IS NOT NULL AND NOT p_evento = ANY ({_lista(EVENTOS)}) THEN
        RAISE EXCEPTION 'evento inválido' USING ERRCODE = 'CR422';
    END IF;
    IF p_limite IS NULL OR p_limite NOT BETWEEN 1 AND 200
       OR p_offset IS NULL OR p_offset < 0 THEN
        RAISE EXCEPTION 'paginação inválida' USING ERRCODE = 'CR422';
    END IF;
    RETURN QUERY
    SELECT a.em, a.evento, a.ator_usuario_id, public.auth_mascarar_email(t.email),
           a.usuario_id, a.email_mascarado, a.ip_truncado
      FROM public.auditoria_auth a
      LEFT JOIN public.usuarios t ON t.tenant_id = a.tenant_id AND t.id = a.ator_usuario_id
     WHERE a.tenant_id = v_tenant AND a.em >= v_de AND a.em <= v_ate
       AND (p_evento IS NULL OR a.evento = p_evento)
       AND (p_usuario IS NULL OR a.usuario_id = p_usuario OR a.ator_usuario_id = p_usuario)
     ORDER BY a.em DESC, a.id DESC
     LIMIT p_limite OFFSET p_offset;
END;
$$;
"""

FUNCOES_APP = (
    "painel_gestor_resumo(integer)",
    "painel_gestor_acessos_por_dia(integer)",
    "painel_gestor_ultimo_acesso()",
    "auditoria_auth_listar(timestamptz, timestamptz, text, uuid, integer, integer)",
)
FUNCOES_AUTH = ("auth_2fa_dispensar(bytea, bytea, bytea, text, text)",)
FUNCOES_INTERNAS = (
    "painel_exige_gestor()",
    "auth_mfa_politica(boolean, uuid)",
    "auth_mfa_dispensado(uuid, uuid)",
)


def upgrade() -> None:
    op.execute(
        "ALTER TABLE inquilinos ADD COLUMN mfa_exigido boolean NOT NULL DEFAULT true,"
        " ADD COLUMN mfa_exigido_desde timestamptz"
    )
    op.execute(FUNCOES)
    for definicao in NOVAS:
        op.execute(definicao)
    for assinatura in (*FUNCOES_APP, *FUNCOES_AUTH, *FUNCOES_INTERNAS):
        op.execute(f"REVOKE EXECUTE ON FUNCTION public.{assinatura} FROM PUBLIC")
    for assinatura in FUNCOES_APP:
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{assinatura} TO crm_app")
    for assinatura in FUNCOES_AUTH:
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{assinatura} TO crm_auth")


def downgrade() -> None:
    # Sessões sem fator emitidas com a política desligada deixam de valer pelo corte da 0011.
    for definicao in ANTERIORES:
        op.execute(definicao)
    for assinatura in (*FUNCOES_APP, *FUNCOES_AUTH, *FUNCOES_INTERNAS):
        op.execute(f"DROP FUNCTION public.{assinatura}")
    op.execute("ALTER TABLE inquilinos DROP COLUMN mfa_exigido, DROP COLUMN mfa_exigido_desde")
