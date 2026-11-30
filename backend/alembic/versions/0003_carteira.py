"""carteira de corretores: corretores, dados bancários, interações, auditoria e RLS por carteira

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-30

Spec 006. Identidade nas políticas vem de app.sessao (hash hex do token), validada em sessoes ->
usuarios ativos do mesmo app.tenant por app_current_usuario()/app_current_papel(). GUCs que
crm_app pode forjar (app.usuario, app.papel) não entram em nenhuma política.

crm_app: SELECT/INSERT/UPDATE (colunas listadas) em corretores, SELECT/INSERT em interações,
nada em corretor_dados_bancarios e auditoria_dados_bancarios (só pelas funções
dados_bancarios_ler/gravar). Anonimização (corretores_anonimizar_vencidos) só para crm_owner.
Como FORCE RLS vale para o dono, cada tabela tem uma política extra TO crm_owner para as
funções SECURITY DEFINER e a rotina de anonimização.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABELAS = (
    "corretores",
    "corretor_dados_bancarios",
    "interacoes_corretor",
    "auditoria_dados_bancarios",
)

# Erros de negócio: CR404 -> 404, CR409 -> 409, CR422 -> 422, 42501 -> 403 (app/auth/deps.py).

FUNCOES_BASE = """
-- Sessão válida (não expirada) -> usuário ativo, não pendente, do mesmo app.tenant; senão NULL.
CREATE FUNCTION public.app_current_usuario() RETURNS uuid
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_hash bytea;
    v_usuario uuid;
BEGIN
    BEGIN
        v_hash := decode(nullif(current_setting('app.sessao', true), ''), 'hex');
    EXCEPTION WHEN invalid_parameter_value OR invalid_text_representation THEN
        RETURN NULL;
    END;
    SELECT u.id INTO v_usuario
      FROM public.sessoes s
      JOIN public.usuarios u ON u.tenant_id = s.tenant_id AND u.id = s.usuario_id
     WHERE s.token_hash = v_hash
       AND s.tenant_id = public.app_current_tenant()
       AND s.expira_em_absoluto > now()
       AND s.ultimo_uso > now() - interval '12 hours'
       AND u.ativo AND u.senha_hash IS NOT NULL;
    RETURN v_usuario;
END;
$$;

CREATE FUNCTION public.app_current_papel() RETURNS public.papel_usuario
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    SELECT u.papel FROM public.usuarios u
     WHERE u.tenant_id = public.app_current_tenant() AND u.id = public.app_current_usuario()
$$;

CREATE FUNCTION public.cpf_valido(p text) RETURNS boolean
LANGUAGE plpgsql IMMUTABLE SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_soma integer;
    v_dv integer;
BEGIN
    IF p IS NULL OR p !~ '^\\d{11}$' OR p ~ '^(\\d)\\1{10}$' THEN
        RETURN false;
    END IF;
    FOR k IN 9..10 LOOP
        v_soma := 0;
        FOR i IN 1..k LOOP
            v_soma := v_soma + substr(p, i, 1)::integer * (k + 2 - i);
        END LOOP;
        v_dv := (v_soma * 10) % 11 % 10;
        IF v_dv <> substr(p, k + 1, 1)::integer THEN
            RETURN false;
        END IF;
    END LOOP;
    RETURN true;
END;
$$;

CREATE FUNCTION public.cnpj_valido(p text) RETURNS boolean
LANGUAGE plpgsql IMMUTABLE SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_pesos integer[] := ARRAY[6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2];
    v_soma integer;
    v_dv integer;
BEGIN
    IF p IS NULL OR p !~ '^\\d{14}$' OR p ~ '^(\\d)\\1{13}$' THEN
        RETURN false;
    END IF;
    FOR k IN 12..13 LOOP
        v_soma := 0;
        FOR i IN 1..k LOOP
            -- 1º dígito usa os pesos 5..2,9..2 (a partir do 2º); o 2º usa 6..2,9..2
            v_soma := v_soma + substr(p, i, 1)::integer * v_pesos[i + 13 - k];
        END LOOP;
        v_dv := CASE WHEN v_soma % 11 < 2 THEN 0 ELSE 11 - v_soma % 11 END;
        IF v_dv <> substr(p, k + 1, 1)::integer THEN
            RETURN false;
        END IF;
    END LOOP;
    RETURN true;
