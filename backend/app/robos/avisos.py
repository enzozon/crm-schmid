"""Verifica eventos e batimentos pelo timer de operação e envia avisos ao Telegram."""

import hashlib
import logging
import os
import uuid
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from app.base_corretores.dias_uteis import proxima_visita
from app.cadastros import pottencial
from app.justos.lembrete import pendentes
from app.producao import segunda_fonte
from app.producao.importacoes import ramos_sem_classificacao_da_coleta
from app.robos.batimento import LIMITES
from app.robos.catalogo import CATALOGO
from app.robos.conexao import abrir_engine
from app.settings import get_settings

log = logging.getLogger(__name__)
logging.getLogger("httpx").setLevel(logging.WARNING)  # a URL do Telegram leva o token

CRM = "https://crm.tschmid.com.br"
LINK = f"{CRM}/robos"
FUSO = ZoneInfo("America/Sao_Paulo")
SILENCIO = timedelta(hours=1)
JANELA_AVISO_RAMOS = timedelta(hours=24)
NOMES = {
    "excelsior": "Excelsior",
    "canario": "Canário",
    "bradesco": "Bradesco",
    "backup": "Backup",
    "mapfre": "MAPFRE",
    "suhai": "Suhai",
    "bradesco_cadastro": "Bradesco (cadastro)",
    "zurich": "Zurich",
    "metlife": "MetLife",
    "youse": "Youse",
    "justos": "Justos",
    "ezze": "Ezze",
    "cadastro": "Cadastro",  # spec 044: não é robô, usa o mesmo canal
    "leitura_portais": "Leitura dos portais",
}
MOTIVOS = {
    "falha_final": "falhou",
    "canario_falhando": "canário falhando",
    "precisa_login": "precisa de login há mais de 15 min",
    "envio_indeterminado": "envio indeterminado",
    "parcial": "a última coleta foi parcial",
    "mes_preso": "o mês passado ainda não fechou",
    "mes_sem_final": "um mês ficou sem a posição final",  # o texto é o de texto_mes_sem_final
    "sem_mapa": "sem Mapa novo há mais de um dia útil",
    "sem_coleta": "sem coleta concluída há mais de um dia útil",
    "filtros_bi": "os filtros do Power BI mudaram. Revise a prévia em Produção → Importar",
    "parado": "robô parado",
    "voltou": "a coleta voltou a funcionar",
    "manutencao": "em manutenção",  # #583: o texto do aviso é o de texto_manutencao
    # spec 028, regra 12: sondagem do pré-credenciamento (só o título do catálogo, nunca o CNPJ)
    "cadastro_encontrado": "cadastro encontrado — confirmar concluído no CRM",
    "aceite_atrasado": "pedido criado pela equipe há 30 dias sem o aceite da corretora",
    "cadastro_livre": "o Bradesco não mostra mais um cadastro em andamento",
    # spec 066: o código leva só seguradora, mês e quantos itens
    "conferencia_sem_explicacao": "conferência com diferença sem explicação",
    # spec 043, regra 12: só seguradoras e contagens, nunca documento ou nome
    "leitura_login": "precisa de login no portal",
    "leitura_falha": "falhou duas vezes hoje",
    "leitura_freio": "freio: novos demais, todos foram à revisão",
    "leitura_cadastros": "cadastros novos criados",
    "chrome_ocupado": "o Chrome dos robôs ficou ocupado e a leitura não rodou",
    # o mesmo Chrome visto pelo robô da Youse, que espera sem falhar (#586)
    "chrome_preso": "o Chrome dos robôs está ocupado por outro comando há mais de 90 minutos "
    "e os cadastros da Youse estão esperando. Confira se um comando de vistoria, listas, "
    "Drive, leitura dos portais ou coleta da Justos ficou aberto ou travado",
    # spec 046: só o motivo e contagens
    "justos_login": "a coleta da renda Justos precisa de login no portal",
    "justos_falha": "a coleta da renda Justos falhou e nada foi gravado",
    "justos_corretoras": "a produção da Justos por corretora não foi atualizada",
    "justos_apolices": "os cancelamentos da Justos não foram conferidos",
    "justos_prova": "a coleta da Justos foi gravada, mas falta arquivo de prova",
    "justos_mes_antigo": "a Justos veio com defeito em mês já fechado. Ele segue com os números "
    "que já tinha, e o mês atual foi atualizado",
    "justos_a_conferir": "a Justos tem venda mensal em conferência, fora das Metas. Mês ainda "
    "aberto não fecha enquanto o portal não corrigir. Quantidade por mês",
    "justos_provisorio": "a Justos ainda não fechou a comissão de mês anterior ao passado",
    # spec 048, regra 9: um por mês
    "ia_gasto": "a IA dos robôs já usou 80% do limite de gasto do mês",
    "ia_excedente": "uma chamada da IA dos robôs passou do custo previsto; confira o gasto",
    # spec 059, parte 5: o código leva só códigos, meses e contagens
    "youse_coleta_login": "Entre no portal da Youse no Chrome dos robôs",
    "youse_coleta_portal_mudou": "o portal mudou e a coleta não leu a tela",
    "youse_coleta_falha": "a coleta de produção falhou",
    "youse_coleta_nao_confere": "um mês não conferiu e ficou em prévia",
    "youse_coleta_mes_mudou": "um mês fechado mudou no portal",
    "youse_coleta_mes_perdido": "um mês antigo não veio na coleta",
    "youse_coleta_mes_fora": "um mês saiu da janela do portal sem versão fechada e não dá mais "
    "para baixar",
    # spec 060, parte 5: o código leva só o código
    "ezze_coleta_login": "entre no portal da Ezze no Chrome dos robôs",
    "ezze_coleta_portal_mudou": "o portal mudou e a coleta está parada até o ajuste",
    "ezze_coleta_falha": "a coleta de produção falhou",
}

