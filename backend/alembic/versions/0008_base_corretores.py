"""base de corretores digital: seguradoras, vínculos, aliases, contatos, fila de revisão,
inativação, procedência por campo e leitura ampla de corretores

Revision ID: 0008
Revises: 0009
Create Date: 2026-12-01

Spec 011. Mesmo padrão da 0003/0004: identidade só por app_current_usuario()/app_current_papel(),
FORCE RLS com política extra TO crm_owner (importador/CLI e funções), grants por coluna.

Q21: corretores_ver passa a TENANT AND papel interno (gestor, administrativo, comercial);
interações seguem (a política delas lê corretores). Dados bancários inalterados (funções da 0003).
Produção (spec 007) continua por carteira: as políticas da 0004 ganham o filtro explícito de
responsável, que antes vinha de corretores_ver.
Q22: UPDATE em corretores/vínculos com USING amplo e WITH CHECK restrito: fora da carteira o
comercial recebe 42501 (403) em vez de 0 linhas silenciosas. Contato/interação: qualquer interno.
fila_revisao, aliases_seguradora e solicitacoes_inativacao: decisão só do gestor (o pedido de
inativação também, por ora: só a revisão o cria). Vínculo csv/portal decidido na revisão:
revisao_gravar_vinculo (SECURITY DEFINER, só gestor, só na transação da decisão).
Escrita de fila_revisao, aliases e procedencia_campos (INSERT): só crm_owner.
Q25: seguradoras é o catálogo global da 0007 (portal, PK codigo): a 0008 só acrescenta colunas e
as 13 da planilha; vínculos e aliases referenciam seguradoras (codigo). RLS/grants do catálogo
ficam como a 0007 definiu (sem RLS), exceto o SELECT de crm_app: só nas colunas do portal; as 4
da 0008 são lidas só por crm_owner (relatórios/CLI), nunca pelo papel corretor (decisão do Enzo).
"""

import os
from collections.abc import Sequence

from sqlalchemy import text

from alembic import op

revision: str = "0008"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Ordem de criação; o downgrade derruba na ordem inversa.
TABELAS = (
    "vinculos_seguradora",
    "aliases_seguradora",
    "contatos_corretor",
    "fila_revisao",
    "solicitacoes_inativacao",
    "procedencia_campos",
)

SEGURADORAS = (
    "Bradesco", "Suhai", "Ezze", "Excelsior", "Justos", "Mapfre", "Pottencial",
    "Darwin", "Sompo", "Youse", "Zurich", "Axa", "MetLife",
)  # fmt: skip
# codigo = nome.lower(); 'bradesco' já vem da 0007 (o downgrade não apaga linha do portal)
SEED_0007 = ("bradesco",)
NOSSOS_CODIGOS = tuple(n.lower() for n in SEGURADORAS if n.lower() not in SEED_0007)
COLUNAS_SEGURADORAS = """
    ADD COLUMN tem_exportacao boolean NOT NULL DEFAULT false,
    ADD COLUMN tem_api boolean NOT NULL DEFAULT false,
    ADD COLUMN url_portal text,
    ADD COLUMN ordem smallint UNIQUE
"""
# nome existente nunca é vazio (CHECK da 0007): só a ordem da planilha é gravada
SEED_SEGURADORAS = (
    "INSERT INTO seguradoras (codigo, nome, ordem) VALUES "
    + ", ".join(f"('{n.lower()}', '{n}', {i})" for i, n in enumerate(SEGURADORAS, 1))
    + " ON CONFLICT (codigo) DO UPDATE SET ordem = EXCLUDED.ordem"
)
# Única FK para seguradoras fora das tabelas da 0008 (que o downgrade derruba).
EM_USO_SQL = "SELECT EXISTS (SELECT 1 FROM importacoes_producao WHERE seguradora IN ({nossos}))"

TIPOS_REVISAO = (
    "sem_cnpj", "cnpj_invalido", "duplicado", "match_nome", "contato_sem_corretor",
    "divergencia_receita", "inativar_receita", "divergencia_susep", "susep_faltando",
    "divergencia_status", "atribuir_responsavel", "divergencia_planilha", "sumiu_da_planilha",
)  # fmt: skip

STATUS_VINCULO = (
    "cadastrado", "filial", "em_processo", "outra_assessoria", "nao_tem_interesse",
    "sem_cadastro", "nao_aprovado", "produtor", "nao_verificado",
)  # fmt: skip