END;
$$;
"""

FUNCOES = """
-- Invoker de propósito: lê usuarios com o papel de quem escreve (crm_app sob RLS ou crm_owner).
CREATE FUNCTION public.corretores_antes_gravar() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF OLD.anonimizado_em IS NOT NULL THEN
            RAISE EXCEPTION 'corretor anonimizado' USING ERRCODE = 'CR409';
        END IF;
        IF NEW.responsavel_id IS DISTINCT FROM OLD.responsavel_id
           AND public.app_current_papel() IS DISTINCT FROM 'administrativo'
           AND public.app_current_papel() IS DISTINCT FROM 'gestor' THEN
            RAISE EXCEPTION 'só administrativo ou gestor troca o responsável'
                USING ERRCODE = '42501';
        END IF;
        NEW.atualizado_em := now();
    END IF;
    IF TG_OP = 'INSERT' OR NEW.responsavel_id IS DISTINCT FROM OLD.responsavel_id THEN
        PERFORM 1 FROM public.usuarios u
         WHERE u.tenant_id = NEW.tenant_id AND u.id = NEW.responsavel_id
           AND u.papel = 'comercial' AND u.ativo AND NOT u.pendente;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'responsável precisa ser comercial ativo' USING ERRCODE = 'CR422';
        END IF;
    END IF;
    -- fim da parceria: início da retenção; só muda quando a etapa muda
    IF TG_OP = 'INSERT' OR NEW.etapa IS DISTINCT FROM OLD.etapa THEN
        NEW.fim_parceria_em := CASE WHEN NEW.etapa IN ('encerrado', 'perdido')
                                    THEN current_date END;
    END IF;
    RETURN NEW;
END;
$$;

CREATE FUNCTION public.dados_bancarios_exige_acesso(p_corretor uuid) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
BEGIN
    IF v_usuario IS NULL
       OR public.app_current_papel() NOT IN ('administrativo', 'gestor') THEN
        RAISE EXCEPTION 'sem permissão para dados bancários' USING ERRCODE = '42501';
    END IF;
    PERFORM 1 FROM public.corretores c WHERE c.tenant_id = v_tenant AND c.id = p_corretor;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'corretor não encontrado' USING ERRCODE = 'CR404';
    END IF;
    RETURN v_usuario;
END;
$$;

CREATE FUNCTION public.dados_bancarios_ler(p_corretor uuid)
RETURNS TABLE (
    banco text, agencia text, conta text, tipo_conta public.tipo_conta, pix text,
    titular_tipo public.titular_tipo, titular_razao_social text, titular_cnpj text,
    atualizado_em timestamptz, atualizado_por uuid
)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_usuario uuid := public.dados_bancarios_exige_acesso(p_corretor);
    v_tenant uuid := public.app_current_tenant();
BEGIN
    INSERT INTO public.auditoria_dados_bancarios (tenant_id, corretor_id, usuario_id, acao)
    VALUES (v_tenant, p_corretor, v_usuario, 'ler');
    RETURN QUERY
    SELECT b.banco, b.agencia, b.conta, b.tipo_conta, b.pix, b.titular_tipo,
           b.titular_razao_social, b.titular_cnpj, b.atualizado_em, b.atualizado_por
      FROM public.corretor_dados_bancarios b
     WHERE b.tenant_id = v_tenant AND b.corretor_id = p_corretor;
END;
$$;

CREATE FUNCTION public.dados_bancarios_gravar(
    p_corretor uuid, p_banco text, p_agencia text, p_conta text,
    p_tipo_conta public.tipo_conta, p_pix text, p_titular_tipo public.titular_tipo,
    p_titular_razao_social text, p_titular_cnpj text
) RETURNS timestamptz
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_usuario uuid := public.dados_bancarios_exige_acesso(p_corretor);
    v_tenant uuid := public.app_current_tenant();
    v_em timestamptz;