RECENTES = text("""
    SELECT e.tenant_id,
           CASE s.seguradora WHEN 'bradesco' THEN 'bradesco_cadastro' ELSE s.seguradora END AS robo,
           CASE WHEN e.situacao = 'envio_indeterminado' THEN 'envio_indeterminado'
                ELSE 'falha_final' END AS motivo,
           coalesce(e.motivo, 'tela') AS codigo, e.par_id::text AS chave
      FROM robo_execucoes e
      JOIN pedido_seguradoras s ON (s.tenant_id, s.id) = (e.tenant_id, e.par_id)
     WHERE e.situacao IN ('revisao_manual', 'erro', 'abortada', 'envio_indeterminado',
                          'faltam_documentos')
       AND e.motivo IS DISTINCT FROM 'cancelada_pela_equipe'
       AND e.concluido_em > now() - interval '60 minutes'
    UNION ALL
    SELECT tenant_id, 'canario', 'canario_falhando',
           CASE WHEN NOT etapa1_ok THEN 'canario_etapa1' ELSE 'canario_fixtures' END, seguradora
      FROM robo_canario_execucoes
     WHERE situacao = 'falha' AND executado_em > now() - interval '60 minutes'
    UNION ALL
    SELECT tenant_id, 'bradesco', 'falha_final', coalesce(resumo->>'codigo', 'coletor'), ''
      FROM coletas_bradesco b
     WHERE situacao = 'erro' AND concluido_em > now() - interval '60 minutes'
       AND NOT EXISTS (SELECT 1 FROM coletas_bradesco n
                        WHERE n.tenant_id = b.tenant_id AND n.concluido_em > b.concluido_em
                          AND n.situacao IN ('concluida', 'manutencao'))
    UNION ALL
    SELECT b.tenant_id, 'bradesco', 'precisa_login', 'login', ''
      FROM coletas_bradesco b
     WHERE b.situacao = 'precisa_login'
       AND b.concluido_em < now() - interval '15 minutes'
       AND b.concluido_em > now() - interval '24 hours'
       AND NOT EXISTS (SELECT 1 FROM coletas_bradesco n
                        WHERE n.tenant_id = b.tenant_id AND n.concluido_em > b.concluido_em
                          AND n.situacao IN ('concluida', 'manutencao'))
    UNION ALL
    SELECT b.tenant_id, 'bradesco', 'parcial', coalesce(resumo->>'codigo', 'coletor'), ''
      FROM coletas_bradesco b
     WHERE b.situacao = 'parcial' AND b.concluido_em IS NOT NULL
       AND NOT EXISTS (SELECT 1 FROM coletas_bradesco n
                        WHERE n.tenant_id = b.tenant_id AND n.concluido_em > b.concluido_em
                          AND n.situacao IN ('concluida', 'erro', 'precisa_login', 'manutencao'))
    UNION ALL
    SELECT u.tenant_id, 'bradesco', 'manutencao', coalesce(u.resumo->>'manutencao_ate', ''), ''
      FROM (SELECT DISTINCT ON (tenant_id) tenant_id, situacao, resumo, concluido_em
              FROM coletas_bradesco WHERE situacao NOT IN ('pendente', 'rodando')
             ORDER BY tenant_id, concluido_em DESC NULLS LAST, id DESC) u
     WHERE u.situacao = 'manutencao' AND u.concluido_em > now() - interval '24 hours'
    UNION ALL
    SELECT a.tenant_id, 'bradesco', 'voltou', 'voltou', ''
      FROM robo_avisos a
     WHERE a.robo = 'bradesco' AND a.chave = ''
       AND a.motivo IN ('falha_final', 'precisa_login', 'parcial', 'manutencao', 'voltou')
       AND a.enviado_em > now() - interval '7 days'
     GROUP BY a.tenant_id
    HAVING max(a.enviado_em) FILTER (WHERE a.motivo <> 'voltou')
           > coalesce(max(a.enviado_em) FILTER (WHERE a.motivo = 'voltou'), '-infinity')
       AND max(a.enviado_em) FILTER (WHERE a.motivo <> 'voltou')
           < (SELECT max(c.concluido_em) FROM coletas_bradesco c
               WHERE c.tenant_id = a.tenant_id AND c.situacao = 'concluida')
    UNION ALL
    -- spec 044: um aviso por pedido, no dia em que ele completa 30 dias sem aceite
    SELECT p.tenant_id, 'cadastro', 'aceite_atrasado', 'aceite_atrasado', p.id::text
      FROM pedidos_cadastro p
     WHERE p.origem = 'equipe' AND p.criado_em <= now() - interval '30 days'
       AND NOT EXISTS (SELECT 1 FROM robo_avisos a
                        WHERE a.tenant_id = p.tenant_id AND a.robo = 'cadastro'
                          AND a.chave = p.id::text)
       AND cardinality(cadastro_aguardam_aceite(p.tenant_id, p.id)) > 0
""")