TIPOS = {
    "origem_cadastro": ("planilha", "sistema", "forms"),
    "status_vinculo": STATUS_VINCULO,
    "fonte_vinculo": ("planilha", "csv", "portal", "manual"),
    "status_alias": ("auto", "pendente", "aprovado", "rejeitado"),
    "tipo_revisao": TIPOS_REVISAO,
}

COLUNAS_CORRETORES = """
    ADD COLUMN grupo_economico text,
    ADD COLUMN multicalculo text,
    ADD COLUMN ultima_visita date,
    ADD COLUMN intervalo_visita_dias integer CHECK (intervalo_visita_dias > 0),
    ADD COLUMN origem origem_cadastro NOT NULL DEFAULT 'sistema',
    ADD COLUMN razao_social_receita text,
    ADD COLUMN nome_fantasia_receita text,
    ADD COLUMN municipio_receita text,
    ADD COLUMN bairro_receita text,
    ADD COLUMN uf_receita text,
    ADD COLUMN situacao_receita text,
    ADD COLUMN receita_consultada_em timestamptz,
    ADD COLUMN susep_situacao text,
    ADD COLUMN susep_consultada_em timestamptz,
    ADD COLUMN documento_hash text
"""
# Editáveis pelo app; origem, *_receita e susep_* só pelo importador/enriquecimento (crm_owner).
# documento_hash: sha256 do CNPJ (só PJ), gravado pela anonimização para a planilha não recriar
# o corretor apagado.
COLUNAS_CADASTRO_NOVAS = "grupo_economico, multicalculo, ultima_visita, intervalo_visita_dias"

CRIAR_TABELAS = (
    """
    CREATE TABLE vinculos_seguradora (
        tenant_id uuid NOT NULL,
        corretor_id uuid NOT NULL,
        seguradora text NOT NULL REFERENCES seguradoras (codigo),
        status_planilha status_vinculo NOT NULL DEFAULT 'nao_verificado',
        status_verificado status_vinculo,
        codigo_na_seguradora text CHECK (btrim(codigo_na_seguradora) <> ''),
        fonte fonte_vinculo NOT NULL,
        verificado_em timestamptz,
        verificado_por uuid,
        PRIMARY KEY (tenant_id, corretor_id, seguradora),
        FOREIGN KEY (tenant_id, corretor_id) REFERENCES corretores (tenant_id, id),
        FOREIGN KEY (tenant_id, verificado_por) REFERENCES usuarios (tenant_id, id)
    )
    """,
    """
    CREATE TABLE aliases_seguradora (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL,
        seguradora text NOT NULL REFERENCES seguradoras (codigo),
        codigo text NOT NULL CHECK (btrim(codigo) <> ''),
        nome_na_seguradora text,
        corretor_id uuid,
        confianca numeric(5, 2) CHECK (confianca BETWEEN 0 AND 100),
        status_revisao status_alias NOT NULL DEFAULT 'pendente',
        UNIQUE (tenant_id, seguradora, codigo),
        FOREIGN KEY (tenant_id, corretor_id) REFERENCES corretores (tenant_id, id),
        CHECK (status_revisao <> 'aprovado' OR corretor_id IS NOT NULL)
    )
    """,
    """
    CREATE TABLE contatos_corretor (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL,
        corretor_id uuid NOT NULL,
        nome text CHECK (btrim(nome) <> ''),
        telefone text CHECK (btrim(telefone) <> ''),
        email text CHECK (btrim(email) <> ''),
        cargo text,
        principal boolean NOT NULL DEFAULT false,
        criado_em timestamptz NOT NULL DEFAULT now(),
        FOREIGN KEY (tenant_id, corretor_id) REFERENCES corretores (tenant_id, id),
        CHECK (num_nonnulls(nome, telefone, email) > 0)
    )
    """,
    "CREATE INDEX contatos_corretor_corretor ON contatos_corretor (tenant_id, corretor_id)",
    """
    CREATE TABLE fila_revisao (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        tenant_id uuid NOT NULL REFERENCES inquilinos (id),
        tipo tipo_revisao NOT NULL,
        corretor_id uuid,
        payload jsonb NOT NULL DEFAULT '{}',
        decisao text CHECK (btrim(decisao) <> ''),
        resolvido_por uuid,
        resolvido_em timestamptz,
        criado_em timestamptz NOT NULL DEFAULT now(),
        FOREIGN KEY (tenant_id, corretor_id) REFERENCES corretores (tenant_id, id),
        FOREIGN KEY (tenant_id, resolvido_por) REFERENCES usuarios (tenant_id, id),
        CHECK (num_nonnulls(decisao, resolvido_por, resolvido_em) IN (0, 3))
    )
    """,
    """
    CREATE TABLE solicitacoes_inativacao (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL,
        corretor_id uuid NOT NULL,
        motivo text NOT NULL CHECK (btrim(motivo) <> ''),
        seguradoras text[] NOT NULL DEFAULT '{}',
        data_pedido date NOT NULL DEFAULT current_date,
        status text NOT NULL DEFAULT 'pendente'
            CHECK (status IN ('pendente', 'aprovada', 'rejeitada')),
        criado_por uuid NOT NULL,
        FOREIGN KEY (tenant_id, corretor_id) REFERENCES corretores (tenant_id, id),
        FOREIGN KEY (tenant_id, criado_por) REFERENCES usuarios (tenant_id, id)
    )
    """,
    """
    CREATE TABLE procedencia_campos (
        tenant_id uuid NOT NULL,
        corretor_id uuid NOT NULL,
        campo text NOT NULL CHECK (btrim(campo) <> ''),
        valor_hash text NOT NULL,
        fonte text NOT NULL,
        gravado_em timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (tenant_id, corretor_id, campo),
        FOREIGN KEY (tenant_id, corretor_id) REFERENCES corretores (tenant_id, id)
    )
    """,
)

