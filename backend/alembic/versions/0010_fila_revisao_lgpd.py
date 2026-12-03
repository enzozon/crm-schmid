"""Fila de revisão: vínculo histórico, anonimização de candidatos, retenção e auditoria.

Revision ID: 0010
Revises: 0008a
Create Date: 2026-12-02

Spec 011b (#53). Cadeia: 0007 -> 0009 -> 0008 -> 0008a -> 0010.

- revisao_gravar_vinculo grava fila_revisao.corretor_id (match_nome) e completa o corretor da
  linha de auditoria; revisao_desfazer recusa corretor anonimizado e decisão com mais de 90
  dias, e zera o corretor do match_nome desfeito.
- corretores_anonimizar_vencidos limpa o match_nome resolvido ligado ao corretor anonimizado
  ou sem vínculo histórico seguro, e preserva a posição dos candidatos de itens abertos.
- Backfill de corretor_id nos match_nome resolvidos (pelo snapshot da decisão) e regra de
  anonimização aplicada aos já anonimizados. Só contagens no log.
- auditoria_revisao (5 anos, padrão 0009) escrita só pelo gatilho fila_revisao_auditar.
- fila_revisao_expurgar() (só crm_owner): retenção da spec (90 dias, 2 anos, 1 ano).
- P2 (decisão do controlador): leitura da fila segue para todos os papéis internos; a RLS
  fila_revisao_ver não muda.

Downgrade: funções da 0008a/0009, CHECK da 0008 (apaga os itens expirado, já sem dado
pessoal). Backfill e payloads anonimizados/expurgados não voltam (perda intencional).
"""

import importlib.util
import logging
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType

from sqlalchemy import text

from alembic import op

revision: str = "0010"
down_revision: str | None = "0008a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

log = logging.getLogger("alembic.runtime.migration")


def _migracao(nome: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        f"_migracao_{nome}", Path(__file__).with_name(f"{nome}.py")
    )
    assert spec and spec.loader
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


M08, M08A, M09 = (
    _migracao(n)
    for n in ("0008_base_corretores", "0008a_base_corretores_ajustes", "0009_auditoria_so_funcao")
)


def _troca(sql: str, antigo: str, novo: str) -> str:
    assert sql.count(antigo) == 1, antigo
    return sql.replace(antigo, novo)


def _ou_substitui(sql: str) -> str:
    return sql.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION")


# --- revisao_gravar_vinculo: item match_nome ligado ao corretor decidido (regra 1) ---
GRAVAR_INDISPONIVEL = """        RAISE EXCEPTION 'corretor indisponível' USING ERRCODE = 'CR409';
    END IF;
"""
REVISAO_GRAVAR_VINCULO = _troca(
    _ou_substitui(M08A.REVISAO_GRAVAR_VINCULO),
    GRAVAR_INDISPONIVEL,
    GRAVAR_INDISPONIVEL
    + """    IF f.tipo = 'match_nome' THEN
        UPDATE public.fila_revisao x SET corretor_id = p_corretor
         WHERE x.tenant_id = v_tenant AND x.id = p_fila;
        UPDATE public.auditoria_revisao r SET corretor_id = p_corretor
         WHERE r.tenant_id = v_tenant AND r.fila_id = p_fila AND r.acao IN ('decidir', 'lote')
           AND r.criado_em = now();
    END IF;
""",
)

# --- revisao_desfazer: anonimizado, 90 dias, match_nome volta sem corretor (regras 2 e 7) ---
DESFAZER_FINAL = """    IF f.antes IS NULL OR f.depois IS NULL THEN"""
REVISAO_DESFAZER = _troca(
    _troca(
        _ou_substitui(M08A.REVISAO_DESFAZER),
        DESFAZER_FINAL,
        """    IF EXISTS (SELECT 1 FROM public.corretores c WHERE c.tenant_id = v_tenant
                AND c.id = f.corretor_id AND c.anonimizado_em IS NOT NULL) THEN
        RAISE EXCEPTION 'corretor anonimizado' USING ERRCODE = 'CR409';
    END IF;
    IF f.antes IS NULL OR f.depois IS NULL
       OR f.resolvido_em < now() - interval '90 days' THEN""",
    ),
    "       SET decisao = NULL, resolvido_por = NULL, resolvido_em = NULL, antes = NULL,\n"
    "           depois = NULL\n",
    "       SET decisao = NULL, resolvido_por = NULL, resolvido_em = NULL, antes = NULL,\n"
    "           depois = NULL,\n"
    "           corretor_id = CASE WHEN x.tipo = 'match_nome' THEN NULL ELSE x.corretor_id END\n",
)