REGISTRAR = text("""
    INSERT INTO robo_avisos (tenant_id, robo, motivo, chave)
    SELECT :tenant, :robo, :motivo, :chave
     WHERE NOT EXISTS (SELECT 1 FROM robo_avisos
                        WHERE tenant_id = :tenant AND robo = :robo AND motivo = :motivo
                          AND chave = :chave AND enviado_em >= :desde)
    RETURNING id
""")

# Bradesco: a queda (qualquer motivo ≠ voltou) vale até a próxima coleta concluída; o "voltou",
# até a próxima queda avisada. A régua é concluido_em, a mesma do RECENTES.
REGISTRAR_BRADESCO = text("""
    INSERT INTO robo_avisos (tenant_id, robo, motivo)
    SELECT :tenant, 'bradesco', :motivo
     WHERE NOT EXISTS (
        SELECT 1 FROM robo_avisos
         WHERE tenant_id = :tenant AND robo = 'bradesco'
           AND chave = '' AND motivo IN ('falha_final', 'precisa_login', 'voltou')
           AND (motivo = 'voltou') = (:motivo = 'voltou')
           AND enviado_em > coalesce(CASE WHEN :motivo = 'voltou'
               THEN (SELECT max(enviado_em) FROM robo_avisos
                      WHERE tenant_id = :tenant AND robo = 'bradesco' AND chave = ''
                        AND motivo IN ('falha_final', 'precisa_login', 'parcial', 'manutencao'))
               ELSE (SELECT max(concluido_em) FROM coletas_bradesco
                      WHERE tenant_id = :tenant
                        AND situacao IN ('concluida', 'manutencao')) END,
               '-infinity'))
    RETURNING id
""")


# Uma vez por manutenção: até a próxima coleta que trouxer dados (#583).
REGISTRAR_MANUTENCAO = text("""
    INSERT INTO robo_avisos (tenant_id, robo, motivo)
    SELECT :tenant, 'bradesco', :motivo
     WHERE NOT EXISTS (
        SELECT 1 FROM robo_avisos
         WHERE tenant_id = :tenant AND robo = 'bradesco' AND chave = '' AND motivo = :motivo
           AND enviado_em > coalesce((SELECT max(concluido_em) FROM coletas_bradesco
                WHERE tenant_id = :tenant AND situacao IN ('concluida', 'parcial')), '-infinity'))
    RETURNING id
""")


