"""Histórico dos robôs (spec 031): as 3 últimas rodadas por robô e tenant, com até 21 prints.

Rodada é um ciclo que fez algo (processou, coletou, fez backup ou falhou); ciclo vazio não
registra. Os prints vão para $CRM_RAIZ/robo-historico/<robo>/<id>/<n>.png; o banco só guarda os
nomes. Os prints vão sem máscara (#370): os da prévia mais o da tela final (fotografar_final). Só
os papéis internos leem, com registro de quem abriu; nenhum print vai para a IA.
registrar_rodada nunca derruba o robô: erro aqui vira log sem dado pessoal.
"""

import json
import logging
import re
import shutil
import uuid
from collections.abc import Callable, Sequence
from contextvars import ContextVar
from datetime import UTC, datetime
from html import escape
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from app.robos.batimento import codigo_sql
from app.robos.campos import CampoComErro, citar_campos
from app.robos.catalogo import CATALOGO
from app.robos.previa import raiz_estado

if TYPE_CHECKING:  # a API importa este módulo sem carregar o navegador
    from playwright.sync_api import Page

log = logging.getLogger(__name__)

Resultado = Literal["ok", "parcial", "erro"]
MAX_PRINTS = 21
# (quando, PNG, tentativa de imagem local); registrar_execucao consome.
_PRINT_FINAL: ContextVar[tuple[datetime, bytes | None, bool] | None] = ContextVar(
    "print_final", default=None
)

# código -> (título, explicação "por quê", ação sugerida). O catálogo da tela de erros já cobre
# os códigos de parada dos robôs; aqui entram os que só existem no histórico.
MOTIVOS: dict[str, tuple[str, str, str]] = {
    codigo: (guia.titulo, guia.o_que_aconteceu, guia.como_corrigir)
    for codigo, guia in CATALOGO.items()
} | {
    "token": (
        "Login pediu token",
        "O portal do Bradesco pediu o token do celular; o robô não digita token.",
        "Faça login no Chrome do Bradesco com o token; a coleta tenta de novo em 15 min.",
    ),
    "captcha": (
        "Login pediu captcha",
        "O portal mostrou um captcha no login; robô nunca resolve captcha.",
        "Faça login no Chrome do Bradesco resolvendo o captcha.",
    ),
    "senha": (
        "Senha recusada",
        "O portal recusou a senha salva no Chrome do Bradesco.",
        "Confira a senha salva no Chrome do Bradesco e faça login manualmente.",
    ),
    "sessao_meia": (
        "Sessão pela metade",
        "O login passou, mas a área logada não abriu inteira (sessão meia-aberta no portal).",
        "Saia e entre de novo no Chrome do Bradesco; se repetir, feche o Chrome e abra outra vez.",
    ),
    "desconhecido": (
        "Login não passou",
        "O relogin automático não passou e o portal não disse o porquê.",
        "Faça login no Chrome do Bradesco; veja os prints desta rodada.",
    ),
    "lease_perdida": (
        "Execução tomada por outra",
        "A execução passou do prazo e outra rodada assumiu; o resultado desta foi descartado.",
        "Nada a fazer se a próxima rodada concluir; se repetir, veja se o computador está lento.",
    ),
    "teste_restauracao_falhou": (
        "Teste de restauração falhou",
        "O ensaio semanal encontrou um problema na cópia ou na validação do banco.",
        "Veja o journal do crm-teste-restauracao.service.",
    ),
    "backup_falhou": (
        "Backup falhou",
        "O backup diário não terminou (banco, disco ou cópia para o Google Drive).",
        "Veja o journal do crm-backup.service e rode o backup de novo.",
    ),
}


def motivo_info(robo: str, motivo: str | None) -> tuple[str, str, str] | None:
    if motivo is None:
        return None
    return MOTIVOS.get(f"{robo}.{motivo}") or MOTIVOS.get(motivo)


def resultado_de(robo: str, motivo: str | None) -> Resultado:
    """Sem motivo é ok; problema de dado ou bloqueio é parcial (o robô fez a parte dele)."""
    if motivo is None:
        return "ok"
    guia = CATALOGO.get(f"{robo}.{motivo}") or CATALOGO.get(motivo)
    return "parcial" if guia and guia.tipo != "tecnico" else "erro"