# --- anonimização (regra 3); {ids} = uuid[] dos corretores anonimizados ---
MARCA = M08A.MARCA_ANONIMIZADO
ID_CANDIDATO = "(CASE WHEN jsonb_typeof(e) = 'object' THEN e->>'corretor_id' ELSE e #>> '{{}}' END)"
ANONIMIZAR_EXTRA = f"""
    -- Sem vínculo histórico, qualquer anonimização no tenant pode atingir o match legado.
    UPDATE public.fila_revisao f SET payload = {MARCA}, antes = NULL, depois = NULL
     WHERE f.tipo = 'match_nome' AND f.resolvido_em IS NOT NULL
       AND NOT (f.payload ?| ARRAY['anonimizado', 'expurgado'])
       AND (f.corretor_id = ANY ({{ids}}) OR (
           f.corretor_id IS NULL AND EXISTS (
               SELECT 1 FROM public.corretores c
                WHERE c.tenant_id = f.tenant_id AND c.id = ANY ({{ids}})
           )
       ));
    -- Preserva a numeração da planilha e distingue itens que convergiriam no índice único.
    UPDATE public.fila_revisao f
       SET payload = jsonb_set(f.payload, '{{{{candidatos}}}}', (
               SELECT jsonb_agg(CASE WHEN {ID_CANDIDATO} = ANY ({{ids}}::text[])
                                 THEN CASE WHEN jsonb_typeof(e) = 'object'
                                           THEN jsonb_build_object('corretor_id', NULL,
                                                                   'score', NULL)
                                           ELSE 'null'::jsonb END
                                 ELSE e END ORDER BY o)
                 FROM jsonb_array_elements(f.payload->'candidatos') WITH ORDINALITY x(e, o)))
           || jsonb_build_object('pre_aprovar', false, 'candidatos_anonimizados', f.id)
     WHERE f.resolvido_em IS NULL AND jsonb_typeof(f.payload->'candidatos') = 'array'
       AND EXISTS (SELECT 1 FROM jsonb_array_elements(f.payload->'candidatos') e
                    WHERE {ID_CANDIDATO} = ANY ({{ids}}::text[]));"""
ANONIMIZAR_APAGAR = M08A.ANONIMIZAR_APAGAR + ANONIMIZAR_EXTRA.format(ids="v_ids")
ANONIMIZADOS = "ARRAY(SELECT c.id FROM corretores c WHERE c.anonimizado_em IS NOT NULL)"


def _anonimizar(apagar: str) -> str:
    return str(M08.ANONIMIZAR).format(apagar=apagar, colunas=M08.ANONIMIZAR_COLUNAS_0008)


BACKFILL = """
UPDATE fila_revisao f SET corretor_id = c.id
  FROM corretores c
 WHERE f.tipo = 'match_nome' AND f.resolvido_em IS NOT NULL AND f.corretor_id IS NULL
   AND f.decisao ~ '^(aprovar(:[0-9]+)?|trocar:[0-9]+)$'
   AND f.depois #>> '{alias,status_revisao}' = 'aprovado'
   AND c.tenant_id = f.tenant_id AND c.id::text = f.depois #>> '{alias,corretor_id}'
"""

# --- CHECK: expirado (CLI, sem usuário) ---
CHECK_FILA_0008 = "num_nonnulls(decisao, resolvido_por, resolvido_em) IN (0, 3)"
CHECK_FILA = (
    "num_nonnulls(decisao, resolvido_por, resolvido_em) = 0 OR"
    " (decisao IS NOT NULL AND resolvido_em IS NOT NULL"
    " AND (resolvido_por IS NOT NULL OR decisao = 'expirado'))"
)

