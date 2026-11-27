"""autenticação: inquilinos, usuários, sessões, convites, auditoria e funções auth_*

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-27

crm_app não lê senha_hash, não cria usuário e não toca em sessões/convites/tentativas:
tudo passa pelas funções SECURITY DEFINER (dono crm_owner). Como FORCE RLS vale para o dono,
as tabelas de autenticação têm uma política extra TO crm_owner para essas funções buscarem
antes de existir inquilino (login, sessão, convite).

crm_app também não altera usuarios direto: toda mudança passa por auth_alterar_usuario (último
gestor, revogação de sessões, auditoria). O bootstrap (auth_criar_primeiro_gestor) é só do
operador: a CLI conecta como crm_owner.

Ordem única de locks (todas as funções e app/auth/deps.py), para não haver deadlock:
  (a) advisory lock de gestores do inquilino -> (b) linha de usuarios -> (c) linhas de sessoes.
Convites só são tocados com a linha do usuário (b) já travada. A validação de sessão por
requisição (auth_sessao) confirma numa transação própria antes do resto da requisição, então
nenhuma requisição segura (c) enquanto pede (a) ou (b).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABELAS_RLS = ("usuarios", "sessoes", "convites", "auditoria_auth")

# Erros de negócio levantados pelas funções; o app traduz o SQLSTATE em HTTP.
#   CR404 -> 404, CR409 -> 409, CR422 -> 422, 42501 (insufficient_privilege) -> 403.

FUNCOES = """
CREATE FUNCTION public.auth_mascarar_email(p_email text) RETURNS text
LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, public, pg_temp AS $$
    SELECT left(split_part(p_email, '@', 1), 1) || '***@'
        || left(split_part(p_email, '@', 2), 1) || '***'
        || coalesce(substring(split_part(p_email, '@', 2) from '\\.[^.]*$'), '')
$$;

CREATE FUNCTION public.auth_auditar(
    p_tenant uuid, p_usuario uuid, p_evento text, p_ip text
) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    INSERT INTO public.auditoria_auth (tenant_id, usuario_id, evento, email_mascarado, ip_truncado)
    SELECT p_tenant, p_usuario, p_evento, public.auth_mascarar_email(u.email), p_ip
      FROM public.usuarios u WHERE u.tenant_id = p_tenant AND u.id = p_usuario
$$;

CREATE FUNCTION public.auth_limpar() RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    DELETE FROM public.login_tentativas WHERE em < now() - interval '1 day';
    DELETE FROM public.sessoes
     WHERE expira_em_absoluto <= now() OR ultimo_uso <= now() - interval '12 hours';
    DELETE FROM public.convites WHERE expira_em <= now();
    -- retenção da auditoria: 5 anos
    DELETE FROM public.auditoria_auth WHERE em < now() - interval '5 years';
$$;

-- Conta e grava a tentativa antes do Argon2. Bloqueada: não grava (não estende o bloqueio).
CREATE FUNCTION public.auth_registrar_tentativa(p_chave_email bytea, p_ip text)
RETURNS TABLE (bloqueado boolean, retry_after integer)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_inicio timestamptz := now() - interval '15 minutes';
    v_email_ip integer;
    v_email integer;
    v_ip integer;
    v_mais_antiga timestamptz;
BEGIN
    -- ordem fixa (e-mail, depois IP): sem deadlock entre tentativas concorrentes
    PERFORM pg_advisory_xact_lock(
        hashtextextended('auth_tent_e:' || encode(p_chave_email, 'hex'), 0));
    PERFORM pg_advisory_xact_lock(hashtextextended('auth_tent_i:' || p_ip, 0));
    SELECT count(*) FILTER (WHERE t.chave_email = p_chave_email AND t.ip = p_ip),
           count(*) FILTER (WHERE t.chave_email = p_chave_email),
           count(*) FILTER (WHERE t.ip = p_ip)
      INTO v_email_ip, v_email, v_ip
      FROM public.login_tentativas t
     WHERE t.em > v_inicio AND (t.chave_email = p_chave_email OR t.ip = p_ip);
    IF v_email_ip >= 5 OR v_email >= 20 OR v_ip >= 30 THEN
        SELECT min(t.em) INTO v_mais_antiga FROM public.login_tentativas t
         WHERE t.em > v_inicio AND (t.chave_email = p_chave_email OR t.ip = p_ip);
        RETURN QUERY SELECT true,
            greatest(1, ceil(extract(epoch FROM
                v_mais_antiga + interval '15 minutes' - now())))::integer;
        RETURN;
    END IF;
    INSERT INTO public.login_tentativas (chave_email, ip) VALUES (p_chave_email, p_ip);
    RETURN QUERY SELECT false, 0;
