"""Metas C1: vínculos, configuração e carteira desacoplada do papel (spec 021a, #191)

Revision ID: 0038
Revises: 0037
Create Date: 2026-12-10

- metas_usuarios: código comercial e editor de metas/ponto por usuário. crm_app só lê (RLS por
  tenant, papéis internos); escrita só pela função metas_vincular_usuario, sem EXECUTE para
  crm_app/crm_auth/crm_publico (CLI como crm_owner). A troca audita (auditoria_metas), sobe
  credencial_versao e apaga as sessões do alvo.
- app_current_codigo_comercial() / app_current_editor_metas(): derivados de app_current_usuario().
- metas_vigencias (ponto, acumulado, produto), metas_programa_datas e metas_seguradora_aliases:
  escrita do crm_app só para o editor (RLS); histórico nunca é apagado nem sobreposto (gatilho).
- Responsável de carteira: usuário ativo, não pendente, não-sistema com código comercial ativo
  ou, na transição, papel comercial sem linha em metas_usuarios (gatilho corretores_antes_gravar
  e carteira_promover_pedido; o sentinela "A distribuir" segue aceito no gatilho e como fallback
  do promover).
- crm_app passa a ler usuarios.sistema (coluna booleana).
- Sem seed de 'swiss_re' aqui: a base de corretores lista todo o catálogo (inclusive ordem
  NULL) e ganharia uma coluna; o seed fica para a C2, junto do filtro por ordem.
- Sem vínculo de pessoas reais: o operador vincula depois pela CLI metas-vincular-usuario.
"""

import runpy
from pathlib import Path

from alembic import op

revision = "0038"
down_revision = "0037"
branch_labels = None
depends_on = None

_PASTA = Path(__file__).parent
M0003 = runpy.run_path(str(_PASTA / "0003_carteira.py"))
M0018 = runpy.run_path(str(_PASTA / "0018_cadastro_carteira.py"))

_FILTRO_ANTIGO = "AND u.papel = 'comercial' AND u.ativo AND NOT u.pendente;"
# Transição: comercial sem linha em metas_usuarios segue válido até o operador vincular.
_TEM_CODIGO = (
    "(EXISTS (SELECT 1 FROM public.metas_usuarios m"
    " WHERE m.tenant_id = u.tenant_id AND m.usuario_id = u.id AND m.comercial_ativo)"
    "\n                OR (u.papel = 'comercial' AND NOT EXISTS ("
    "SELECT 1 FROM public.metas_usuarios m"
    " WHERE m.tenant_id = u.tenant_id AND m.usuario_id = u.id)))"
)


def _trocar(sql: str, antigo: str, novo: str) -> str:
    assert sql.count(antigo) == 1, antigo
    return sql.replace(antigo, novo)


def _gatilho_0003() -> str:
    inicio = M0003["FUNCOES"].index("CREATE FUNCTION public.corretores_antes_gravar()")
    fim = M0003["FUNCOES"].index("$$;", inicio) + 3
    return _trocar(M0003["FUNCOES"][inicio:fim], "CREATE FUNCTION", "CREATE OR REPLACE FUNCTION")


GATILHO_ANTIGO = _gatilho_0003()
GATILHO_NOVO = _trocar(
    _trocar(
        GATILHO_ANTIGO,
        _FILTRO_ANTIGO,
        "AND u.ativo AND NOT u.pendente\n"
        "           AND CASE WHEN u.sistema THEN u.papel = 'comercial'  -- sentinela A distribuir\n"
        f"                    ELSE {_TEM_CODIGO} END;",
    ),
    "'responsável precisa ser comercial ativo'",
    "'responsável precisa ter código comercial ativo'",
)
PROMOVER_ANTIGO = _trocar(M0018["PROMOVER"], "CREATE FUNCTION", "CREATE OR REPLACE FUNCTION")
PROMOVER_NOVO = _trocar(
    _trocar(
        PROMOVER_ANTIGO,
        _FILTRO_ANTIGO,
        f"AND u.ativo AND NOT u.pendente AND NOT u.sistema\n           AND {_TEM_CODIGO};",
    ),
    "o do pedido se for comercial ativo",
    "o do pedido se tiver código comercial ativo",
)