# --- auditoria_revisao (padrão 0004/0009) ---
AUDITORIA = """
CREATE TABLE auditoria_revisao (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    fila_id bigint NOT NULL,  -- sem FK: o item pode ser expurgado
    tipo tipo_revisao NOT NULL,
    acao text NOT NULL CHECK (acao IN ('decidir', 'desfazer', 'lote', 'expirar')),
    decisao text,
    corretor_id uuid,
    usuario_id uuid,
    criado_em timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX auditoria_revisao_tenant ON auditoria_revisao (tenant_id, criado_em);
ALTER TABLE auditoria_revisao ENABLE ROW LEVEL SECURITY;
ALTER TABLE auditoria_revisao FORCE ROW LEVEL SECURITY;
CREATE POLICY auditoria_revisao_tenant ON auditoria_revisao
    USING (tenant_id = app_current_tenant()) WITH CHECK (tenant_id = app_current_tenant());
CREATE POLICY auditoria_revisao_funcoes ON auditoria_revisao TO crm_owner
    USING (true) WITH CHECK (true);

-- Toda resolução, desfazer e expiração, por qualquer caminho (API, xlsx, regras, CLI), sem
-- payload ou argumentos livres. IDs vêm das colunas tipadas da fila.
CREATE FUNCTION public.fila_revisao_auditar() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_usuario uuid := public.app_current_usuario();
    v_acao text;
    v_decisao text;
    v_por uuid;
BEGIN
    IF OLD.resolvido_em IS NULL AND NEW.resolvido_em IS NOT NULL THEN
        v_acao := CASE WHEN NEW.decisao = 'expirado' THEN 'expirar'
                       WHEN NEW.resolvido_por = v_usuario THEN 'decidir' ELSE 'lote' END;
        v_decisao := NEW.decisao;
        v_por := NEW.resolvido_por;
    ELSIF OLD.resolvido_em IS NOT NULL AND NEW.resolvido_em IS NULL THEN
        v_acao := 'desfazer';
        v_decisao := OLD.decisao;
        v_por := v_usuario;
    ELSE
        RETURN NULL;
    END IF;
    v_decisao := CASE
        WHEN v_decisao IN ('aprovar', 'nova', 'ignorar', 'expirado', 'fechado_por_cnpj',
                          'fechado_regra_q27', 'fechado_regra_q31') THEN v_decisao
        WHEN v_decisao ~ '^aprovar:[0-9]+$' THEN 'aprovar'
        WHEN v_decisao ~ '^trocar:[0-9]+$' THEN 'trocar'
    END;
    INSERT INTO public.auditoria_revisao (tenant_id, fila_id, tipo, acao, decisao, corretor_id,
                                          usuario_id)
    VALUES (NEW.tenant_id, NEW.id, NEW.tipo, v_acao, v_decisao,
            coalesce(NEW.corretor_id, OLD.corretor_id), v_por);
    RETURN NULL;
END;
$$;
CREATE TRIGGER fila_revisao_auditar AFTER UPDATE OF resolvido_em ON fila_revisao
    FOR EACH ROW EXECUTE FUNCTION public.fila_revisao_auditar();
"""

# --- retenção (regra 5), só crm_owner; retorna o total de itens tocados ---
TIPOS_SEM_CORRETOR = "'sem_cnpj', 'cnpj_invalido', 'contato_sem_corretor', 'duplicado'"
EXPURGO_FILA = f"""
CREATE FUNCTION public.fila_revisao_expurgar() RETURNS bigint
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_total bigint := 0;
    v_n bigint;
BEGIN
    -- desfazer: 90 dias
    UPDATE public.fila_revisao f SET antes = NULL, depois = NULL
     WHERE f.resolvido_em < now() - interval '90 days'
       AND (f.antes IS NOT NULL OR f.depois IS NOT NULL);
    GET DIAGNOSTICS v_n = ROW_COUNT;
    v_total := v_total + v_n;
    -- payload de item resolvido: 2 anos
    UPDATE public.fila_revisao f SET payload = jsonb_build_object('expurgado', f.id)
     WHERE f.resolvido_em < now() - interval '2 years'
       AND NOT f.payload ?| ARRAY['expurgado', 'anonimizado'];
    GET DIAGNOSTICS v_n = ROW_COUNT;
    v_total := v_total + v_n;
    -- aberto sem corretor com dado pessoal: expira em 1 ano
    UPDATE public.fila_revisao f
       SET decisao = 'expirado', resolvido_por = NULL, resolvido_em = now(),
           payload = jsonb_build_object('expurgado', f.id), antes = NULL, depois = NULL
     WHERE f.resolvido_em IS NULL AND f.corretor_id IS NULL
       AND f.tipo IN ({TIPOS_SEM_CORRETOR})
       AND f.criado_em < now() - interval '1 year';
    GET DIAGNOSTICS v_n = ROW_COUNT;
    RETURN v_total + v_n;
END;
$$;
REVOKE ALL ON FUNCTION public.fila_revisao_expurgar() FROM PUBLIC;
"""

