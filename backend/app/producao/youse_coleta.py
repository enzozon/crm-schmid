"""Gravador da coleta da Youse (spec 059, parte 3): uv run python -m app.cli youse-coleta

Sem navegador e com o papel crm_owner: pega a trava do Chrome dos robôs, chama o coletor
(`app.producao.youse_coletor`) sem credencial nenhuma, compara o pacote com o banco e importa em
nome de um gestor. A saída e o estado levam só códigos, meses e situações.
"""

import calendar
import json
import logging
import os
import re
import signal
import subprocess
import sys
from collections.abc import Callable, Sequence
from datetime import date, datetime, time, timedelta
from pathlib import Path
from time import monotonic
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from bot_youse_renda.contrato_crm import CARDS, LoteYouse, MesYouse
from bot_youse_renda.rodada import meses_da_rodada, ultimo_dia
from fastapi import HTTPException
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.cadastros import codigo_email, listas
from app.cadastros.leitura_gravador import avisar_login_unico
from app.cadastros.listas import FalhaLista
from app.cadastros.vistoria import FalhaVistoria, _tenant
from app.db import sqlalchemy_url
from app.producao import segunda_fonte_youse
from app.producao.revincular import abrir_sessao, fechar_sessao
from app.producao.youse import MAX_PACOTE, _abrir, importar_pacote
from app.producao.youse_coletor import PASTA, PRAZO_S
from app.robos import avisos
from app.settings import get_settings

COMANDO = [sys.executable, "-m", "app.producao.youse_coletor"]
RAIZ = Path(__file__).resolve().parents[2]
# Só isto passa ao coletor: lista do que entra, para um segredo novo nunca ir junto.
# WSL_*: o coletor abre o Chrome do Windows quando ele está fechado
AMBIENTE = (
    "PATH", "HOME", "LANG", "LC_ALL", "TZ", "PYTHONPATH", "PYTHONDONTWRITEBYTECODE",
    "WSL_INTEROP", "WSL_DISTRO_NAME", "CRM_YOUSE_DL", "CRM_YOUSE_DL_WIN",
)  # fmt: skip
PRAZO_COLETOR_S = PRAZO_S + 5 * 60  # o coletor para sozinho antes; isto pega o que travou
ENCERRAR_S = 60  # do SIGTERM ao SIGKILL: tempo de fechar a aba
ESPERA_CHROME_S = 600
TENTATIVAS_DIA = 2
MESES_NO_PORTAL = 6  # inteiros, contando o corrente
PERDIDO = "mes_antigo_perdido"  # coleta publicada, mas incompleta: a segunda rodada tenta de novo
_CODIGO = re.compile(r"[A-Za-z_]+(:[A-Za-z_]+)*")  # o mesmo formato que o banco aceita
_HOJE = "(now() AT TIME ZONE 'America/Sao_Paulo')::date"
FUSO = ZoneInfo("America/Sao_Paulo")
SEMPRE = datetime.min.replace(tzinfo=FUSO)  # `desde` do aviso que sai uma vez só
_SEM_SESSAO = ("navegador_sem_login", "escolha_de_usuario")
_TELA = ("janela_ausente", "tela_inesperada", "assessoria_ausente", "leitura_invalida")
log = logging.getLogger(__name__)


class FalhaGravador(RuntimeError):
    """A mensagem é só um código."""


def _codigo(valor: object) -> str:
    """O que veio do coletor só segue adiante se tiver cara de código."""
    if isinstance(valor, str) and len(valor) <= 80 and _CODIGO.fullmatch(valor):
        return valor
    return "coletor_sem_codigo"


# --- meses ---


