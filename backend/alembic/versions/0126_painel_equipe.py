"""Painel do gestor: total e último acesso contam apenas contas ativas da equipe (#121)

Revision ID: 0126
Revises: 0125
Create Date: 2026-12-28

- painel_gestor_resumo e painel_gestor_ultimo_acesso (0014 / 0099): excluem contas desativadas
  (NOT u.ativo), corretores do portal (u.papel = 'corretor') e contas de sistema (u.sistema)
  de usuarios_ativos e da lista de último acesso, mantendo o mesmo conjunto (X <= Y).
- Mantém segurança (painel_exige_gestor, SECURITY DEFINER, dono crm_owner e GRANTs de crm_app).
- Downgrade devolve as definições da 0099 (resumo) e da 0014 (último acesso).
"""

import importlib.util
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType

from alembic import op

revision: str = "0126"
down_revision: str | None = "0125"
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


M14 = _migracao("0014_painel_gestor_mfa_opcional")
M99 = _migracao("0099_trocar_propria_senha")

RESUMO_ANTERIOR = M99.NOVAS[1]
ULTIMO_ANTERIOR = M14.M7._funcao(M14.FUNCOES, "painel_gestor_ultimo_acesso")
ANTERIORES = (RESUMO_ANTERIOR, ULTIMO_ANTERIOR)

RESUMO_NOVO = M14.M7._troca(
    M14.M7._troca(
        RESUMO_ANTERIOR,
        "count(DISTINCT a.usuario_id) FILTER (WHERE a.evento = 'login_ok'),",
        "count(DISTINCT a.usuario_id) FILTER (WHERE a.evento = 'login_ok' AND u.id IS NOT NULL),",
    ),
    "      FROM public.auditoria_auth a\n",
    "      FROM public.auditoria_auth a\n"
    "      LEFT JOIN public.usuarios u\n"
    "        ON u.tenant_id = a.tenant_id AND u.id = a.usuario_id\n"
    "       AND NOT u.sistema AND u.ativo AND u.papel <> 'corretor'\n",
)
ULTIMO_NOVO = M14.M7._troca(
    ULTIMO_ANTERIOR,
    "WHERE u.tenant_id = v_tenant AND NOT u.sistema",
    "WHERE u.tenant_id = v_tenant AND NOT u.sistema AND u.ativo AND u.papel <> 'corretor'",
)
NOVAS = (RESUMO_NOVO, ULTIMO_NOVO)


def upgrade() -> None:
    for definicao in NOVAS:
        op.execute(definicao)


def downgrade() -> None:
    for definicao in ANTERIORES:
        op.execute(definicao)