BEGIN
    -- FOR SHARE: espera/bloqueia a anonimização concorrente e relê anonimizado_em
    PERFORM 1 FROM public.corretores c
     WHERE c.tenant_id = v_tenant AND c.id = p_corretor AND c.anonimizado_em IS NULL
       FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'corretor anonimizado' USING ERRCODE = 'CR409';
    END IF;
    BEGIN
        INSERT INTO public.corretor_dados_bancarios AS b (
            corretor_id, tenant_id, banco, agencia, conta, tipo_conta, pix, titular_tipo,
            titular_razao_social, titular_cnpj, atualizado_em, atualizado_por
        ) VALUES (
            p_corretor, v_tenant, p_banco, p_agencia, p_conta, p_tipo_conta, p_pix,
            p_titular_tipo, p_titular_razao_social, p_titular_cnpj, now(), v_usuario
        )
        ON CONFLICT (corretor_id) DO UPDATE SET
            banco = EXCLUDED.banco, agencia = EXCLUDED.agencia, conta = EXCLUDED.conta,
            tipo_conta = EXCLUDED.tipo_conta, pix = EXCLUDED.pix,
            titular_tipo = EXCLUDED.titular_tipo,
            titular_razao_social = EXCLUDED.titular_razao_social,
            titular_cnpj = EXCLUDED.titular_cnpj,
            atualizado_em = EXCLUDED.atualizado_em, atualizado_por = EXCLUDED.atualizado_por
        RETURNING b.atualizado_em INTO v_em;
    EXCEPTION WHEN check_violation OR not_null_violation THEN
        -- sem eco: a mensagem não traz os valores
        RAISE EXCEPTION 'dados bancários inválidos' USING ERRCODE = 'CR422';
    END;
    INSERT INTO public.auditoria_dados_bancarios (tenant_id, corretor_id, usuario_id, acao)
    VALUES (v_tenant, p_corretor, v_usuario, 'gravar');
    RETURN v_em;
END;
$$;

-- Trava o corretor (FOR SHARE) antes de aceitar a interação: não corre com a anonimização.
CREATE FUNCTION public.interacoes_antes_inserir() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_anonimizado timestamptz;
BEGIN
    -- Só consulta/trava corretor visível à sessão (mesma regra de VE_CORRETOR); senão não
    -- revela estado: inexistente, outro tenant ou outra carteira a RLS/FK recusam depois.
    IF NEW.tenant_id IS DISTINCT FROM public.app_current_tenant() THEN
        RETURN NEW;
    END IF;
    SELECT c.anonimizado_em INTO v_anonimizado FROM public.corretores c
     WHERE c.tenant_id = NEW.tenant_id AND c.id = NEW.corretor_id
       AND (public.app_current_papel() IN ('gestor', 'administrativo')
            OR (public.app_current_papel() = 'comercial'
                AND c.responsavel_id = public.app_current_usuario()))
       FOR SHARE;
    IF FOUND AND v_anonimizado IS NOT NULL THEN
        RAISE EXCEPTION 'corretor anonimizado' USING ERRCODE = 'CR409';
    END IF;
    RETURN NEW;
END;
$$;

-- Retenção (LGPD): 5 anos após o fim da parceria; 2 anos se perdido. Só crm_owner executa.
-- Trava os vencidos (ORDER BY id FOR UPDATE) primeiro; cada comando seguinte vê o gravado.
CREATE FUNCTION public.corretores_anonimizar_vencidos() RETURNS integer
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_ids uuid[];
BEGIN
    SELECT coalesce(array_agg(c.id), '{}') INTO v_ids FROM (
        SELECT c.id FROM public.corretores c
         WHERE c.anonimizado_em IS NULL
           AND c.etapa IN ('encerrado', 'perdido')
           AND c.fim_parceria_em <= current_date - CASE WHEN c.etapa = 'perdido'
                   THEN interval '2 years' ELSE interval '5 years' END
         ORDER BY c.id  -- ordem determinística: sem ciclo de deadlock entre execuções
           FOR UPDATE
    ) c;
    WITH bancarios AS (
        DELETE FROM public.corretor_dados_bancarios b
         WHERE b.corretor_id = ANY (v_ids)
        RETURNING b.tenant_id, b.corretor_id
    )
    INSERT INTO public.auditoria_dados_bancarios (tenant_id, corretor_id, usuario_id, acao)
    SELECT tenant_id, corretor_id, NULL, 'anonimizar' FROM bancarios;
    UPDATE public.interacoes_corretor i SET resumo = NULL WHERE i.corretor_id = ANY (v_ids);
    UPDATE public.corretores c
       SET nome = 'Corretor anonimizado', nome_fantasia = NULL, documento = NULL,
           susep = NULL, nascimento = NULL, email = NULL, telefone = NULL,
           whatsapp = NULL, cep = NULL, logradouro = NULL, numero = NULL,
           complemento = NULL, bairro = NULL, cidade = NULL, uf = NULL,
           anonimizado_em = now()
     WHERE c.id = ANY (v_ids);
    RETURN cardinality(v_ids);
