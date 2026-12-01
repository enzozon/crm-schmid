"""portal do corretor: vínculo usuário -> corretor, termo, cotas, seguradora e funções portal_*

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-01

Spec 010. O corretor externo (papel 'corretor') não ganha ramo de RLS em nenhuma tabela/visão
interna: lê só pelas funções portal_* (SECURITY DEFINER), que exigem juntos o tenant da sessão,
o corretor da sessão (app_current_corretor) e lote ativo. A política permissiva usuarios_tenant
dá lugar a usuarios_app (TO crm_app): o corretor vê só a própria linha.

Sessão do corretor: 2 h de inatividade / 24 h absoluta, na emissão (auth_criar_sessao,
auth_aceitar_convite) e em toda validação (auth_sessao, app_current_usuario). Internos: 12 h / 7 d.

Ordem de locks (estende a da 0002): (a) advisory de gestores -> corretores (FOR SHARE ou UPDATE
da etapa) -> (b) usuarios -> (c) sessoes. A revogação na transição (gatilho em corretores) e a
revalidação do vínculo (convite, aceite, login) seguem essa ordem.

Downgrade: recusa, sem efeito, se houver usuário corretor ou lotes ativos que colidam na chave
antiga (tenant, fonte, referência); senão restaura as definições da 0002-0006 (lidas dos
próprios arquivos de migração, sem cópia).
"""

import importlib.util
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType

from sqlalchemy import text

from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LIMITE_PILOTO = 5  # D7: corretores ativos no portal sem 2FA


def _migracao(nome: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        f"_migracao_{nome}", Path(__file__).with_name(f"{nome}.py")
    )
    assert spec and spec.loader
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _funcao(sql: str, nome: str) -> str:
    """Recorta `CREATE [OR REPLACE] FUNCTION public.<nome>(...) ... $$;` de um bloco de SQL."""
    for prefixo in ("CREATE FUNCTION ", "CREATE OR REPLACE FUNCTION "):
        inicio = sql.find(f"{prefixo}public.{nome}(")
        if inicio >= 0:
            fim = sql.index("\n$$;", inicio) + len("\n$$;")
            corpo = sql[inicio + len(prefixo) : fim]
            return f"CREATE OR REPLACE FUNCTION {corpo}\n"
    raise RuntimeError(f"função {nome} não encontrada")


def _troca(sql: str, antes: str, depois: str) -> str:
    assert sql.count(antes) == 1, antes
    return sql.replace(antes, depois)


M2, M3, M4, M6 = (
    _migracao(n)
    for n in ("0002_autenticacao", "0003_carteira", "0004_producao", "0006_crm_app_sem_auth")
)

# Definições anteriores (restauradas no downgrade).
ANTERIORES = {
    "app_current_usuario": _funcao(M3.FUNCOES_BASE, "app_current_usuario"),
    "auth_sessao": _funcao(M6.AUTH_SESSAO, "auth_sessao"),
    **{
        nome: _funcao(M2.FUNCOES, nome)
        for nome in (
            "auth_criar_sessao",
            "auth_convite_preview",
            "auth_aceitar_convite",
            "auth_reemitir_convite",
            "auth_redefinir_acesso",
            "auth_alterar_usuario",
        )
    },
    "producao_publicar": _funcao(M4.FUNCOES, "producao_publicar"),
}
VINCULAR_ANTERIOR = _funcao(M4.FUNCOES, "producao_vincular")

# Remapeamento histórico (casos de borda da spec 010): linhas já de outro corretor só com
# gestor; destino com usuário externo ativo exige p_confirmar = total atual, senão recusa com ele.
PRODUCAO_VINCULAR = _troca(
    _troca(
        _troca(
            VINCULAR_ANTERIOR.replace("CREATE OR REPLACE FUNCTION", "CREATE FUNCTION"),
            "(p_chave text, p_corretor uuid, p_importacoes uuid[])",
            "(\n    p_chave text, p_corretor uuid, p_importacoes uuid[],"
            " p_confirmar integer DEFAULT NULL\n)",
        ),
        "    v_linhas integer;\nBEGIN",
        "    v_linhas integer;\n    v_previstas bigint;\n    v_historico boolean;\nBEGIN",
    ),
    "    SELECT v.corretor_id INTO v_anterior",
    """    -- serializa decisão e escrita pela chave: transferências da mesma chave não se cruzam
    PERFORM pg_advisory_xact_lock(hashtextextended(
        'producao_vincular:' || v_tenant::text || ':' || p_chave, 0));
    SELECT count(*), coalesce(bool_or(pc.corretor_id IS NOT NULL), false)
      INTO v_previstas, v_historico
      FROM public.producao_corretor pc
     WHERE pc.tenant_id = v_tenant AND pc.chave_origem = p_chave
       AND pc.importacao_id = ANY (v_importacoes)
       AND pc.corretor_id IS DISTINCT FROM p_corretor;
    IF v_historico AND public.app_current_papel() IS DISTINCT FROM 'gestor' THEN
        RAISE EXCEPTION 'remapeamento requer gestor' USING ERRCODE = '42501';
    END IF;
    -- p_confirmar = linhas que o usuário viu no 409; impacto diferente pede nova confirmação
    IF v_previstas > 0 AND p_confirmar IS DISTINCT FROM v_previstas AND EXISTS (
        SELECT 1 FROM public.usuarios u
         WHERE u.tenant_id = v_tenant AND u.corretor_id = p_corretor
           AND u.papel = 'corretor' AND u.ativo) THEN
        RAISE EXCEPTION 'confirmar_transferencia:%', v_previstas USING ERRCODE = 'CR409';
    END IF;
    SELECT v.corretor_id INTO v_anterior""",
)

# Seguradora na chave da publicação (regra 13).
PRODUCAO_PUBLICAR = _troca(
    _troca(
        ANTERIORES["producao_publicar"],
        "'producao:' || v_tenant::text || ':' || v_imp.fonte::text",
        "'producao:' || v_tenant::text || ':' || v_imp.seguradora || ':' || v_imp.fonte::text",
    ),
    "AND i.fonte = v_imp.fonte AND i.referencia = v_ref",
    "AND i.seguradora = v_imp.seguradora\n"
    "       AND i.fonte = v_imp.fonte AND i.referencia = v_ref",
)

