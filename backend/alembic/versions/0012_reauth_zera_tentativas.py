"""Reautenticação correta zera as tentativas do e-mail (spec 013, regra 7)

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-03

#62. reautenticar() registra tentativa antes de conferir a senha; sem limpar no acerto, cinco
reautenticações corretas em 15 min bloqueavam reset, troca e login com 429. Mesma regra do
login (auth_2fa_iniciar): acerto apaga login_tentativas da chave do e-mail.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ASSINATURA = "auth_reautenticacao_ok(bytea)"


def upgrade() -> None:
    op.execute(
        """
CREATE FUNCTION public.auth_reautenticacao_ok(p_chave_email bytea) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    DELETE FROM public.login_tentativas t WHERE t.chave_email = p_chave_email;
$$;
"""
    )
    op.execute(f"REVOKE EXECUTE ON FUNCTION public.{ASSINATURA} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION public.{ASSINATURA} TO crm_auth")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION public.{ASSINATURA}")
