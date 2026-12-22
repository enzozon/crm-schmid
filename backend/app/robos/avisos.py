"""Aviso no celular pelo Telegram (spec 022, regra 7).

Motivos: falha final de robô, canário falhando, precisa_login há mais de 15 min e envio
indeterminado. No máximo 1 aviso por (tenant, robô, motivo) a cada 60 min (robo_avisos).
Bradesco: 1 aviso por queda (até a próxima coleta concluída) e 1 aviso "voltou" quando ela vier.
O texto leva só o robô, o motivo, o título do catálogo e o link do CRM: nunca dados pessoais.
Sem TELEGRAM_BOT_TOKEN ou TELEGRAM_CHAT_ID no ambiente, não faz nada.

verificar() roda no laço do worker do Excelsior (a cada batimento) e olha as falhas recentes
de todos os robôs, inclusive as coletas do Bradesco.
"""

import logging
import os
import uuid

import httpx
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from app.robos.catalogo import CATALOGO

log = logging.getLogger(__name__)
logging.getLogger("httpx").setLevel(logging.WARNING)  # a URL do Telegram leva o token

LINK = "https://crm.tschmid.com.br/robos"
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
    "cadastro": "Cadastro",  # spec 044: não é robô, usa o mesmo canal
}
MOTIVOS = {
    "falha_final": "falhou",
    "canario_falhando": "canário falhando",
    "precisa_login": "precisa de login há mais de 15 min",
    "envio_indeterminado": "envio indeterminado",
    "voltou": "a coleta voltou a funcionar",
    # spec 028, regra 12: sondagem do pré-credenciamento (só o título do catálogo, nunca o CNPJ)
    "cadastro_encontrado": "cadastro encontrado — confirmar concluído no CRM",
    "aceite_atrasado": "pedido criado pela equipe há 30 dias sem o aceite da corretora",
    "cadastro_livre": "o Bradesco não mostra mais um cadastro em andamento",
}

RECENTES = text("""
    SELECT e.tenant_id,
           CASE s.seguradora WHEN 'bradesco' THEN 'bradesco_cadastro' ELSE s.seguradora END AS robo,
           CASE WHEN e.situacao = 'envio_indeterminado' THEN 'envio_indeterminado'
                ELSE 'falha_final' END AS motivo,
           coalesce(e.motivo, 'tela') AS codigo
      FROM robo_execucoes e
      JOIN pedido_seguradoras s ON (s.tenant_id, s.id) = (e.tenant_id, e.par_id)
     WHERE e.situacao IN ('revisao_manual', 'erro', 'abortada', 'envio_indeterminado',
                          'faltam_documentos')
       AND e.concluido_em > now() - interval '30 minutes'
    UNION ALL
    SELECT tenant_id, 'canario', 'canario_falhando',
           CASE WHEN NOT etapa1_ok THEN 'canario_etapa1' ELSE 'canario_fixtures' END
      FROM robo_canario_execucoes
     WHERE situacao = 'falha' AND executado_em > now() - interval '30 minutes'
    UNION ALL
    SELECT tenant_id, 'bradesco', 'falha_final', coalesce(resumo->>'codigo', 'coletor')
      FROM coletas_bradesco b
     WHERE situacao = 'erro' AND concluido_em > now() - interval '30 minutes'
       AND NOT EXISTS (SELECT 1 FROM coletas_bradesco n
                        WHERE n.tenant_id = b.tenant_id AND n.concluido_em > b.concluido_em
                          AND n.situacao = 'concluida')
    UNION ALL
    SELECT b.tenant_id, 'bradesco', 'precisa_login', 'login'
      FROM coletas_bradesco b
     WHERE b.situacao = 'precisa_login'
       AND b.concluido_em < now() - interval '15 minutes'
       AND b.concluido_em > now() - interval '24 hours'
       AND NOT EXISTS (SELECT 1 FROM coletas_bradesco n
                        WHERE n.tenant_id = b.tenant_id AND n.concluido_em > b.concluido_em
                          AND n.situacao = 'concluida')
    UNION ALL
    SELECT a.tenant_id, 'bradesco', 'voltou', 'voltou'
      FROM robo_avisos a
     WHERE a.robo = 'bradesco' AND a.enviado_em > now() - interval '7 days'
     GROUP BY a.tenant_id
    HAVING max(a.enviado_em) FILTER (WHERE a.motivo <> 'voltou')
           > coalesce(max(a.enviado_em) FILTER (WHERE a.motivo = 'voltou'), '-infinity')
       AND max(a.enviado_em) FILTER (WHERE a.motivo <> 'voltou')
           < (SELECT max(c.concluido_em) FROM coletas_bradesco c
               WHERE c.tenant_id = a.tenant_id AND c.situacao = 'concluida')
    UNION ALL
    -- spec 044: um aviso por pedido, no dia em que ele completa 30 dias sem aceite
    SELECT p.tenant_id, 'cadastro', 'aceite_atrasado', 'aceite_atrasado'
      FROM pedidos_cadastro p
     WHERE p.origem = 'equipe' AND p.criado_em <= now() - interval '30 days'
       AND p.criado_em + interval '30 days' > coalesce(
           (SELECT max(a.enviado_em) FROM robo_avisos a
             WHERE a.tenant_id = p.tenant_id AND a.robo = 'cadastro'), '-infinity')
       AND cardinality(cadastro_aguardam_aceite(p.tenant_id, p.id)) > 0
""")