def texto_manutencao(ate: str | None) -> str:
    """ "Bradesco em manutenção até 27/12"; sem data anunciada, sem o "até"."""
    fim = f" até {date.fromisoformat(ate):%d/%m}" if ate else ""
    return f"Bradesco em manutenção{fim}"


def manutencao_bradesco(db: Session) -> str | None:
    """Texto para as telas quando a última coleta achou o portal em manutenção e o keep-alive
    ainda não viu o portal de volta."""
    ultima = db.execute(
        text("""
        SELECT situacao, resumo->>'manutencao_ate' AS ate, concluido_em FROM coletas_bradesco
         WHERE situacao NOT IN ('pendente', 'rodando')
         ORDER BY concluido_em DESC NULLS LAST, id DESC LIMIT 1
    """)
    ).one_or_none()
    if ultima is None or ultima.situacao != "manutencao":
        return None
    sessao = db.execute(
        text(
            "SELECT resultado, ultimo_em FROM robos_saude()"
            " WHERE robo = 'bradesco' AND etapa = 'sessao'"
        )
    ).one_or_none()
    if sessao and sessao.resultado in ("ok", "login") and sessao.ultimo_em > ultima.concluido_em:
        return None
    return texto_manutencao(ultima.ate)


# A coleta e o cadastro Bradesco usam processos distintos. O vínculo com o tenant vem da
# configuração ou do histórico da coleta. Os batimentos são dos serviços da máquina.
BATIMENTOS = text("""
    WITH cadastro AS (
        SELECT tenant_id, CASE seguradora WHEN 'bradesco' THEN 'bradesco_cadastro'
                                         ELSE seguradora END AS robo FROM seguradora_config
        UNION SELECT tenant_id, 'canario' FROM seguradora_config WHERE seguradora = 'excelsior'
        UNION SELECT id, 'backup' FROM inquilinos
        UNION SELECT tenant_id, 'bradesco' FROM seguradora_config WHERE seguradora = 'bradesco'
        UNION SELECT tenant_id, 'bradesco' FROM coletas_bradesco
    )
    SELECT c.tenant_id, b.robo, b.etapa, b.resultado, b.ultimo_em, b.proxima_em,
           coalesce(b.resultado_desde, b.ultimo_em) AS desde
      FROM cadastro c JOIN robo_batimentos b USING (robo)
""")

ATUALIZACOES = text("""
    WITH uso AS (
        SELECT tenant_id, min(criado_em) AS inicio,
               max(concluido_em) FILTER (WHERE situacao = 'concluida') AS coleta
          FROM coletas_bradesco GROUP BY tenant_id
    ), mapas AS (
        SELECT tenant_id, max(confirmado_em) AS mapa
          FROM importacoes_producao
         WHERE fonte IN ('mapa_pdf', 'bi_xlsx') AND seguradora = 'bradesco'
           AND situacao = 'ativo' GROUP BY tenant_id
    ), cadastro AS (
        SELECT tenant_id, atualizado_em FROM seguradora_config WHERE seguradora = 'bradesco'
    )
    SELECT tenant_id,
           coalesce(m.mapa, u.inicio, c.atualizado_em) AS mapa,
           coalesce(u.coleta, u.inicio, m.mapa, c.atualizado_em) AS coleta
      FROM uso u FULL JOIN mapas m USING (tenant_id)
                 FULL JOIN cadastro c USING (tenant_id)
""")

PUBLICACOES = text("""
    WITH publicacoes AS (
        SELECT b.tenant_id, b.id, b.concluido_em,
               sum((f.item ->> 'pendencias')::int) FILTER (
                   WHERE f.item ->> 'situacao' = 'publicada') AS pendencias
          FROM coletas_bradesco b
          CROSS JOIN LATERAL jsonb_each(b.resumo) AS r(fonte, valor)
          CROSS JOIN LATERAL jsonb_array_elements(
              CASE WHEN jsonb_typeof(r.valor) = 'array' THEN r.valor
                   ELSE jsonb_build_array(r.valor) END
          ) AS f(item)
         WHERE b.concluido_em IS NOT NULL
           AND r.fonte IN ('bi_xlsx', 'mapa_pdf', 'premio_aceito_xls', 'api_bradesco')
         GROUP BY b.tenant_id, b.id, b.concluido_em
    )
    SELECT DISTINCT ON (tenant_id) tenant_id, id, pendencias
      FROM publicacoes WHERE pendencias IS NOT NULL
     ORDER BY tenant_id, concluido_em DESC, id DESC
""")

