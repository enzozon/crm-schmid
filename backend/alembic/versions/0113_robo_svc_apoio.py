"""Funções de apoio aos robôs para o papel crm_robo (spec 057, parte 5, #414)

Revision ID: 0113
Revises: 0112
Create Date: 2026-12-25

- Nove funções robo_svc_* (SECURITY DEFINER do crm_owner): canário (estado, gravar e o pedido
  manual), batimento (bater e última batida) e diagnóstico (reservar, gravar e o do catálogo, sem
  IA). EXECUTE só para o crm_robo, que segue sem direito em tabela.
- A regra é a de app.robos.canario, batimento e diagnostico; as funções antigas não mudam e o
  crm_robo não as executa. Nenhum robô usa estas funções ainda.
- O diagnóstico não mexe no orçamento mensal da IA: quem chama a API ainda precisa reservá-lo.
- Só aditiva; a descida remove as nove funções.
"""

from alembic import op
from app.db import exige_papel

revision = "0113"
down_revision = "0112"
branch_labels = None
depends_on = None

_OPCOES = "SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp"
_INVALIDO = "RAISE EXCEPTION 'parametro_invalido' USING ERRCODE = 'P0001'"

# Sem linha: o canário nunca rodou. Parâmetro vazio é erro, para não parecer isso.
_CANARIO_ESTADO = f"""
CREATE FUNCTION public.robo_svc_canario_estado(p_tenant uuid, p_seguradora text)
RETURNS TABLE (situacao text, fixtures_ok boolean)
LANGUAGE plpgsql STABLE {_OPCOES} AS $$
BEGIN
    IF p_tenant IS NULL OR p_seguradora IS NULL THEN
        {_INVALIDO};
    END IF;
    RETURN QUERY
    SELECT c.situacao, c.fixtures_ok FROM public.robo_canario_execucoes c
     WHERE c.tenant_id = p_tenant AND c.seguradora = p_seguradora
     ORDER BY c.executado_em DESC, c.id DESC LIMIT 1;
END $$
"""

# MAPFRE e Zurich: falha só da caixa ou da página avisa, mas preserva a fila de preparo
_CANARIO_GRAVAR = f"""
CREATE FUNCTION public.robo_svc_canario_gravar(
    p_tenant uuid, p_seguradora text, p_etapa1_ok boolean, p_fixtures_ok boolean,
    p_seletores text[], p_erro text)
RETURNS void
LANGUAGE plpgsql {_OPCOES} AS $$
BEGIN
    IF p_tenant IS NULL OR p_seguradora IS NULL OR p_etapa1_ok IS NULL
       OR p_fixtures_ok IS NULL THEN
        {_INVALIDO};
    END IF;
    IF p_seguradora IN ('mapfre', 'zurich') AND p_fixtures_ok AND NOT p_etapa1_ok THEN
        INSERT INTO public.robo_canario_execucoes
               (tenant_id, seguradora, situacao, etapa1_ok, fixtures_ok, seletores_falhos,
                erro_resumo)
        VALUES (p_tenant, p_seguradora, 'falha', false, true, coalesce(p_seletores, '{{}}'),
                left(p_erro, 200));
    ELSE
        PERFORM public.robo_registrar_canario(
            p_tenant, p_seguradora,
            CASE WHEN p_etapa1_ok AND p_fixtures_ok THEN 'ok' ELSE 'falha' END,
            p_etapa1_ok, p_fixtures_ok, p_seletores, p_erro);
    END IF;
END $$
"""

# Pegar, verificar e concluir na mesma transação: se o robô cair, o pedido volta à fila. Com commit
# no meio ele fica 'rodando'; depois de 15 minutos é órfão, e sem isto prenderia o botão do gestor.
_PEDIDO_PEGAR = f"""
CREATE FUNCTION public.robo_svc_pedido_canario_pegar()
RETURNS TABLE (id uuid, tenant_id uuid)
LANGUAGE plpgsql {_OPCOES} AS $$
BEGIN
    UPDATE public.robo_pedidos p
       SET situacao = 'expirado', resultado = 'pedido_expirado',
           concluido_em = p.criado_em + interval '15 minutes'
     WHERE p.robo = 'canario' AND p.situacao = 'pendente'
       AND p.criado_em < now() - interval '15 minutes';
    UPDATE public.robo_pedidos p
       SET situacao = 'expirado', resultado = 'pedido_expirado',
           concluido_em = p.iniciado_em + interval '15 minutes'
     WHERE p.robo = 'canario' AND p.situacao = 'rodando'
       AND p.iniciado_em < now() - interval '15 minutes';
    RETURN QUERY
    UPDATE public.robo_pedidos x SET situacao = 'rodando', iniciado_em = now()
     WHERE x.id = (SELECT p.id FROM public.robo_pedidos p
                    WHERE p.robo = 'canario' AND p.situacao = 'pendente'
                    ORDER BY p.criado_em, p.id LIMIT 1 FOR UPDATE SKIP LOCKED)
    RETURNING x.id, x.tenant_id;
END $$
"""