# 0003 com {visivel}: a 0008 troca a regra de visibilidade (Q21); downgrade volta à carteira.
INTERACOES_ANTES_INSERIR = """
-- Trava o corretor (FOR SHARE) antes de aceitar a interação: não corre com a anonimização.
CREATE OR REPLACE FUNCTION public.interacoes_antes_inserir() RETURNS trigger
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
       AND {visivel}
       FOR SHARE;
    IF FOUND AND v_anonimizado IS NOT NULL THEN
        RAISE EXCEPTION 'corretor anonimizado' USING ERRCODE = 'CR409';
    END IF;
    RETURN NEW;
END;
$$;
"""
VISIVEL_0003 = """(public.app_current_papel() IN ('gestor', 'administrativo')
            OR (public.app_current_papel() = 'comercial'
                AND c.responsavel_id = public.app_current_usuario()))"""
VISIVEL_0008 = "public.app_current_papel() IN ('gestor', 'administrativo', 'comercial')"

# 0003 com {apagar} e {colunas}: a 0008 cobre os dados pessoais das tabelas/colunas novas.
ANONIMIZAR = """
-- Retenção (LGPD): 5 anos após o fim da parceria; 2 anos se perdido. Só crm_owner executa.
-- Trava os vencidos (ORDER BY id FOR UPDATE) primeiro; cada comando seguinte vê o gravado.
CREATE OR REPLACE FUNCTION public.corretores_anonimizar_vencidos() RETURNS integer
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_ids uuid[];
BEGIN
    SELECT coalesce(array_agg(c.id), '{{}}') INTO v_ids FROM (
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
    UPDATE public.interacoes_corretor i SET resumo = NULL WHERE i.corretor_id = ANY (v_ids);{apagar}
    UPDATE public.corretores c
       SET nome = 'Corretor anonimizado', nome_fantasia = NULL, documento = NULL,
           susep = NULL, nascimento = NULL, email = NULL, telefone = NULL,
           whatsapp = NULL, cep = NULL, logradouro = NULL, numero = NULL,
           complemento = NULL, bairro = NULL, cidade = NULL, uf = NULL,{colunas}
           anonimizado_em = now()
     WHERE c.id = ANY (v_ids);
    RETURN cardinality(v_ids);
END;
$$;
"""
ANONIMIZAR_APAGAR_0008 = """
    -- spec 011: contatos (terceiros), hashes de valores pessoais e nomes vindos das fontes
    DELETE FROM public.contatos_corretor k WHERE k.corretor_id = ANY (v_ids);
    DELETE FROM public.procedencia_campos p WHERE p.corretor_id = ANY (v_ids);
    UPDATE public.aliases_seguradora a SET nome_na_seguradora = NULL
     WHERE a.corretor_id = ANY (v_ids);
    UPDATE public.fila_revisao f SET payload = '{}' WHERE f.corretor_id = ANY (v_ids);"""