FILTROS_BI = text("""
    SELECT DISTINCT tenant_id FROM coletas_bradesco
     WHERE concluido_em >= :desde AND (
        resumo @> '{"bi_xlsx":[{"filtros_bi_alterados": true}]}' OR
        resumo @> '{"bi_xlsx":{"filtros_bi_alterados": true}}'
     )
""")

# Último corte publicado antes deste mês, de quem já tem corte deste mês. O Prêmio Aceito fica
# fora: a referência dele é o dia 1º da competência, não um corte.
CORTES_ANTERIORES = text("""
    SELECT tenant_id, max(referencia) FILTER (WHERE referencia < :mes) AS ultimo
      FROM importacoes_producao
     WHERE seguradora = 'bradesco' AND situacao = 'ativo' AND fonte IN ('mapa_pdf', 'bi_xlsx')
     GROUP BY tenant_id
    HAVING max(referencia) >= :mes AND min(referencia) < :mes
""")

TRAVA_AVISOS = text("SELECT pg_advisory_xact_lock(hashtext('robo_avisos'))")


def _atrasou(atualizacao: datetime | None, agora: datetime) -> bool:
    if atualizacao is None:
        return False
    local = atualizacao.astimezone(FUSO)
    limite = proxima_visita(local.date(), 1)
    return limite is not None and agora > datetime.combine(limite, local.time(), tzinfo=FUSO)


def _avisar_pendencias(engine: Engine, cliente: httpx.Client | None) -> int:
    with Session(engine) as db, db.begin():
        db.execute(TRAVA_AVISOS)
        enviados = 0
        for tenant, coleta, total in db.execute(PUBLICACOES):
            anterior = db.execute(
                text("""
                    SELECT (resumo ->> 'pendencias_avisadas')::int
                      FROM coletas_bradesco
                     WHERE tenant_id = :tenant AND resumo ? 'pendencias_avisadas'
                     ORDER BY concluido_em DESC, id DESC LIMIT 1
                """),
                {"tenant": tenant},
            ).scalar_one_or_none()
            if total == anterior:
                continue
            if total:
                if not enviar(
                    f"Robô Bradesco: {total} pendência(s) de vínculo.\n"
                    f"{CRM}/producao/nao-vinculados",
                    cliente,
                ):
                    continue
                enviados += 1
            db.execute(
                text("""
                    UPDATE coletas_bradesco SET resumo = jsonb_set(
                        resumo, '{pendencias_avisadas}', to_jsonb(CAST(:total AS bigint)))
                     WHERE tenant_id = :tenant AND id = :coleta
                """),
                {"tenant": tenant, "coleta": coleta, "total": total},
            )
    return enviados


def texto_mes_sem_final(mes: str, ultimo: str) -> str:
    return (
        f"Robô Bradesco: {date.fromisoformat(mes):%m/%Y} ficou sem a posição final. A última "
        f"posição publicada é de {date.fromisoformat(ultimo):%d/%m/%Y}, e o mês teve dia útil "
        f"depois dela.\nO CRM não completou nenhum valor.\n{LINK}"
    )


def _avisar_mes_sem_final(engine: Engine, cliente: httpx.Client | None, hoje: date) -> int:
    """Uma vez por mês: o mês passado terminou sem corte no último dia útil. Só avisa."""
    novo = hoje.replace(day=1)
    passado = (novo - timedelta(days=1)).replace(day=1)
    with Session(engine) as db:
        cortes = db.execute(CORTES_ANTERIORES, {"mes": novo}).all()
    enviados = 0
    for tenant, ultimo in cortes:
        # o dia útil seguinte ao último corte já cai no mês novo: o mês fechou completo
        seguinte = proxima_visita(ultimo, 1)
        if seguinte is None or seguinte >= novo:
            continue
        enviados += avisar(
            engine,
            tenant,
            "bradesco",
            "mes_sem_final",
            ultimo.isoformat(),
            cliente,
            chave=passado.isoformat(),
            desde=datetime.min.replace(tzinfo=FUSO),
        )
    return enviados