# --- auditoria_expurgar (0009) com auditoria_revisao; inventário de ACL ampliado ---
COLUNA_DATA = {**M09.COLUNA_DATA, "auditoria_revisao": "criado_em"}
INTERNAS = (*M09.INTERNAS, "fila_revisao_auditar()", "fila_revisao_expurgar()")


def _auditoria_expurgar(colunas: dict[str, str]) -> str:
    expurgo = "\n".join(
        f"    DELETE FROM public.{t} WHERE {c} < now() - interval '5 years';\n"
        "    GET DIAGNOSTICS v_n = ROW_COUNT;\n    v_total := v_total + v_n;"
        for t, c in colunas.items()
    )
    return f"""
CREATE OR REPLACE FUNCTION public.auditoria_expurgar() RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_total bigint := 0;
    v_n bigint;
BEGIN
{expurgo}
    RETURN v_total;
END;
$$;
"""


INVENTARIO = _troca(
    _troca(M09.INVENTARIO, f"ARRAY{list(M09.AUDITORIAS)!r}", f"ARRAY{list(COLUNA_DATA)!r}"),
    f"ARRAY{list(M09.INTERNAS)!r}",
    f"ARRAY{list(INTERNAS)!r}",
)


def _contar(sql: str) -> int:
    return op.get_bind().execute(text(sql)).rowcount


def upgrade() -> None:
    op.execute(
        f"ALTER TABLE fila_revisao DROP CONSTRAINT fila_revisao_check,"
        f" ADD CONSTRAINT fila_revisao_check CHECK ({CHECK_FILA})"
    )
    op.execute(AUDITORIA)
    papeis = ", ".join(M09._papeis())
    op.execute(f"REVOKE ALL ON auditoria_revisao FROM {papeis}")
    op.execute(f"REVOKE ALL ON SEQUENCE auditoria_revisao_id_seq FROM {papeis}")
    op.execute(f"REVOKE ALL ON FUNCTION public.fila_revisao_auditar() FROM {papeis}")
    for sql in (REVISAO_GRAVAR_VINCULO, REVISAO_DESFAZER, EXPURGO_FILA):
        op.execute(sql)
    op.execute(_anonimizar(ANONIMIZAR_APAGAR))
    op.execute(_auditoria_expurgar(COLUNA_DATA))
    ligados = _contar(BACKFILL)
    for sql in ANONIMIZAR_EXTRA.format(ids=ANONIMIZADOS).split(";"):
        if sql.strip():
            op.execute(sql)
    log.info("0010: %d item(ns) match_nome ligado(s) ao corretor pelo snapshot", ligados)
    op.execute(INVENTARIO)


def downgrade() -> None:
    op.execute(_auditoria_expurgar(M09.COLUNA_DATA))
    op.execute(_anonimizar(M08A.ANONIMIZAR_APAGAR))
    op.execute(_ou_substitui(M08A.REVISAO_DESFAZER))
    op.execute(_ou_substitui(M08A.REVISAO_GRAVAR_VINCULO))
    op.execute("DROP FUNCTION public.fila_revisao_expurgar()")
    op.execute("DROP TRIGGER fila_revisao_auditar ON fila_revisao")
    op.execute("DROP FUNCTION public.fila_revisao_auditar()")
    op.execute("DROP TABLE auditoria_revisao")
    # o CHECK da 0008 exige resolvido_por: os expirados (payload já expurgado) saem
    op.execute("DELETE FROM fila_revisao WHERE decisao = 'expirado' AND resolvido_por IS NULL")
    op.execute(
        f"ALTER TABLE fila_revisao DROP CONSTRAINT fila_revisao_check,"
        f" ADD CONSTRAINT fila_revisao_check CHECK ({CHECK_FILA_0008})"
    )