ANONIMIZAR_COLUNAS_0008 = """
           -- só PJ: CNPJ é registro público; hash de CPF (dado pessoal) seria recuperável
           documento_hash = CASE WHEN tipo = 'pj'
                                 THEN encode(sha256(convert_to(documento, 'UTF8')), 'hex') END,
           grupo_economico = NULL, razao_social_receita = NULL, nome_fantasia_receita = NULL,
           municipio_receita = NULL, bairro_receita = NULL, uf_receita = NULL,"""

# Expressões das políticas: initplan, avaliadas uma vez por consulta.
TENANT = "tenant_id = (SELECT app_current_tenant())"
PAPEL = "(SELECT app_current_papel())"
USUARIO = "(SELECT app_current_usuario())"
GESTAO = f"{PAPEL} IN ('gestor', 'administrativo')"
INTERNOS = f"{PAPEL} IN ('gestor', 'administrativo', 'comercial')"
SO_GESTOR = f"{TENANT} AND {PAPEL} = 'gestor'"
LEITURA = f"{TENANT} AND {INTERNOS}"
DA_CARTEIRA = f"({GESTAO} OR ({PAPEL} = 'comercial' AND responsavel_id = {USUARIO}))"
# Cópia exata da 0003 (VE_CORRETOR), para o downgrade.
VE_CORRETOR_0003 = (
    f"{TENANT} AND ((SELECT app_current_papel()) IN ('gestor', 'administrativo')"
    " OR ((SELECT app_current_papel()) = 'comercial'"
    " AND responsavel_id = (SELECT app_current_usuario())))"
)


def corretor_aberto(tabela: str, extra: str = "") -> str:
    """Corretor da linha visível (corretores_ver) e não anonimizado."""
    return (
        "EXISTS (SELECT 1 FROM corretores c"
        f" WHERE c.tenant_id = {tabela}.tenant_id AND c.id = {tabela}.corretor_id"
        f" AND c.anonimizado_em IS NULL{extra})"
    )


def edita_corretor(tabela: str) -> str:
    """Q22: gestão em qualquer corretor; comercial só nos seus."""
    carteira = f" AND ({GESTAO} OR ({PAPEL} = 'comercial' AND c.responsavel_id = {USUARIO}))"
    return f"{TENANT} AND {corretor_aberto(tabela, carteira)}"


def ve_producao(tabela: str, carteira: str) -> str:
    """ve_linha_de_corretor da 0004; carteira="" reproduz a 0004 exatamente."""
    ativo = (
        "EXISTS (SELECT 1 FROM importacoes_producao_ativas i"
        f" WHERE i.tenant_id = {tabela}.tenant_id AND i.id = {tabela}.importacao_id)"
    )
    return (
        f"{TENANT} AND ({GESTAO} OR ((SELECT app_current_papel()) = 'comercial'"
        f" AND corretor_id IS NOT NULL AND {ativo}"
        " AND EXISTS (SELECT 1 FROM corretores c"
        f" WHERE c.tenant_id = {tabela}.tenant_id AND c.id = {tabela}.corretor_id{carteira})))"
    )


PRODUCAO_CARTEIRA = " AND c.responsavel_id = (SELECT app_current_usuario())"
TABELAS_PRODUCAO = ("producao_corretor", "premio_aceito_corretor")

# procedência: o app só grava vínculo manual; planilha/csv/portal e status_planilha são do
# importador (crm_owner)
VINCULO_GRAVA = (
    f"{edita_corretor('vinculos_seguradora')} AND fonte = 'manual'"
    f" AND (verificado_por IS NULL OR verificado_por = {USUARIO})"
)
CONTATO_GRAVA = f"{LEITURA} AND {corretor_aberto('contatos_corretor')}"

