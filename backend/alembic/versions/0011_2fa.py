"""2FA (TOTP) para todos os papéis: desafio de login, cadastro, troca, recuperação, reset e
bloqueio

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-03

Spec 013 (#57). A senha (ou o aceite do convite) não cria mais sessão: cria um desafio de 10 min
(auth_desafios_2fa, hash do cookie __Host-crm_2fa). Só o segundo fator, o cadastro confirmado ou
o adiamento na carência emitem sessão. A verificação criptográfica (TOTP, AES-GCM) é do backend;
o banco guarda só a cifra do segredo e o SHA-256 dos códigos de recuperação, e garante passo
estritamente crescente, uso único dos códigos, cotas de falha e a emissão na mesma transação.

Corte: sessão sem mfa_verificado_em (antiga ou de carência) só vale enquanto o usuário está na
carência (auth_sessao e app_current_usuario). Contas ativas com senha recebem 7 dias.

Ordem de locks (estende a 0002): advisory 2FA da conta -> advisory 2FA do IP -> (corretores FOR
SHARE) -> advisory de gestores -> usuarios -> auth_totp/auth_recuperacao/desafios -> sessoes.

Downgrade (tráfego suspenso): revoga todas as sessões, apaga o material 2FA e devolve as funções
da 0007/0009; um novo upgrade exige novo cadastro.
"""

import importlib.util
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType

from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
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


M7, M9 = (_migracao(n) for n in ("0007_portal_corretor", "0009_auditoria_so_funcao"))

ANTERIORES = {
    "app_current_usuario": M7._funcao(M7.FUNCOES, "app_current_usuario"),
    "auth_sessao": M7._funcao(M7.FUNCOES, "auth_sessao"),
    "auth_limpar": M7._funcao(M9.FUNCOES, "auth_limpar"),
    "corretores_revogar_portal": M7._funcao(M7.FUNCOES, "corretores_revogar_portal"),
}
# Emissão direta de sessão (retiradas no upgrade, devolvidas ao crm_auth no downgrade).
EMISSAO_ANTIGA = {
    "auth_criar_sessao(uuid, integer, bytea, bytea, text, text, bytea)": M7._funcao(
        M7.FUNCOES, "auth_criar_sessao"
    ),
    "auth_aceitar_convite(bytea, text, bytea, text, text, bytea)": M7._funcao(
        M7.FUNCOES, "auth_aceitar_convite"
    ),
}

# Sessão sem segundo fator só vale na carência (corte global, inclusive sessões antigas).
CORTE = "(s.mfa_verificado_em IS NOT NULL OR u.mfa_carencia_ate > now())"

APP_CURRENT_USUARIO = M7._troca(
    ANTERIORES["app_current_usuario"],
    "       AND u.ativo AND u.senha_hash IS NOT NULL;",
    f"       AND u.ativo AND u.senha_hash IS NOT NULL AND {CORTE};",
)
AUTH_SESSAO = M7._troca(
    ANTERIORES["auth_sessao"],
    "       AND u.ativo AND u.senha_hash IS NOT NULL\n",
    f"       AND u.ativo AND u.senha_hash IS NOT NULL AND {CORTE}\n",
)
AUTH_LIMPAR = M7._troca(
    ANTERIORES["auth_limpar"],
    "    DELETE FROM public.convites WHERE expira_em <= now();\n",
    "    DELETE FROM public.convites WHERE expira_em <= now();\n"
    "    DELETE FROM public.auth_desafios_2fa WHERE expira_em <= now();\n"
    "    DELETE FROM public.auth_tentativas_2fa WHERE em < now() - interval '30 minutes';\n",
)
# Revogação definitiva do portal também apaga o fator, os códigos e os desafios.
REVOGAR_PORTAL = M7._troca(
    ANTERIORES["corretores_revogar_portal"],
    "            DELETE FROM public.sessoes s\n",
    "            PERFORM public.auth_2fa_apagar(NEW.tenant_id, v_usuario);\n"
    "            DELETE FROM public.sessoes s\n",
)

SESSAO_VALIDA = M7.SESSAO_VALIDA
EXPIRA = M7.EXPIRA_ABSOLUTO
ACESSO_CORRETOR = """
    IF v_corretor IS NOT NULL
       AND NOT public.auth_corretor_com_acesso(v_tenant, v_corretor) THEN
        RAISE EXCEPTION 'desafio inválido' USING ERRCODE = 'CR401';
    END IF;"""