TENANT = "tenant_id = (SELECT app_current_tenant())"
INTERNO = "(SELECT app_current_papel()) IN ('gestor', 'administrativo', 'comercial')"
LEITOR = (
    "((SELECT app_current_editor_metas()) OR (SELECT app_current_codigo_comercial()) IS NOT NULL)"
)
EDITOR = "(SELECT app_current_editor_metas())"

DDL = """
CREATE TABLE metas_usuarios (
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    usuario_id uuid NOT NULL,
    codigo_comercial text CHECK (codigo_comercial ~ '^[a-z][a-z0-9_]{1,31}$'),
    comercial_ativo boolean NOT NULL DEFAULT false
        CHECK (NOT comercial_ativo OR codigo_comercial IS NOT NULL),
    editor_metas_ponto boolean NOT NULL DEFAULT false,
    atualizado_em timestamptz,
    PRIMARY KEY (tenant_id, usuario_id),
    FOREIGN KEY (tenant_id, usuario_id) REFERENCES usuarios (tenant_id, id),
    UNIQUE (tenant_id, codigo_comercial)
);

-- Trilha das mudanças da CLI: também prova que um código já foi usado (não se reatribui).
CREATE TABLE auditoria_metas (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    alvo_id uuid NOT NULL,
    operador text NOT NULL CHECK (btrim(operador) <> '' AND length(operador) <= 120),
    antes jsonb,
    depois jsonb NOT NULL,
    em timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id, alvo_id) REFERENCES usuarios (tenant_id, id)
);

CREATE TABLE metas_vigencias (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    tipo text NOT NULL CHECK (tipo IN ('ponto', 'acumulado', 'produto')),
    usuario_id uuid NOT NULL,
    seguradora_codigo text REFERENCES seguradoras (codigo),
    produto text CHECK (produto IS NULL OR (btrim(produto) <> '' AND length(produto) <= 120)),
    active_from date NOT NULL,
    active_until date CHECK (active_until IS NULL OR active_until >= active_from),
    criado_por uuid NOT NULL,
    criado_em timestamptz NOT NULL DEFAULT now(),
    encerrado_por uuid,
    encerrado_em timestamptz,
    FOREIGN KEY (tenant_id, usuario_id) REFERENCES usuarios (tenant_id, id),
    FOREIGN KEY (tenant_id, criado_por) REFERENCES usuarios (tenant_id, id),
    FOREIGN KEY (tenant_id, encerrado_por) REFERENCES usuarios (tenant_id, id),
    CHECK (CASE tipo WHEN 'ponto' THEN seguradora_codigo IS NULL AND produto IS NULL
                     WHEN 'acumulado' THEN seguradora_codigo IS NOT NULL AND produto IS NULL
                     ELSE seguradora_codigo IS NOT NULL AND produto IS NOT NULL END)
);
CREATE INDEX metas_vigencias_chave ON metas_vigencias (tenant_id, tipo, usuario_id);

-- Só acrescenta: a data vigente é a última por chave; as anteriores são o histórico.
CREATE TABLE metas_programa_datas (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    chave text NOT NULL
        CHECK (chave IN ('inicio_programa', 'inicio_ponto', 'referencia_recorrencia')),
    valor date NOT NULL,
    criado_por uuid NOT NULL,
    criado_em timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id, criado_por) REFERENCES usuarios (tenant_id, id)
);

-- tenant_id NULL = alias global (só crm_owner grava); o do tenant prevalece na C2.
CREATE TABLE metas_seguradora_aliases (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid REFERENCES inquilinos (id),
    alias text NOT NULL CHECK (alias ~ '^[a-z0-9]{1,60}$'),
    seguradora_codigo text NOT NULL REFERENCES seguradoras (codigo),
    criado_por uuid,
    criado_em timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id, criado_por) REFERENCES usuarios (tenant_id, id),
    CHECK (tenant_id IS NULL OR criado_por IS NOT NULL),
    UNIQUE NULLS NOT DISTINCT (tenant_id, alias)
);

CREATE FUNCTION public.app_current_codigo_comercial() RETURNS text
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    SELECT m.codigo_comercial FROM public.metas_usuarios m
     WHERE m.tenant_id = public.app_current_tenant() AND m.usuario_id = public.app_current_usuario()
       AND m.comercial_ativo
$$;

CREATE FUNCTION public.app_current_editor_metas() RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    SELECT coalesce((SELECT m.editor_metas_ponto FROM public.metas_usuarios m
                      WHERE m.tenant_id = public.app_current_tenant()
                        AND m.usuario_id = public.app_current_usuario()), false)
$$;

-- Só o operador (crm_owner, CLI). NULL mantém o valor atual; o código é estável.
CREATE FUNCTION public.metas_vincular_usuario(
    p_email text, p_codigo text, p_comercial boolean, p_editor boolean, p_operador text
) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid;
    v_usuario uuid;
    v_antes public.metas_usuarios%ROWTYPE;
    v_existia boolean;
    v_codigo text;
    v_comercial boolean;
    v_editor boolean;
BEGIN
    SELECT u.tenant_id, u.id INTO v_tenant, v_usuario FROM public.usuarios u
     WHERE u.email = lower(btrim(p_email)) AND NOT u.sistema AND u.papel <> 'corretor';
    IF NOT FOUND THEN
        RAISE EXCEPTION 'usuário interno não encontrado' USING ERRCODE = 'CR404';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('metas_usuarios:' || v_tenant::text, 0));
    SELECT * INTO v_antes FROM public.metas_usuarios m
     WHERE m.tenant_id = v_tenant AND m.usuario_id = v_usuario FOR UPDATE;
    v_existia := FOUND;
    IF p_codigo IS NOT NULL AND p_codigo !~ '^[a-z][a-z0-9_]{1,31}$' THEN
        RAISE EXCEPTION 'código comercial inválido' USING ERRCODE = 'CR422';
    END IF;
    IF v_antes.codigo_comercial IS NOT NULL AND p_codigo IS DISTINCT FROM NULL
       AND p_codigo <> v_antes.codigo_comercial THEN
        RAISE EXCEPTION 'código comercial já definido não muda' USING ERRCODE = 'CR409';
    END IF;
    v_codigo := coalesce(v_antes.codigo_comercial, p_codigo);
    IF p_codigo IS NOT NULL AND (
        EXISTS (SELECT 1 FROM public.metas_usuarios m WHERE m.tenant_id = v_tenant
                   AND m.codigo_comercial = p_codigo AND m.usuario_id <> v_usuario)
        OR EXISTS (SELECT 1 FROM public.auditoria_metas a WHERE a.tenant_id = v_tenant
                   AND a.depois->>'codigo_comercial' = p_codigo AND a.alvo_id <> v_usuario)
    ) THEN
        RAISE EXCEPTION 'código comercial já usado por outra pessoa' USING ERRCODE = 'CR409';
    END IF;
    v_comercial := coalesce(p_comercial, v_antes.comercial_ativo, false);
    v_editor := coalesce(p_editor, v_antes.editor_metas_ponto, false);
    IF v_comercial AND v_codigo IS NULL THEN
        RAISE EXCEPTION 'comercial ativo precisa de código' USING ERRCODE = 'CR422';
    END IF;
    IF v_existia AND v_codigo IS NOT DISTINCT FROM v_antes.codigo_comercial
       AND v_comercial = v_antes.comercial_ativo AND v_editor = v_antes.editor_metas_ponto THEN
        RETURN v_usuario;  -- nada muda: sem auditoria nem revogação
    END IF;
    INSERT INTO public.metas_usuarios AS m (tenant_id, usuario_id, codigo_comercial,
           comercial_ativo, editor_metas_ponto, atualizado_em)
    VALUES (v_tenant, v_usuario, v_codigo, v_comercial, v_editor, now())
    ON CONFLICT (tenant_id, usuario_id) DO UPDATE
       SET codigo_comercial = EXCLUDED.codigo_comercial,
           comercial_ativo = EXCLUDED.comercial_ativo,
           editor_metas_ponto = EXCLUDED.editor_metas_ponto, atualizado_em = now();
    INSERT INTO public.auditoria_metas (tenant_id, alvo_id, operador, antes, depois)
    VALUES (v_tenant, v_usuario, btrim(p_operador),
            CASE WHEN v_existia THEN jsonb_build_object(
                'codigo_comercial', v_antes.codigo_comercial,
                'comercial_ativo', v_antes.comercial_ativo,
                'editor_metas_ponto', v_antes.editor_metas_ponto) END,
            jsonb_build_object('codigo_comercial', v_codigo, 'comercial_ativo', v_comercial,
                               'editor_metas_ponto', v_editor));
    UPDATE public.usuarios u SET credencial_versao = u.credencial_versao + 1,
           atualizado_em = now()
     WHERE u.tenant_id = v_tenant AND u.id = v_usuario;
    DELETE FROM public.sessoes s WHERE s.tenant_id = v_tenant AND s.usuario_id = v_usuario;
    RETURN v_usuario;
END;
$$;

-- Invoker (crm_app do editor ou crm_owner): autor, imutabilidade do passado e sem sobreposição.
CREATE FUNCTION public.metas_vigencias_antes_gravar() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_ator uuid := public.app_current_usuario();
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF (NEW.id, NEW.tenant_id, NEW.tipo, NEW.usuario_id, NEW.seguradora_codigo, NEW.produto,
            NEW.active_from, NEW.criado_por, NEW.criado_em)
           IS DISTINCT FROM
           (OLD.id, OLD.tenant_id, OLD.tipo, OLD.usuario_id, OLD.seguradora_codigo, OLD.produto,
            OLD.active_from, OLD.criado_por, OLD.criado_em) THEN
            RAISE EXCEPTION 'vigência só muda o fim' USING ERRCODE = 'CR422';
        END IF;
        IF OLD.active_until < (now() AT TIME ZONE 'America/Sao_Paulo')::date THEN
            RAISE EXCEPTION 'vigência encerrada não muda' USING ERRCODE = 'CR409';
        END IF;
        NEW.encerrado_por := coalesce(v_ator, NEW.encerrado_por);
        NEW.encerrado_em := now();
    ELSE
        NEW.criado_por := coalesce(v_ator, NEW.criado_por);
        NEW.criado_em := now();
        IF NEW.tipo = 'ponto' THEN
            PERFORM 1 FROM public.usuarios u
             WHERE u.tenant_id = NEW.tenant_id AND u.id = NEW.usuario_id
               AND NOT u.sistema AND u.papel <> 'corretor';
        ELSE
            PERFORM 1 FROM public.metas_usuarios m
             WHERE m.tenant_id = NEW.tenant_id AND m.usuario_id = NEW.usuario_id
               AND m.comercial_ativo;
        END IF;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'pessoa não pode ter esta vigência' USING ERRCODE = 'CR422';
        END IF;
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended(
        concat_ws(':', 'metas_vigencias', NEW.tenant_id, NEW.tipo, NEW.usuario_id,
                  NEW.seguradora_codigo, lower(btrim(NEW.produto))), 0));
    IF EXISTS (
        SELECT 1 FROM public.metas_vigencias v
         WHERE v.tenant_id = NEW.tenant_id AND v.tipo = NEW.tipo
           AND v.usuario_id = NEW.usuario_id AND v.id <> NEW.id
           AND v.seguradora_codigo IS NOT DISTINCT FROM NEW.seguradora_codigo
           AND lower(btrim(v.produto)) IS NOT DISTINCT FROM lower(btrim(NEW.produto))
           AND daterange(v.active_from, v.active_until, '[]')
               && daterange(NEW.active_from, NEW.active_until, '[]')
    ) THEN
        RAISE EXCEPTION 'vigência sobreposta' USING ERRCODE = 'CR409';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER metas_vigencias_antes_gravar BEFORE INSERT OR UPDATE ON metas_vigencias
FOR EACH ROW EXECUTE FUNCTION metas_vigencias_antes_gravar();

CREATE FUNCTION public.metas_autor() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    NEW.criado_por := coalesce(public.app_current_usuario(), NEW.criado_por);
    NEW.criado_em := now();
    RETURN NEW;
END;
$$;
CREATE TRIGGER metas_autor BEFORE INSERT ON metas_programa_datas
FOR EACH ROW EXECUTE FUNCTION metas_autor();
CREATE TRIGGER metas_autor BEFORE INSERT ON metas_seguradora_aliases
FOR EACH ROW WHEN (NEW.tenant_id IS NOT NULL) EXECUTE FUNCTION metas_autor();
"""