POLITICAS = (
    *(f"CREATE POLICY {t}_ver ON {t} FOR SELECT USING ({LEITURA})" for t in TABELAS),
    f"CREATE POLICY vinculos_seguradora_inserir ON vinculos_seguradora FOR INSERT"
    f" WITH CHECK ({VINCULO_GRAVA})",
    f"CREATE POLICY vinculos_seguradora_alterar ON vinculos_seguradora FOR UPDATE"
    f" USING ({LEITURA}) WITH CHECK ({VINCULO_GRAVA})",
    f"CREATE POLICY contatos_corretor_inserir ON contatos_corretor FOR INSERT"
    f" WITH CHECK ({CONTATO_GRAVA})",
    f"CREATE POLICY contatos_corretor_alterar ON contatos_corretor FOR UPDATE"
    f" USING ({LEITURA}) WITH CHECK ({CONTATO_GRAVA})",
    f"CREATE POLICY fila_revisao_decidir ON fila_revisao FOR UPDATE"
    # decisão é final: item resolvido sai do alcance do UPDATE
    f" USING ({LEITURA} AND resolvido_em IS NULL)"
    f" WITH CHECK ({SO_GESTOR} AND resolvido_por = {USUARIO})",
    f"CREATE POLICY aliases_seguradora_aprovar ON aliases_seguradora FOR UPDATE"
    f" USING ({LEITURA}) WITH CHECK ({SO_GESTOR})",
    f"CREATE POLICY solicitacoes_inativacao_aprovar ON solicitacoes_inativacao FOR UPDATE"
    f" USING ({LEITURA}) WITH CHECK ({SO_GESTOR})",
    # revisão (inativar_receita): o gestor pede em nome próprio; status fica no default pendente
    f"CREATE POLICY solicitacoes_inativacao_pedir ON solicitacoes_inativacao FOR INSERT"
    f" WITH CHECK ({SO_GESTOR} AND criado_por = {USUARIO}"
    f" AND {corretor_aberto('solicitacoes_inativacao')})",
)

GRANTS = (
    *(f"GRANT SELECT ON {t} TO crm_app" for t in TABELAS),
    "GRANT INSERT (tenant_id, corretor_id, seguradora, status_verificado,"
    " codigo_na_seguradora, fonte, verificado_em, verificado_por) ON vinculos_seguradora"
    " TO crm_app",
    "GRANT UPDATE (status_verificado, codigo_na_seguradora, fonte, verificado_em,"
    " verificado_por) ON vinculos_seguradora TO crm_app",
    "GRANT INSERT (tenant_id, corretor_id, nome, telefone, email, cargo, principal)"
    " ON contatos_corretor TO crm_app",
    "GRANT UPDATE (nome, telefone, email, cargo, principal) ON contatos_corretor TO crm_app",
    "GRANT UPDATE (decisao, resolvido_por, resolvido_em) ON fila_revisao TO crm_app",
    "GRANT UPDATE (corretor_id, status_revisao) ON aliases_seguradora TO crm_app",
    "GRANT UPDATE (status) ON solicitacoes_inativacao TO crm_app",
    "GRANT INSERT (tenant_id, corretor_id, motivo, criado_por) ON solicitacoes_inativacao"
    " TO crm_app",
    f"GRANT INSERT ({COLUNAS_CADASTRO_NOVAS}), UPDATE ({COLUNAS_CADASTRO_NOVAS})"
    " ON corretores TO crm_app",
    # identity: o INSERT não precisa de USAGE; sem isso crm_app não lê last_value (volume)
    "REVOKE ALL ON SEQUENCE fila_revisao_id_seq FROM crm_app",
)