def pasta_rodada(robo: str, rodada: uuid.UUID) -> Path:
    """robo vem do CHECK do banco e rodada é uuid: nenhum caminho vem do usuário."""
    return raiz_estado() / "robo-historico" / robo / str(rodada)


def capturar_png(capturar: Callable[[], bytes]) -> bytes | None:
    try:
        return capturar() or None
    except Exception as erro:  # noqa: BLE001 — fotografar nunca altera o resultado
        log.warning("robô: print não tirado (%s)", type(erro).__name__)
        return None


def abriu_site() -> bool:
    final = _PRINT_FINAL.get()
    return final is not None and not final[2]


def guardar_print_final(png: bytes | None, *, local: bool = False) -> None:
    _PRINT_FINAL.set((datetime.now(UTC), png, local))


def fotografar_final(page: "Page") -> None:
    """Página inteira no ponto da parada, sem máscara (#370)."""
    guardar_print_final(capturar_png(lambda: page.screenshot(full_page=True)))


_RODADA = """
    SELECT robo, id FROM robo_registrar_rodada(:id, :tenant, :robo, :ini, :res, :resumo, :motivo,
                                               CAST(:detalhe AS jsonb), :prints)
"""
# o crm_robo só grava a rodada da execução que reivindicou, ou a do canário (spec 057, seção 3)
_RODADA_CRM_ROBO = """
    SELECT robo, id FROM robo_svc_registrar_rodada(:id, :execucao, :dono, :tenant, :robo, :ini,
                                                   :res, :resumo, :motivo,
                                                   CAST(:detalhe AS jsonb), :prints)
"""


def _sem_dado_pessoal(texto: str) -> str:
    texto = re.sub(r"[\w.%+-]+@[\w.-]+", "<e-mail>", texto)
    return re.sub(r"\d[\d ./()-]{4,}\d", "<número>", texto)[:300]


def registrar_rodada(
    engine: Engine,
    robo: str,
    iniciada_em: datetime,
    resultado: Resultado,
    resumo: str,
    motivo: str | None = None,
    detalhe: dict[str, Any] | None = None,
    prints: Sequence[Path | bytes] = (),
    *,
    tenant: uuid.UUID | None,
    execucao: uuid.UUID | None = None,
    dono: uuid.UUID | None = None,
) -> uuid.UUID | None:
    """Copia os PNGs (arquivo ou bytes; os 21 últimos), grava e poda; nunca levanta.
    tenant None é rodada global (backup, canário): todos os tenants veem, então vai sem print.
    execucao e dono (de quem a reivindicou) são para o crm_robo: sem eles, ele só grava canário."""
    if tenant is None:
        prints = ()
    rodada = uuid.uuid4()
    pasta = pasta_rodada(robo, rodada)
    nomes: list[str] = []
    try:
        for origem in [p for p in prints if isinstance(p, bytes) or p.is_file()][-MAX_PRINTS:]:
            pasta.mkdir(mode=0o700, parents=True, exist_ok=True)
            nome = f"{len(nomes) + 1}.png"
            if isinstance(origem, bytes):
                (pasta / nome).write_bytes(origem)
            else:
                shutil.copyfile(origem, pasta / nome)
            (pasta / nome).chmod(0o600)
            nomes.append(nome)
    except OSError as erro:  # falha no print: rodada sem print
        log.warning("histórico %s: prints não copiados (%s)", robo, type(erro).__name__)
        shutil.rmtree(pasta, ignore_errors=True)
        nomes = []
    try:
        with Session(engine) as db, db.begin():
            valores = {
                "id": rodada,
                "tenant": tenant,
                "robo": robo,
                "ini": iniciada_em,
                "res": resultado,
                "resumo": _sem_dado_pessoal(resumo),
                "motivo": motivo,
                "detalhe": json.dumps(detalhe or {}),
                "prints": nomes,
            }
            sql = _RODADA
            if db.scalar(text("SELECT current_user")) == "crm_robo":
                sql = _RODADA_CRM_ROBO
                valores |= {"execucao": execucao, "dono": dono}
            podadas = db.execute(text(sql), valores).all()
    except Exception as erro:  # noqa: BLE001 — histórico nunca derruba o robô
        log.warning("histórico %s: rodada não registrada (%s)", robo, codigo_sql(erro))
        shutil.rmtree(pasta, ignore_errors=True)
        return None
    for velho, ident in podadas:
        shutil.rmtree(pasta_rodada(velho, ident), ignore_errors=True)
    return rodada