# Sem commit no meio, 'rodando' só é visível a quem pegou: outra conexão recebe pedido_perdido
_PEDIDO_CONCLUIR = f"""
CREATE FUNCTION public.robo_svc_pedido_canario_concluir(p_pedido uuid, p_ok boolean) RETURNS void
LANGUAGE plpgsql {_OPCOES} AS $$
BEGIN
    IF p_ok IS NULL THEN
        {_INVALIDO};
    END IF;
    UPDATE public.robo_pedidos p
       SET situacao = CASE WHEN p_ok THEN 'concluido' ELSE 'erro' END,
           resultado = CASE WHEN p_ok THEN 'ok' ELSE 'erro' END,
           concluido_em = clock_timestamp()
     WHERE p.id = p_pedido AND p.robo = 'canario' AND p.situacao = 'rodando';
    IF NOT FOUND THEN
        RAISE EXCEPTION 'pedido_perdido' USING ERRCODE = 'P0001';
    END IF;
END $$
"""

# Só os serviços que vão usar o crm_robo: backup, expurgo, coleta do Bradesco e leitura de portais
# seguem com o dono, e um robô não pode bater por eles
_ROBOS = """('excelsior', 'canario', 'mapfre', 'suhai', 'bradesco_cadastro', 'zurich', 'youse',
                   'metlife')"""

# Sem resultado é só presença: não mexe no resultado nem na próxima execução (batimento.presenca)
_BATER = f"""
CREATE FUNCTION public.robo_svc_bater(
    p_robo text, p_resultado text, p_proxima timestamptz, p_etapa text, p_versao text)
RETURNS void
LANGUAGE plpgsql {_OPCOES} AS $$
BEGIN
    IF (p_robo IN {_ROBOS} AND p_etapa IS NOT NULL) IS NOT TRUE THEN
        {_INVALIDO};
    END IF;
    IF p_resultado IS NULL THEN
        INSERT INTO public.robo_batimentos (robo, etapa, resultado, versao, resultado_desde)
        VALUES (p_robo, p_etapa, 'ok', p_versao, now())
        ON CONFLICT (robo, etapa) DO UPDATE SET ultimo_em = now(), versao = p_versao;
    ELSE
        PERFORM public.robo_bater(p_robo, p_resultado, p_proxima, p_etapa, p_versao);
    END IF;
END $$
"""

# proxima_em: o pedido manual de canário bate sem perder a próxima execução do timer
_ULTIMA_BATIDA = f"""
CREATE FUNCTION public.robo_svc_ultima_batida(p_robo text)
RETURNS TABLE (ultimo_em timestamptz, proxima_em timestamptz)
LANGUAGE plpgsql STABLE {_OPCOES} AS $$
BEGIN
    IF (p_robo IN {_ROBOS}) IS NOT TRUE THEN
        {_INVALIDO};
    END IF;
    RETURN QUERY
    SELECT b.ultimo_em, b.proxima_em FROM public.robo_batimentos b
     WHERE b.robo = p_robo AND b.etapa = 'ciclo';
END $$
"""

# Alguns caminhos só diagnosticam depois de concluir, já sem a trava
_PODE = """e.id = p_execucao
       AND ((e.situacao = 'rodando' AND e.trava_dono = p_dono
             AND e.trava_ate > clock_timestamp())
            OR (e.situacao NOT IN ('pendente', 'rodando')
                AND e.concluido_em > clock_timestamp() - interval '15 minutes'))"""
_INICIO_DO_DIA = """(date_trunc('day', now() AT TIME ZONE 'America/Sao_Paulo')
                        AT TIME ZONE 'America/Sao_Paulo')"""

# 30 por dia: TETO_DIA de app.robos.diagnostico. A trava é a mesma do caminho atual, então os dois
# convivem sem passar do limite. Isso só vale em read committed: com a foto antiga dos outros
# níveis, a contagem não veria a reserva que acabou de sair. Devolve se a chamada foi reservada.
_DIAG_RESERVAR = f"""
CREATE FUNCTION public.robo_svc_diagnostico_reservar(
    p_execucao uuid, p_dono uuid, p_passo text, p_tem_chave boolean)
RETURNS boolean
LANGUAGE plpgsql {_OPCOES} AS $$
DECLARE
    v_vazio boolean;
BEGIN
    IF current_setting('transaction_isolation') <> 'read committed' THEN
        RAISE EXCEPTION 'isolamento_invalido' USING ERRCODE = 'P0001';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtext('robo_diagnostico'));
    SELECT e.diagnostico IS NULL INTO v_vazio FROM public.robo_execucoes e
     WHERE {_PODE} FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'lease_perdida' USING ERRCODE = 'P0001';
    END IF;
    UPDATE public.robo_execucoes e SET passo = p_passo WHERE e.id = p_execucao AND e.passo IS NULL;
    IF NOT v_vazio OR p_tem_chave IS NOT TRUE THEN
        RETURN false;
    END IF;
    IF (SELECT count(*) FROM public.robo_execucoes e
         WHERE e.diagnostico IS NOT NULL
           AND (e.diagnostico->>'em')::timestamptz >= {_INICIO_DO_DIA})
       + (SELECT count(*) FROM public.coletas_bradesco b
           WHERE b.diagnostico IS NOT NULL
             AND (b.diagnostico->>'em')::timestamptz >= {_INICIO_DO_DIA}) >= 30 THEN
        RETURN false;
    END IF;
    UPDATE public.robo_execucoes e
       SET diagnostico = jsonb_build_object('estado', 'chamando', 'em', now())
     WHERE e.id = p_execucao;
    RETURN true;
END $$
"""