def _inicio_janela(ref: date) -> date:
    """Primeiro mês que o portal ainda devolve inteiro."""
    total = ref.year * 12 + ref.month - 1 - (MESES_NO_PORTAL - 1)
    return date(total // 12, total % 12 + 1, 1)


def _inicio_janela_dias(ref: date) -> date:
    """Limite diário estimado pela janela móvel de seis meses (spec 059)."""
    hoje = ref + timedelta(days=1)
    total = hoje.year * 12 + hoje.month - 1 - MESES_NO_PORTAL
    ano, mes_idx = divmod(total, 12)
    mes = mes_idx + 1
    return date(ano, mes, min(hoje.day, calendar.monthrange(ano, mes)[1]))


def meses_a_pedir(ref: date, fechados: set[date]) -> list[str]:
    """Anterior e corrente sempre; depois os antigos que faltam, do que sai primeiro do portal."""
    principais = [m[0] for m in meses_da_rodada(ref)]
    janela = meses_da_rodada(ref, _inicio_janela(ref))
    antigos = [m[0] for m in janela if m[0] not in principais and m[0] not in fechados]
    return [f"{m:%Y-%m}" for m in principais + antigos]


def _fechados(engine: Engine, tenant: UUID) -> set[date]:
    with engine.begin() as conn:
        return set(
            conn.execute(
                text(
                    "SELECT competencia FROM producao_youse_mensal"
                    " WHERE tenant_id = :t AND situacao = 'ativo' AND fechado"
                    " UNION"
                    " SELECT competencia FROM producao_youse_arquivo WHERE tenant_id = :t"
                ),
                {"t": tenant},
            ).scalars()
        )


def _do_arquivo(conn: Connection, tenant: UUID) -> set[date]:
    return set(
        conn.execute(
            text("SELECT competencia FROM producao_youse_arquivo WHERE tenant_id = :t"),
            {"t": tenant},
        ).scalars()
    )


def _regras_mes(mes: MesYouse, do_arquivo: set[date]) -> list[str]:
    regras = list(mes.regras_falhas)
    if mes.competencia in do_arquivo and "mes_ja_veio_do_arquivo" not in regras:
        regras.append("mes_ja_veio_do_arquivo")
    return regras


def _dias_a_pedir_conn(
    conn: Connection,
    tenant: UUID,
    ref: date,
    *,
    so_dias: bool,
    meses_pedidos: Sequence[str] = (),
) -> list[str]:
    inicio = _inicio_janela_dias(ref)
    primeiro_mes = inicio.replace(day=1)
    do_arquivo = _do_arquivo(conn, tenant)
    meses_guardados = conn.execute(
        text(
            "SELECT competencia, max(periodo_fim) FILTER (WHERE situacao = 'ativo') AS corte"
            " FROM producao_youse_mensal WHERE tenant_id = :t AND situacao IN ('ativo', 'previa')"
            " AND competencia >= :ini AND competencia <= :fim GROUP BY competencia"
        ),
        {"t": tenant, "ini": primeiro_mes, "fim": ref.replace(day=1)},
    ).all()
    cortes = {r.competencia: r.corte for r in meses_guardados}
    limite_por_mes: dict[date, date] = {
        comp: min(corte, ref)
        for comp, corte in cortes.items()
        if corte is not None and comp not in do_arquivo
    }
    if not so_dias:
        for mes_str in meses_pedidos:
            comp = date.fromisoformat(f"{mes_str}-01")
            if comp in do_arquivo or not primeiro_mes <= comp <= ref:
                continue
            if comp in cortes and cortes[comp] is None:
                continue  # só prévia: os dias seriam descartados
            # O pacote desta rodada ainda pode publicar o mês ou levar o corte até ontem.
            limite_por_mes[comp] = min(
                comp.replace(day=calendar.monthrange(comp.year, comp.month)[1]), ref
            )
    if not limite_por_mes:
        return []
    try:
        with conn.begin_nested(), Session(bind=conn) as db:
            faltam = segunda_fonte_youse.dias_faltantes(
                db, tenant, limite_por_mes, incluir_divergentes=not so_dias, desde=inicio
            )
            return [d.isoformat() for d in faltam]
    except Exception as erro:  # noqa: BLE001 — regra 12: os meses seguem; só o tipo no log
        log.warning("dias da Youse não calculados (%s)", type(erro).__name__)
        return []


def _dias_a_pedir(
    engine: Engine,
    tenant: UUID,
    ref: date,
    *,
    so_dias: bool,
    meses_pedidos: Sequence[str] = (),
) -> list[str]:
    with engine.begin() as conn:
        return _dias_a_pedir_conn(conn, tenant, ref, so_dias=so_dias, meses_pedidos=meses_pedidos)


# --- coletor ---


def _chamar(meses: list[str], pode_entrar: bool, dias: list[str] | None = None) -> dict[str, Any]:
    ambiente = {k: os.environ[k] for k in AMBIENTE if k in os.environ}
    ambiente["APP_ENV"] = get_settings().app_env
    comando = [*COMANDO]
    if meses:
        comando.extend(["--meses", ",".join(meses)])
    if dias:
        comando.extend(["--dias", ",".join(dias)])
    if pode_entrar:
        comando.append("--pode-entrar")
    limite = monotonic() + PRAZO_COLETOR_S
    with codigo_email.AtendenteCodigo("youse" if pode_entrar else None, limite) as atendente:
        try:
            processo = subprocess.Popen(
                comando + atendente.argumentos,
                cwd=RAIZ,
                env=ambiente,
                stdin=atendente.stdin,
                pass_fds=atendente.fds,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,  # pode citar conteúdo da tela
                start_new_session=True,  # Ctrl-C chega só aqui; o coletor recebe um SIGTERM
            )
        except OSError:
            raise FalhaGravador("coletor_nao_abriu") from None
        try:
            atendente.atender()
            saida, _ = processo.communicate(timeout=max(0.0, limite - monotonic()))
        except subprocess.TimeoutExpired:
            raise FalhaGravador("prazo_esgotado") from None
        finally:  # também quando este processo é interrompido
            if processo.poll() is None:
                _encerrar(processo)
    try:
        resposta = json.loads(saida)
    except ValueError:
        resposta = None
    if not isinstance(resposta, dict):
        raise FalhaGravador("coletor_sem_resposta")
    return resposta


def _encerrar(processo: subprocess.Popen[bytes]) -> None:
    # outro sinal agora soltaria a trava do Chrome com o coletor vivo
    anteriores = {s: signal.signal(s, signal.SIG_IGN) for s in (signal.SIGTERM, signal.SIGINT)}
    try:
        processo.terminate()
        try:
            processo.communicate(timeout=ENCERRAR_S)
        except subprocess.TimeoutExpired:
            processo.kill()
            processo.communicate()
    finally:
        for sinal, tratador in anteriores.items():
            signal.signal(sinal, tratador)


def _coletar(
    engine: Engine,
    tenant: UUID,
    meses: list[str],
    dias: list[str] | None = None,
) -> tuple[bytes | None, dict[str, str], dict[date, dict[str, str]], dict[str, str]]:
    """(pacote, meses antigos perdidos, dias lidos, dias perdidos). Quem chama segura a trava."""
    antes_zip = set(PASTA.glob("*.zip"))
    antes_dias = set(PASTA.glob("dias-*.json"))
    resposta = _chamar(meses, pode_entrar=False, dias=dias)
    if resposta.get("codigo") == "login_necessario" and meses:  # só os dias: sem login a mais
        listas._reservar_login(engine, tenant, "youse")
        resposta = _chamar(meses, pode_entrar=True, dias=dias)
    if resposta.get("codigo") != "ok":
        raise FalhaGravador(_codigo(resposta.get("codigo")))
    dados: bytes | None = None
    if meses:
        novos = set(PASTA.glob("*.zip")) - antes_zip
        if len(novos) != 1:
            raise FalhaGravador("pacote_ausente")
        try:
            with novos.pop().open("rb") as arquivo:
                dados = arquivo.read(MAX_PACOTE + 1)
        except OSError:
            raise FalhaGravador("pacote_ausente") from None

    dias_lidos: dict[date, dict[str, str]] = {}
    novos_dias = set(PASTA.glob("dias-*.json")) - antes_dias
    if resposta.get("dias"):
        try:
            if len(novos_dias) != 1:
                raise ValueError
            bruto = json.loads(novos_dias.pop().read_text())
            if not isinstance(bruto, dict):
                raise ValueError
            dias_lidos = {date.fromisoformat(k): v for k, v in bruto.items()}
        except (OSError, ValueError):
            if not meses:
                raise FalhaGravador("pacote_ausente") from None
            log.warning("dias da Youse ilegíveis: os meses seguem")

    perdidos = resposta.get("perdidos")
    meses_perdidos = {
        mes: _codigo(motivo)
        for mes, motivo in (perdidos.items() if isinstance(perdidos, dict) else ())
        if mes in meses
    }
    dias_resp = resposta.get("dias_perdidos")
    dias_perdidos = {
        dia: _codigo(motivo)
        for dia, motivo in (dias_resp.items() if isinstance(dias_resp, dict) else ())
        if dias and dia in dias
    }
    return dados, meses_perdidos, dias_lidos, dias_perdidos


# --- banco ---


def _estado_rodada(
    conn: Connection, tenant: UUID, ref: date | None = None
) -> tuple[str | None, bool]:
    """(motivo para pular, rodada apenas para os dias)."""
    linha = conn.execute(
        text(f"""
        SELECT tentativas_dia, falha,
               (ultima_coleta_em AT TIME ZONE 'America/Sao_Paulo')::date = {_HOJE} AS coletou,
               (ultima_tentativa_em AT TIME ZONE 'America/Sao_Paulo')::date = {_HOJE} AS tentou
          FROM producao_youse_coleta_estado WHERE tenant_id = :t"""),
        {"t": tenant},
    ).first()
    if not linha:
        return None, False
    incompleta = linha.coletou and linha.falha == PERDIDO
    if linha.tentou and linha.tentativas_dia >= TENTATIVAS_DIA:
        if linha.coletou and not incompleta:
            return "ja_coletada_hoje", False
        return (PERDIDO if incompleta else "tentativas_esgotadas"), False
    if linha.coletou and not incompleta:
        if not _dias_a_pedir_conn(conn, tenant, ref or ultimo_dia(), so_dias=True):
            return "ja_coletada_hoje", False
        return None, True
    return None, False


def _pular(conn: Connection, tenant: UUID, ref: date | None = None) -> str | None:
    return _estado_rodada(conn, tenant, ref)[0]


def _iniciar_rodada(
    engine: Engine, tenant: UUID, ref: date | None = None
) -> tuple[str | None, bool]:
    """(motivo para não coletar, só dias). A tentativa já conta aqui: queda não repete sem fim."""
    with engine.begin() as conn:
        motivo, so_dias = _estado_rodada(conn, tenant, ref)
        if motivo:
            return motivo, False
        conn.execute(
            text(f"""
            INSERT INTO producao_youse_coleta_estado AS e
                   (tenant_id, ultima_tentativa_em, tentativas_dia, falha)
            VALUES (:t, now(), 1, 'interrompida')
            ON CONFLICT (tenant_id) DO UPDATE SET ultima_tentativa_em = now(),
                falha = CASE WHEN (e.ultima_coleta_em AT TIME ZONE 'America/Sao_Paulo')::date
                    = {_HOJE} THEN e.falha ELSE 'interrompida' END,
                tentativas_dia = CASE WHEN (e.ultima_tentativa_em
                    AT TIME ZONE 'America/Sao_Paulo')::date = {_HOJE}
                    THEN e.tentativas_dia + 1 ELSE 1 END"""),
            {"t": tenant},
        )
    return None, so_dias


def _iniciar(engine: Engine, tenant: UUID) -> str | None:
    return _iniciar_rodada(engine, tenant)[0]


def _registrar_falha(engine: Engine, tenant: UUID, codigo: str) -> None:
    """Não apaga a coleta boa do dia: outra rodada pode ter concluído enquanto esta esperava."""
    with engine.begin() as conn:
        conn.execute(
            text(f"""
            INSERT INTO producao_youse_coleta_estado AS e (tenant_id, falha) VALUES (:t, :f)
            ON CONFLICT (tenant_id) DO UPDATE SET falha = EXCLUDED.falha
             WHERE (e.ultima_coleta_em AT TIME ZONE 'America/Sao_Paulo')::date
                   IS DISTINCT FROM {_HOJE}"""),
            {"t": tenant, "f": codigo},
        )


def _sem_novidade(db: Session, tenant: UUID, lote: LoteYouse) -> bool:
    """Regra 17. Vale o registro mais novo de cada mês, ativo ou prévia: um mês igual ao ativo
    ainda é novidade se há uma prévia depois dele a resolver, e vice-versa."""
    do_arquivo = _do_arquivo(db.connection(), tenant)
    atuais = {
        r["competencia"]: dict(r)
        for r in db.execute(
            text(f"""
            SELECT DISTINCT ON (m.competencia) m.competencia, m.periodo_fim, m.fechado,
                   m.regras_falhas, c.assessoria, m.vendas_sha256, m.cancelamentos_sha256,
                   {", ".join(f"m.{c}" for c in CARDS)}
              FROM producao_youse_mensal m
              JOIN producao_youse_coletas c ON (c.tenant_id, c.id) = (m.tenant_id, m.coleta_id)
             WHERE m.tenant_id = :t AND m.situacao IN ('ativo', 'previa')
             ORDER BY m.competencia, m.coletado_em DESC, m.situacao"""),
            {"t": tenant},
        ).mappings()
    }
    return all(
        atuais.get(m.competencia)
        == {
            "competencia": m.competencia,
            "periodo_fim": m.periodo_fim,
            "fechado": m.fechado,
            "regras_falhas": _regras_mes(m, do_arquivo),
            "assessoria": lote.assessoria,
            "vendas_sha256": m.csv_vendas_sha256,
            "cancelamentos_sha256": m.csv_cancelamentos_sha256,
            **m.cards(),
        }
        for m in lote.meses
    )


def _gravar_segunda_fonte(
    db: Session,
    tenant: UUID,
    dias_lidos: dict[date, dict[str, str]],
    *,
    meses_sem_dias: Sequence[date] = (),
) -> bool:
    """Falha na segunda fonte nunca derruba a coleta da primeira (spec 066, regra 12)."""
    try:
        with db.begin_nested():
            gravados = segunda_fonte_youse.gravar_dias(
                db,
                tenant,
                dias_lidos,
                meses_sem_dias=meses_sem_dias,
                ignorar_mes_inativo=True,
                ignorar_dia_invalido=True,
            )
        return bool(gravados)
    except Exception as erro:  # noqa: BLE001 — sem dado pessoal ou valor no log
        log.warning("segunda fonte da Youse falhou (%s)", type(erro).__name__)
        return False


def _gravar(
    engine: Engine,
    tenant: UUID,
    dados: bytes,
    lote: LoteYouse,
    falha: str | None,
    dias_lidos: dict[date, dict[str, str]] | None = None,
) -> str:
    """Números e estado na mesma transação."""
    with Session(engine) as db, db.begin():
        novidade = not _sem_novidade(db, tenant, lote)
        if novidade:
            sessao = abrir_sessao(db, tenant, ("gestor",))
            if sessao is None:
                raise FalhaGravador("sem_gestor")
            importar_pacote(db, tenant, dados)
            fechar_sessao(db, sessao)
        meses_novos = [m.competencia for m in lote.meses] if novidade else ()
        if dias_lidos or meses_novos:
            _gravar_segunda_fonte(db, tenant, dias_lidos or {}, meses_sem_dias=meses_novos)
        db.execute(
            text(
                "UPDATE producao_youse_coleta_estado SET ultima_coleta_em = now(), falha = :f"
                " WHERE tenant_id = :t"
            ),
            {"t": tenant, "f": falha},
        )
    return "importada" if novidade else "sem_novidade"


def _gravar_so_dias(engine: Engine, tenant: UUID, dias_lidos: dict[date, dict[str, str]]) -> str:
    with Session(engine) as db, db.begin():
        if not dias_lidos:
            return "sem_novidade"
        gravou = _gravar_segunda_fonte(db, tenant, dias_lidos)
    return "dias_gravados" if gravou else "dias_nao_gravados"


# --- avisos ---


def _motivo_aviso(codigo: str) -> str:
    if codigo.startswith("login_") or "captcha" in codigo or codigo in _SEM_SESSAO:
        return "youse_coleta_login"
    if codigo.startswith(("card_", "csv:", "periodo_fora_do_limite:")) or codigo in _TELA:
        return "youse_coleta_portal_mudou"
    return "youse_coleta_falha"


def _mudados(engine: Engine, tenant: UUID, meses: list[date]) -> list[tuple[date, UUID]]:
    """Mês fechado que mudou, com a primeira coleta que trouxe o valor de agora. Sai do catálogo,
    não da rodada: se o envio falhar, a seguinte tenta de novo, mesmo já com outra versão igual."""
    colunas = ("periodo_fim", *CARDS)
    with engine.begin() as conn:
        linhas = conn.execute(
            text(f"""
            SELECT a.competencia, p.coleta_id FROM producao_youse_mensal a
             CROSS JOIN LATERAL (
                SELECT coletado_em FROM producao_youse_mensal v
                 WHERE v.tenant_id = a.tenant_id AND v.competencia = a.competencia AND v.fechado
                   AND v.situacao = 'substituido' AND v.regras_falhas = '[]'::jsonb
                   AND v.coletado_em < a.coletado_em
                   AND ({", ".join(f"a.{c}" for c in colunas)})
                       IS DISTINCT FROM ({", ".join(f"v.{c}" for c in colunas)})
                 ORDER BY v.coletado_em DESC LIMIT 1) v
             CROSS JOIN LATERAL (
                SELECT coleta_id FROM producao_youse_mensal p
                 WHERE p.tenant_id = a.tenant_id AND p.competencia = a.competencia AND p.fechado
                   AND p.situacao IN ('ativo', 'substituido') AND p.regras_falhas = '[]'::jsonb
                   AND p.coletado_em > v.coletado_em
                 ORDER BY p.coletado_em LIMIT 1) p
             WHERE a.tenant_id = :t AND a.situacao = 'ativo' AND a.fechado
               AND a.competencia = ANY(:meses)"""),
            {"t": tenant, "meses": meses},
        )
        return [(linha.competencia, linha.coleta_id) for linha in linhas]


def _avisar(
    engine: Engine, tenant: UUID, motivo: str, codigo: str, chave: str = "", desde: Any = None
) -> None:
    """Só códigos, meses e contagens. Sem `desde`: um por dia."""
    desde = desde or datetime.combine(datetime.now(FUSO).date(), time.min, FUSO)
    avisos.avisar(engine, tenant, "youse", motivo, codigo, chave=chave, desde=desde)


def _avisar_perdidos(engine: Engine, tenant: UUID, perdidos: dict[str, str]) -> None:
    for mes, motivo in perdidos.items():
        _avisar(engine, tenant, "youse_coleta_mes_perdido", f"{mes}: {motivo}", mes)


def _avisar_rodada(engine: Engine, tenant: UUID, saida: dict[str, Any]) -> None:
    if saida["resultado"] in ("pulada", "dias_nao_lidos"):  # segunda fonte não avisa
        return
    if saida["resultado"] == "falha":
        motivo = _motivo_aviso(saida["motivo"])
        if motivo == "youse_coleta_login" and codigo_email.ligado():
            avisar_login_unico(engine, tenant, "youse", f"Youse: {saida['motivo']}")
        else:
            _avisar(engine, tenant, motivo, saida["motivo"])
        return
    for mes in saida["meses"]:
        for motivo in mes["motivos"]:
            if motivo == "mes_ja_veio_do_arquivo":
                continue
            chave = f"{mes['mes']}:{motivo}"
            _avisar(
                engine, tenant, "youse_coleta_nao_confere", f"{mes['mes']}: {motivo}", chave, SEMPRE
            )
    meses = [date.fromisoformat(f"{m['mes']}-01") for m in saida["meses"]]
    for competencia, coleta in _mudados(engine, tenant, meses):
        mes_ = f"{competencia:%Y-%m}"
        _avisar(engine, tenant, "youse_coleta_mes_mudou", mes_, f"{mes_}:{coleta}", SEMPRE)
    if saida["perdidos"]:
        return  # coleta incompleta não encerra a queda
    with engine.begin() as conn:
        queda = conn.execute(
            text(
                "SELECT max(enviado_em) FROM robo_avisos WHERE tenant_id = :t AND (robo = 'youse'"
                " AND motivo IN ('youse_coleta_login', 'youse_coleta_portal_mudou',"
                " 'youse_coleta_falha') OR robo = 'leitura_portais'"
                " AND motivo = 'leitura_login' AND chave = 'youse')"
            ),
            {"t": tenant},
        ).scalar_one()
    if queda:
        _avisar(engine, tenant, "voltou", "", desde=queda)


def _avisar_fora_da_janela(engine: Engine, tenant: UUID) -> None:
    """Mês sem versão fechada que o portal já não entrega. A conta parte da primeira coleta ou do
    primeiro aviso da coleta, não do estado, que cada rodada sobrescreve."""
    with engine.begin() as conn:
        primeiro = conn.execute(
            text(
                "SELECT least("
                "(SELECT min(coletado_em) FROM producao_youse_coletas WHERE tenant_id = :t),"
                "(SELECT min(enviado_em) FROM robo_avisos WHERE tenant_id = :t AND robo = 'youse'"
                " AND starts_with(motivo, 'youse_coleta_')))"
            ),
            {"t": tenant},
        ).scalar_one()
    if primeiro is None:
        return
    mes = _inicio_janela(primeiro.astimezone(FUSO).date() - timedelta(days=1))
    fechados = _fechados(engine, tenant)
    while mes < _inicio_janela(ultimo_dia()):
        if mes not in fechados:
            nome = f"{mes:%Y-%m}"
            _avisar(engine, tenant, "youse_coleta_mes_fora", nome, nome, SEMPRE)
        mes = (mes + timedelta(days=32)).replace(day=1)


def _sem_derrubar(avisar: Callable[..., None], *args: Any) -> None:
    """Falha ao avisar nunca muda o resultado nem a saída da coleta."""
    try:
        avisar(*args)
    except Exception as erro:  # noqa: BLE001 — a mensagem pode levar a URL com token: só o tipo
        log.warning("aviso da coleta falhou (%s)", type(erro).__name__)


# --- rodada ---


def _rodada(
    engine: Engine, tenant: UUID, dry_run: bool, perdidos: dict[str, str]
) -> dict[str, Any]:
    """`perdidos` é preenchido já na coleta: o aviso sai mesmo se a gravação falhar."""
    ref = ultimo_dia()
    so_dias = False
    if not dry_run:
        with engine.begin() as conn:
            if motivo := _pular(conn, tenant, ref):  # nem espera o Chrome
                return {"resultado": "pulada", "motivo": motivo}
    # O coletor não pega a trava. A gravação fica dentro dela: uma rodada por vez até o fim
    with listas.trava_chrome(espera=ESPERA_CHROME_S):
        if not dry_run:
            motivo, so_dias = _iniciar_rodada(engine, tenant, ref)
            if motivo:
                return {"resultado": "pulada", "motivo": motivo}
        meses = [] if so_dias else meses_a_pedir(ref, _fechados(engine, tenant))
        dias = _dias_a_pedir(engine, tenant, ref, so_dias=so_dias, meses_pedidos=meses)
        try:
            dados, faltaram, dias_lidos, dias_perdidos = _coletar(engine, tenant, meses, dias)
        except FalhaGravador as erro:
            if not so_dias:
                raise
            return {"resultado": "dias_nao_lidos", "motivo": _motivo(erro)}
        perdidos.update(faltaram)
        lote: LoteYouse | None = None
        if dados is not None:
            lote = _abrir(dados).lote  # confere os hashes e refaz a conferência
            falha = PERDIDO if perdidos else None  # o coletor só deixa passar perda de mês antigo
            with engine.begin() as conn:
                do_arquivo = _do_arquivo(conn, tenant)
            resultado = (
                "ensaio" if dry_run else _gravar(engine, tenant, dados, lote, falha, dias_lidos)
            )
        else:
            do_arquivo = set()
            resultado = "ensaio" if dry_run else _gravar_so_dias(engine, tenant, dias_lidos)
    saida: dict[str, Any] = {
        "resultado": resultado,
        "meses": [
            {
                "mes": f"{m.competencia:%Y-%m}",
                "fechado": m.fechado,
                "confere": not (motivos := _regras_mes(m, do_arquivo)),
                "motivos": motivos,
            }
            for m in (lote.meses if lote else ())
        ],
        "perdidos": perdidos,
    }
    if dias_lidos:
        saida["dias"] = sorted(d.isoformat() for d in dias_lidos)
    if dias_perdidos:
        saida["dias_perdidos"] = dias_perdidos
    return saida


def _motivo(erro: Exception) -> str:
    if isinstance(erro, HTTPException):
        return "outra_assessoria" if erro.status_code == 409 else "pacote_recusado"
    if isinstance(erro, SQLAlchemyError):
        return "falha_banco"
    if isinstance(erro, OSError):
        return "falha_arquivo"  # o texto do erro cita caminho
    return _codigo(str(erro))  # FalhaGravador e FalhaLista: só código


def _interromper(*_: object) -> None:
    raise SystemExit(1)  # passa pelos `finally`: o coletor é encerrado e o estado diz interrompida


def youse_coleta_cli(url: str | None, tenant: str, dry_run: bool) -> int:
    """Sai 0 com a coleta boa, sem novidade ou pulada; 1 em falha ou enquanto faltar mês antigo;
    2 sem configuração."""
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    anterior = signal.signal(signal.SIGTERM, _interromper)
    try:
        try:
            with engine.begin() as conn:
                tenant_id = _tenant(conn, tenant)
        except (FalhaVistoria, SQLAlchemyError) as erro:
            banco = isinstance(erro, SQLAlchemyError)
            print("falha_banco" if banco else str(erro), file=sys.stderr)
            return 1 if banco else 2
        perdidos: dict[str, str] = {}
        try:
            saida = _rodada(engine, tenant_id, dry_run, perdidos)
        except (FalhaGravador, FalhaLista, HTTPException, SQLAlchemyError, OSError) as erro:
            saida = {"resultado": "falha", "motivo": _motivo(erro)}
            if not dry_run:
                try:
                    _registrar_falha(engine, tenant_id, saida["motivo"])
                except SQLAlchemyError:
                    print("estado_nao_gravado", file=sys.stderr)
        print(json.dumps(saida), flush=True)
        if not dry_run:
            _sem_derrubar(_avisar_perdidos, engine, tenant_id, perdidos)
            _sem_derrubar(_avisar_rodada, engine, tenant_id, saida)
            _sem_derrubar(_avisar_fora_da_janela, engine, tenant_id)
        incompleta = saida.get("perdidos") or saida.get("motivo") == PERDIDO
        return 1 if saida["resultado"] == "falha" or incompleta else 0
    finally:
        signal.signal(signal.SIGTERM, anterior)
        engine.dispose()