def _lembrar_justos(engine: Engine, cliente: httpx.Client | None, agora: datetime) -> int:
    """Um aviso por titular por dia útil (a data vai na chave); se o envio falhar, nada fica
    registrado e o próximo ciclo tenta de novo."""
    hoje = agora.astimezone(FUSO).date()
    enviados = 0
    with Session(engine) as db:
        achados = pendentes(db, hoje)
    for tenant in dict.fromkeys(t for t, _ in achados):
        with Session(engine) as db:
            db.execute(TRAVA_AVISOS)
            titulares = [u for t, u in achados if t == tenant]
            novos = [
                db.execute(
                    REGISTRAR,
                    {
                        "tenant": tenant,
                        "robo": "leitura_portais",  # canal comum, aceito por robo_avisos
                        "motivo": "justos_publicar",
                        "chave": f"{hoje}:{u}",
                        "desde": datetime.min.replace(tzinfo=FUSO),
                    },
                ).first()
                for u in titulares
            ]
            if any(novos) and enviar(
                f"Justos: {len(titulares)} titular(es) com o mês sem publicar nas Metas.\n"
                f"{CRM}/producao/justos",
                cliente,
            ):
                db.commit()
                enviados += 1
    return enviados


def _avisar_conferencia(engine: Engine, cliente: httpx.Client | None) -> int:
    """Spec 066: uma vez por conjunto de diferenças (a impressão vai na chave)."""
    enviados = 0
    try:
        with Session(engine) as db:
            achados = segunda_fonte.sem_explicacao(db)
    except Exception as erro:  # noqa: BLE001 — não segura os outros avisos
        log.warning("aviso Telegram: conferência falhou (%s)", type(erro).__name__)
        return 0
    for tenant, seguradora, mes, itens, impressao in achados:
        try:
            enviados += avisar(
                engine,
                tenant,
                "leitura_portais",  # canal comum, aceito por robo_avisos
                "conferencia_sem_explicacao",
                f"{NOMES[seguradora]} {mes:%m/%Y}: {itens} item(ns).",
                cliente,
                chave=f"{seguradora}:{mes:%Y-%m}:{impressao}",
                desde=datetime.min.replace(tzinfo=FUSO),
            )
        except Exception as erro:  # noqa: BLE001 — um aviso ruim não segura os outros
            log.warning("aviso Telegram: conferência falhou (%s)", type(erro).__name__)
    return enviados


def _avisar_fichas_pottencial(engine: Engine, cliente: httpx.Client | None) -> int:
    """#650: um aviso por usuário a cada 24 h; o id dele vai só na chave, nunca no texto."""
    enviados = 0
    try:
        with Session(engine) as db:
            achados = pottencial.muitas_fichas(db)
        for tenant, usuario, total in achados:
            enviados += avisar(
                engine,
                tenant,
                "cadastro",
                "fichas_pottencial",
                str(total),
                cliente,
                chave=str(usuario),
                desde=datetime.now(FUSO) - timedelta(hours=24),
            )
    except Exception as erro:  # noqa: BLE001 — não segura os outros avisos
        log.warning("aviso Telegram: fichas da Pottencial falhou (%s)", type(erro).__name__)
    return enviados


def _avisar_ramos(engine: Engine, cliente: httpx.Client | None, agora: datetime) -> int:
    try:
        with Session(engine) as db:
            achados = ramos_sem_classificacao_da_coleta(db, agora - JANELA_AVISO_RAMOS)
    except Exception as erro:  # noqa: BLE001 — a leitura não segura os outros avisos
        log.warning("aviso Telegram: leitura de ramos falhou (%s)", type(erro).__name__)
        return 0
    enviados = 0
    for tenant, parcelas, ramos in achados:
        chave = hashlib.sha256(",".join(ramos).encode()).hexdigest()
        lista = ", ".join(ramos[:10])
        resto = f" e mais {len(ramos) - 10}" if len(ramos) > 10 else ""
        try:
            enviados += avisar(
                engine,
                tenant,
                "bradesco",
                "ramo_sem_classificacao",
                f"{parcelas} parcela(s) de ramo sem classificação (ramo interno: {lista}{resto}).",
                cliente,
                chave=chave,
                desde=datetime.min.replace(tzinfo=FUSO),
            )
        except Exception as erro:  # noqa: BLE001 — outro tenant ainda pode receber o aviso
            log.warning("aviso Telegram: aviso de ramos falhou (%s)", type(erro).__name__)
    return enviados


def configuracao() -> tuple[str, str] | None:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    return (token, chat) if token and chat else None


def titulo(robo: str, codigo: str) -> str | None:
    guia = CATALOGO.get(f"{robo}.{codigo}") or CATALOGO.get(codigo)
    return guia.titulo if guia else None