REGISTRAR = text("""
    INSERT INTO robo_avisos (tenant_id, robo, motivo)
    SELECT :tenant, :robo, :motivo
     WHERE NOT EXISTS (SELECT 1 FROM robo_avisos
                        WHERE tenant_id = :tenant AND robo = :robo AND motivo = :motivo
                          AND enviado_em > now() - interval '60 minutes')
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
           AND (motivo = 'voltou') = (:motivo = 'voltou')
           AND enviado_em > coalesce(CASE WHEN :motivo = 'voltou'
               THEN (SELECT max(enviado_em) FROM robo_avisos
                      WHERE tenant_id = :tenant AND robo = 'bradesco' AND motivo <> 'voltou')
               ELSE (SELECT max(concluido_em) FROM coletas_bradesco
                      WHERE tenant_id = :tenant AND situacao = 'concluida') END,
               '-infinity'))
    RETURNING id
""")


def configuracao() -> tuple[str, str] | None:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    return (token, chat) if token and chat else None


def titulo(robo: str, codigo: str) -> str | None:
    guia = CATALOGO.get(f"{robo}.{codigo}") or CATALOGO.get(codigo)
    return guia.titulo if guia else None


def montar(robo: str, motivo: str, codigo: str) -> str:
    """Texto do aviso: só robô, motivo, título do catálogo e link (nunca dados do pedido)."""
    linhas = [f"Robô {NOMES.get(robo, robo)}: {MOTIVOS[motivo]}."]
    explicacao = titulo(robo, codigo)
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
) -> bool:
    """Envia e registra; False se não configurado, se já houve aviso igual na última hora (no
    Bradesco: na mesma queda) ou se o envio falhou (aí nada fica registrado e o próximo
    batimento tenta de novo)."""
    if configuracao() is None:
        return False
    with Session(engine) as db:
        # a trava vale até o COMMIT: outro processo espera e então vê o aviso já registrado
        db.execute(text("SELECT pg_advisory_xact_lock(hashtext('robo_avisos'))"))
        sql = REGISTRAR_BRADESCO if robo == "bradesco" else REGISTRAR
        novo = db.execute(sql, {"tenant": tenant, "robo": robo, "motivo": motivo}).first()
        enviado = novo is not None and enviar(montar(robo, motivo, codigo), cliente)
        if enviado:
            db.commit()  # sem commit, o Session fecha com ROLLBACK e o aviso não suprime nada
    return enviado


def verificar(engine: Engine, cliente: httpx.Client | None = None) -> int:
    """Avisa as falhas recentes de todos os robôs; devolve quantos avisos saíram. Nunca levanta."""
    if configuracao() is None:
        return 0
    try:
        with Session(engine) as db:
            linhas = db.execute(RECENTES).all()
        vistos: set[tuple[uuid.UUID, str, str]] = set()
        enviados = 0
        for tenant, robo, motivo, codigo in linhas:
            if (tenant, robo, motivo) in vistos:
                continue
            if motivo == "falha_final":
                guia = CATALOGO.get(f"{robo}.{codigo}") or CATALOGO.get(codigo)
                if guia is not None and guia.tipo != "tecnico":
                    continue  # dado ou bloqueio: aparece na tela, não acorda ninguém
            vistos.add((tenant, robo, motivo))
            enviados += avisar(engine, tenant, robo, motivo, codigo, cliente)
        return enviados
    except Exception as erro:  # noqa: BLE001 — o aviso nunca derruba o robô
        log.warning("aviso Telegram: verificação falhou (%s)", type(erro).__name__)
        return 0


def testar() -> int:
    """CLI telegram-teste: 0 enviado, 2 sem configuração, 1 falha."""
    if configuracao() is None:
        print("Defina TELEGRAM_BOT_TOKEN e TELEGRAM_CHAT_ID.")
        return 2
    ok = enviar(f"Teste do aviso dos robôs do CRM.\n{LINK}")
    print("Mensagem de teste enviada." if ok else "Falha no envio (veja o log).")
    return 0 if ok else 1