VISAO_ATIVAS = _troca(
    M4.VISAO_ATIVAS.replace("CREATE VIEW", "CREATE OR REPLACE VIEW"),
    "confirmado_em\n",
    "confirmado_em, seguradora\n",
)
VISAO_VIGENTE = _troca(
    _troca(
        _troca(
            M4.VISAO_VIGENTE.replace("CREATE VIEW", "CREATE OR REPLACE VIEW"),
            "SELECT c.*, i.referencia, i.fonte,",
            "SELECT c.*, i.referencia, i.fonte, i.seguradora,",
        ),
        "\n  FROM (SELECT * FROM identificadas WHERE fonte = 'mapa_pdf') m",
        ",\n       coalesce(m.seguradora, b.seguradora) AS seguradora"
        "\n  FROM (SELECT * FROM identificadas WHERE fonte = 'mapa_pdf') m",
    ),
    "   AND m.ocorrencias = 1",
    "   AND m.seguradora = b.seguradora\n   AND m.ocorrencias = 1",
)

# Validade da sessão s do usuário u (regra 9).
SESSAO_VALIDA = """s.expira_em_absoluto > now()
       AND s.ultimo_uso > now() - CASE WHEN u.papel = 'corretor'
                                       THEN interval '2 hours' ELSE interval '12 hours' END
       AND (u.papel <> 'corretor' OR s.criada_em > now() - interval '24 hours')"""
EXPIRA_ABSOLUTO = (
    "now() + CASE WHEN {papel} = 'corretor' THEN interval '24 hours' ELSE interval '7 days' END"
)
ACESSO = "c.anonimizado_em IS NULL AND c.etapa IN ('ativo', 'inativo')"
PRODUTO_PA = """CASE WHEN upper(btrim(p.ramo)) = 'AUT' THEN 'auto'::public.produto_producao
                ELSE coalesce(
                    (SELECT ri.produto FROM public.ramos_internos ri
                      WHERE ri.tenant_id = p.tenant_id
                        AND ri.codigo = CASE WHEN p.ramo_interno ~ '^\\d{1,9}$'
                                             THEN p.ramo_interno::integer END),
                    're_sem_classificacao') END"""

TERMO_RASCUNHO = (
    "RASCUNHO — Termo de uso do Portal do Corretor (pendente de revisão jurídica)\n\n"
    "1. O portal mostra ao corretor apenas a sua própria produção, conforme os relatórios "
    "importados pela assessoria.\n"
    "2. O acesso é pessoal e intransferível; não compartilhe sua senha.\n"
    "3. Os dados de segurados exibidos destinam-se exclusivamente ao atendimento da sua "
    "carteira e não podem ser copiados para outros fins.\n"
    "4. Os acessos são registrados para auditoria e segurança.\n"
    "5. A assessoria pode suspender o acesso ao fim da parceria ou em caso de uso indevido."
)