def montar(robo: str, motivo: str, codigo: str, chave: str = "") -> str:
    """Texto do aviso: só robô, motivo, título do catálogo e link (nunca dados do pedido)."""
    if motivo == "manutencao":  # código = data de fim (ou vazio)
        return f"{texto_manutencao(codigo or None)}\n{LINK}"
    if motivo == "mes_sem_final":  # chave = mês; código = último corte
        return texto_mes_sem_final(chave, codigo)
    if motivo == "fichas_pottencial":  # código = quantidade de pedidos
        return (
            f"Cadastro: um usuário abriu a ficha da Pottencial de {codigo} pedidos diferentes "
            f"em {pottencial.JANELA_MINUTOS} minutos.\nQuem abriu e quando está registrado no "
            "banco; a tela Auditoria ainda não mostra."
        )
    if motivo == "ramo_sem_classificacao":
        return (
            f"Robô Bradesco: {codigo}\n"
            "Revise o de-para em Produção → Bradesco → Ramos internos.\n"
            f"{CRM}/producao/bradesco/ramos-internos"
        )
    descricao = MOTIVOS[motivo]
    if robo == "youse" and motivo == "precisa_login":
        descricao = "precisa de login"
    seguradora = f" ({NOMES.get(chave, chave)})" if robo == "canario" and chave else ""
    linhas = [f"Robô {NOMES.get(robo, robo)}{seguradora}: {descricao}."]
    coleta = motivo.startswith(("youse_coleta_", "ezze_coleta_"))
    # código = seguradoras e contagens (leitura_portais._avisar) ou código da coleta (e mês)
    if robo == "leitura_portais" or coleta:
        linhas.append(codigo)
    explicacao = None if coleta else titulo(robo, codigo)  # o catálogo é do cadastro
    if explicacao:
        linhas.append(explicacao)
    linhas.append(LINK)
    return "\n".join(linhas)


def enviar(texto: str, cliente: httpx.Client | None = None) -> bool:
    cfg = configuracao()
    if cfg is None:
        return False
    token, chat = cfg
    proprio = cliente is None
    # IPv4 + nova tentativa: no WSL o IPv6 não tem rota e o httpx não recua sozinho (#228)
    http = cliente or httpx.Client(
        timeout=10.0, transport=httpx.HTTPTransport(local_address="0.0.0.0", retries=2)
    )
    try:
        resposta = http.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat, "text": texto, "disable_web_page_preview": True},
        )
        resposta.raise_for_status()
        return True
    except Exception as erro:  # noqa: BLE001 — a mensagem pode levar a URL (com token): só o tipo
        log.warning("aviso Telegram: falha no envio (%s)", type(erro).__name__)
        return False
    finally:
        if proprio:
            http.close()


def avisar(
    engine: Engine,
    tenant: uuid.UUID,
    robo: str,
    motivo: str,
    codigo: str,
    cliente: httpx.Client | None = None,
    *,
    chave: str = "",
    desde: datetime | None = None,
) -> bool:
    """Envia e registra; False se não configurado, se já houve aviso igual na última hora (no
    Bradesco: na mesma queda) ou se o envio falhou (aí nada fica registrado e o próximo
    batimento tenta de novo)."""
    if configuracao() is None:
        return False
    with Session(engine) as db:
        # a trava vale até o COMMIT: outro processo espera e então vê o aviso já registrado
        db.execute(TRAVA_AVISOS)
        sql = REGISTRAR
        if (
            robo == "bradesco"
            and not chave
            and motivo in ("falha_final", "precisa_login", "voltou")
        ):
            sql = REGISTRAR_BRADESCO
        elif motivo == "manutencao":
            sql = REGISTRAR_MANUTENCAO
        novo = db.execute(
            sql,
            {
                "tenant": tenant,
                "robo": robo,
                "motivo": motivo,
                "chave": chave,
                "desde": desde or datetime.now(FUSO) - SILENCIO,
            },
        ).first()
        enviado = novo is not None and enviar(montar(robo, motivo, codigo, chave), cliente)
        if enviado:
            db.commit()  # sem commit, o Session fecha com ROLLBACK e o aviso não suprime nada
    return enviado


