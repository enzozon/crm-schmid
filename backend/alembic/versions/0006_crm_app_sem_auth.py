"""crm_auth (passo 2, restritivo): crm_app perde as funções de auth e PUBLIC perde EXECUTE

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-01

Spec 009. crm_app fica só com auth_sessao/auth_encerrar_sessao entre as auth_* de escrita, e as
duas são endurecidas. PUBLIC deixa de executar qualquer função de public, inclusive as futuras
de crm_owner (o default privilege global: a forma IN SCHEMA não revoga o padrão do Postgres).
Rollback: desce 0006 -> app antigo -> desce 0005.
"""

from collections.abc import Sequence

from sqlalchemy import text

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FUNCOES_MOVIDAS = (
    "auth_limpar()",
    "auth_registrar_tentativa(bytea, text)",
    "auth_credencial(text)",
    "auth_criar_sessao(uuid, integer, bytea, bytea, text, text, bytea)",
    "auth_convite_preview(bytea)",
    "auth_aceitar_convite(bytea, text, bytea, text, text, bytea)",
    "auth_convidar(text, text, public.papel_usuario, bytea, text)",
    "auth_reemitir_convite(uuid, bytea, text)",
    "auth_redefinir_acesso(uuid, bytea, text)",
    "auth_alterar_usuario(uuid, text, public.papel_usuario, boolean, text)",
)

# Inventário (0001-0004) das funções de crm_owner que PUBLIC ainda executava; a migração recusa
# se o banco divergir. As que RLS/CHECK/colunas geradas avaliam como crm_app ganham GRANT
# explícito; gatilho não precisa de EXECUTE de quem dispara.
PUBLICAS_COM_APP = (
    "app_current_tenant()",
    "cpf_valido(text)",
    "cnpj_valido(text)",
    "producao_chave(text)",
    "producao_total_confere(jsonb)",
)
PUBLICAS_SEM_APP = ("interacoes_antes_inserir()",)

INVENTARIO_SQL = """
SELECT p.oid::regprocedure::text FROM pg_proc p
  JOIN pg_namespace n ON n.oid = p.pronamespace
 WHERE n.nspname = 'public'  -- qualquer dono: função alheia com PUBLIC vira divergência
   AND has_function_privilege('public', p.oid, 'EXECUTE')
   AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_proc'::regclass
                   AND d.objid = p.oid AND d.deptype = 'e')
"""

# Sessão só de usuário ativo com credencial; a troca de versão (papel, ativo, redefinição) já
# apaga as sessões na mesma transação, então sessão viva implica versão atual.
AUTH_SESSAO = """
CREATE OR REPLACE FUNCTION public.auth_sessao(p_token_hash bytea)
RETURNS TABLE (usuario_id uuid, tenant_id uuid)
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    UPDATE public.sessoes s
       SET ultimo_uso = least(greatest(s.ultimo_uso, now()), s.expira_em_absoluto)
      FROM public.usuarios u
     WHERE s.token_hash = p_token_hash
       AND s.expira_em_absoluto > now()
       AND s.ultimo_uso > now() - interval '12 hours'
       AND u.tenant_id = s.tenant_id AND u.id = s.usuario_id
       AND u.ativo AND u.senha_hash IS NOT NULL
    RETURNING s.usuario_id, s.tenant_id
$$;
"""

# Só encerra a sessão da própria requisição (app.sessao), não um hash vazado de outra.
AUTH_ENCERRAR_SESSAO = """
CREATE OR REPLACE FUNCTION public.auth_encerrar_sessao(p_token_hash bytea) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_atual bytea;
    v_s record;
    v_ip text;
BEGIN
    BEGIN
        v_atual := decode(nullif(current_setting('app.sessao', true), ''), 'hex');
    EXCEPTION WHEN invalid_parameter_value OR invalid_text_representation THEN
        RETURN;
    END;
    IF v_atual IS NULL OR v_atual <> p_token_hash THEN
        RETURN;
    END IF;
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
"""

# Cópias exatas da 0002, para o downgrade.
AUTH_SESSAO_0002 = """
CREATE OR REPLACE FUNCTION public.auth_sessao(p_token_hash bytea)
RETURNS TABLE (usuario_id uuid, tenant_id uuid)
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    UPDATE public.sessoes s
       SET ultimo_uso = least(greatest(s.ultimo_uso, now()), s.expira_em_absoluto)
     WHERE s.token_hash = p_token_hash
       AND s.expira_em_absoluto > now()
       AND s.ultimo_uso > now() - interval '12 hours'
    RETURNING s.usuario_id, s.tenant_id
$$;
"""

AUTH_ENCERRAR_SESSAO_0002 = """
CREATE OR REPLACE FUNCTION public.auth_encerrar_sessao(p_token_hash bytea) RETURNS void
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
"""


def upgrade() -> None:
    publicas = set(op.get_bind().execute(text(INVENTARIO_SQL)).scalars())
    esperado = set(PUBLICAS_COM_APP + PUBLICAS_SEM_APP)
    if publicas != esperado:
        raise RuntimeError(
            f"Funções com EXECUTE para PUBLIC divergem do inventário da 0006: {sorted(publicas)}"
        )
    for assinatura in FUNCOES_MOVIDAS:
        op.execute(f"REVOKE EXECUTE ON FUNCTION public.{assinatura} FROM crm_app")
    op.execute(AUTH_SESSAO)
    op.execute(AUTH_ENCERRAR_SESSAO)
    op.execute(
        "ALTER DEFAULT PRIVILEGES FOR ROLE crm_owner REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC"
    )
    for assinatura in (*PUBLICAS_COM_APP, *PUBLICAS_SEM_APP):
        op.execute(f"REVOKE EXECUTE ON FUNCTION public.{assinatura} FROM PUBLIC")
    for assinatura in PUBLICAS_COM_APP:
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{assinatura} TO crm_app")


def downgrade() -> None:
    for assinatura in PUBLICAS_COM_APP:
        op.execute(f"REVOKE EXECUTE ON FUNCTION public.{assinatura} FROM crm_app")
    for assinatura in (*PUBLICAS_COM_APP, *PUBLICAS_SEM_APP):
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{assinatura} TO PUBLIC")
    op.execute("ALTER DEFAULT PRIVILEGES FOR ROLE crm_owner GRANT EXECUTE ON FUNCTIONS TO PUBLIC")
    op.execute(AUTH_ENCERRAR_SESSAO_0002)
    op.execute(AUTH_SESSAO_0002)
    for assinatura in FUNCOES_MOVIDAS:
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{assinatura} TO crm_app")
