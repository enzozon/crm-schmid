"""auditoria só por função: sem DML de crm_app/crm_auth, IP e seguradora normalizados, expurgo
de 5 anos só pelo operador

Revision ID: 0009
Revises: 0007
Create Date: 2026-12-02

Spec 012 (#42). 0008 é do branch da base de corretores (ainda não mesclado): se ele entrar
antes, esta migração é rebaseada para down_revision = "0008".

- REVOKE do INSERT de crm_app em auditoria_auth (0002); a escrita legítima já passa por
  auth_auditar, chamada só pelas funções auth_*.
- auth_auditar grava o IP normalizado (inet válido, truncado em /24 ou /48; senão NULL);
  portal_cota_consumir grava só seguradora cadastrada (senão NULL).
- O expurgo de 5 anos sai de auth_limpar (crm_auth, chamada no login) e de portal_cota_consumir
  (requisição do corretor) e vai para auditoria_expurgar(), só do crm_owner (CLI
  `expurgar-auditoria`), cobrindo as quatro tabelas auditoria_*.
- Inventário da ACL efetiva ao fim do upgrade: diverge -> a migração falha.

Downgrade: devolve as definições da 0002/0007, o GRANT INSERT e o uso da sequência originais.
"""

import importlib.util
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType

from alembic import op

revision: str = "0009"
down_revision: str | None = "0007"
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


M2, M7 = (_migracao(n) for n in ("0002_autenticacao", "0007_portal_corretor"))
ANTERIORES = (
    M7._funcao(M2.FUNCOES, "auth_auditar"),
    M7._funcao(M2.FUNCOES, "auth_limpar"),
    M7._funcao(M7.FUNCOES, "portal_cota_consumir"),
)

AUDITORIAS = (
    "auditoria_auth",
    "auditoria_dados_bancarios",
    "auditoria_producao",
    "auditoria_portal",
)
# Coluna de data de cada auditoria (corte de 5 anos).
COLUNA_DATA = {
    "auditoria_auth": "em",
    "auditoria_dados_bancarios": "em",
    "auditoria_producao": "criado_em",
    "auditoria_portal": "em",
}
INTERNAS = ("auditoria_ip(text)", "auditoria_expurgar()", "auth_auditar(uuid, uuid, text, text)")

EXPURGO = "\n".join(
    f"    DELETE FROM public.{t} WHERE {c} < now() - interval '5 years';\n"
    "    GET DIAGNOSTICS v_n = ROW_COUNT;\n    v_total := v_total + v_n;"
    for t, c in COLUNA_DATA.items()
)

FUNCOES = f"""
-- IP de auditoria: inet válido truncado (/24 IPv4, /48 IPv6) como app.auth.seguranca.truncar_ip;
-- qualquer outro texto vira NULL (o chamador não persiste texto arbitrário).
CREATE FUNCTION public.auditoria_ip(p_ip text) RETURNS text
LANGUAGE plpgsql IMMUTABLE SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v inet;
BEGIN
    IF p_ip IS NULL OR length(p_ip) > 64 THEN
        RETURN NULL;
    END IF;
    v := p_ip::inet;
    RETURN network(set_masklen(v, CASE family(v) WHEN 4 THEN 24 ELSE 48 END))::text;
EXCEPTION WHEN data_exception THEN
    RETURN NULL;
END;
$$;

CREATE OR REPLACE FUNCTION public.auth_auditar(
    p_tenant uuid, p_usuario uuid, p_evento text, p_ip text
) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    INSERT INTO public.auditoria_auth (tenant_id, usuario_id, evento, email_mascarado, ip_truncado)
    SELECT p_tenant, p_usuario, p_evento, public.auth_mascarar_email(u.email),
           public.auditoria_ip(p_ip)
      FROM public.usuarios u WHERE u.tenant_id = p_tenant AND u.id = p_usuario
$$;

-- Sem expurgo de auditoria (crm_auth chamava no login, sem sessão): vai para auditoria_expurgar.
CREATE OR REPLACE FUNCTION public.auth_limpar() RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    DELETE FROM public.login_tentativas WHERE em < now() - interval '1 day';
    DELETE FROM public.sessoes
     WHERE expira_em_absoluto <= now() OR ultimo_uso <= now() - interval '12 hours';
    DELETE FROM public.convites WHERE expira_em <= now();
$$;

-- Retenção das auditorias (5 anos), só do operador (crm_owner, CLI expurgar-auditoria).
CREATE FUNCTION public.auditoria_expurgar() RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_total bigint := 0;
    v_n bigint;
BEGIN
{EXPURGO}
    RETURN v_total;
END;
$$;
"""