# Efeito de decisão da revisão que crm_app não grava (vínculo com fonte csv/portal): só gestor e
# só dentro da transação em que ele acabou de resolver o item (revisao.py).
ASSINATURA_REVISAO_VINCULO = (
    "public.revisao_gravar_vinculo(bigint, uuid, text, public.status_vinculo, text,"
    " public.fonte_vinculo, boolean)"
)
REVISAO_GRAVAR_VINCULO = f"""
CREATE FUNCTION public.revisao_gravar_vinculo(
    p_fila bigint, p_corretor uuid, p_seguradora text, p_status public.status_vinculo,
    p_codigo text, p_fonte public.fonte_vinculo, p_sobrescrever_manual boolean
) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
BEGIN
    IF v_usuario IS NULL OR public.app_current_papel() IS DISTINCT FROM 'gestor' THEN
        RAISE EXCEPTION 'sem permissão' USING ERRCODE = '42501';
    END IF;
    -- só o item resolvido nesta transação, e só a seguradora (e o corretor, no status) dele
    PERFORM 1 FROM public.fila_revisao f
      JOIN public.seguradoras s ON s.nome = f.payload->>'seguradora'
     WHERE f.tenant_id = v_tenant AND f.id = p_fila
       AND f.tipo IN ('match_nome', 'divergencia_status')
       AND f.resolvido_por = v_usuario AND f.resolvido_em = now()
       AND s.codigo = p_seguradora
       AND (f.tipo = 'match_nome' OR f.corretor_id = p_corretor);
    IF NOT FOUND THEN
        RAISE EXCEPTION 'sem decisão nesta transação' USING ERRCODE = '42501';
    END IF;
    PERFORM 1 FROM public.corretores c
     WHERE c.tenant_id = v_tenant AND c.id = p_corretor AND c.anonimizado_em IS NULL
       FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'corretor indisponível' USING ERRCODE = 'CR409';
    END IF;
    IF NOT p_sobrescrever_manual THEN
        -- vínculo manual mantém status e fonte; só ganha o código se não tinha
        UPDATE public.vinculos_seguradora v
           SET codigo_na_seguradora = coalesce(v.codigo_na_seguradora, p_codigo)
         WHERE v.tenant_id = v_tenant AND v.corretor_id = p_corretor
           AND v.seguradora = p_seguradora AND v.fonte = 'manual';
        IF FOUND THEN
            RETURN;
        END IF;
    END IF;
    INSERT INTO public.vinculos_seguradora (tenant_id, corretor_id, seguradora,
           status_verificado, codigo_na_seguradora, fonte, verificado_em, verificado_por)
    VALUES (v_tenant, p_corretor, p_seguradora, p_status, p_codigo, p_fonte, now(), v_usuario)
    ON CONFLICT (tenant_id, corretor_id, seguradora) DO UPDATE
       SET status_verificado = EXCLUDED.status_verificado,
           codigo_na_seguradora = coalesce(EXCLUDED.codigo_na_seguradora,
                                           vinculos_seguradora.codigo_na_seguradora),
           fonte = EXCLUDED.fonte, verificado_em = EXCLUDED.verificado_em,
           verificado_por = EXCLUDED.verificado_por;
END;
$$;
REVOKE ALL ON FUNCTION {ASSINATURA_REVISAO_VINCULO} FROM PUBLIC;
GRANT EXECUTE ON FUNCTION {ASSINATURA_REVISAO_VINCULO} TO crm_app;
"""


# Usuários de sistema ("A distribuir", "Importação planilha"): sem login, nunca. Trava no banco
# vale para as funções de gestão (redefinir acesso, alterar usuário, aceitar convite) e o dono.
USUARIO_SISTEMA = """
CREATE FUNCTION public.usuarios_sistema_imutavel() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF OLD.sistema AND (NEW.senha_hash IS DISTINCT FROM OLD.senha_hash
                        OR NEW.ativo IS DISTINCT FROM OLD.ativo
                        OR NEW.papel IS DISTINCT FROM OLD.papel
                        OR NEW.email IS DISTINCT FROM OLD.email
                        OR NEW.sistema IS DISTINCT FROM OLD.sistema) THEN
        RAISE EXCEPTION 'usuário de sistema' USING ERRCODE = 'CR409';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER usuarios_sistema BEFORE UPDATE ON usuarios
    FOR EACH ROW EXECUTE FUNCTION usuarios_sistema_imutavel();
"""