# Só troca a reserva pelo resultado, e mantém a hora dela, que conta no limite do dia
_DIAG_GRAVAR = f"""
CREATE FUNCTION public.robo_svc_diagnostico_gravar(
    p_execucao uuid, p_dono uuid, p_diagnostico jsonb)
RETURNS void
LANGUAGE plpgsql {_OPCOES} AS $$
DECLARE
    v_atual jsonb;
BEGIN
    SELECT e.diagnostico INTO v_atual FROM public.robo_execucoes e
     WHERE {_PODE} FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'lease_perdida' USING ERRCODE = 'P0001';
    END IF;
    p_diagnostico := public.robo_diagnostico_conferido(p_diagnostico);
    IF NOT p_diagnostico ? 'estado' THEN
        {_INVALIDO};
    END IF;
    IF (v_atual->>'estado' = 'chamando' AND NOT v_atual ? 'causa') IS NOT TRUE THEN
        RAISE EXCEPTION 'sem_reserva' USING ERRCODE = 'P0001';
    END IF;
    UPDATE public.robo_execucoes e
       SET diagnostico = p_diagnostico || jsonb_build_object('em', v_atual->'em')
     WHERE e.id = p_execucao;
END $$
"""

# Motivo que o catálogo explica, sem IA: não reserva nem conta no dia. Vazio é sem `causa`: a
# reserva e a IA fora do ar também recebem a explicação. No já explicado só entram as marcas que
# faltam, as que a Suhai e a Bradesco completam (gravar_diagnostico).
_DIAG_CATALOGO = f"""
CREATE FUNCTION public.robo_svc_diagnostico_catalogo(
    p_execucao uuid, p_dono uuid, p_diagnostico jsonb)
RETURNS void
LANGUAGE plpgsql {_OPCOES} AS $$
DECLARE
    v_atual jsonb;
BEGIN
    SELECT coalesce(e.diagnostico, '{{}}') INTO v_atual FROM public.robo_execucoes e
     WHERE {_PODE} FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'lease_perdida' USING ERRCODE = 'P0001';
    END IF;
    p_diagnostico := public.robo_diagnostico_conferido(p_diagnostico);
    IF p_diagnostico ? 'estado' THEN
        {_INVALIDO};
    END IF;
    IF v_atual ? 'causa' THEN
        SELECT coalesce(jsonb_object_agg(c.key, c.value), '{{}}') INTO p_diagnostico
          FROM jsonb_each(p_diagnostico) c
         WHERE c.key IN ('anexos_orfaos', 'zeros_perdidos', 'protocolo_lido');
    END IF;
    UPDATE public.robo_execucoes e
       SET diagnostico = p_diagnostico || v_atual
     WHERE e.id = p_execucao;
END $$
"""

FUNCOES = {
    "robo_svc_canario_estado(uuid, text)": _CANARIO_ESTADO,
    "robo_svc_canario_gravar(uuid, text, boolean, boolean, text[], text)": _CANARIO_GRAVAR,
    "robo_svc_pedido_canario_pegar()": _PEDIDO_PEGAR,
    "robo_svc_pedido_canario_concluir(uuid, boolean)": _PEDIDO_CONCLUIR,
    "robo_svc_bater(text, text, timestamptz, text, text)": _BATER,
    "robo_svc_ultima_batida(text)": _ULTIMA_BATIDA,
    "robo_svc_diagnostico_reservar(uuid, uuid, text, boolean)": _DIAG_RESERVAR,
    "robo_svc_diagnostico_gravar(uuid, uuid, jsonb)": _DIAG_GRAVAR,
    "robo_svc_diagnostico_catalogo(uuid, uuid, jsonb)": _DIAG_CATALOGO,
}


def upgrade() -> None:
    exige_papel(op.get_bind(), "crm_robo")
    for assinatura, sql in FUNCOES.items():
        op.execute(sql)
        op.execute(
            f"REVOKE ALL ON FUNCTION public.{assinatura}"
            " FROM PUBLIC, crm_app, crm_auth, crm_publico"
        )
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{assinatura} TO crm_robo")


def downgrade() -> None:
    for assinatura in FUNCOES:
        op.execute(f"DROP FUNCTION public.{assinatura}")