PORTAL_COTA = M7._troca(
    M7._troca(
        M7._funcao(M7.FUNCOES, "portal_cota_consumir"),
        "    DELETE FROM public.auditoria_portal a WHERE a.em < now() - interval '5 years';\n",
        "",
    ),
    "left(p_seguradora, 40)",
    "(SELECT s.codigo FROM public.seguradoras s WHERE s.codigo = p_seguradora)",
)

# Inventário da ACL efetiva (herança de papel, PUBLIC, colunas, sequências e funções internas).
INVENTARIO = f"""
DO $$
DECLARE
    v_papel text;
    v_tabela text;
    v_seq text;
    v_funcao text;
BEGIN
    FOR v_papel IN
        SELECT 'public' UNION ALL
        SELECT rolname::text FROM pg_roles WHERE rolname IN ('crm_app', 'crm_auth')
    LOOP
        IF v_papel <> 'public' AND pg_has_role(v_papel, 'crm_owner', 'MEMBER') THEN
            RAISE EXCEPTION 'ACL de auditoria: % é membro de crm_owner', v_papel;
        END IF;
        FOREACH v_tabela IN ARRAY ARRAY{list(AUDITORIAS)!r}::text[] LOOP
            IF has_table_privilege(v_papel, 'public.' || v_tabela,
                    'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
               OR has_any_column_privilege(v_papel, 'public.' || v_tabela,
                    'SELECT,INSERT,UPDATE,REFERENCES') THEN
                RAISE EXCEPTION 'ACL de auditoria: % tem privilégio em %', v_papel, v_tabela;
            END IF;
            v_seq := pg_get_serial_sequence('public.' || v_tabela, 'id');
            IF v_seq IS NOT NULL
               AND has_sequence_privilege(v_papel, v_seq, 'USAGE,SELECT,UPDATE') THEN
                RAISE EXCEPTION 'ACL de auditoria: % usa a sequência %', v_papel, v_seq;
            END IF;
            IF (SELECT r.rolname FROM pg_class c JOIN pg_roles r ON r.oid = c.relowner
                 WHERE c.oid = ('public.' || v_tabela)::regclass) <> 'crm_owner' THEN
                RAISE EXCEPTION 'ACL de auditoria: % não é do crm_owner', v_tabela;
            END IF;
        END LOOP;
        FOREACH v_funcao IN ARRAY ARRAY{list(INTERNAS)!r}::text[] LOOP
            IF has_function_privilege(v_papel, 'public.' || v_funcao, 'EXECUTE') THEN
                RAISE EXCEPTION 'ACL de auditoria: % executa %', v_papel, v_funcao;
            END IF;
        END LOOP;
    END LOOP;
END;
$$;
"""


def _papeis() -> list[str]:
    linhas = op.get_bind().exec_driver_sql(
        "SELECT rolname FROM pg_roles WHERE rolname IN ('crm_app', 'crm_auth') ORDER BY 1"
    )
    return ["PUBLIC", *(r[0] for r in linhas)]


def upgrade() -> None:
    op.execute(FUNCOES)
    op.execute(PORTAL_COTA)
    for assinatura in INTERNAS:
        op.execute(f"REVOKE EXECUTE ON FUNCTION public.{assinatura} FROM PUBLIC")
    papeis = ", ".join(_papeis())
    for tabela in AUDITORIAS:
        op.execute(f"REVOKE ALL ON {tabela} FROM {papeis}")
        op.execute(f"REVOKE ALL ON SEQUENCE {tabela}_id_seq FROM {papeis}")
    op.execute(INVENTARIO)


def downgrade() -> None:
    op.execute("DROP FUNCTION public.auditoria_expurgar()")
    for definicao in ANTERIORES:
        op.execute(definicao)
    op.execute("DROP FUNCTION public.auditoria_ip(text)")
    op.execute("GRANT INSERT ON auditoria_auth TO crm_app")
    # Vinha dos privilégios padrão da 0001 (USAGE, SELECT em sequências para crm_app).
    op.execute("GRANT USAGE, SELECT ON SEQUENCE auditoria_auth_id_seq TO crm_app")