def verificar(engine: Engine, cliente: httpx.Client | None = None) -> int:
    """Avisa as falhas recentes de todos os robôs; devolve quantos avisos saíram. Nunca levanta."""
    if configuracao() is None:
        return 0
    # primeiro e com try próprio: falha nas etapas abaixo não cala este aviso
    enviados = _avisar_fichas_pottencial(engine, cliente)
    try:
        with Session(engine) as db:
            agora = db.execute(text("SELECT now()")).scalar_one().astimezone(FUSO)
            hoje = datetime.combine(agora.date(), time.min, tzinfo=FUSO)
            linhas = db.execute(RECENTES).all()
            batimentos = db.execute(BATIMENTOS).all()
            atualizacoes = db.execute(ATUALIZACOES).all()
            filtros = db.execute(FILTROS_BI, {"desde": hoje}).scalars().all()
        vistos: set[tuple[uuid.UUID, str, str, str]] = set()
        for tenant, robo, motivo, codigo, chave in linhas:
            evento = (tenant, robo, motivo, chave)
            if evento in vistos:
                continue
            if motivo == "falha_final":
                guia = CATALOGO.get(f"{robo}.{codigo}") or CATALOGO.get(codigo)
                if guia is not None and guia.tipo != "tecnico":
                    continue  # dado ou bloqueio aparece no cartão
            vistos.add(evento)
            enviados += avisar(
                engine,
                tenant,
                robo,
                motivo,
                codigo,
                cliente,
                chave=chave,
                desde=hoje if motivo == "parcial" else None,
            )
        for b in batimentos:
            if b.etapa == "sessao":
                espera = timedelta(minutes=15 if b.robo == "bradesco" else 0)
                if b.resultado == "login" and agora - b.desde >= espera:
                    enviados += avisar(
                        engine,
                        b.tenant_id,
                        b.robo,
                        "precisa_login",
                        "",
                        cliente,
                        chave="sessao",
                        desde=b.desde,
                    )
                continue
            if b.robo not in LIMITES:
                continue
            prazo = (
                b.proxima_em + timedelta(minutes=10)
                if b.robo == "canario" and b.proxima_em
                else b.ultimo_em + LIMITES[b.robo]
            )
            if agora >= prazo:
                enviados += avisar(
                    engine, b.tenant_id, b.robo, "parado", "", cliente, desde=b.ultimo_em
                )
        # a linha da coleta vale 24 h; o keep-alive diz se a manutenção continua (fim de semana)
        parados_de_proposito = {t for t, _, motivo, _, _ in linhas if motivo == "manutencao"} | {
            b.tenant_id
            for b in batimentos
            if (b.robo, b.etapa, b.resultado) == ("bradesco", "sessao", "manutencao")
            and agora - b.ultimo_em < timedelta(hours=1)
        }
        for r in atualizacoes:
            if r.tenant_id in parados_de_proposito:
                continue
            for motivo, atualizacao in (("sem_mapa", r.mapa), ("sem_coleta", r.coleta)):
                if _atrasou(atualizacao, agora):
                    enviados += avisar(
                        engine, r.tenant_id, "bradesco", motivo, "", cliente, desde=hoje
                    )
        for tenant in filtros:
            enviados += avisar(engine, tenant, "bradesco", "filtros_bi", "", cliente, desde=hoje)
        enviados += _avisar_mes_sem_final(engine, cliente, agora.date())
        enviados += _avisar_pendencias(engine, cliente)
        enviados += _avisar_conferencia(engine, cliente)
        enviados += _avisar_ramos(engine, cliente, agora)
        # por último: falha no lembrete não segura os avisos dos robôs
        return enviados + _lembrar_justos(engine, cliente, agora)
    except Exception as erro:  # noqa: BLE001 — o aviso nunca derruba o robô
        log.warning("aviso Telegram: verificação falhou (%s)", type(erro).__name__)
        return enviados


def testar() -> int:
    """CLI telegram-teste: 0 enviado, 2 sem configuração, 1 falha."""
    if configuracao() is None:
        print("Defina TELEGRAM_BOT_TOKEN e TELEGRAM_CHAT_ID.")
        return 2
    ok = enviar(f"Teste do aviso dos robôs do CRM.\n{LINK}")
    print("Mensagem de teste enviada." if ok else "Falha no envio (veja o log).")
    return 0 if ok else 1


def main() -> int:
    logging.basicConfig(level=logging.WARNING)
    engine = abrir_engine(get_settings().migration_database_url)
    if engine is None:
        log.error("Defina MIGRATION_DATABASE_URL (papel crm_owner).")
        return 2
    try:
        verificar(engine)
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