END;
$$;

CREATE FUNCTION public.auth_credencial(p_email text)
RETURNS TABLE (usuario_id uuid, tenant_id uuid, senha_hash text, credencial_versao integer)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    SELECT u.id, u.tenant_id, u.senha_hash, u.credencial_versao FROM public.usuarios u
     WHERE u.email = lower(btrim(p_email)) AND u.ativo AND u.senha_hash IS NOT NULL
$$;

-- Recusa se a credencial mudou (papel, ativo, redefinição, aceite) desde auth_credencial.
CREATE FUNCTION public.auth_criar_sessao(
    p_usuario_id uuid, p_credencial_versao integer, p_token_hash bytea,
    p_token_anterior_hash bytea, p_ip text, p_ua text, p_chave_email bytea
) RETURNS TABLE (tenant_id uuid, expira_em_absoluto timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid;
BEGIN
    SELECT u.tenant_id INTO v_tenant FROM public.usuarios u
     WHERE u.id = p_usuario_id AND u.ativo AND u.senha_hash IS NOT NULL
       AND u.credencial_versao = p_credencial_versao
       FOR UPDATE;
    IF NOT FOUND THEN
        RETURN;
    END IF;
    IF p_token_anterior_hash IS NOT NULL THEN
        DELETE FROM public.sessoes s WHERE s.token_hash = p_token_anterior_hash;
    END IF;
    DELETE FROM public.login_tentativas t WHERE t.chave_email = p_chave_email;
    PERFORM public.auth_auditar(v_tenant, p_usuario_id, 'login_ok', p_ip);
    RETURN QUERY
    INSERT INTO public.sessoes AS s (token_hash, tenant_id, usuario_id, ip_truncado, user_agent)
    VALUES (p_token_hash, v_tenant, p_usuario_id, p_ip, left(p_ua, 200))
    RETURNING s.tenant_id, s.expira_em_absoluto;
END;
$$;

CREATE FUNCTION public.auth_sessao(p_token_hash bytea)
RETURNS TABLE (usuario_id uuid, tenant_id uuid)
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    UPDATE public.sessoes s
       SET ultimo_uso = least(greatest(s.ultimo_uso, now()), s.expira_em_absoluto)
     WHERE s.token_hash = p_token_hash
       AND s.expira_em_absoluto > now()
       AND s.ultimo_uso > now() - interval '12 hours'
    RETURNING s.usuario_id, s.tenant_id
$$;

CREATE FUNCTION public.auth_encerrar_sessao(p_token_hash bytea) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_s record;
    v_ip text;
BEGIN
    SELECT s.tenant_id, s.usuario_id INTO v_s FROM public.sessoes s
     WHERE s.token_hash = p_token_hash;
    IF NOT FOUND THEN
        RETURN;
    END IF;
    -- (b) antes de (c): a FK da auditoria trava o usuário; pegá-lo depois da sessão inverteria
    PERFORM 1 FROM public.usuarios u
     WHERE u.tenant_id = v_s.tenant_id AND u.id = v_s.usuario_id FOR KEY SHARE;
    DELETE FROM public.sessoes s WHERE s.token_hash = p_token_hash
    RETURNING s.ip_truncado INTO v_ip;
    IF FOUND THEN
        PERFORM public.auth_auditar(v_s.tenant_id, v_s.usuario_id, 'logout', v_ip);
    END IF;
END;
$$;

CREATE FUNCTION public.auth_convite_preview(p_token_hash bytea) RETURNS text
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    SELECT u.nome FROM public.convites c
      JOIN public.usuarios u ON u.tenant_id = c.tenant_id AND u.id = c.usuario_id
     WHERE c.token_hash = p_token_hash AND c.usado_em IS NULL AND c.expira_em > now()
       AND u.ativo AND u.senha_hash IS NULL
$$;

-- Ordem de locks: (a) advisory do inquilino -> (b) usuário -> convite -> (c) sessões.
CREATE FUNCTION public.auth_aceitar_convite(
    p_token_hash bytea, p_senha_hash text, p_token_sessao_hash bytea,
    p_ip text, p_ua text, p_token_anterior_hash bytea DEFAULT NULL
) RETURNS TABLE (usuario_id uuid, tenant_id uuid, expira_em_absoluto timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_usuario uuid;
    v_tenant uuid;
BEGIN
    SELECT c.usuario_id, c.tenant_id INTO v_usuario, v_tenant
      FROM public.convites c WHERE c.token_hash = p_token_hash;
    IF NOT FOUND THEN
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
    UPDATE public.usuarios u SET senha_hash = p_senha_hash, atualizado_em = now(),
           credencial_versao = u.credencial_versao + 1
     WHERE u.tenant_id = v_tenant AND u.id = v_usuario;
    UPDATE public.convites c SET usado_em = now() WHERE c.token_hash = p_token_hash;
    IF p_token_anterior_hash IS NOT NULL THEN
        DELETE FROM public.sessoes s WHERE s.token_hash = p_token_anterior_hash;
    END IF;
    PERFORM public.auth_auditar(v_tenant, v_usuario, 'convite_aceito', p_ip);
    RETURN QUERY
    INSERT INTO public.sessoes AS s (token_hash, tenant_id, usuario_id, ip_truncado, user_agent)
    VALUES (p_token_sessao_hash, v_tenant, v_usuario, p_ip, left(p_ua, 200))
    RETURNING s.usuario_id, s.tenant_id, s.expira_em_absoluto;
END;
$$;

-- Serializa mudanças de gestores do inquilino e confere que quem chama é gestor ativo dele.
CREATE FUNCTION public.auth_exige_gestor() RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid;
BEGIN
    BEGIN
        v_usuario := nullif(current_setting('app.usuario', true), '')::uuid;
    EXCEPTION WHEN invalid_text_representation THEN
        v_usuario := NULL;
    END;
    IF v_tenant IS NULL OR v_usuario IS NULL THEN
        RAISE EXCEPTION 'requer gestor' USING ERRCODE = '42501';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('auth_gestores:' || v_tenant::text, 0));
    PERFORM 1 FROM public.usuarios u
     WHERE u.tenant_id = v_tenant AND u.id = v_usuario AND u.papel = 'gestor'
       AND u.ativo AND u.senha_hash IS NOT NULL;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'requer gestor' USING ERRCODE = '42501';
    END IF;
    RETURN v_tenant;
END;
$$;

CREATE FUNCTION public.auth_exige_gestor_restante(p_tenant uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    PERFORM 1 FROM public.usuarios u
     WHERE u.tenant_id = p_tenant AND u.papel = 'gestor' AND u.ativo
       AND u.senha_hash IS NOT NULL;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'último gestor ativo' USING ERRCODE = 'CR409';
    END IF;
END;
$$;

CREATE FUNCTION public.auth_novo_convite(p_tenant uuid, p_usuario uuid, p_token_hash bytea)
RETURNS timestamptz
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    DELETE FROM public.convites c WHERE c.tenant_id = p_tenant AND c.usuario_id = p_usuario;
    INSERT INTO public.convites (token_hash, tenant_id, usuario_id)
    VALUES (p_token_hash, p_tenant, p_usuario) RETURNING expira_em;
$$;

CREATE FUNCTION public.auth_convidar(
    p_email text, p_nome text, p_papel public.papel_usuario, p_token_hash bytea, p_ip text
) RETURNS TABLE (usuario_id uuid, expira_em timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.auth_exige_gestor();
    v_usuario uuid;
BEGIN
    IF p_papel = 'corretor' THEN
        RAISE EXCEPTION 'papel não atribuível' USING ERRCODE = 'CR422';
    END IF;
    BEGIN
        INSERT INTO public.usuarios (tenant_id, email, nome, papel)
        VALUES (v_tenant, lower(btrim(p_email)), p_nome, p_papel) RETURNING id INTO v_usuario;
    EXCEPTION WHEN unique_violation THEN
        RAISE EXCEPTION 'e-mail já cadastrado' USING ERRCODE = 'CR409';
    END;
    PERFORM public.auth_auditar(v_tenant, v_usuario, 'convite_criado', p_ip);
    RETURN QUERY SELECT v_usuario, public.auth_novo_convite(v_tenant, v_usuario, p_token_hash);
END;
$$;

CREATE FUNCTION public.auth_reemitir_convite(p_usuario_id uuid, p_token_hash bytea, p_ip text)
RETURNS timestamptz
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.auth_exige_gestor();
    v_u record;
BEGIN
    SELECT u.ativo, u.senha_hash IS NULL AS pendente INTO v_u FROM public.usuarios u
     WHERE u.tenant_id = v_tenant AND u.id = p_usuario_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'usuário não encontrado' USING ERRCODE = 'CR404';
    END IF;
    IF NOT (v_u.ativo AND v_u.pendente) THEN
        RAISE EXCEPTION 'só usuário pendente' USING ERRCODE = 'CR409';
    END IF;
    PERFORM public.auth_auditar(v_tenant, p_usuario_id, 'convite_reemitido', p_ip);
    RETURN public.auth_novo_convite(v_tenant, p_usuario_id, p_token_hash);
END;
$$;

CREATE FUNCTION public.auth_redefinir_acesso(p_usuario_id uuid, p_token_hash bytea, p_ip text)
RETURNS timestamptz
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.auth_exige_gestor();
    v_u record;
BEGIN
    SELECT u.ativo, u.senha_hash IS NULL AS pendente INTO v_u FROM public.usuarios u
     WHERE u.tenant_id = v_tenant AND u.id = p_usuario_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'usuário não encontrado' USING ERRCODE = 'CR404';
    END IF;
    IF NOT v_u.ativo OR v_u.pendente THEN
        RAISE EXCEPTION 'só usuário ativo' USING ERRCODE = 'CR409';
    END IF;
    UPDATE public.usuarios u SET senha_hash = NULL, atualizado_em = now(),
           credencial_versao = u.credencial_versao + 1
     WHERE u.tenant_id = v_tenant AND u.id = p_usuario_id;
    DELETE FROM public.sessoes s WHERE s.tenant_id = v_tenant AND s.usuario_id = p_usuario_id;
    PERFORM public.auth_exige_gestor_restante(v_tenant);
    PERFORM public.auth_auditar(v_tenant, p_usuario_id, 'acesso_redefinido', p_ip);
    RETURN public.auth_novo_convite(v_tenant, p_usuario_id, p_token_hash);
END;
$$;

-- Parâmetro NULL = sem mudança.
CREATE FUNCTION public.auth_alterar_usuario(
    p_usuario_id uuid, p_nome text, p_papel public.papel_usuario, p_ativo boolean, p_ip text
) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.auth_exige_gestor();
    v_u record;
BEGIN
    IF p_papel = 'corretor' THEN
        RAISE EXCEPTION 'papel não atribuível' USING ERRCODE = 'CR422';
    END IF;
    SELECT u.papel, u.ativo INTO v_u FROM public.usuarios u
     WHERE u.tenant_id = v_tenant AND u.id = p_usuario_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'usuário não encontrado' USING ERRCODE = 'CR404';
    END IF;
    UPDATE public.usuarios u
       SET nome = coalesce(p_nome, u.nome), papel = coalesce(p_papel, u.papel),
           ativo = coalesce(p_ativo, u.ativo), atualizado_em = now(),
           credencial_versao = u.credencial_versao + CASE
               WHEN coalesce(p_papel, u.papel) <> u.papel
                 OR coalesce(p_ativo, u.ativo) <> u.ativo THEN 1 ELSE 0 END
     WHERE u.tenant_id = v_tenant AND u.id = p_usuario_id;
    IF (p_papel IS NOT NULL AND p_papel <> v_u.papel) OR p_ativo IS FALSE THEN
        DELETE FROM public.sessoes s
         WHERE s.tenant_id = v_tenant AND s.usuario_id = p_usuario_id;
    END IF;
    PERFORM public.auth_exige_gestor_restante(v_tenant);
    IF p_papel IS NOT NULL AND p_papel <> v_u.papel THEN
        PERFORM public.auth_auditar(v_tenant, p_usuario_id, 'papel_alterado', p_ip);
    END IF;
    IF p_ativo IS NOT NULL AND p_ativo <> v_u.ativo THEN
        PERFORM public.auth_auditar(v_tenant, p_usuario_id,
            CASE WHEN p_ativo THEN 'ativado' ELSE 'desativado' END, p_ip);
    END IF;
END;
$$;

-- Bootstrap (CLI criar-gestor, como crm_owner): só funciona enquanto não existe nenhum gestor.
CREATE FUNCTION public.auth_criar_primeiro_gestor(p_email text, p_nome text, p_senha_hash text)
RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid;
    v_usuario uuid;
BEGIN
    PERFORM pg_advisory_xact_lock(hashtextextended('auth_primeiro_gestor', 0));
    PERFORM 1 FROM public.usuarios u WHERE u.papel = 'gestor';
    IF FOUND THEN
        RAISE EXCEPTION 'já existe gestor' USING ERRCODE = 'CR409';
    END IF;
    SELECT i.id INTO v_tenant FROM public.inquilinos i WHERE i.nome = 'Schmid';
    IF NOT FOUND THEN
        INSERT INTO public.inquilinos (nome) VALUES ('Schmid') RETURNING id INTO v_tenant;
    END IF;
    BEGIN
        INSERT INTO public.usuarios (tenant_id, email, nome, papel, senha_hash)
        VALUES (v_tenant, lower(btrim(p_email)), p_nome, 'gestor', p_senha_hash)
        RETURNING id INTO v_usuario;
    EXCEPTION WHEN unique_violation THEN
        RAISE EXCEPTION 'e-mail já cadastrado' USING ERRCODE = 'CR409';
    END;
    RETURN v_usuario;
END;
$$;
"""

# (nome, assinatura) das funções chamáveis por crm_app; as auxiliares ficam só com o dono.
FUNCOES_APP = (
    "auth_limpar()",
    "auth_registrar_tentativa(bytea, text)",
    "auth_credencial(text)",
    "auth_criar_sessao(uuid, integer, bytea, bytea, text, text, bytea)",
    "auth_sessao(bytea)",
    "auth_encerrar_sessao(bytea)",
    "auth_convite_preview(bytea)",
    "auth_aceitar_convite(bytea, text, bytea, text, text, bytea)",
    "auth_convidar(text, text, public.papel_usuario, bytea, text)",
    "auth_reemitir_convite(uuid, bytea, text)",
    "auth_redefinir_acesso(uuid, bytea, text)",
    "auth_alterar_usuario(uuid, text, public.papel_usuario, boolean, text)",
)
# Sem EXECUTE para crm_app: internas e o bootstrap do operador (CLI como crm_owner).
FUNCOES_INTERNAS = (
    "auth_criar_primeiro_gestor(text, text, text)",
    "auth_mascarar_email(text)",
    "auth_auditar(uuid, uuid, text, text)",
    "auth_exige_gestor()",
    "auth_exige_gestor_restante(uuid)",
    "auth_novo_convite(uuid, uuid, bytea)",
)


def upgrade() -> None:
    op.execute(
        "CREATE TYPE papel_usuario AS ENUM ('gestor', 'administrativo', 'comercial', 'corretor')"
    )
    op.execute(
        """
        CREATE TABLE inquilinos (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            nome text NOT NULL UNIQUE
        )
        """
    )
    # citext exigiria CREATE no banco (o crm_owner não tem no CI): e-mail canônico + CHECK.
    op.execute(
        """
        CREATE TABLE usuarios (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES inquilinos (id),
            email text NOT NULL UNIQUE CHECK (email = lower(btrim(email)) AND email LIKE '%_@_%'),
            nome text NOT NULL CHECK (btrim(nome) <> ''),
            papel papel_usuario NOT NULL,
            senha_hash text,
            -- muda com papel, ativo, redefinição e aceite: login em curso não cria sessão
            credencial_versao integer NOT NULL DEFAULT 0,
            pendente boolean GENERATED ALWAYS AS (senha_hash IS NULL) STORED,
            ativo boolean NOT NULL DEFAULT true,
            criado_em timestamptz NOT NULL DEFAULT now(),
            atualizado_em timestamptz NOT NULL DEFAULT now(),
            UNIQUE (tenant_id, id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE sessoes (
            token_hash bytea PRIMARY KEY,
            tenant_id uuid NOT NULL,
            usuario_id uuid NOT NULL,
            criada_em timestamptz NOT NULL DEFAULT now(),
            ultimo_uso timestamptz NOT NULL DEFAULT now(),
            expira_em_absoluto timestamptz NOT NULL DEFAULT now() + interval '7 days',
            ip_truncado text,
            user_agent varchar(200),
            FOREIGN KEY (tenant_id, usuario_id) REFERENCES usuarios (tenant_id, id)
        )
        """
    )
    op.execute("CREATE INDEX sessoes_usuario ON sessoes (tenant_id, usuario_id)")
    op.execute(
        """
        CREATE TABLE convites (
            token_hash bytea PRIMARY KEY,
            tenant_id uuid NOT NULL,
            usuario_id uuid NOT NULL,
            expira_em timestamptz NOT NULL DEFAULT now() + interval '72 hours',
            usado_em timestamptz,
            FOREIGN KEY (tenant_id, usuario_id) REFERENCES usuarios (tenant_id, id)
        )
        """
    )
    op.execute("CREATE INDEX convites_usuario ON convites (tenant_id, usuario_id)")
    op.execute(
        """
        CREATE TABLE auditoria_auth (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            tenant_id uuid NOT NULL REFERENCES inquilinos (id),
            usuario_id uuid,
            evento text NOT NULL,
            email_mascarado text,
            ip_truncado text,
            em timestamptz NOT NULL DEFAULT now(),
            FOREIGN KEY (tenant_id, usuario_id) REFERENCES usuarios (tenant_id, id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE login_tentativas (
            chave_email bytea NOT NULL,
            ip text NOT NULL,
            em timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX login_tentativas_email ON login_tentativas (chave_email, em)")
    op.execute("CREATE INDEX login_tentativas_ip ON login_tentativas (ip, em)")

    for tabela in TABELAS_RLS:
        op.execute(f"ALTER TABLE {tabela} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {tabela} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {tabela}_tenant ON {tabela} "
            "USING (tenant_id = app_current_tenant()) WITH CHECK (tenant_id = app_current_tenant())"
        )
        op.execute(
            f"CREATE POLICY {tabela}_funcoes ON {tabela} TO crm_owner "
            "USING (true) WITH CHECK (true)"
        )

    # Os privilégios padrão da 0001 dariam DML completo: revoga e concede só o mínimo.
    for tabela in ("inquilinos", *TABELAS_RLS, "login_tentativas"):
        op.execute(f"REVOKE ALL ON {tabela} FROM crm_app")
    op.execute("GRANT SELECT ON inquilinos TO crm_app")
    op.execute(
        "GRANT SELECT (id, tenant_id, email, nome, papel, ativo, pendente, criado_em, "
        "atualizado_em) ON usuarios TO crm_app"
    )
    op.execute("GRANT INSERT ON auditoria_auth TO crm_app")

    op.execute(FUNCOES)
    for assinatura in (*FUNCOES_APP, *FUNCOES_INTERNAS):
        op.execute(f"REVOKE EXECUTE ON FUNCTION public.{assinatura} FROM PUBLIC")
    for assinatura in FUNCOES_APP:
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{assinatura} TO crm_app")


def downgrade() -> None:
    for assinatura in (*FUNCOES_APP, *reversed(FUNCOES_INTERNAS)):
        op.execute(f"DROP FUNCTION public.{assinatura}")
    op.execute(
        "DROP TABLE login_tentativas, auditoria_auth, convites, sessoes, usuarios, inquilinos"
    )
    op.execute("DROP TYPE papel_usuario")