def registrar_execucao(
    engine: Engine,
    tenant: uuid.UUID,
    robo: str,
    iniciada_em: datetime,
    etapa: Literal["prévia", "envio"],
    situacao: str,
    motivo: str | None = None,
    campos: Sequence[CampoComErro] = (),
    *,
    par_id: uuid.UUID | None = None,
    pedido_id: uuid.UUID | None = None,
    execucao: uuid.UUID | None = None,
    dono: uuid.UUID | None = None,
    previa: Sequence[Path] = (),
) -> None:
    """Registra os prints da prévia e a página final (ou uma imagem com a situação da rodada)."""
    sucesso = situacao in ("previa_pronta", "enviado")
    motivo = None if sucesso else motivo or situacao
    info = motivo_info(robo, motivo)
    explicacao = (
        info[1] if info else ("Etapa concluída." if sucesso else "A etapa foi interrompida.")
    )
    final = _PRINT_FINAL.get()
    _PRINT_FINAL.set(None)
    png = None
    if final is not None and final[0] >= iniciada_em:
        _, png, imagem_local_tentada = final
        abriu_site = not imagem_local_tentada
    else:
        imagem_local_tentada = abriu_site = False
    if png is None and not imagem_local_tentada:
        png = capturar_png(
            lambda: fotografar_rodada(robo, etapa, sucesso, abriu_site, explicacao, campos)
        )
    detalhe: dict[str, Any] = {
        "pares": 1,
        "campos": [campo.model_dump() for campo in campos],
        "o_que_aconteceu": citar_campos(explicacao, campos),
    }
    # o crm_robo não lê pedido_seguradoras: o núcleo passa o pedido que a reivindicação devolveu
    if pedido_id is not None:
        detalhe["pedido_id"] = str(pedido_id)
    elif par_id is not None:
        try:
            with Session(engine) as db:
                pedido_id = db.scalar(
                    text("SELECT pedido_id FROM pedido_seguradoras WHERE tenant_id=:t AND id=:p"),
                    {"t": tenant, "p": par_id},
                )
            if pedido_id is not None:
                detalhe["pedido_id"] = str(pedido_id)
        except Exception as erro:  # noqa: BLE001 — histórico não altera a execução
            log.warning("histórico %s: pedido não localizado (%s)", robo, type(erro).__name__)
    registrar_rodada(
        engine,
        robo,
        iniciada_em,
        resultado_de(robo, motivo),
        f"{etapa}: 1 par, {situacao}",
        motivo,
        detalhe,
        [*previa, *([png] if png is not None else [])],
        tenant=tenant,
        execucao=execucao,
        dono=dono,
    )


def fotografar_rodada(
    robo: str,
    etapa: str,
    sucesso: bool,
    abriu_site: bool,
    explicacao: str,
    campos: Sequence[CampoComErro],
) -> bytes:
    from app.robos.mapfre import fotografar_html

    if abriu_site:
        contexto = "Não foi possível obter uma imagem da página."
    elif sucesso:
        contexto = "A etapa foi concluída."
    else:
        contexto = "O robô parou antes de abrir o site."
    itens = "".join(
        f"<li><strong>{escape(campo.rotulo)}</strong> — {escape(campo.problema)}</li>"
        for campo in campos
    )
    return fotografar_html(
        '<!doctype html><meta charset="utf-8">'
        "<style>body{font:20px sans-serif;margin:48px;color:#17243a}li{margin:12px 0}</style>"
        f"<h1>{escape(robo.replace('_', ' ').title())} · {escape(etapa)}</h1>"
        f"<p>{escape(contexto)}</p><p>{escape(explicacao)}</p><ul>{itens}</ul>"
    )
