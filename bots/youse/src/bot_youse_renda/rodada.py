"""Uma rodada completa (design, seções 7.1 e 7.4): trava, sessão, meses, conferência e lote.

Downloads e lotes ficam guardados sem prazo: o bot nunca apaga o que coletou.

Códigos de saída: 0 ok, 5 sem novidade, 6 algum mês não confere, 7 precisa de login, 1 erro.
"""

import calendar
import hashlib
import json
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import IO
from zoneinfo import ZoneInfo

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page

from bot_youse_renda.conferencia import agregados
from bot_youse_renda.config import Config
from bot_youse_renda.contrato_crm import LoteYouse, MesYouse
from bot_youse_renda.csvs import ler_cancelamentos, ler_vendas
from bot_youse_renda.navegador import abrir
from bot_youse_renda.pacote import conferir_relatorios, empacotar
from bot_youse_renda.relatorios import ColetaMes, ErroPortal, coletar_mes, ler_assessoria
from bot_youse_renda.sessao import garantir_sessao

FUSO = ZoneInfo("America/Sao_Paulo")
OK, ERRO, SEM_NOVIDADE, NAO_CONFERE, PRECISA_LOGIN = 0, 1, 5, 6, 7
ESPERAS: tuple[float, ...] = (30, 120)  # entre as tentativas de um mês (3 no total)

Mes = tuple[date, date, bool]  # início, fim, fechado


class JaRodando(RuntimeError):
    def __init__(self) -> None:
        super().__init__("ja_rodando")


def ultimo_dia() -> date:
    """Ontem: o portal não aceita Data Final igual a hoje."""
    return datetime.now(FUSO).date() - timedelta(days=1)


def _mes(ano: int, mes: int, ref: date) -> Mes:
    inicio = date(ano, mes, 1)
    if (ano, mes) == (ref.year, ref.month):
        return inicio, ref, False
    return inicio, date(ano, mes, calendar.monthrange(ano, mes)[1]), True


def _anterior(d: date) -> date:
    return (d.replace(day=1) - timedelta(days=1)).replace(day=1)


def meses_da_rodada(ref: date, desde: date | None = None) -> list[Mes]:
    """Sem `desde`: mês anterior e mês corrente. Com `desde`: todos os meses até o corrente."""
    inicio = desde.replace(day=1) if desde else _anterior(ref)
    meses: list[Mes] = []
    atual = inicio
    while atual <= ref:
        meses.append(_mes(atual.year, atual.month, ref))
        atual = (atual.replace(day=28) + timedelta(days=4)).replace(day=1)
    return meses


def meses_explicitos(texto: str, ref: date) -> list[Mes]:
    """`2026-10,2026-11` → meses fechados; o mês corrente vai até `ref`."""
    saida = []
    for parte in texto.split(","):
        ano, mes = (int(x) for x in parte.strip().split("-"))
        if date(ano, mes, 1) > ref:
            raise ValueError("mes_sem_dados_ainda")
        saida.append(_mes(ano, mes, ref))
    return sorted(saida)