FUNCOES = f"""
CREATE OR REPLACE FUNCTION public.app_current_usuario() RETURNS uuid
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
       AND {SESSAO_VALIDA}
       AND u.ativo AND u.senha_hash IS NOT NULL;
    RETURN v_usuario;
END;
$$;

CREATE OR REPLACE FUNCTION public.auth_sessao(p_token_hash bytea)
RETURNS TABLE (usuario_id uuid, tenant_id uuid)
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    UPDATE public.sessoes s
       SET ultimo_uso = least(greatest(s.ultimo_uso, now()), s.expira_em_absoluto)
      FROM public.usuarios u
     WHERE s.token_hash = p_token_hash
       AND {SESSAO_VALIDA}
       AND u.tenant_id = s.tenant_id AND u.id = s.usuario_id
       AND u.ativo AND u.senha_hash IS NOT NULL
    RETURNING s.usuario_id, s.tenant_id
$$;

-- Corretor do tenant com acesso ao portal (regra 5); trava a linha (FOR SHARE) contra a
-- transição de etapa concorrente: ordem corretores -> usuarios -> sessoes.
CREATE FUNCTION public.auth_corretor_com_acesso(p_tenant uuid, p_corretor uuid)
RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    PERFORM 1 FROM public.corretores c
     WHERE c.tenant_id = p_tenant AND c.id = p_corretor AND {ACESSO}
       FOR SHARE;
    RETURN FOUND;
END;
$$;

CREATE OR REPLACE FUNCTION public.auth_criar_sessao(
    p_usuario_id uuid, p_credencial_versao integer, p_token_hash bytea,
    p_token_anterior_hash bytea, p_ip text, p_ua text, p_chave_email bytea
) RETURNS TABLE (tenant_id uuid, expira_em_absoluto timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid;
    v_papel public.papel_usuario;
    v_corretor uuid;
BEGIN
    SELECT u.tenant_id, u.corretor_id INTO v_tenant, v_corretor FROM public.usuarios u
     WHERE u.id = p_usuario_id;
    IF v_corretor IS NOT NULL
       AND NOT public.auth_corretor_com_acesso(v_tenant, v_corretor) THEN
        RETURN;
    END IF;
    SELECT u.tenant_id, u.papel INTO v_tenant, v_papel FROM public.usuarios u
     WHERE u.id = p_usuario_id AND u.ativo AND u.senha_hash IS NOT NULL
       AND u.credencial_versao = p_credencial_versao
       FOR UPDATE;
    IF NOT FOUND THEN
        RETURN;
    END IF;
    IF p_token_anterior_hash IS NOT NULL THEN
        DELETE FROM public.sessoes s WHERE s.token_hash = p_token_anterior_hash;
    END IF;
    DELETE FROM public.login_tentativas t WHERE t.chave_email = p_chave_email;
    PERFORM public.auth_auditar(v_tenant, p_usuario_id, 'login_ok', p_ip);
    RETURN QUERY
    INSERT INTO public.sessoes AS s (token_hash, tenant_id, usuario_id, ip_truncado, user_agent,
                                     expira_em_absoluto)
    VALUES (p_token_hash, v_tenant, p_usuario_id, p_ip, left(p_ua, 200),
            {EXPIRA_ABSOLUTO.format(papel="v_papel")})
    RETURNING s.tenant_id, s.expira_em_absoluto;
END;
$$;

CREATE OR REPLACE FUNCTION public.auth_convite_preview(p_token_hash bytea) RETURNS text
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    SELECT u.nome FROM public.convites c
      JOIN public.usuarios u ON u.tenant_id = c.tenant_id AND u.id = c.usuario_id
     WHERE c.token_hash = p_token_hash AND c.usado_em IS NULL AND c.expira_em > now()
       AND u.ativo AND u.senha_hash IS NULL
       AND (u.corretor_id IS NULL OR EXISTS (
            SELECT 1 FROM public.corretores c
             WHERE c.tenant_id = u.tenant_id AND c.id = u.corretor_id AND {ACESSO}))
$$;

CREATE OR REPLACE FUNCTION public.auth_aceitar_convite(
    p_token_hash bytea, p_senha_hash text, p_token_sessao_hash bytea,
    p_ip text, p_ua text, p_token_anterior_hash bytea DEFAULT NULL
) RETURNS TABLE (usuario_id uuid, tenant_id uuid, expira_em_absoluto timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_usuario uuid;
    v_tenant uuid;
    v_papel public.papel_usuario;
    v_corretor uuid;
BEGIN
    SELECT c.usuario_id, c.tenant_id INTO v_usuario, v_tenant
      FROM public.convites c WHERE c.token_hash = p_token_hash;
    IF NOT FOUND THEN
        RETURN;
    END IF;
    SELECT u.corretor_id INTO v_corretor FROM public.usuarios u
     WHERE u.tenant_id = v_tenant AND u.id = v_usuario;
    IF v_corretor IS NOT NULL
       AND NOT public.auth_corretor_com_acesso(v_tenant, v_corretor) THEN
        RETURN;
    END IF;
    SELECT u.papel INTO v_papel FROM public.usuarios u
     WHERE u.tenant_id = v_tenant AND u.id = v_usuario AND u.ativo AND u.senha_hash IS NULL
       FOR UPDATE;
    IF NOT FOUND THEN
        RETURN;
    END IF;
    PERFORM 1 FROM public.convites c
     WHERE c.token_hash = p_token_hash AND c.usado_em IS NULL AND c.expira_em > now()
       FOR UPDATE;
    IF NOT FOUND THEN
        RETURN;
    END IF;
    UPDATE public.usuarios u SET senha_hash = p_senha_hash, atualizado_em = now(),
           credencial_versao = u.credencial_versao + 1
     WHERE u.tenant_id = v_tenant AND u.id = v_usuario;
    UPDATE public.convites c SET usado_em = now() WHERE c.token_hash = p_token_hash;
    IF p_token_anterior_hash IS NOT NULL THEN
        DELETE FROM public.sessoes s WHERE s.token_hash = p_token_anterior_hash;
    END IF;
    PERFORM public.auth_auditar(v_tenant, v_usuario, 'convite_aceito', p_ip);
    RETURN QUERY
    INSERT INTO public.sessoes AS s (token_hash, tenant_id, usuario_id, ip_truncado, user_agent,
                                     expira_em_absoluto)
    VALUES (p_token_sessao_hash, v_tenant, v_usuario, p_ip, left(p_ua, 200),
            {EXPIRA_ABSOLUTO.format(papel="v_papel")})
    RETURNING s.usuario_id, s.tenant_id, s.expira_em_absoluto;
END;
$$;

-- Usuário do tenant (pela sessão do gestor); se vinculado, o corretor precisa ter acesso.
-- Recusa com o mesmo CR404 do inexistente (regra 4).
CREATE FUNCTION public.auth_exige_vinculo_valido(p_tenant uuid, p_usuario uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_corretor uuid;
BEGIN
    SELECT u.corretor_id INTO v_corretor FROM public.usuarios u
     WHERE u.tenant_id = p_tenant AND u.id = p_usuario;
    IF v_corretor IS NOT NULL AND NOT public.auth_corretor_com_acesso(p_tenant, v_corretor) THEN
        RAISE EXCEPTION 'usuário não encontrado' USING ERRCODE = 'CR404';
    END IF;
END;
$$;

CREATE OR REPLACE FUNCTION public.auth_reemitir_convite(
    p_usuario_id uuid, p_token_hash bytea, p_ip text
) RETURNS timestamptz
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.auth_exige_gestor();
    v_u record;
BEGIN
    PERFORM public.auth_exige_vinculo_valido(v_tenant, p_usuario_id);
    SELECT u.ativo, u.senha_hash IS NULL AS pendente INTO v_u FROM public.usuarios u
     WHERE u.tenant_id = v_tenant AND u.id = p_usuario_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'usuário não encontrado' USING ERRCODE = 'CR404';
    END IF;
    IF NOT (v_u.ativo AND v_u.pendente) THEN
        RAISE EXCEPTION 'só usuário pendente' USING ERRCODE = 'CR409';
    END IF;
    PERFORM public.auth_auditar(v_tenant, p_usuario_id, 'convite_reemitido', p_ip);
    RETURN public.auth_novo_convite(v_tenant, p_usuario_id, p_token_hash);
END;
$$;

CREATE OR REPLACE FUNCTION public.auth_redefinir_acesso(
    p_usuario_id uuid, p_token_hash bytea, p_ip text
) RETURNS timestamptz
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.auth_exige_gestor();
    v_u record;
BEGIN
    PERFORM public.auth_exige_vinculo_valido(v_tenant, p_usuario_id);
    SELECT u.ativo, u.senha_hash IS NULL AS pendente INTO v_u FROM public.usuarios u
     WHERE u.tenant_id = v_tenant AND u.id = p_usuario_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'usuário não encontrado' USING ERRCODE = 'CR404';
    END IF;
    IF NOT v_u.ativo OR v_u.pendente THEN
        RAISE EXCEPTION 'só usuário ativo' USING ERRCODE = 'CR409';
    END IF;
    UPDATE public.usuarios u SET senha_hash = NULL, atualizado_em = now(),
           credencial_versao = u.credencial_versao + 1
     WHERE u.tenant_id = v_tenant AND u.id = p_usuario_id;
    DELETE FROM public.sessoes s WHERE s.tenant_id = v_tenant AND s.usuario_id = p_usuario_id;
    PERFORM public.auth_exige_gestor_restante(v_tenant);
    PERFORM public.auth_auditar(v_tenant, p_usuario_id, 'acesso_redefinido', p_ip);
    RETURN public.auth_novo_convite(v_tenant, p_usuario_id, p_token_hash);
END;
$$;

-- Parâmetro NULL = sem mudança. corretor <-> interno nunca (regra 1), olhando o papel anterior
-- e o novo; desativar um corretor também invalida os convites pendentes (regra 6).
CREATE OR REPLACE FUNCTION public.auth_alterar_usuario(
    p_usuario_id uuid, p_nome text, p_papel public.papel_usuario, p_ativo boolean, p_ip text
) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.auth_exige_gestor();
    v_u record;
BEGIN
    IF p_papel = 'corretor' THEN
        RAISE EXCEPTION 'papel não atribuível' USING ERRCODE = 'CR422';
    END IF;
    SELECT u.papel, u.ativo INTO v_u FROM public.usuarios u
     WHERE u.tenant_id = v_tenant AND u.id = p_usuario_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'usuário não encontrado' USING ERRCODE = 'CR404';
    END IF;
    IF v_u.papel = 'corretor' AND p_papel IS NOT NULL THEN
        RAISE EXCEPTION 'papel não atribuível' USING ERRCODE = 'CR422';
    END IF;
    -- Teto do piloto (D7) também na reativação; serializado pelo advisory de auth_exige_gestor.
    IF v_u.papel = 'corretor' AND p_ativo AND NOT v_u.ativo
       AND (SELECT count(*) FROM public.usuarios u
             WHERE u.tenant_id = v_tenant AND u.papel = 'corretor' AND u.ativo)
           >= {LIMITE_PILOTO} THEN
        RAISE EXCEPTION 'limite do piloto sem 2FA' USING ERRCODE = 'CR422';
    END IF;
    UPDATE public.usuarios u
       SET nome = coalesce(p_nome, u.nome), papel = coalesce(p_papel, u.papel),
           ativo = coalesce(p_ativo, u.ativo), atualizado_em = now(),
           credencial_versao = u.credencial_versao + CASE
               WHEN coalesce(p_papel, u.papel) <> u.papel
                 OR coalesce(p_ativo, u.ativo) <> u.ativo THEN 1 ELSE 0 END
     WHERE u.tenant_id = v_tenant AND u.id = p_usuario_id;
    IF (p_papel IS NOT NULL AND p_papel <> v_u.papel) OR p_ativo IS FALSE THEN
        DELETE FROM public.sessoes s
         WHERE s.tenant_id = v_tenant AND s.usuario_id = p_usuario_id;
    END IF;
    IF p_ativo IS FALSE AND v_u.papel = 'corretor' THEN
        DELETE FROM public.convites c
         WHERE c.tenant_id = v_tenant AND c.usuario_id = p_usuario_id;
    END IF;
    PERFORM public.auth_exige_gestor_restante(v_tenant);
    IF p_papel IS NOT NULL AND p_papel <> v_u.papel THEN
        PERFORM public.auth_auditar(v_tenant, p_usuario_id, 'papel_alterado', p_ip);
    END IF;
    IF p_ativo IS NOT NULL AND p_ativo <> v_u.ativo THEN
        PERFORM public.auth_auditar(v_tenant, p_usuario_id,
            CASE WHEN p_ativo THEN 'ativado' ELSE 'desativado' END, p_ip);
    END IF;
END;
$$;

-- Convite de corretor externo (regra 3): só gestor (pela sessão), corretor do tenant da
-- sessão com acesso, teto do piloto (D7, serializado pelo advisory de auth_exige_gestor).
-- p_origem: 'gestor' hoje; o onboarding (#45) acrescenta 'onboarding'.
CREATE FUNCTION public.auth_convidar_corretor(
    p_email text, p_nome text, p_corretor_id uuid, p_token_hash bytea, p_ip text, p_origem text
) RETURNS TABLE (usuario_id uuid, expira_em timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.auth_exige_gestor();
    v_usuario uuid;
BEGIN
    IF p_origem IS DISTINCT FROM 'gestor' THEN
        RAISE EXCEPTION 'origem inválida' USING ERRCODE = 'CR422';
    END IF;
    IF NOT public.auth_corretor_com_acesso(v_tenant, p_corretor_id) THEN
        RAISE EXCEPTION 'corretor não encontrado' USING ERRCODE = 'CR404';
    END IF;
    IF (SELECT count(*) FROM public.usuarios u
         WHERE u.tenant_id = v_tenant AND u.papel = 'corretor' AND u.ativo)
       >= {LIMITE_PILOTO} THEN
        RAISE EXCEPTION 'limite do piloto sem 2FA' USING ERRCODE = 'CR422';
    END IF;
    BEGIN
        INSERT INTO public.usuarios (tenant_id, email, nome, papel, corretor_id)
        VALUES (v_tenant, lower(btrim(p_email)), p_nome, 'corretor', p_corretor_id)
        RETURNING id INTO v_usuario;
    EXCEPTION WHEN unique_violation THEN
        RAISE EXCEPTION 'email_indisponivel' USING ERRCODE = 'CR409';
    END;
    PERFORM public.auth_auditar(v_tenant, v_usuario, 'convite_criado:' || p_origem, p_ip);
    RETURN QUERY SELECT v_usuario, public.auth_novo_convite(v_tenant, v_usuario, p_token_hash);
END;
$$;

-- Regra 6: corretor deixando ativo/inativo (ou anonimizado) derruba sessões, convites e a
-- senha dos usuários vinculados na mesma transação. Reativar exige novo convite.
CREATE FUNCTION public.corretores_revogar_portal() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_usuario uuid;
BEGIN
    IF OLD.anonimizado_em IS NULL AND OLD.etapa IN ('ativo', 'inativo')
       AND NOT (NEW.anonimizado_em IS NULL AND NEW.etapa IN ('ativo', 'inativo')) THEN
        FOR v_usuario IN
            UPDATE public.usuarios u
               SET senha_hash = NULL, credencial_versao = u.credencial_versao + 1,
                   atualizado_em = now()
             WHERE u.tenant_id = NEW.tenant_id AND u.corretor_id = NEW.id
            RETURNING u.id
        LOOP
            DELETE FROM public.convites c
             WHERE c.tenant_id = NEW.tenant_id AND c.usuario_id = v_usuario;
            DELETE FROM public.sessoes s
             WHERE s.tenant_id = NEW.tenant_id AND s.usuario_id = v_usuario;
            PERFORM public.auth_auditar(NEW.tenant_id, v_usuario, 'acesso_revogado', NULL);
        END LOOP;
    END IF;
    RETURN NULL;
END;
$$;

CREATE FUNCTION public.portal_termo_vigente() RETURNS text
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    SELECT t.versao FROM public.termos_uso t ORDER BY t.publicado_em DESC, t.versao DESC LIMIT 1
$$;

-- Escopo fixo pela sessão (regra 8): não nulo só para corretor ativo, sessão válida, corretor
-- com acesso e termo vigente aceito.
CREATE FUNCTION public.app_current_corretor() RETURNS uuid
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    SELECT u.corretor_id FROM public.usuarios u
      JOIN public.corretores c ON c.tenant_id = u.tenant_id AND c.id = u.corretor_id
     WHERE u.tenant_id = public.app_current_tenant() AND u.id = public.app_current_usuario()
       AND u.papel = 'corretor' AND {ACESSO}
       AND EXISTS (SELECT 1 FROM public.aceites_termo a
                    WHERE a.usuario_id = u.id AND a.versao = public.portal_termo_vigente())
$$;

-- Regra 14: identidade da sessão; versão diferente da vigente -> CR409; idempotente.
CREATE FUNCTION public.portal_aceitar_termo(p_versao text, p_ip text DEFAULT NULL) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_usuario uuid := public.app_current_usuario();
BEGIN
    IF v_usuario IS NULL OR public.app_current_papel() IS DISTINCT FROM 'corretor' THEN
        RAISE EXCEPTION 'sem permissão' USING ERRCODE = '42501';
    END IF;
    IF p_versao IS DISTINCT FROM public.portal_termo_vigente() THEN
        RAISE EXCEPTION 'versão do termo não vigente' USING ERRCODE = 'CR409';
    END IF;
    INSERT INTO public.aceites_termo (tenant_id, usuario_id, versao, ip_truncado)
    VALUES (public.app_current_tenant(), v_usuario, p_versao, p_ip)
    ON CONFLICT (usuario_id, versao) DO NOTHING;
END;
$$;

-- Regra 15: contador atômico por (usuário, rota) e, só nas parcelas, por IP truncado entre
-- tenants (as outras rotas não contam no IP); janela de 1 minuto; o app
-- confirma esta transação antes da leitura. Audita ficha, comparativo e parcelas (sem valores
-- nem termo de busca). Devolve false quando a cota estourou (a tentativa conta).
CREATE FUNCTION public.portal_cota_consumir(
    p_rota text, p_ip text, p_seguradora text DEFAULT NULL, p_referencia date DEFAULT NULL
) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
    v_janela timestamptz := date_trunc('minute', now());
    v_por_usuario integer;
    v_por_ip integer;
BEGIN
    IF v_usuario IS NULL OR public.app_current_papel() IS DISTINCT FROM 'corretor' THEN
        RAISE EXCEPTION 'sem permissão' USING ERRCODE = '42501';
    END IF;
    IF p_rota NOT IN ('referencias', 'producao', 'evolucao', 'comparativo', 'parcelas') THEN
        RAISE EXCEPTION 'rota inválida' USING ERRCODE = 'CR422';
    END IF;
    DELETE FROM public.portal_cotas c WHERE c.janela < now() - interval '1 day';
    DELETE FROM public.auditoria_portal a WHERE a.em < now() - interval '5 years';
    INSERT INTO public.portal_cotas AS c (tenant_id, chave, janela, contador)
    VALUES (v_tenant, 'u:' || v_usuario::text || ':' || p_rota, v_janela, 1)
    ON CONFLICT (chave, janela) DO UPDATE SET contador = c.contador + 1
    RETURNING c.contador INTO v_por_usuario;
    IF p_rota = 'parcelas' THEN
        INSERT INTO public.portal_cotas AS c (tenant_id, chave, janela, contador)
        VALUES (NULL, 'ip:' || coalesce(p_ip, '-'), v_janela, 1)
        ON CONFLICT (chave, janela) DO UPDATE SET contador = c.contador + 1
        RETURNING c.contador INTO v_por_ip;
    END IF;
    IF p_rota IN ('producao', 'comparativo', 'parcelas') THEN
        INSERT INTO public.auditoria_portal (tenant_id, usuario_id, rota, seguradora, referencia)
        VALUES (v_tenant, v_usuario, p_rota, left(p_seguradora, 40), p_referencia);
    END IF;
    RETURN v_por_usuario <= CASE WHEN p_rota = 'parcelas' THEN 30 ELSE 120 END
       AND coalesce(v_por_ip, 0) <= 120;
END;
$$;

-- Produção (Mapa/BI) do corretor nos lotes ativos da seguradora, por referência/período/
-- produto; Mapa prevalece sobre BI campo a campo. Interna: só as portal_* chamam.
CREATE FUNCTION public.portal_pel(p_tenant uuid, p_corretor uuid, p_seguradora text)
RETURNS TABLE (referencia date, periodo public.periodo_producao,
               produto public.produto_producao, realizado numeric, objetivo numeric,
               pct_real_obj numeric, itens bigint, pct_cresc_real numeric)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    WITH por_fonte AS (
        SELECT i.referencia, i.fonte, pc.periodo, pc.produto,
               sum(pc.realizado) AS realizado, sum(pc.objetivo) AS objetivo,
               CASE WHEN count(*) = 1 THEN max(pc.pct_real_obj)
                    ELSE round(100 * sum(pc.realizado) / nullif(sum(pc.objetivo), 0), 2)
               END AS pct_real_obj,
               sum(pc.itens) AS itens,
               CASE WHEN count(*) = 1 THEN max(pc.pct_cresc_real) END AS pct_cresc_real
          FROM public.producao_corretor pc
          JOIN public.importacoes_producao i
            ON i.tenant_id = pc.tenant_id AND i.id = pc.importacao_id
         WHERE p_corretor IS NOT NULL
           AND pc.tenant_id = p_tenant AND pc.corretor_id = p_corretor
           AND i.tenant_id = p_tenant AND i.situacao = 'ativo'
           AND i.seguradora = p_seguradora AND i.fonte IN ('mapa_pdf', 'bi_xlsx')
         GROUP BY i.referencia, i.fonte, pc.periodo, pc.produto
    ), m AS (SELECT * FROM por_fonte WHERE fonte = 'mapa_pdf'),
       b AS (SELECT * FROM por_fonte WHERE fonte = 'bi_xlsx')
    SELECT coalesce(m.referencia, b.referencia), coalesce(m.periodo, b.periodo),
           coalesce(m.produto, b.produto), coalesce(m.realizado, b.realizado),
           coalesce(m.objetivo, b.objetivo), coalesce(m.pct_real_obj, b.pct_real_obj),
           coalesce(m.itens, b.itens), m.pct_cresc_real
      FROM m FULL JOIN b
        ON m.referencia = b.referencia AND m.periodo = b.periodo AND m.produto = b.produto
$$;

-- Regra 10: referências só de lotes ativos com linhas vinculadas ao corretor da sessão.
CREATE FUNCTION public.portal_referencias()
RETURNS TABLE (seguradora text, fonte public.fonte_producao, referencia date)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
SET statement_timeout = '2s' AS $$
    WITH ctx AS (SELECT public.app_current_tenant() AS t, public.app_current_corretor() AS c)
    SELECT DISTINCT i.seguradora, i.fonte, i.referencia
      FROM ctx, public.importacoes_producao i
     WHERE ctx.c IS NOT NULL AND i.tenant_id = ctx.t AND i.situacao = 'ativo'
       AND (EXISTS (SELECT 1 FROM public.producao_corretor pc
                     WHERE pc.tenant_id = i.tenant_id AND pc.importacao_id = i.id
                       AND pc.corretor_id = ctx.c)
            OR EXISTS (SELECT 1 FROM public.premio_aceito_corretor pa
                        WHERE pa.tenant_id = i.tenant_id AND pa.importacao_id = i.id
                          AND pa.corretor_id = ctx.c))
     ORDER BY i.seguradora, i.referencia DESC, i.fonte
$$;

-- Ficha: KPIs por produto na referência (padrão: a mais recente do corretor). Sem grupo,
-- ranking nem posição (regra 11).
CREATE FUNCTION public.portal_ficha(
    p_seguradora text, p_referencia date, p_periodo public.periodo_producao
) RETURNS TABLE (nome text, referencia date, produto public.produto_producao,
                 realizado numeric, objetivo numeric, pct_real_obj numeric, itens bigint)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
SET statement_timeout = '2s' AS $$
#variable_conflict use_column
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_corretor uuid := public.app_current_corretor();
    v_ref date;
BEGIN
    IF v_corretor IS NULL THEN
        RETURN;
    END IF;
    v_ref := coalesce(p_referencia,
        (SELECT max(p.referencia) FROM public.portal_pel(v_tenant, v_corretor, p_seguradora) p));
    RETURN QUERY
    SELECT c.nome, p.referencia, p.produto, p.realizado, p.objetivo, p.pct_real_obj, p.itens
      FROM public.portal_pel(v_tenant, v_corretor, p_seguradora) p
      JOIN public.corretores c ON c.tenant_id = v_tenant AND c.id = v_corretor
     WHERE p.referencia = v_ref AND p.periodo = p_periodo
     ORDER BY p.produto;
END;
$$;

-- Evolução do Prêmio Aceito (auto x RE) por competência, só lotes ativos.
CREATE FUNCTION public.portal_evolucao(p_seguradora text, p_produto public.produto_producao)
RETURNS TABLE (competencia date, auto numeric, re numeric)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
SET statement_timeout = '2s' AS $$
    WITH ctx AS (SELECT public.app_current_tenant() AS t, public.app_current_corretor() AS c)
    SELECT pa.competencia,
           coalesce(sum(pa.premio) FILTER (WHERE pa.produto = 'auto'), 0),
           coalesce(sum(pa.premio) FILTER (WHERE pa.produto <> 'auto'), 0)
      FROM ctx, public.premio_aceito_corretor pa
      JOIN public.importacoes_producao i
        ON i.tenant_id = pa.tenant_id AND i.id = pa.importacao_id
     WHERE ctx.c IS NOT NULL AND pa.tenant_id = ctx.t AND pa.corretor_id = ctx.c
       AND i.situacao = 'ativo' AND i.seguradora = p_seguradora
       AND (p_produto IS NULL OR pa.produto = p_produto)
     GROUP BY pa.competencia
     ORDER BY pa.competencia
$$;

-- Comparativo: produção anual do corretor na referência e nas do ano anterior (a base é
-- calculada no app só com essas linhas, regra 21).
CREATE FUNCTION public.portal_comparativo(p_seguradora text, p_referencia date)
RETURNS TABLE (referencia date, produto public.produto_producao, realizado numeric,
               pct_cresc_real numeric)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
SET statement_timeout = '2s' AS $$
    SELECT p.referencia, p.produto, p.realizado, p.pct_cresc_real
      FROM public.portal_pel(public.app_current_tenant(), public.app_current_corretor(),
                             p_seguradora) p
     WHERE p.periodo = 'ano'
       AND (p.referencia = p_referencia
            OR extract(year FROM p.referencia) = extract(year FROM p_referencia) - 1)
     ORDER BY p.referencia, p.produto
$$;

-- Parcelas do Prêmio Aceito (regras 15 e 20): página fixa de 50, pagina 1..200, busca 3-60
-- caracteres. O segurado só sai com termo revisado pelo jurídico e no máximo 5 corretores
-- ativos no tenant; senão volta nulo e a busca não olha o nome (não vira oráculo).
CREATE FUNCTION public.portal_parcelas(
    p_seguradora text, p_competencia date, p_busca text, p_pagina integer
) RETURNS TABLE (apolice text, parcela text, produto public.produto_producao,
                 premio numeric, segurado text, total bigint)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
SET statement_timeout = '2s' AS $$
#variable_conflict use_column
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_corretor uuid := public.app_current_corretor();
    v_busca text := nullif(btrim(p_busca), '');
    v_segurado boolean;
BEGIN
    IF v_busca IS NOT NULL AND char_length(v_busca) NOT BETWEEN 3 AND 60 THEN
        RAISE EXCEPTION 'busca inválida' USING ERRCODE = 'CR422';
    END IF;
    IF p_pagina IS NULL OR p_pagina NOT BETWEEN 1 AND 200 THEN
        RAISE EXCEPTION 'página inválida' USING ERRCODE = 'CR422';
    END IF;
    IF v_corretor IS NULL THEN
        RETURN;
    END IF;
    v_segurado := coalesce((SELECT t.revisado_juridico FROM public.termos_uso t
                             WHERE t.versao = public.portal_termo_vigente()), false)
        AND (SELECT count(*) FROM public.usuarios u
              WHERE u.tenant_id = v_tenant AND u.papel = 'corretor' AND u.ativo)
            <= {LIMITE_PILOTO};
    RETURN QUERY
    WITH filtradas AS (
        SELECT p.apolice, p.parcela, {PRODUTO_PA} AS produto,
               p.premio::numeric AS premio, p.segurado_nome, p.linha_origem
          FROM public.premio_aceito_parcelas p
          JOIN public.importacoes_producao i
            ON i.tenant_id = p.tenant_id AND i.id = p.importacao_id
         WHERE p.tenant_id = v_tenant AND p.corretor_id = v_corretor
           AND i.situacao = 'ativo' AND i.seguradora = p_seguradora
           AND p.competencia = p_competencia
           AND (v_busca IS NULL
                OR strpos(coalesce(p.apolice, ''), v_busca) > 0
                OR (v_segurado
                    AND strpos(lower(coalesce(p.segurado_nome, '')), lower(v_busca)) > 0))
    )
    SELECT f.apolice, f.parcela, f.produto, f.premio,
           CASE WHEN v_segurado THEN f.segurado_nome END, count(*) OVER ()
      FROM filtradas f
     ORDER BY f.apolice, f.linha_origem
     LIMIT 50 OFFSET (p_pagina - 1) * 50;
END;
$$;
"""