END;
$$;
"""

# 0002 lia o GUC app.usuario (forjável por crm_app); passa a usar a sessão validada.
AUTH_EXIGE_GESTOR = """
CREATE OR REPLACE FUNCTION public.auth_exige_gestor() RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
BEGIN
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
"""

# Cópia exata da 0002, para o downgrade.
AUTH_EXIGE_GESTOR_0002 = """
CREATE OR REPLACE FUNCTION public.auth_exige_gestor() RETURNS uuid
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
"""

FUNCOES_APP = (
    "app_current_usuario()",
    "app_current_papel()",
    "dados_bancarios_ler(uuid)",
    "dados_bancarios_gravar(uuid, text, text, text, public.tipo_conta, text, "
    "public.titular_tipo, text, text)",
)
FUNCOES_INTERNAS = (
    "corretores_anonimizar_vencidos()",
    "dados_bancarios_exige_acesso(uuid)",
    "corretores_antes_gravar()",
)
# Usadas em CHECK (imutáveis, sem dados): ficam executáveis por todos.
FUNCOES_VALIDACAO = ("cpf_valido(text)", "cnpj_valido(text)")

# Expressões das políticas: initplan, avaliadas uma vez por consulta.
TENANT = "tenant_id = (SELECT app_current_tenant())"
VE_CORRETOR = (
    f"{TENANT} AND ((SELECT app_current_papel()) IN ('gestor', 'administrativo')"
    " OR ((SELECT app_current_papel()) = 'comercial'"
    " AND responsavel_id = (SELECT app_current_usuario())))"
)
COLUNAS_CADASTRO = (
    "tipo, nome, nome_fantasia, documento, susep, nascimento, email, telefone, whatsapp, "
    "cep, logradouro, numero, complemento, bairro, cidade, uf, etapa, responsavel_id"
)


def upgrade() -> None:
    op.execute("CREATE TYPE tipo_pessoa AS ENUM ('pf', 'pj')")
    op.execute(
        "CREATE TYPE etapa_corretor AS ENUM ('prospecto', 'em_contato', 'negociando', 'ativo',"
        " 'inativo', 'encerrado', 'perdido')"
    )
    op.execute("CREATE TYPE tipo_conta AS ENUM ('corrente', 'poupanca', 'pagamento')")
    op.execute("CREATE TYPE titular_tipo AS ENUM ('corretor', 'corretora')")
    op.execute(
        "CREATE TYPE tipo_interacao AS ENUM ('ligacao', 'whatsapp', 'email', 'reuniao',"
        " 'visita', 'outro')"
    )
    op.execute(FUNCOES_BASE)
    op.execute(
        """
        CREATE TABLE corretores (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES inquilinos (id),
            tipo tipo_pessoa NOT NULL,
            nome text NOT NULL CHECK (btrim(nome) <> ''),
            nome_fantasia text
                CHECK ((tipo = 'pj' OR nome_fantasia IS NULL) AND btrim(nome_fantasia) <> ''),
            documento text,
            susep text CHECK (btrim(susep) <> ''),
            nascimento date CHECK (tipo = 'pf' OR nascimento IS NULL),
            email text CHECK (email = lower(btrim(email)) AND email LIKE '%_@_%'),
            telefone text,
            whatsapp text,
            cep text,
            logradouro text,
            numero text,
            complemento text,
            bairro text,
            cidade text,
            uf text CHECK (uf ~ '^[A-Z]{2}$'),
            etapa etapa_corretor NOT NULL DEFAULT 'prospecto',
            responsavel_id uuid NOT NULL,
            fim_parceria_em date,
            anonimizado_em timestamptz,
            criado_em timestamptz NOT NULL DEFAULT now(),
            atualizado_em timestamptz NOT NULL DEFAULT now(),
            UNIQUE (tenant_id, id),
            UNIQUE (tenant_id, documento),
            FOREIGN KEY (tenant_id, responsavel_id) REFERENCES usuarios (tenant_id, id),
            CONSTRAINT corretores_documento CHECK (
                CASE WHEN documento IS NULL THEN anonimizado_em IS NOT NULL
                     WHEN tipo = 'pf' THEN cpf_valido(documento)
                     ELSE cnpj_valido(documento) END
            ),
            CONSTRAINT corretores_ativo_susep
                CHECK (etapa <> 'ativo' OR susep IS NOT NULL OR anonimizado_em IS NOT NULL)
        )
        """
    )
    op.execute("CREATE INDEX corretores_responsavel ON corretores (tenant_id, responsavel_id)")
    op.execute(
        """
        CREATE TABLE corretor_dados_bancarios (
            corretor_id uuid PRIMARY KEY,
            tenant_id uuid NOT NULL,
            banco text CHECK (banco ~ '^\\d{3}$'),
            agencia text CHECK (btrim(agencia) <> ''),
            conta text CHECK (btrim(conta) <> ''),
            tipo_conta tipo_conta,
            pix text CHECK (btrim(pix) <> ''),
            titular_tipo titular_tipo NOT NULL,
            titular_razao_social text,
            titular_cnpj text,
            atualizado_em timestamptz NOT NULL DEFAULT now(),
            atualizado_por uuid NOT NULL,
            FOREIGN KEY (tenant_id, corretor_id) REFERENCES corretores (tenant_id, id),
            FOREIGN KEY (tenant_id, atualizado_por) REFERENCES usuarios (tenant_id, id),
            -- conta: os 4 campos juntos ou nenhum; e conta completa ou Pix
            CONSTRAINT dados_bancarios_conta_ou_pix CHECK (
                num_nonnulls(banco, agencia, conta, tipo_conta) IN (0, 4)
                AND (banco IS NOT NULL OR pix IS NOT NULL)
            ),
            CONSTRAINT dados_bancarios_titular CHECK (
                CASE titular_tipo
                    WHEN 'corretora' THEN titular_razao_social IS NOT NULL
                                          AND btrim(titular_razao_social) <> ''
                                          AND cnpj_valido(titular_cnpj)
                    ELSE titular_razao_social IS NULL AND titular_cnpj IS NULL END
            )
        )
        """
    )
    op.execute(
        """
        CREATE TABLE interacoes_corretor (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            tenant_id uuid NOT NULL,
            corretor_id uuid NOT NULL,
            autor_id uuid NOT NULL DEFAULT app_current_usuario(),
            tipo tipo_interacao NOT NULL,
            em timestamptz NOT NULL DEFAULT now(),
            resumo text CHECK (char_length(resumo) <= 2000),
            FOREIGN KEY (tenant_id, corretor_id) REFERENCES corretores (tenant_id, id),
            FOREIGN KEY (tenant_id, autor_id) REFERENCES usuarios (tenant_id, id)
        )
        """
    )
    op.execute("CREATE INDEX interacoes_corretor_em ON interacoes_corretor (corretor_id, em DESC)")
    # usuario_id nulo só para a rotina de anonimização (não há usuário).
    op.execute(
        """
        CREATE TABLE auditoria_dados_bancarios (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            tenant_id uuid NOT NULL,
            corretor_id uuid NOT NULL,
            usuario_id uuid,
            acao text NOT NULL CHECK (acao IN ('ler', 'gravar', 'anonimizar')),
            em timestamptz NOT NULL DEFAULT now(),
            FOREIGN KEY (tenant_id, corretor_id) REFERENCES corretores (tenant_id, id),
            FOREIGN KEY (tenant_id, usuario_id) REFERENCES usuarios (tenant_id, id),
            CHECK (usuario_id IS NOT NULL OR acao = 'anonimizar')
        )
        """
    )
    op.execute(
        "CREATE INDEX auditoria_dados_bancarios_corretor"
        " ON auditoria_dados_bancarios (tenant_id, corretor_id, em DESC)"
    )

    op.execute(FUNCOES)
    op.execute(AUTH_EXIGE_GESTOR)
    op.execute(
        "CREATE TRIGGER corretores_antes_gravar BEFORE INSERT OR UPDATE ON corretores"
        " FOR EACH ROW EXECUTE FUNCTION corretores_antes_gravar()"
    )
    op.execute(
        "CREATE TRIGGER interacoes_antes_inserir BEFORE INSERT ON interacoes_corretor"
        " FOR EACH ROW EXECUTE FUNCTION interacoes_antes_inserir()"
    )

    for tabela in TABELAS:
        op.execute(f"ALTER TABLE {tabela} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {tabela} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {tabela}_funcoes ON {tabela} TO crm_owner "
            "USING (true) WITH CHECK (true)"
        )
        op.execute(f"REVOKE ALL ON {tabela} FROM crm_app")

    op.execute(f"CREATE POLICY corretores_ver ON corretores FOR SELECT USING ({VE_CORRETOR})")
    op.execute(
        f"CREATE POLICY corretores_inserir ON corretores FOR INSERT WITH CHECK ({TENANT} AND ("
        "(SELECT app_current_papel()) IN ('gestor', 'administrativo')"
        " OR ((SELECT app_current_papel()) = 'comercial'"
        " AND responsavel_id = (SELECT app_current_usuario()))))"
    )
    op.execute(
        f"CREATE POLICY corretores_alterar ON corretores FOR UPDATE"
        f" USING ({VE_CORRETOR}) WITH CHECK ({VE_CORRETOR})"
    )
    visivel = (
        "EXISTS (SELECT 1 FROM corretores c"
        " WHERE c.tenant_id = interacoes_corretor.tenant_id"
        " AND c.id = interacoes_corretor.corretor_id{extra})"
    )
    op.execute(
        "CREATE POLICY interacoes_ver ON interacoes_corretor FOR SELECT"
        f" USING ({TENANT} AND {visivel.format(extra='')})"
    )
    op.execute(
        "CREATE POLICY interacoes_inserir ON interacoes_corretor FOR INSERT WITH CHECK ("
        f"{TENANT} AND autor_id = (SELECT app_current_usuario())"
        f" AND {visivel.format(extra=' AND c.anonimizado_em IS NULL')})"
    )
    # fim_parceria_em, anonimizado_em, datas e ids ficam fora dos grants: só trigger/rotina.
    op.execute("GRANT SELECT ON corretores TO crm_app")
    op.execute(f"GRANT UPDATE ({COLUNAS_CADASTRO}) ON corretores TO crm_app")
    op.execute(f"GRANT INSERT (tenant_id, {COLUNAS_CADASTRO}) ON corretores TO crm_app")
    op.execute("GRANT SELECT ON interacoes_corretor TO crm_app")
    op.execute(
        "GRANT INSERT (tenant_id, corretor_id, autor_id, tipo, em, resumo)"
        " ON interacoes_corretor TO crm_app"
    )
    # identity: o INSERT não precisa de USAGE; sem isso crm_app não lê last_value (volume)
    op.execute(
        "REVOKE ALL ON SEQUENCE auditoria_dados_bancarios_id_seq, interacoes_corretor_id_seq"
        " FROM crm_app"
    )

    for assinatura in (*FUNCOES_APP, *FUNCOES_INTERNAS):
        op.execute(f"REVOKE EXECUTE ON FUNCTION public.{assinatura} FROM PUBLIC")
    for assinatura in FUNCOES_APP:
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{assinatura} TO crm_app")


def downgrade() -> None:
    op.execute(AUTH_EXIGE_GESTOR_0002)
    op.execute(
        "DROP TABLE auditoria_dados_bancarios, interacoes_corretor,"
        " corretor_dados_bancarios, corretores"
    )
    for assinatura in (
        "corretores_anonimizar_vencidos()",
        "dados_bancarios_gravar(uuid, text, text, text, public.tipo_conta, text, "
        "public.titular_tipo, text, text)",
        "dados_bancarios_ler(uuid)",
        "dados_bancarios_exige_acesso(uuid)",
        "corretores_antes_gravar()",
        "interacoes_antes_inserir()",
        *FUNCOES_VALIDACAO,
        "app_current_papel()",
        "app_current_usuario()",
    ):
        op.execute(f"DROP FUNCTION public.{assinatura}")
    op.execute("DROP TYPE tipo_interacao, titular_tipo, tipo_conta, etapa_corretor, tipo_pessoa")