@contextmanager
def trava(pasta: Path) -> Iterator[None]:
    """Uma rodada por vez. A segunda sai com `JaRodando` sem tocar em nada."""
    pasta.mkdir(parents=True, exist_ok=True)
    arquivo: IO[str] = open(pasta / ".trava", "a+")  # noqa: SIM115
    try:
        try:
            if sys.platform == "win32":  # pragma: no cover - Windows
                import msvcrt

                msvcrt.locking(arquivo.fileno(), msvcrt.LK_NBLCK, 1)  # type: ignore[attr-defined,unused-ignore]
            else:
                import fcntl

                fcntl.flock(arquivo.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as erro:
            raise JaRodando() from erro
        yield
    finally:
        arquivo.close()


def _sha(caminho: Path) -> str:
    return hashlib.sha256(caminho.read_bytes()).hexdigest()


def montar_mes(coleta: ColetaMes, fechado: bool) -> MesYouse:
    mes = MesYouse.model_validate(
        {
            "competencia": coleta.inicio,
            "periodo_fim": coleta.fim,
            "fechado": fechado,
            **coleta.cards,
            "conferencia": "ok",
            "regras_falhas": [],
            "avisos": [],
            "csv_vendas_sha256": _sha(coleta.csv_vendas),
            "csv_cancelamentos_sha256": _sha(coleta.csv_cancelamentos),
        }
    )
    falhas, avisos = conferir_relatorios(
        mes, coleta.csv_vendas.read_bytes(), coleta.csv_cancelamentos.read_bytes()
    )
    return mes.model_copy(
        update={
            "conferencia": "nao_confere" if falhas else "ok",
            "regras_falhas": falhas,
            "avisos": avisos,
        }
    )


def decidir_codigo(lote: LoteYouse, anterior: LoteYouse | None) -> int:
    if any(m.conferencia != "ok" for m in lote.meses):
        return NAO_CONFERE
    if anterior is not None:
        antes = {m.competencia: m.conteudo_sha256() for m in anterior.meses}
        if all(antes.get(m.competencia) == m.conteudo_sha256() for m in lote.meses):
            return SEM_NOVIDADE
    return OK


def _com_tentativas(
    page: Page, mes: Mes, pasta: Path, dormir: Callable[[float], None]
) -> ColetaMes:
    inicio, fim, _ = mes
    for espera in (*ESPERAS, None):
        try:
            return coletar_mes(page, inicio, fim, pasta)
        except (PlaywrightError, ErroPortal):
            if espera is None:
                raise
            dormir(espera)
    raise AssertionError("inalcançável")  # pragma: no cover


def ler_ultimo(pasta: Path) -> LoteYouse | None:
    caminho = pasta / "ultimo.json"
    return LoteYouse.model_validate_json(caminho.read_text("utf-8")) if caminho.exists() else None


@dataclass
class Resultado:
    codigo: int
    situacao: str
    lote: LoteYouse | None = None
    arquivo: Path | None = None
    motivo: str | None = None
    extras: dict[str, object] = field(default_factory=dict)

    def linha(self) -> str:
        meses = self.lote.meses if self.lote else []
        return json.dumps(
            {
                "situacao": self.situacao,
                "meses": len(meses),
                "publicaveis": sum(m.conferencia == "ok" for m in meses),
                "nao_conferem": [
                    {"competencia": m.competencia.isoformat(), "regras": m.regras_falhas}
                    for m in meses
                    if m.conferencia != "ok"
                ],
                "motivo": self.motivo,
                "arquivo": str(self.arquivo) if self.arquivo else None,
                **self.extras,
            },
            ensure_ascii=False,
        )


SITUACOES = {
    OK: "ok",
    SEM_NOVIDADE: "sem_novidade",
    NAO_CONFERE: "nao_confere",
    PRECISA_LOGIN: "precisa_login",
    ERRO: "erro",
}


def rodar(
    config: Config,
    meses: list[Mes],
    saida: Path | None = None,
    dormir: Callable[[float], None] = time.sleep,
) -> Resultado:
    pasta = config.pasta_dados
    with trava(pasta):
        carimbo = datetime.now(FUSO)
        downloads = pasta / "downloads" / carimbo.strftime("%Y%m%d-%H%M%S")
        with abrir(config) as (page, guarda):
            garantir_sessao(page, config, guarda)
            assessoria = ler_assessoria(page)
            coletas = [(_com_tentativas(page, m, downloads, dormir), m[2]) for m in meses]
        lote = LoteYouse(
            coletado_em=carimbo,
            assessoria=assessoria,
            meses=[montar_mes(c, fechado) for c, fechado in coletas],
        )
        codigo = decidir_codigo(lote, ler_ultimo(pasta))
        destino = saida or pasta / "lotes" / f"lote-{carimbo:%Y%m%d-%H%M%S}.json"
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(lote.model_dump_json(indent=2), "utf-8")
        if codigo != NAO_CONFERE:
            (pasta / "ultimo.json").write_text(lote.model_dump_json(), "utf-8")
        pacote = gravar_pacote(pasta, lote)
        return Resultado(codigo, SITUACOES[codigo], lote, destino, extras={"pacote": str(pacote)})


def gravar_pacote(pasta: Path, lote: LoteYouse) -> Path:
    """O arquivo que vai para o CRM: lote e CSVs juntos."""
    carimbo = f"{lote.coletado_em.astimezone(FUSO):%Y%m%d-%H%M%S}"
    destino = pasta / "pacotes" / f"youse-{carimbo}.zip"
    dados = empacotar(lote, pasta / "downloads" / carimbo)
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(dados)
    return destino


def calibrar(config: Config, meses: list[Mes]) -> list[dict[str, object]]:
    """Cards e agregados dos CSVs, capturados juntos. Só números: nenhuma linha de apólice."""
    pasta = config.pasta_dados
    saida: list[dict[str, object]] = []
    with trava(pasta):
        downloads = pasta / "downloads" / f"calibracao-{datetime.now(FUSO):%Y%m%d-%H%M%S}"
        with abrir(config) as (page, guarda):
            garantir_sessao(page, config, guarda)
            for inicio, fim, _ in meses:
                c = coletar_mes(page, inicio, fim, downloads)
                vendas = ler_vendas(c.csv_vendas.read_bytes())
                canc = ler_cancelamentos(c.csv_cancelamentos.read_bytes())
                saida.append(
                    {
                        "mes": inicio.isoformat(),
                        "fim": fim.isoformat(),
                        "cards": {k: str(v) for k, v in c.cards.items()},
                        "agregados": {
                            k: str(v) for k, v in agregados(vendas, canc, inicio, fim).items()
                        },
                    }
                )
    return saida


def comparar_calibracao(item: dict[str, object]) -> list[str]:
    """Para cada card, os agregados com o mesmo valor (ajuda a fixar as regras de 7.2)."""
    cards = item["cards"]
    ag = item["agregados"]
    assert isinstance(cards, dict) and isinstance(ag, dict)
    linhas = []
    for nome, valor in cards.items():
        iguais = [k for k, v in ag.items() if Decimal(v) == Decimal(valor)]
        linhas.append(f"{item['mes']} {nome} = {valor} :: {', '.join(iguais) or 'nenhum agregado'}")
    return linhas
