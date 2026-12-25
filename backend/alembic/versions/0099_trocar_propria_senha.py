"""Troca da própria senha e registro de senha errada (spec 056, #415)

Revision ID: 0099
Revises: 0107
Create Date: 2026-12-23

- auth_trocar_senha (crm_auth): o titular vem da sessão. Trava o usuário antes da sessão (ordem de
  locks da 0002), exige a credencial_versao lida com o hash conferido no backend, encerra as outras
  sessões e audita. A versão nova invalida os desafios de 2FA abertos com a senha antiga.
- auth_senha_errada (crm_auth): audita a falha se o e-mail existe; sem conta não há inquilino a
  quem mostrar. synchronous_commit = off nos dois casos: a espera pelo disco só existiria para
  conta real e revelaria, pelo tempo de resposta, que o e-mail existe.
- auditoria_auth_listar e painel_gestor_resumo (0014): os três eventos novos no filtro, as duas
  falhas na contagem de segurança.
- A descida mantém os registros já gravados.
"""

import importlib.util
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType

from alembic import op

revision: str = "0099"
down_revision: str | None = "0107"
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
FALHAS = ("login_falha", "senha_falha")

LISTAR = M14.M7._funcao(M14.FUNCOES, "auditoria_auth_listar")
RESUMO = M14.M7._funcao(M14.FUNCOES, "painel_gestor_resumo")
ANTERIORES = (LISTAR, RESUMO)
NOVAS = (
    M14.M7._troca(
        LISTAR, M14._lista(M14.EVENTOS), M14._lista((*M14.EVENTOS, "senha_trocada", *FALHAS))
    ),
    M14.M7._troca(
        RESUMO, M14._lista(M14.EVENTOS_SEGURANCA), M14._lista((*M14.EVENTOS_SEGURANCA, *FALHAS))
    ),
)

FUNCOES = f"""
CREATE FUNCTION public.auth_trocar_senha(
    p_sessao_hash bytea, p_credencial_versao integer, p_senha_hash text, p_ip text
) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid;
    v_usuario uuid;
    v_versao integer;
BEGIN
    SELECT s.tenant_id, s.usuario_id INTO v_tenant, v_usuario
      FROM public.sessoes s WHERE s.token_hash = p_sessao_hash;
    SELECT u.credencial_versao INTO v_versao FROM public.usuarios u
     WHERE u.tenant_id = v_tenant AND u.id = v_usuario FOR UPDATE;
    -- com o usuário travado: sessão ainda válida e conta ainda ativa
    PERFORM 1 FROM public.auth_sessao(p_sessao_hash);
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Não autenticado' USING ERRCODE = 'CR401';
    END IF;
    IF v_versao IS DISTINCT FROM p_credencial_versao THEN
        RAISE EXCEPTION 'O acesso mudou durante a troca; tente de novo' USING ERRCODE = 'CR409';
    END IF;
    UPDATE public.usuarios u SET senha_hash = p_senha_hash, atualizado_em = now(),
           credencial_versao = u.credencial_versao + 1
     WHERE u.tenant_id = v_tenant AND u.id = v_usuario;
    DELETE FROM public.sessoes s
     WHERE s.tenant_id = v_tenant AND s.usuario_id = v_usuario
       AND s.token_hash <> p_sessao_hash;
    PERFORM public.auth_auditar(v_tenant, v_usuario, 'senha_trocada', p_ip);
END;
$$;

-- Quem chama já passou pelo limite de tentativas (auth_registrar_tentativa), que é o teto daqui só
-- para quem não sabe a senha: o acerto zera o contador.
CREATE FUNCTION public.auth_senha_errada(p_email text, p_evento text, p_ip text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF p_evento IS NULL OR NOT p_evento = ANY ({M14._lista(FALHAS)}) THEN
        RAISE EXCEPTION 'evento inválido' USING ERRCODE = 'CR422';
    END IF;
    PERFORM set_config('synchronous_commit', 'off', true);
    PERFORM public.auth_auditar(u.tenant_id, u.id, p_evento, p_ip)
       FROM public.usuarios u WHERE u.email = lower(btrim(p_email)) AND NOT u.sistema;
END;
$$;
"""
FUNCOES_AUTH = (
    "auth_trocar_senha(bytea, integer, text, text)",
    "auth_senha_errada(text, text, text)",
)


def upgrade() -> None:
    op.execute(FUNCOES)
    for definicao in NOVAS:
        op.execute(definicao)
    for assinatura in FUNCOES_AUTH:
        op.execute(f"REVOKE EXECUTE ON FUNCTION public.{assinatura} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{assinatura} TO crm_auth")


def downgrade() -> None:
    for definicao in ANTERIORES:
        op.execute(definicao)
    for assinatura in FUNCOES_AUTH:
        op.execute(f"DROP FUNCTION public.{assinatura}")