def upgrade() -> None:
    for nome, valores in TIPOS.items():
        op.execute(f"CREATE TYPE {nome} AS ENUM ({', '.join(f'{v!r}' for v in valores)})")
    op.execute(f"ALTER TABLE corretores {COLUNAS_CORRETORES}")
    op.execute("ALTER TABLE usuarios ADD COLUMN sistema boolean NOT NULL DEFAULT false")
    op.execute(USUARIO_SISTEMA)
    op.execute(f"ALTER TABLE seguradoras {COLUNAS_SEGURADORAS}")
    op.execute(SEED_SEGURADORAS)
    for sql in CRIAR_TABELAS:
        op.execute(sql)

    op.execute(INTERACOES_ANTES_INSERIR.format(visivel=VISIVEL_0008))
    op.execute(ANONIMIZAR.format(apagar=ANONIMIZAR_APAGAR_0008, colunas=ANONIMIZAR_COLUNAS_0008))
    # contato: mesma trava da interação contra a anonimização concorrente
    op.execute(
        "CREATE TRIGGER contatos_antes_inserir BEFORE INSERT ON contatos_corretor"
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
    for sql in (*POLITICAS, *GRANTS):
        op.execute(sql)
    # crm_app é um só para todos os papéis: o corretor (portal) não vê as colunas da 0008
    op.execute("REVOKE SELECT ON seguradoras FROM crm_app")
    op.execute("GRANT SELECT (codigo, nome) ON seguradoras TO crm_app")
    op.execute(REVISAO_GRAVAR_VINCULO)

    op.execute(f"ALTER POLICY corretores_ver ON corretores USING ({LEITURA})")
    op.execute(
        f"ALTER POLICY corretores_alterar ON corretores"
        f" USING ({LEITURA}) WITH CHECK ({TENANT} AND {DA_CARTEIRA})"
    )
    for tabela in TABELAS_PRODUCAO:
        op.execute(
            f"ALTER POLICY {tabela}_ver ON {tabela}"
            f" USING ({ve_producao(tabela, PRODUCAO_CARTEIRA)})"
        )


def downgrade() -> None:
    bind = op.get_bind()
    # 0008a registra o que esta migração inseriu; sem o registro, vale a lista
    registro = bind.execute(text("SELECT to_regclass('_seguradoras_da_0008')")).scalar()
    nossos = (
        "SELECT codigo FROM _seguradoras_da_0008"
        if registro
        else ", ".join(map(repr, NOSSOS_CODIGOS))
    )
    # Antes de qualquer mudança: recusa sem efeito parcial (como a 0007).
    if os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1":
        com_dados = [
            t
            for t in (
                "vinculos_seguradora",
                "fila_revisao",
                "contatos_corretor",
                "procedencia_campos",
            )
            if bind.execute(text(f"SELECT EXISTS (SELECT 1 FROM {t})")).scalar_one()
        ]
        if com_dados:
            raise RuntimeError(
                "Downgrade da 0008 recusado: apagaria dados de "
                + ", ".join(com_dados)
                + " (CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para confirmar)"
            )
    if bind.execute(text(EM_USO_SQL.format(nossos=nossos))).scalar_one():
        raise RuntimeError(
            "Downgrade da 0008 recusado: há produção importada de seguradora cadastrada pela 0008"
        )
    for tabela in TABELAS_PRODUCAO:
        op.execute(f"ALTER POLICY {tabela}_ver ON {tabela} USING ({ve_producao(tabela, '')})")
    op.execute(
        f"ALTER POLICY corretores_alterar ON corretores"
        f" USING ({VE_CORRETOR_0003}) WITH CHECK ({VE_CORRETOR_0003})"
    )
    op.execute(f"ALTER POLICY corretores_ver ON corretores USING ({VE_CORRETOR_0003})")
    op.execute(ANONIMIZAR.format(apagar="", colunas=""))
    op.execute(INTERACOES_ANTES_INSERIR.format(visivel=VISIVEL_0003))
    op.execute(f"DROP FUNCTION {ASSINATURA_REVISAO_VINCULO}")
    op.execute(f"DROP TABLE {', '.join(reversed(TABELAS))}")
    op.execute("REVOKE ALL ON seguradoras FROM crm_app")  # inclui os grants por coluna
    op.execute("GRANT SELECT ON seguradoras TO crm_app")  # como a 0007
    op.execute(f"DELETE FROM seguradoras WHERE codigo IN ({nossos})")
    op.execute("DROP TABLE IF EXISTS _seguradoras_da_0008")
    for tabela, novas in (("seguradoras", COLUNAS_SEGURADORAS), ("corretores", COLUNAS_CORRETORES)):
        colunas = [linha.split()[2] for linha in novas.strip().splitlines()]
        op.execute(f"ALTER TABLE {tabela} {', '.join(f'DROP COLUMN {c}' for c in colunas)}")
    op.execute("DROP TRIGGER usuarios_sistema ON usuarios")
    op.execute("DROP FUNCTION public.usuarios_sistema_imutavel()")
    op.execute("ALTER TABLE usuarios DROP COLUMN sistema")
    op.execute(f"DROP TYPE {', '.join(reversed(TIPOS))}")