TABELAS = (
    "metas_usuarios",
    "auditoria_metas",
    "metas_vigencias",
    "metas_programa_datas",
    "metas_seguradora_aliases",
)

POLITICAS = f"""
CREATE POLICY metas_usuarios_ler ON metas_usuarios FOR SELECT TO crm_app
    USING ({TENANT} AND {INTERNO});
CREATE POLICY metas_vigencias_ler ON metas_vigencias FOR SELECT TO crm_app
    USING ({TENANT} AND {LEITOR});
CREATE POLICY metas_vigencias_inserir ON metas_vigencias FOR INSERT TO crm_app
    WITH CHECK ({TENANT} AND {EDITOR});
CREATE POLICY metas_vigencias_encerrar ON metas_vigencias FOR UPDATE TO crm_app
    USING ({TENANT} AND {EDITOR}) WITH CHECK ({TENANT} AND {EDITOR});
CREATE POLICY metas_programa_datas_ler ON metas_programa_datas FOR SELECT TO crm_app
    USING ({TENANT} AND {LEITOR});
CREATE POLICY metas_programa_datas_inserir ON metas_programa_datas FOR INSERT TO crm_app
    WITH CHECK ({TENANT} AND {EDITOR});
CREATE POLICY metas_aliases_ler ON metas_seguradora_aliases FOR SELECT TO crm_app
    USING ((tenant_id IS NULL OR {TENANT}) AND {LEITOR});
CREATE POLICY metas_aliases_inserir ON metas_seguradora_aliases FOR INSERT TO crm_app
    WITH CHECK ({TENANT} AND {EDITOR});
CREATE POLICY metas_aliases_apagar ON metas_seguradora_aliases FOR DELETE TO crm_app
    USING ({TENANT} AND {EDITOR});

GRANT SELECT ON metas_usuarios, metas_vigencias, metas_programa_datas,
    metas_seguradora_aliases TO crm_app;
GRANT INSERT ON metas_vigencias, metas_programa_datas, metas_seguradora_aliases TO crm_app;
GRANT UPDATE (active_until, encerrado_por, encerrado_em) ON metas_vigencias TO crm_app;
GRANT DELETE ON metas_seguradora_aliases TO crm_app;
-- "não-sistema" no filtro de responsável (rotas e gatilho invoker sob crm_app).
GRANT SELECT (sistema) ON usuarios TO crm_app;
-- identidade dispensa privilégio na sequência; os padrões da 0001 dariam USAGE ao crm_app.
REVOKE ALL ON SEQUENCE auditoria_metas_id_seq, metas_programa_datas_id_seq FROM crm_app;

REVOKE ALL ON FUNCTION public.metas_vincular_usuario(text, text, boolean, boolean, text)
    FROM PUBLIC, crm_app, crm_auth, crm_publico;
REVOKE ALL ON FUNCTION public.app_current_codigo_comercial(), public.app_current_editor_metas()
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.app_current_codigo_comercial(), public.app_current_editor_metas()
    TO crm_app;
"""


def upgrade() -> None:
    op.execute(DDL)
    for tabela in TABELAS:
        op.execute(f"ALTER TABLE {tabela} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {tabela} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {tabela}_funcoes ON {tabela} TO crm_owner"
            " USING (true) WITH CHECK (true)"
        )
        op.execute(f"REVOKE ALL ON {tabela} FROM PUBLIC, crm_app, crm_auth, crm_publico")
    op.execute(POLITICAS)
    op.execute(GATILHO_NOVO)
    op.execute(PROMOVER_NOVO)


def downgrade() -> None:
    op.execute(PROMOVER_ANTIGO)
    op.execute(GATILHO_ANTIGO)
    op.execute("REVOKE SELECT (sistema) ON usuarios FROM crm_app")
    op.execute("DROP TABLE " + ", ".join(reversed(TABELAS)))
    op.execute(
        "DROP FUNCTION public.metas_vincular_usuario(text, text, boolean, boolean, text),"
        " public.app_current_codigo_comercial(), public.app_current_editor_metas(),"
        " public.metas_vigencias_antes_gravar(), public.metas_autor()"
    )