FUNCOES_NOVAS_APP = (
    "app_current_corretor()",
    "portal_aceitar_termo(text, text)",
    "portal_cota_consumir(text, text, text, date)",
    "portal_referencias()",
    "portal_ficha(text, date, public.periodo_producao)",
    "portal_evolucao(text, public.produto_producao)",
    "portal_comparativo(text, date)",
    "portal_parcelas(text, date, text, integer)",
)
FUNCOES_NOVAS_AUTH = ("auth_convidar_corretor(text, text, uuid, bytea, text, text)",)
FUNCOES_NOVAS_INTERNAS = (
    "portal_pel(uuid, uuid, text)",
    "portal_termo_vigente()",
    "corretores_revogar_portal()",
    "auth_exige_vinculo_valido(uuid, uuid)",
    "auth_corretor_com_acesso(uuid, uuid)",
)
VINCULAR = "producao_vincular(text, uuid, uuid[], integer)"
TABELAS_NOVAS = ("auditoria_portal", "portal_cotas", "aceites_termo", "termos_uso", "seguradoras")

TENANT = "tenant_id = (SELECT app_current_tenant())"
USUARIOS_APP = (
    f"{TENANT} AND ((SELECT app_current_papel()) <> 'corretor'"
    " OR id = (SELECT app_current_usuario()))"
)

