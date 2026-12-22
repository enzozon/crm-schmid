"""auth_sessao: grava ultimo_uso no máximo uma vez por minuto

Revision ID: 0076
Revises: 0075
Create Date: 2026-12-22

- Cada requisição fazia UPDATE (e commit em disco) na mesma linha de sessoes. Com ultimo_uso nos
  últimos 60 s a função agora só lê, com as mesmas condições de validade; senão grava como antes.
- Revogação, usuário desativado e troca de senha continuam valendo na requisição seguinte. A
  expiração por inatividade pode ocorrer até 60 s mais cedo.
- ultimo_uso no futuro (relógio ajustado) continua indo para o UPDATE, que o limita à expiração.
"""

from alembic import op

revision = "0076"
down_revision = "0075"
branch_labels = None
depends_on = None

# As mesmas da versão anterior, uma vez só: a leitura e a gravação não podem divergir.
CONDICOES = """s.token_hash = p_token_hash
       AND s.expira_em_absoluto > now()
       AND s.ultimo_uso > now() - CASE WHEN u.papel = 'corretor'
                                       THEN interval '2 hours' ELSE interval '12 hours' END
       AND (u.papel <> 'corretor' OR s.criada_em > now() - interval '24 hours')
       AND u.tenant_id = s.tenant_id AND u.id = s.usuario_id
       AND u.ativo AND u.senha_hash IS NOT NULL AND (s.mfa_verificado_em IS NOT NULL OR u.mfa_carencia_ate > now() OR public.auth_mfa_dispensado(s.tenant_id, s.usuario_id))"""  # noqa: E501

TOCAR = f"""    UPDATE public.sessoes s
       SET ultimo_uso = least(greatest(s.ultimo_uso, now()), s.expira_em_absoluto)
      FROM public.usuarios u
     WHERE {CONDICOES}
    RETURNING s.usuario_id, s.tenant_id"""

ASSINATURA = """CREATE OR REPLACE FUNCTION public.auth_sessao(p_token_hash bytea)
RETURNS TABLE (usuario_id uuid, tenant_id uuid)"""
OPCOES = "SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp"

ANTES = f"""{ASSINATURA}
LANGUAGE sql {OPCOES} AS $$
{TOCAR}
$$"""

DEPOIS = f"""{ASSINATURA}
LANGUAGE plpgsql {OPCOES} AS $$
BEGIN
    RETURN QUERY
    SELECT s.usuario_id, s.tenant_id
      FROM public.sessoes s, public.usuarios u
     WHERE {CONDICOES}
       AND s.ultimo_uso BETWEEN now() - interval '60 seconds' AND clock_timestamp();
    IF FOUND THEN
        RETURN;
    END IF;
    RETURN QUERY
{TOCAR};
END;
$$"""


def upgrade() -> None:
    op.execute(DEPOIS)


def downgrade() -> None:
    op.execute(ANTES)
