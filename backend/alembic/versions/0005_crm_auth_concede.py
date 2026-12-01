"""crm_auth (passo 1, aditivo): EXECUTE nas funções de login/convite/gestão e limite do convite

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-01

Spec 009. O papel crm_auth é do cluster (criado pelo operador/CI, fora das migrações); sem ele
a migração falha antes de aplicar qualquer coisa. crm_app mantém tudo neste passo: app antigo e
novo funcionam. A 0006 retira de crm_app. Deploy: 0005 -> app novo -> 0006.
"""

from collections.abc import Sequence

from alembic import op
from app.db import exige_papel

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# As 10 funções que saem de crm_app na 0006 (criam sessão, convite ou mudam usuário).
FUNCOES_AUTH = (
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
LIMITE_CONVITE = "auth_limite_convite(bytea, boolean)"

# Falhas de convite por IP (chave HMAC do IP): 10 em 15 min -> bloqueado. Reaproveita a tabela
# do login com ip = 'convite' (não colide com o limite por IP do login). Sem falha: só confere.
FUNCAO_LIMITE_CONVITE = """
CREATE FUNCTION public.auth_limite_convite(p_chave bytea, p_falhou boolean)
RETURNS TABLE (bloqueado boolean, retry_after integer)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_falhas integer;
    v_mais_antiga timestamptz;
BEGIN
    PERFORM pg_advisory_xact_lock(
        hashtextextended('auth_conv_i:' || encode(p_chave, 'hex'), 0));
    SELECT count(*), min(t.em) INTO v_falhas, v_mais_antiga FROM public.login_tentativas t
     WHERE t.chave_email = p_chave AND t.ip = 'convite'
       AND t.em > now() - interval '15 minutes';
    IF v_falhas >= 10 THEN
        RETURN QUERY SELECT true,
            greatest(1, ceil(extract(epoch FROM
                v_mais_antiga + interval '15 minutes' - now())))::integer;
        RETURN;
    END IF;
    IF p_falhou THEN
        -- retenção sem depender do /auth/login: falhas de convite vencidas saem aqui
        DELETE FROM public.login_tentativas t
         WHERE t.ip = 'convite' AND t.em <= now() - interval '15 minutes';
        INSERT INTO public.login_tentativas (chave_email, ip) VALUES (p_chave, 'convite');
    END IF;
    RETURN QUERY SELECT false, 0;
END;
$$;
"""


def upgrade() -> None:
    exige_papel(op.get_bind(), "crm_auth")
    op.execute(FUNCAO_LIMITE_CONVITE)
    op.execute(f"REVOKE EXECUTE ON FUNCTION public.{LIMITE_CONVITE} FROM PUBLIC")
    for assinatura in (*FUNCOES_AUTH, LIMITE_CONVITE):
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{assinatura} TO crm_auth")


def downgrade() -> None:
    for assinatura in FUNCOES_AUTH:
        op.execute(f"REVOKE EXECUTE ON FUNCTION public.{assinatura} FROM crm_auth")
    op.execute(f"DROP FUNCTION public.{LIMITE_CONVITE}")
