"""Os meses de uma rodada, as tentativas de cada um e o pacote que vai para o CRM.

Quem abre o navegador é o coletor do CRM (`app.producao.youse_coletor`). Os relatórios ficam
guardados por 5 anos a partir da coleta, como no CRM. O bot não apaga nada sozinho.
"""

import calendar
import hashlib
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page

from bot_youse_renda.contrato_crm import FUSO, LoteYouse, MesYouse
from bot_youse_renda.pacote import conferir_relatorios, empacotar
from bot_youse_renda.relatorios import Baixar, ColetaMes, ErroPortal, coletar_mes

Mes = tuple[date, date, bool]  # início, fim, fechado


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


def com_tentativas(
    page: Page,
    mes: Mes,
    pasta: Path,
    baixar: Baixar,
    preparar: Callable[[], None],
    esperas: tuple[float, ...],
) -> ColetaMes:
    """`preparar` reabre a tela antes de cada tentativa; o erro que não é do portal interrompe."""
    inicio, fim, _ = mes
    for espera in (*esperas, None):
        try:
            preparar()
            return coletar_mes(page, inicio, fim, pasta, baixar)
        except (PlaywrightError, ErroPortal):
            if espera is None:
                raise
            page.wait_for_timeout(espera * 1000)  # não `sleep`: a guarda de rede roda aqui
    raise AssertionError("inalcançável")  # pragma: no cover


def gravar_pacote(pasta: Path, lote: LoteYouse, relatorios: Path) -> Path:
    """O arquivo que vai para o CRM: lote e CSVs juntos. Só o dono lê."""
    dados = empacotar(lote, relatorios)
    pasta.mkdir(mode=0o700, parents=True, exist_ok=True)
    destino = pasta / f"youse-{lote.coletado_em.astimezone(FUSO):%Y%m%d-%H%M%S}.zip"
    parcial = destino.with_suffix(".parcial")
    parcial.touch(mode=0o600)
    parcial.write_bytes(dados)
    return parcial.replace(destino)