DOWNGRADE_BLOQUEIO_SQL = """
SELECT EXISTS (SELECT 1 FROM usuarios WHERE papel = 'corretor')
    OR EXISTS (SELECT 1 FROM importacoes_producao WHERE situacao = 'ativo'
                GROUP BY tenant_id, fonte, referencia HAVING count(*) > 1)
"""


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE seguradoras (
            codigo text PRIMARY KEY CHECK (codigo ~ '^[a-z][a-z0-9_]{1,39}$'),
            nome text NOT NULL CHECK (btrim(nome) <> '')
        )
        """
    )
    op.execute("INSERT INTO seguradoras (codigo, nome) VALUES ('bradesco', 'Bradesco')")
    op.execute(
        "ALTER TABLE importacoes_producao ADD COLUMN seguradora text NOT NULL"
        " DEFAULT 'bradesco' REFERENCES seguradoras (codigo)"
    )
    op.execute("DROP INDEX importacoes_producao_ativo")
    op.execute(
        "CREATE UNIQUE INDEX importacoes_producao_ativo ON importacoes_producao"
        " (tenant_id, seguradora, fonte, referencia) WHERE situacao = 'ativo'"
    )
    op.execute(
        "ALTER TABLE usuarios ADD COLUMN corretor_id uuid,"
        " ADD CONSTRAINT usuarios_corretor_fk FOREIGN KEY (tenant_id, corretor_id)"
        " REFERENCES corretores (tenant_id, id),"
        " ADD CONSTRAINT usuarios_corretor_vinculo"
        " CHECK ((papel = 'corretor') = (corretor_id IS NOT NULL))"
    )
    op.execute("CREATE INDEX usuarios_corretor ON usuarios (tenant_id, corretor_id)")
    op.execute(
        """
        CREATE TABLE termos_uso (
            versao text PRIMARY KEY CHECK (btrim(versao) <> ''),
            texto text NOT NULL CHECK (btrim(texto) <> ''),
            publicado_em timestamptz NOT NULL DEFAULT now(),
            revisado_juridico boolean NOT NULL DEFAULT false
        )
        """
    )
    op.get_bind().execute(
        text("INSERT INTO termos_uso (versao, texto) VALUES ('2026-12-01-rascunho', :t)"),
        {"t": TERMO_RASCUNHO},
    )
    op.execute(
        """
        CREATE TABLE aceites_termo (
            tenant_id uuid NOT NULL,
            usuario_id uuid NOT NULL,
            versao text NOT NULL REFERENCES termos_uso (versao),
            aceito_em timestamptz NOT NULL DEFAULT now(),
            ip_truncado text,
            PRIMARY KEY (usuario_id, versao),
            FOREIGN KEY (tenant_id, usuario_id) REFERENCES usuarios (tenant_id, id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE portal_cotas (
            tenant_id uuid REFERENCES inquilinos (id),  -- NULL na chave de IP (entre tenants)
            chave text NOT NULL,
            janela timestamptz NOT NULL,
            contador integer NOT NULL,
            PRIMARY KEY (chave, janela)
        )
        """
    )
    op.execute("CREATE INDEX portal_cotas_janela ON portal_cotas (janela)")
    op.execute(
        """
        CREATE TABLE auditoria_portal (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            tenant_id uuid NOT NULL,
            usuario_id uuid NOT NULL,
            rota text NOT NULL,
            seguradora text,
            referencia date,
            em timestamptz NOT NULL DEFAULT now(),
            FOREIGN KEY (tenant_id, usuario_id) REFERENCES usuarios (tenant_id, id)
        )
        """
    )
    op.execute("CREATE INDEX auditoria_portal_em ON auditoria_portal (em)")

    for tabela in TABELAS_NOVAS:
        op.execute(f"REVOKE ALL ON {tabela} FROM crm_app")
    op.execute("REVOKE ALL ON SEQUENCE auditoria_portal_id_seq FROM crm_app")
    op.execute("GRANT SELECT ON seguradoras, termos_uso, aceites_termo TO crm_app")
    op.execute("GRANT SELECT (corretor_id) ON usuarios TO crm_app")
    for tabela in ("aceites_termo", "portal_cotas", "auditoria_portal"):
        op.execute(f"ALTER TABLE {tabela} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {tabela} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {tabela}_funcoes ON {tabela} TO crm_owner"
            " USING (true) WITH CHECK (true)"
        )
    op.execute(
        "CREATE POLICY aceites_termo_ver ON aceites_termo FOR SELECT TO crm_app"
        f" USING ({TENANT} AND usuario_id = (SELECT app_current_usuario()))"
    )

    # Regra 7: o corretor vê só a própria linha; as SECURITY DEFINER (dono) não passam aqui.
    op.execute("DROP POLICY usuarios_tenant ON usuarios")
    op.execute(f"CREATE POLICY usuarios_app ON usuarios TO crm_app USING ({USUARIOS_APP})")

    op.execute(FUNCOES)
    op.execute(PRODUCAO_PUBLICAR)
    op.execute("DROP FUNCTION public.producao_vincular(text, uuid, uuid[])")
    op.execute(PRODUCAO_VINCULAR)
    op.execute(f"REVOKE EXECUTE ON FUNCTION public.{VINCULAR} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION public.{VINCULAR} TO crm_app")
    op.execute(VISAO_ATIVAS)
    op.execute(VISAO_VIGENTE)
    op.execute(
        "CREATE TRIGGER corretores_revogar_portal AFTER UPDATE OF etapa, anonimizado_em"
        " ON corretores FOR EACH ROW EXECUTE FUNCTION corretores_revogar_portal()"
    )
    for assinatura in (*FUNCOES_NOVAS_APP, *FUNCOES_NOVAS_AUTH, *FUNCOES_NOVAS_INTERNAS):
        op.execute(f"REVOKE EXECUTE ON FUNCTION public.{assinatura} FROM PUBLIC")
    for assinatura in FUNCOES_NOVAS_APP:
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{assinatura} TO crm_app")
    for assinatura in FUNCOES_NOVAS_AUTH:
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{assinatura} TO crm_auth")


def downgrade() -> None:
    # Antes de qualquer mudança: recusa sem efeito parcial.
    if op.get_bind().execute(text(DOWNGRADE_BLOQUEIO_SQL)).scalar_one():
        raise RuntimeError(
            "Downgrade da 0007 recusado: há usuário corretor ou lotes ativos que colidem na"
            " chave (tenant, fonte, referência)"
        )
    op.execute("DROP TRIGGER corretores_revogar_portal ON corretores")
    for assinatura in (*FUNCOES_NOVAS_APP, *FUNCOES_NOVAS_AUTH, *FUNCOES_NOVAS_INTERNAS):
        op.execute(f"DROP FUNCTION public.{assinatura}")
    for definicao in ANTERIORES.values():
        op.execute(definicao)
    op.execute(f"DROP FUNCTION public.{VINCULAR}")
    op.execute(VINCULAR_ANTERIOR)
    op.execute(
        "REVOKE EXECUTE ON FUNCTION public.producao_vincular(text, uuid, uuid[]) FROM PUBLIC"
    )
    op.execute("GRANT EXECUTE ON FUNCTION public.producao_vincular(text, uuid, uuid[]) TO crm_app")

    # Visões: CREATE OR REPLACE não remove coluna; recria como na 0004 (e as políticas que
    # dependem de importacoes_producao_ativas).
    op.execute("DROP VIEW producao_vigente")
    op.execute("DROP VIEW importacoes_producao_ativas CASCADE")
    op.execute(M4.VISAO_ATIVAS)
    op.execute("GRANT SELECT ON importacoes_producao_ativas TO crm_app")
    for tabela in ("producao_corretor", "premio_aceito_corretor"):
        op.execute(
            f"CREATE POLICY {tabela}_ver ON {tabela} FOR SELECT"
            f" USING ({M4.ve_linha_de_corretor(tabela)})"
        )
    op.execute(M4.VISAO_VIGENTE)
    op.execute("GRANT SELECT ON producao_vigente TO crm_app")

    op.execute("DROP POLICY usuarios_app ON usuarios")
    op.execute(
        "CREATE POLICY usuarios_tenant ON usuarios "
        "USING (tenant_id = app_current_tenant()) WITH CHECK (tenant_id = app_current_tenant())"
    )
    op.execute(f"DROP TABLE {', '.join(TABELAS_NOVAS[:-1])}")
    op.execute("DROP INDEX usuarios_corretor")
    op.execute(
        "ALTER TABLE usuarios DROP CONSTRAINT usuarios_corretor_vinculo,"
        " DROP CONSTRAINT usuarios_corretor_fk, DROP COLUMN corretor_id"
    )
    op.execute("DROP INDEX importacoes_producao_ativo")
    op.execute("ALTER TABLE importacoes_producao DROP COLUMN seguradora")
    op.execute(
        "CREATE UNIQUE INDEX importacoes_producao_ativo ON importacoes_producao"
        " (tenant_id, fonte, referencia) WHERE situacao = 'ativo'"
    )
    op.execute("DROP TABLE seguradoras")