FUNCOES = f"""
CREATE FUNCTION public.auth_auditar_ator(
    p_tenant uuid, p_usuario uuid, p_evento text, p_ip text, p_ator uuid
) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    INSERT INTO public.auditoria_auth
        (tenant_id, usuario_id, evento, email_mascarado, ip_truncado, ator_usuario_id)
    SELECT p_tenant, p_usuario, p_evento, public.auth_mascarar_email(u.email),
           public.auditoria_ip(p_ip), p_ator
      FROM public.usuarios u WHERE u.tenant_id = p_tenant AND u.id = p_usuario
$$;

CREATE FUNCTION public.auth_2fa_expurgar() RETURNS bigint
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    WITH desafios AS (
        DELETE FROM public.auth_desafios_2fa WHERE expira_em <= now() RETURNING 1
    ), tentativas AS (
        DELETE FROM public.auth_tentativas_2fa WHERE em <= now() - interval '30 minutes'
        RETURNING 1
    )
    SELECT (SELECT count(*) FROM desafios) + (SELECT count(*) FROM tentativas)
$$;

-- Fator, códigos e desafios do usuário (troca, reset, revogação). Usuário já travado.
CREATE FUNCTION public.auth_2fa_apagar(p_tenant uuid, p_usuario uuid) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    DELETE FROM public.auth_totp t WHERE t.tenant_id = p_tenant AND t.usuario_id = p_usuario;
    DELETE FROM public.auth_recuperacao r
     WHERE r.tenant_id = p_tenant AND r.usuario_id = p_usuario;
    DELETE FROM public.auth_desafios_2fa d
     WHERE d.tenant_id = p_tenant AND d.usuario_id = p_usuario;
$$;

-- Cotas de falha (regra 7): 5 por conta e 30 por IP em 15 min; só falhas contam.
CREATE FUNCTION public.auth_2fa_bloqueio(p_usuario uuid, p_ip_chave bytea)
RETURNS TABLE (bloqueado boolean, retry_after integer)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    WITH conta AS (
        SELECT em FROM public.auth_tentativas_2fa WHERE usuario_id = p_usuario
         ORDER BY em DESC LIMIT 5
    ), ip AS (
        SELECT em FROM public.auth_tentativas_2fa WHERE ip_chave = p_ip_chave
         ORDER BY em DESC LIMIT 30
    ), limites AS (
        SELECT max(em) + interval '15 minutes' AS ate FROM conta
          HAVING count(*) = 5 AND max(em) - min(em) < interval '15 minutes'
        UNION ALL
        SELECT max(em) + interval '15 minutes' FROM ip
          HAVING count(*) = 30 AND max(em) - min(em) < interval '15 minutes'
    )
    SELECT coalesce(max(ate) > now(), false),
           greatest(0, ceil(extract(epoch FROM max(ate) - now())))::integer
      FROM limites
$$;

-- Titular pelo desafio vivo ou pela sessão completa (mfa_verificado_em) válida.
CREATE FUNCTION public.auth_2fa_titular(p_desafio_hash bytea, p_sessao_hash bytea)
RETURNS TABLE (tenant_id uuid, usuario_id uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    SELECT d.tenant_id, d.usuario_id FROM public.auth_desafios_2fa d
     WHERE p_desafio_hash IS NOT NULL AND d.token_hash = p_desafio_hash AND d.expira_em > now()
    UNION ALL
    SELECT s.tenant_id, s.usuario_id FROM public.sessoes s
      JOIN public.usuarios u ON u.tenant_id = s.tenant_id AND u.id = s.usuario_id
     WHERE p_desafio_hash IS NULL AND s.token_hash = p_sessao_hash
       AND s.mfa_verificado_em IS NOT NULL AND {SESSAO_VALIDA}
       AND u.ativo AND u.senha_hash IS NOT NULL
$$;

-- Abre a verificação: serializa por conta e por IP (até o fim da transação), revalida o
-- desafio (ou a sessão completa) e devolve o estado de bloqueio e o material cifrado.
CREATE FUNCTION public.auth_2fa_abrir(
    p_desafio_hash bytea, p_sessao_hash bytea, p_ip_chave bytea
) RETURNS TABLE (
    tenant_id uuid, usuario_id uuid, finalidade text, carencia_ate timestamptz,
    expira_em timestamptz, bloqueado boolean, retry_after integer,
    fator_id uuid, chave_id text, cifra bytea, nonce bytea,
    pend_fator_id uuid, pend_chave_id text, pend_cifra bytea, pend_nonce bytea
)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid;
    v_usuario uuid;
    v_corretor uuid;
    v_d public.auth_desafios_2fa;
    v_b record;
BEGIN
    SELECT t.tenant_id, t.usuario_id INTO v_tenant, v_usuario
      FROM public.auth_2fa_titular(p_desafio_hash, p_sessao_hash) t;
    IF NOT FOUND THEN
        RETURN;
    END IF;
    IF p_desafio_hash IS NULL AND p_sessao_hash IS NOT NULL
       AND current_setting('app.sessao', true) = encode(p_sessao_hash, 'hex') THEN
        PERFORM public.auth_exige_gestor();
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('auth_2fa_u:' || v_usuario::text, 0));
    PERFORM pg_advisory_xact_lock(
        hashtextextended('auth_2fa_i:' || encode(p_ip_chave, 'hex'), 0));
    -- revalida sob o lock (consumo concorrente, reset, troca, logout da sessão de origem)
    PERFORM 1 FROM public.auth_2fa_titular(p_desafio_hash, p_sessao_hash) t
     WHERE t.usuario_id = v_usuario;
    IF NOT FOUND THEN
        RETURN;
    END IF;
    SELECT u.corretor_id INTO v_corretor FROM public.usuarios u
     WHERE u.tenant_id = v_tenant AND u.id = v_usuario;
    IF v_corretor IS NOT NULL
       AND NOT public.auth_corretor_com_acesso(v_tenant, v_corretor) THEN
        RETURN;
    END IF;
    PERFORM 1 FROM public.usuarios u
     WHERE u.tenant_id = v_tenant AND u.id = v_usuario FOR UPDATE;
    IF NOT FOUND THEN
        RETURN;
    END IF;
    PERFORM 1 FROM public.auth_2fa_titular(p_desafio_hash, p_sessao_hash) t
     WHERE t.usuario_id = v_usuario;
    IF NOT FOUND THEN
        RETURN;
    END IF;
    IF p_desafio_hash IS NOT NULL THEN
        SELECT d.* INTO v_d FROM public.auth_desafios_2fa d
          JOIN public.usuarios u ON u.tenant_id = d.tenant_id AND u.id = d.usuario_id
         WHERE d.token_hash = p_desafio_hash AND u.ativo AND u.senha_hash IS NOT NULL
           AND u.credencial_versao = d.credencial_versao
           AND (d.finalidade <> 'troca' OR EXISTS (
                SELECT 1 FROM public.sessoes s
                 WHERE s.token_hash = d.sessao_origem_hash AND s.expira_em_absoluto > now()));
        IF NOT FOUND THEN
            RETURN;
        END IF;
    END IF;
    SELECT * INTO v_b FROM public.auth_2fa_bloqueio(v_usuario, p_ip_chave);
    RETURN QUERY
    SELECT v_tenant, v_usuario, v_d.finalidade, u.mfa_carencia_ate, v_d.expira_em,
           v_b.bloqueado, v_b.retry_after,
           t.fator_id, t.chave_id, t.cifra, t.nonce,
           v_d.fator_id, v_d.chave_id, v_d.cifra, v_d.nonce
      FROM public.usuarios u
      LEFT JOIN public.auth_totp t ON t.tenant_id = u.tenant_id AND t.usuario_id = u.id
     WHERE u.tenant_id = v_tenant AND u.id = v_usuario;
END;
$$;

-- Falha de verificação: grava (a cota sobrevive ao erro HTTP) e audita; devolve o bloqueio.
CREATE FUNCTION public.auth_2fa_falha(
    p_desafio_hash bytea, p_sessao_hash bytea, p_ip_chave bytea, p_ip text
) RETURNS TABLE (bloqueado boolean, retry_after integer)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid;
    v_usuario uuid;
    v_b record;
BEGIN
    SELECT t.tenant_id, t.usuario_id INTO v_tenant, v_usuario
      FROM public.auth_2fa_titular(p_desafio_hash, p_sessao_hash) t;
    IF NOT FOUND THEN
        RETURN QUERY SELECT false, 0;
        RETURN;
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('auth_2fa_u:' || v_usuario::text, 0));
    PERFORM pg_advisory_xact_lock(
        hashtextextended('auth_2fa_i:' || encode(p_ip_chave, 'hex'), 0));
    SELECT * INTO v_b FROM public.auth_2fa_bloqueio(v_usuario, p_ip_chave);
    IF v_b.bloqueado THEN  -- não estende o bloqueio
        RETURN QUERY SELECT v_b.bloqueado, v_b.retry_after;
        RETURN;
    END IF;
    INSERT INTO public.auth_tentativas_2fa (tenant_id, usuario_id, ip_chave)
    VALUES (v_tenant, v_usuario, p_ip_chave);
    PERFORM public.auth_auditar(v_tenant, v_usuario, 'mfa_falha', p_ip);
    SELECT * INTO v_b FROM public.auth_2fa_bloqueio(v_usuario, p_ip_chave);
    IF v_b.bloqueado THEN
        PERFORM public.auth_auditar(v_tenant, v_usuario, 'mfa_bloqueio', p_ip);
    END IF;
    RETURN QUERY SELECT v_b.bloqueado, v_b.retry_after;
END;
$$;

-- Emissão (interna): rotaciona a sessão do navegador, grava e devolve a expiração absoluta.
CREATE FUNCTION public.auth_2fa_emitir(
    p_tenant uuid, p_usuario uuid, p_sessao_hash bytea, p_sessao_anterior bytea,
    p_ip text, p_ua text, p_verificada boolean, p_teto timestamptz
) RETURNS timestamptz
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_papel public.papel_usuario;
    v_expira timestamptz;
BEGIN
    SELECT u.papel INTO v_papel FROM public.usuarios u
     WHERE u.tenant_id = p_tenant AND u.id = p_usuario;
    IF p_sessao_anterior IS NOT NULL THEN
        DELETE FROM public.sessoes s WHERE s.token_hash = p_sessao_anterior;
    END IF;
    PERFORM public.auth_auditar(p_tenant, p_usuario, 'login_ok', p_ip);
    INSERT INTO public.sessoes AS s (token_hash, tenant_id, usuario_id, ip_truncado, user_agent,
                                     expira_em_absoluto, mfa_verificado_em)
    VALUES (p_sessao_hash, p_tenant, p_usuario, p_ip, left(p_ua, 200),
            least({EXPIRA.format(papel="v_papel")}, coalesce(p_teto, 'infinity')),
            CASE WHEN p_verificada THEN now() END)
    RETURNING s.expira_em_absoluto INTO v_expira;
    RETURN v_expira;
END;
$$;

-- Desafio na mão: trava o usuário (ordem corretores -> usuarios) e confere versão e finalidade.
CREATE FUNCTION public.auth_2fa_desafio(p_desafio_hash bytea, p_finalidades text[])
RETURNS public.auth_desafios_2fa
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_d public.auth_desafios_2fa;
    v_tenant uuid;
    v_corretor uuid;
BEGIN
    SELECT d.* INTO v_d FROM public.auth_desafios_2fa d
     WHERE d.token_hash = p_desafio_hash AND d.expira_em > now();
    IF NOT FOUND THEN
        RAISE EXCEPTION 'desafio inválido' USING ERRCODE = 'CR401';
    END IF;
    IF NOT v_d.finalidade = ANY (p_finalidades) THEN
        RAISE EXCEPTION 'etapa fora de ordem' USING ERRCODE = 'CR409';
    END IF;
    v_tenant := v_d.tenant_id;
    SELECT u.corretor_id INTO v_corretor FROM public.usuarios u
     WHERE u.tenant_id = v_tenant AND u.id = v_d.usuario_id;
    {ACESSO_CORRETOR}
    PERFORM 1 FROM public.usuarios u
     WHERE u.tenant_id = v_tenant AND u.id = v_d.usuario_id AND u.ativo
       AND u.senha_hash IS NOT NULL AND u.credencial_versao = v_d.credencial_versao
       FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'desafio inválido' USING ERRCODE = 'CR401';
    END IF;
    SELECT d.* INTO v_d FROM public.auth_desafios_2fa d
     WHERE d.token_hash = p_desafio_hash AND d.expira_em > now() FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'desafio inválido' USING ERRCODE = 'CR401';
    END IF;
    IF v_d.finalidade = 'troca' AND NOT EXISTS (
        SELECT 1 FROM public.sessoes s
         JOIN public.usuarios u ON u.tenant_id = s.tenant_id AND u.id = s.usuario_id
                 WHERE s.token_hash = v_d.sessao_origem_hash AND {SESSAO_VALIDA}) THEN
        RAISE EXCEPTION 'desafio inválido' USING ERRCODE = 'CR401';
    END IF;
    RETURN v_d;
END;
$$;

-- Prova do titular (TOTP com passo estritamente maior, ou código de recuperação de uso único).
-- Falsa: nada muda (o chamador registra a falha).
CREATE FUNCTION public.auth_2fa_consumir_prova(
    p_tenant uuid, p_usuario uuid, p_passo bigint, p_codigo_hash bytea, p_ip text
) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF p_passo IS NOT NULL THEN
        UPDATE public.auth_totp t SET ultimo_passo = p_passo
         WHERE t.tenant_id = p_tenant AND t.usuario_id = p_usuario AND t.ultimo_passo < p_passo;
        RETURN FOUND;
    END IF;
    DELETE FROM public.auth_recuperacao r
     WHERE r.tenant_id = p_tenant AND r.usuario_id = p_usuario AND r.codigo_hash = p_codigo_hash
       AND EXISTS (SELECT 1 FROM public.auth_totp t
                    WHERE t.tenant_id = p_tenant AND t.usuario_id = p_usuario);
    IF FOUND THEN
        PERFORM public.auth_auditar(p_tenant, p_usuario, 'mfa_recuperacao_usada', p_ip);
    END IF;
    RETURN FOUND;
END;
$$;

-- Senha conferida (login): abre o desafio de login (fator ativo) ou de cadastro.
CREATE FUNCTION public.auth_2fa_iniciar(
    p_usuario_id uuid, p_credencial_versao integer, p_desafio_hash bytea,
    p_desafio_anterior bytea, p_chave_email bytea
) RETURNS TABLE (etapa text, expira_em timestamptz, carencia_ate timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid;
    v_corretor uuid;
    v_carencia timestamptz;
    v_finalidade text;
BEGIN
    SELECT u.tenant_id, u.corretor_id INTO v_tenant, v_corretor FROM public.usuarios u
     WHERE u.id = p_usuario_id;
    IF v_corretor IS NOT NULL
       AND NOT public.auth_corretor_com_acesso(v_tenant, v_corretor) THEN
        RETURN;
    END IF;
    SELECT u.mfa_carencia_ate INTO v_carencia FROM public.usuarios u
     WHERE u.id = p_usuario_id AND u.ativo AND u.senha_hash IS NOT NULL
       AND u.credencial_versao = p_credencial_versao
       FOR UPDATE;
    IF NOT FOUND THEN
        RETURN;
    END IF;
    IF p_desafio_anterior IS NOT NULL THEN
        DELETE FROM public.auth_desafios_2fa d WHERE d.token_hash = p_desafio_anterior;
    END IF;
    DELETE FROM public.login_tentativas t WHERE t.chave_email = p_chave_email;
    v_finalidade := CASE WHEN EXISTS (
        SELECT 1 FROM public.auth_totp t
         WHERE t.tenant_id = v_tenant AND t.usuario_id = p_usuario_id)
        THEN 'login' ELSE 'cadastro' END;
    RETURN QUERY
    INSERT INTO public.auth_desafios_2fa AS d
        (token_hash, tenant_id, usuario_id, credencial_versao, finalidade)
    VALUES (p_desafio_hash, v_tenant, p_usuario_id, p_credencial_versao, v_finalidade)
    RETURNING CASE d.finalidade WHEN 'login' THEN 'verificar' ELSE 'cadastrar' END,
              d.expira_em,
              CASE WHEN d.finalidade = 'cadastro' AND v_carencia > now() THEN v_carencia END;
END;
$$;

-- Aceite do convite: grava a senha, consome o convite e abre o desafio (sem sessão).
CREATE FUNCTION public.auth_2fa_aceitar_convite(
    p_token_hash bytea, p_senha_hash text, p_desafio_hash bytea, p_ip text,
    p_desafio_anterior bytea
) RETURNS TABLE (etapa text, expira_em timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_usuario uuid;
    v_tenant uuid;
    v_corretor uuid;
    v_versao integer;
BEGIN
    SELECT c.usuario_id, c.tenant_id INTO v_usuario, v_tenant
      FROM public.convites c WHERE c.token_hash = p_token_hash;
    IF NOT FOUND THEN
        RETURN;
    END IF;
    SELECT u.corretor_id INTO v_corretor FROM public.usuarios u
     WHERE u.tenant_id = v_tenant AND u.id = v_usuario;
    IF v_corretor IS NOT NULL
       AND NOT public.auth_corretor_com_acesso(v_tenant, v_corretor) THEN
        RETURN;
    END IF;
    PERFORM 1 FROM public.usuarios u
     WHERE u.tenant_id = v_tenant AND u.id = v_usuario AND u.ativo AND u.senha_hash IS NULL
       FOR UPDATE;
    IF NOT FOUND THEN
        RETURN;
    END IF;
    PERFORM 1 FROM public.convites c
     WHERE c.token_hash = p_token_hash AND c.usado_em IS NULL AND c.expira_em > now()
       FOR UPDATE;
    IF NOT FOUND THEN
        RETURN;
    END IF;
    -- convite aceito após a ativação (inclusive redefinição de acesso): cadastro imediato
    UPDATE public.usuarios u SET senha_hash = p_senha_hash, atualizado_em = now(),
           mfa_carencia_ate = NULL, credencial_versao = u.credencial_versao + 1
     WHERE u.tenant_id = v_tenant AND u.id = v_usuario
    RETURNING u.credencial_versao INTO v_versao;
    UPDATE public.convites c SET usado_em = now() WHERE c.token_hash = p_token_hash;
    IF p_desafio_anterior IS NOT NULL THEN
        DELETE FROM public.auth_desafios_2fa d WHERE d.token_hash = p_desafio_anterior;
    END IF;
    PERFORM public.auth_auditar(v_tenant, v_usuario, 'convite_aceito', p_ip);
    RETURN QUERY
    INSERT INTO public.auth_desafios_2fa AS d
        (token_hash, tenant_id, usuario_id, credencial_versao, finalidade)
    VALUES (p_desafio_hash, v_tenant, v_usuario, v_versao,
            CASE WHEN EXISTS (SELECT 1 FROM public.auth_totp t
                               WHERE t.tenant_id = v_tenant AND t.usuario_id = v_usuario)
                 THEN 'login' ELSE 'cadastro' END)
    RETURNING CASE d.finalidade WHEN 'login' THEN 'verificar' ELSE 'cadastrar' END, d.expira_em;
END;
$$;

-- Segredo pendente do cadastro/troca: a primeira chamada grava, as seguintes devolvem o mesmo.
CREATE FUNCTION public.auth_2fa_pendente(
    p_desafio_hash bytea, p_fator_id uuid, p_chave_id text, p_cifra bytea, p_nonce bytea
) RETURNS TABLE (fator_id uuid, chave_id text, cifra bytea, nonce bytea)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_d public.auth_desafios_2fa;
BEGIN
    v_d := public.auth_2fa_desafio(p_desafio_hash, ARRAY['cadastro', 'troca']);
    RETURN QUERY
    UPDATE public.auth_desafios_2fa d
       SET fator_id = coalesce(d.fator_id, p_fator_id),
           chave_id = coalesce(d.chave_id, p_chave_id),
           cifra = coalesce(d.cifra, p_cifra),
           nonce = coalesce(d.nonce, p_nonce)
     WHERE d.token_hash = v_d.token_hash
    RETURNING d.fator_id, d.chave_id, d.cifra, d.nonce;
END;
$$;

-- Confirmação do cadastro/troca com o passo aceito: ativa o fator, troca os 10 códigos, encerra
-- a carência e emite sessão completa. Troca: nova versão e fim das sessões anteriores.
CREATE FUNCTION public.auth_2fa_confirmar(
    p_desafio_hash bytea, p_passo bigint, p_codigos bytea[], p_sessao_hash bytea,
    p_sessao_anterior bytea, p_ip text, p_ua text
) RETURNS timestamptz
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_d public.auth_desafios_2fa;
BEGIN
    v_d := public.auth_2fa_desafio(p_desafio_hash, ARRAY['cadastro', 'troca']);
    IF v_d.fator_id IS NULL THEN
        RAISE EXCEPTION 'etapa fora de ordem' USING ERRCODE = 'CR409';
    END IF;
    IF cardinality(p_codigos) IS DISTINCT FROM 10 THEN
        RAISE EXCEPTION 'códigos inválidos' USING ERRCODE = 'CR422';
    END IF;
    PERFORM public.auth_2fa_apagar(v_d.tenant_id, v_d.usuario_id);
    INSERT INTO public.auth_totp
        (tenant_id, usuario_id, fator_id, chave_id, cifra, nonce, ultimo_passo)
    VALUES (v_d.tenant_id, v_d.usuario_id, v_d.fator_id, v_d.chave_id, v_d.cifra, v_d.nonce,
            p_passo);
    INSERT INTO public.auth_recuperacao (tenant_id, usuario_id, codigo_hash)
    SELECT v_d.tenant_id, v_d.usuario_id, c FROM unnest(p_codigos) AS c;
    UPDATE public.usuarios u SET mfa_carencia_ate = NULL, atualizado_em = now(),
           credencial_versao = u.credencial_versao
               + CASE WHEN v_d.finalidade = 'troca' THEN 1 ELSE 0 END
     WHERE u.tenant_id = v_d.tenant_id AND u.id = v_d.usuario_id;
    -- troca: todas as sessões; cadastro: as de carência (já cortadas pela regra)
    DELETE FROM public.sessoes s
     WHERE s.tenant_id = v_d.tenant_id AND s.usuario_id = v_d.usuario_id
       AND (v_d.finalidade = 'troca' OR s.mfa_verificado_em IS NULL);
    PERFORM public.auth_auditar(v_d.tenant_id, v_d.usuario_id,
        CASE v_d.finalidade WHEN 'troca' THEN 'mfa_trocado' ELSE 'mfa_cadastrado' END, p_ip);
    RETURN public.auth_2fa_emitir(v_d.tenant_id, v_d.usuario_id, p_sessao_hash,
                                  p_sessao_anterior, p_ip, p_ua, true, NULL);
END;
$$;

-- Login com o segundo fator. NULL = prova recusada (o chamador registra a falha).
CREATE FUNCTION public.auth_2fa_verificar(
    p_desafio_hash bytea, p_passo bigint, p_codigo_hash bytea, p_sessao_hash bytea,
    p_sessao_anterior bytea, p_ip text, p_ua text
) RETURNS timestamptz
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_d public.auth_desafios_2fa;
BEGIN
    v_d := public.auth_2fa_desafio(p_desafio_hash, ARRAY['login']);
    IF NOT public.auth_2fa_consumir_prova(v_d.tenant_id, v_d.usuario_id, p_passo,
                                          p_codigo_hash, p_ip) THEN
        RETURN NULL;
    END IF;
    DELETE FROM public.auth_desafios_2fa d WHERE d.token_hash = v_d.token_hash;
    PERFORM public.auth_auditar(v_d.tenant_id, v_d.usuario_id, 'mfa_ok', p_ip);
    RETURN public.auth_2fa_emitir(v_d.tenant_id, v_d.usuario_id, p_sessao_hash,
                                  p_sessao_anterior, p_ip, p_ua, true, NULL);
END;
$$;

-- "Configurar depois": só na carência; sessão sem 2FA limitada ao prazo.
CREATE FUNCTION public.auth_2fa_adiar(
    p_desafio_hash bytea, p_sessao_hash bytea, p_sessao_anterior bytea, p_ip text, p_ua text
) RETURNS timestamptz
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_d public.auth_desafios_2fa;
    v_carencia timestamptz;
BEGIN
    v_d := public.auth_2fa_desafio(p_desafio_hash, ARRAY['cadastro']);
    SELECT u.mfa_carencia_ate INTO v_carencia FROM public.usuarios u
     WHERE u.tenant_id = v_d.tenant_id AND u.id = v_d.usuario_id;
    IF v_carencia IS NULL OR v_carencia <= now() THEN
        RAISE EXCEPTION 'carência encerrada' USING ERRCODE = 'CR409';
    END IF;
    DELETE FROM public.auth_desafios_2fa d WHERE d.token_hash = v_d.token_hash;
    PERFORM public.auth_auditar(v_d.tenant_id, v_d.usuario_id, 'mfa_adiado', p_ip);
    RETURN public.auth_2fa_emitir(v_d.tenant_id, v_d.usuario_id, p_sessao_hash,
                                  p_sessao_anterior, p_ip, p_ua, false, v_carencia);
END;
$$;

CREATE FUNCTION public.auth_2fa_cancelar(p_desafio_hash bytea) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    DELETE FROM public.auth_desafios_2fa d WHERE d.token_hash = p_desafio_hash
$$;

-- Troca pelo titular (sessão completa + senha conferida no backend + prova nova): consome a
-- prova e abre o desafio de troca ligado à sessão de origem. NULL = prova recusada.
CREATE FUNCTION public.auth_2fa_troca_iniciar(
    p_sessao_hash bytea, p_passo bigint, p_codigo_hash bytea, p_desafio_hash bytea,
    p_desafio_anterior bytea, p_ip text
) RETURNS timestamptz
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid;
    v_usuario uuid;
    v_versao integer;
    v_expira timestamptz;
BEGIN
    SELECT t.tenant_id, t.usuario_id INTO v_tenant, v_usuario
      FROM public.auth_2fa_titular(NULL, p_sessao_hash) t;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'sessão sem 2FA' USING ERRCODE = '42501';
    END IF;
    SELECT u.credencial_versao INTO v_versao FROM public.usuarios u
     WHERE u.tenant_id = v_tenant AND u.id = v_usuario FOR UPDATE;
    IF NOT public.auth_2fa_consumir_prova(v_tenant, v_usuario, p_passo, p_codigo_hash, p_ip) THEN
        RETURN NULL;
    END IF;
    DELETE FROM public.auth_desafios_2fa d
     WHERE d.token_hash = p_desafio_anterior
        OR (d.tenant_id = v_tenant AND d.usuario_id = v_usuario AND d.finalidade = 'troca');
    INSERT INTO public.auth_desafios_2fa AS d
        (token_hash, tenant_id, usuario_id, credencial_versao, finalidade, sessao_origem_hash)
    VALUES (p_desafio_hash, v_tenant, v_usuario, v_versao, 'troca', p_sessao_hash)
    RETURNING d.expira_em INTO v_expira;
    PERFORM public.auth_auditar(v_tenant, v_usuario, 'mfa_troca_iniciada', p_ip);
    RETURN v_expira;
END;
$$;

-- Reset pelo gestor (sessão completa, senha conferida no backend, TOTP novo do gestor): apaga
-- fator, códigos, desafios, sessões e convites do alvo e abre convite de redefinição.
CREATE FUNCTION public.auth_2fa_resetar(
    p_alvo uuid, p_passo_ator bigint, p_token_hash bytea, p_ip text
) RETURNS timestamptz
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.auth_exige_gestor();
    v_ator uuid := public.app_current_usuario();
    v_u record;
BEGIN
    PERFORM 1 FROM public.auth_2fa_titular(
        NULL, decode(nullif(current_setting('app.sessao', true), ''), 'hex')) t
     WHERE t.tenant_id = v_tenant AND t.usuario_id = v_ator;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'requer sessão com 2FA' USING ERRCODE = '42501';
    END IF;
    IF p_alvo = v_ator THEN
        RAISE EXCEPTION 'use a troca do próprio 2FA' USING ERRCODE = 'CR409';
    END IF;
    PERFORM public.auth_exige_vinculo_valido(v_tenant, p_alvo);
    SELECT u.ativo, u.senha_hash IS NULL AS pendente INTO v_u FROM public.usuarios u
     WHERE u.tenant_id = v_tenant AND u.id = p_alvo FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'usuário não encontrado' USING ERRCODE = 'CR404';
    END IF;
    IF NOT v_u.ativo OR v_u.pendente THEN
        RAISE EXCEPTION 'só usuário ativo' USING ERRCODE = 'CR409';
    END IF;
    UPDATE public.auth_totp t SET ultimo_passo = p_passo_ator
     WHERE t.tenant_id = v_tenant AND t.usuario_id = v_ator AND t.ultimo_passo < p_passo_ator;
    IF NOT FOUND THEN  -- passo repetido/antigo: nada mudou (o chamador registra a falha)
        RETURN NULL;
    END IF;
    UPDATE public.usuarios u SET senha_hash = NULL, mfa_carencia_ate = NULL,
           atualizado_em = now(), credencial_versao = u.credencial_versao + 1
     WHERE u.tenant_id = v_tenant AND u.id = p_alvo;
    PERFORM public.auth_2fa_apagar(v_tenant, p_alvo);
    DELETE FROM public.sessoes s WHERE s.tenant_id = v_tenant AND s.usuario_id = p_alvo;
    PERFORM public.auth_exige_gestor_restante(v_tenant);
    PERFORM public.auth_auditar_ator(v_tenant, p_alvo, 'mfa_resetado', p_ip, v_ator);
    PERFORM public.auth_auditar_ator(v_tenant, v_ator, 'mfa_reset_feito', p_ip, v_ator);
    RETURN public.auth_novo_convite(v_tenant, p_alvo, p_token_hash);
END;
$$;

-- Estado mínimo do titular da sessão da requisição (crm_app, /auth/me).
CREATE FUNCTION public.auth_mfa_estado()
RETURNS TABLE (mfa_ativo boolean, carencia_ate timestamptz, sessao_verificada boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_hash bytea;
BEGIN
    BEGIN
        v_hash := decode(nullif(current_setting('app.sessao', true), ''), 'hex');
    EXCEPTION WHEN invalid_parameter_value OR invalid_text_representation THEN
        RETURN;
    END;
    RETURN QUERY
    SELECT EXISTS (SELECT 1 FROM public.auth_totp t
                    WHERE t.tenant_id = s.tenant_id AND t.usuario_id = s.usuario_id),
           u.mfa_carencia_ate, s.mfa_verificado_em IS NOT NULL
      FROM public.sessoes s
      JOIN public.usuarios u ON u.tenant_id = s.tenant_id AND u.id = s.usuario_id
     WHERE s.token_hash = v_hash AND s.tenant_id = public.app_current_tenant();
END;
$$;

-- Operador (CLI, crm_owner): gestor único que perdeu fator e códigos, com identidade comprovada
-- e autorização fora do CRM. Mantém a senha; o próximo login exige novo cadastro.
CREATE FUNCTION public.auth_2fa_reset_operacional(p_email text) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid;
    v_usuario uuid;
BEGIN
    SELECT u.tenant_id, u.id INTO v_tenant, v_usuario FROM public.usuarios u
     WHERE u.email = lower(btrim(p_email)) AND u.ativo AND u.papel = 'gestor';
    IF NOT FOUND THEN
        RAISE EXCEPTION 'gestor ativo não encontrado' USING ERRCODE = 'CR404';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('auth_gestores:' || v_tenant::text, 0));
    PERFORM 1 FROM public.usuarios u
     WHERE u.tenant_id = v_tenant AND u.id = v_usuario
       AND u.ativo AND u.papel = 'gestor' AND u.senha_hash IS NOT NULL FOR UPDATE;
    IF NOT FOUND OR EXISTS (
        SELECT 1 FROM public.usuarios u WHERE u.tenant_id = v_tenant AND u.id <> v_usuario
          AND u.ativo AND u.papel = 'gestor' AND u.senha_hash IS NOT NULL
    ) THEN
        RAISE EXCEPTION 'a recuperação operacional requer gestor único' USING ERRCODE = 'CR409';
    END IF;
    UPDATE public.usuarios u SET mfa_carencia_ate = NULL, atualizado_em = now(),
           credencial_versao = u.credencial_versao + 1
     WHERE u.tenant_id = v_tenant AND u.id = v_usuario;
    PERFORM public.auth_2fa_apagar(v_tenant, v_usuario);
    DELETE FROM public.sessoes s WHERE s.tenant_id = v_tenant AND s.usuario_id = v_usuario;
    PERFORM public.auth_auditar(v_tenant, v_usuario, 'mfa_reset_operacional', NULL);
    RETURN v_usuario;
END;
$$;
"""

FUNCOES_AUTH = (
    "auth_2fa_iniciar(uuid, integer, bytea, bytea, bytea)",
    "auth_2fa_aceitar_convite(bytea, text, bytea, text, bytea)",
    "auth_2fa_abrir(bytea, bytea, bytea)",
    "auth_2fa_falha(bytea, bytea, bytea, text)",
    "auth_2fa_pendente(bytea, uuid, text, bytea, bytea)",
    "auth_2fa_confirmar(bytea, bigint, bytea[], bytea, bytea, text, text)",
    "auth_2fa_verificar(bytea, bigint, bytea, bytea, bytea, text, text)",
    "auth_2fa_adiar(bytea, bytea, bytea, text, text)",
    "auth_2fa_cancelar(bytea)",
    "auth_2fa_troca_iniciar(bytea, bigint, bytea, bytea, bytea, text)",
    "auth_2fa_resetar(uuid, bigint, bytea, text)",
)
FUNCOES_APP = ("auth_mfa_estado()",)
FUNCOES_INTERNAS = (
    "auth_2fa_expurgar()",
    "auth_2fa_reset_operacional(text)",
    "auth_2fa_consumir_prova(uuid, uuid, bigint, bytea, text)",
    "auth_2fa_desafio(bytea, text[])",
    "auth_2fa_emitir(uuid, uuid, bytea, bytea, text, text, boolean, timestamptz)",
    "auth_2fa_titular(bytea, bytea)",
    "auth_2fa_bloqueio(uuid, bytea)",
    "auth_2fa_apagar(uuid, uuid)",
    "auth_auditar_ator(uuid, uuid, text, text, uuid)",
)
TABELAS = ("auth_tentativas_2fa", "auth_desafios_2fa", "auth_recuperacao", "auth_totp")
FK_USUARIO = "FOREIGN KEY (tenant_id, usuario_id) REFERENCES usuarios (tenant_id, id)"


def upgrade() -> None:
    op.execute("ALTER TABLE usuarios ADD COLUMN mfa_carencia_ate timestamptz")
    op.execute("ALTER TABLE sessoes ADD COLUMN mfa_verificado_em timestamptz")
    op.execute(
        "ALTER TABLE auditoria_auth ADD COLUMN ator_usuario_id uuid,"
        " ADD CONSTRAINT auditoria_auth_ator_fk FOREIGN KEY (tenant_id, ator_usuario_id)"
        " REFERENCES usuarios (tenant_id, id)"
    )
    op.execute(
        f"""
        CREATE TABLE auth_totp (
            tenant_id uuid NOT NULL,
            usuario_id uuid NOT NULL,
            fator_id uuid NOT NULL,
            chave_id text NOT NULL,
            cifra bytea NOT NULL,
            nonce bytea NOT NULL CHECK (length(nonce) = 12),
            ultimo_passo bigint NOT NULL,
            cadastrado_em timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, usuario_id),
            {FK_USUARIO}
        )
        """
    )
    op.execute(
        f"""
        CREATE TABLE auth_recuperacao (
            tenant_id uuid NOT NULL,
            usuario_id uuid NOT NULL,
            codigo_hash bytea NOT NULL CHECK (length(codigo_hash) = 32),
            PRIMARY KEY (tenant_id, usuario_id, codigo_hash),
            {FK_USUARIO}
        )
        """
    )
    op.execute(
        f"""
        CREATE TABLE auth_desafios_2fa (
            token_hash bytea PRIMARY KEY,
            tenant_id uuid NOT NULL,
            usuario_id uuid NOT NULL,
            credencial_versao integer NOT NULL,
            finalidade text NOT NULL CHECK (finalidade IN ('login', 'cadastro', 'troca')),
            expira_em timestamptz NOT NULL DEFAULT now() + interval '10 minutes',
            fator_id uuid,
            chave_id text,
            cifra bytea,
            nonce bytea CHECK (length(nonce) = 12),
            sessao_origem_hash bytea,
            CHECK (num_nulls(fator_id, chave_id, cifra, nonce) IN (0, 4)),
            CHECK (fator_id IS NULL OR finalidade <> 'login'),
            CHECK ((finalidade = 'troca') = (sessao_origem_hash IS NOT NULL)),
            {FK_USUARIO}
        )
        """
    )
    op.execute(
        "CREATE INDEX auth_desafios_2fa_usuario ON auth_desafios_2fa (tenant_id, usuario_id)"
    )
    op.execute("CREATE INDEX auth_desafios_2fa_expira ON auth_desafios_2fa (expira_em)")
    op.execute(
        f"""
        CREATE TABLE auth_tentativas_2fa (
            tenant_id uuid NOT NULL,
            usuario_id uuid NOT NULL,
            ip_chave bytea NOT NULL,
            em timestamptz NOT NULL DEFAULT now(),
            {FK_USUARIO}
        )
        """
    )
    op.execute("CREATE INDEX auth_tentativas_2fa_conta ON auth_tentativas_2fa (usuario_id, em)")
    op.execute("CREATE INDEX auth_tentativas_2fa_ip ON auth_tentativas_2fa (ip_chave, em)")
    papeis = ", ".join(M9._papeis())
    for tabela in TABELAS:
        op.execute(f"ALTER TABLE {tabela} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {tabela} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {tabela}_funcoes ON {tabela} TO crm_owner"
            " USING (true) WITH CHECK (true)"
        )
        op.execute(f"REVOKE ALL ON {tabela} FROM {papeis}")

    # Carência global de 7 dias para contas ativas com senha; sessões antigas cortadas no prazo.
    op.execute(
        "UPDATE usuarios SET mfa_carencia_ate = now() + interval '7 days'"
        " WHERE ativo AND senha_hash IS NOT NULL"
    )
    op.execute(
        "UPDATE sessoes s SET expira_em_absoluto = least(s.expira_em_absoluto, u.mfa_carencia_ate)"
        " FROM usuarios u WHERE u.tenant_id = s.tenant_id AND u.id = s.usuario_id"
        " AND u.mfa_carencia_ate IS NOT NULL"
    )

    op.execute(FUNCOES)
    for definicao in (APP_CURRENT_USUARIO, AUTH_SESSAO, AUTH_LIMPAR, REVOGAR_PORTAL):
        op.execute(definicao)
    for assinatura in EMISSAO_ANTIGA:
        op.execute(f"DROP FUNCTION public.{assinatura}")
    for assinatura in (*FUNCOES_AUTH, *FUNCOES_APP, *FUNCOES_INTERNAS):
        op.execute(f"REVOKE EXECUTE ON FUNCTION public.{assinatura} FROM PUBLIC")
    for assinatura in FUNCOES_AUTH:
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{assinatura} TO crm_auth")
    for assinatura in FUNCOES_APP:
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{assinatura} TO crm_app")


def downgrade() -> None:
    # Tráfego suspenso: toda sessão cai (as de carência e as completas).
    op.execute("DELETE FROM sessoes")
    for definicao in ANTERIORES.values():
        op.execute(definicao)
    for assinatura, definicao in EMISSAO_ANTIGA.items():
        op.execute(definicao.replace("CREATE OR REPLACE FUNCTION", "CREATE FUNCTION", 1))
        op.execute(f"REVOKE EXECUTE ON FUNCTION public.{assinatura} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{assinatura} TO crm_auth")
    for assinatura in (*FUNCOES_AUTH, *FUNCOES_APP, *FUNCOES_INTERNAS):
        op.execute(f"DROP FUNCTION IF EXISTS public.{assinatura}")
    op.execute(f"DROP TABLE {', '.join(TABELAS)}")
    op.execute(
        "ALTER TABLE auditoria_auth DROP CONSTRAINT auditoria_auth_ator_fk,"
        " DROP COLUMN ator_usuario_id"
    )
    op.execute("ALTER TABLE sessoes DROP COLUMN mfa_verificado_em")
    op.execute("ALTER TABLE usuarios DROP COLUMN mfa_carencia_ate")
