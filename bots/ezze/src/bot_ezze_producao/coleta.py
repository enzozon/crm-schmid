"""A leitura de um mês inteiro: o Mapa por status, a tela e as propostas."""

from dataclasses import dataclass
from datetime import date

from playwright.sync_api import Page

from bot_ezze_producao.painel import (
    Agrupamento,
    ErroPortal,
    Exibicao,
    Filtro,
    consultar,
    tela,
)
from bot_ezze_producao.propostas import Caderno, coletar_propostas
from bot_ezze_producao.respostas import escrever_propostas

TENTATIVAS = 3


@dataclass(frozen=True)
class ColetaMes:
    inicio: date
    fim: date
    arquivos: dict[str, bytes]
    tentativas: int
    campos: tuple[str, ...] = ()  # do quadro Remuneração, para a calibração


def coletar_mes(page: Page, inicio: date, fim: date, caderno: Caderno) -> ColetaMes:
    """Repete tudo se o total mudar no meio; as propostas já abertas não são abertas de novo."""
    filtro = Filtro(inicio, fim, Agrupamento.STATUS)
    for tentativa in range(1, TENTATIVAS + 1):
        status = consultar(page, filtro)
        telas = {f"tela-{e.name.lower()}": tela(page, e, status) for e in Exibicao}
        linhas, campos = coletar_propostas(page, status, inicio, fim, caderno)
        if consultar(page, filtro) == status:
            # uma resposta traz os dois números; o pacote segue o formato do bot da Suhai
            respostas = {f"status-{e.name.lower()}": status for e in Exibicao}
            arquivos = respostas | telas | {"propostas": escrever_propostas(linhas)}
            return ColetaMes(inicio, fim, arquivos, tentativa, tuple(sorted(campos)))
    raise ErroPortal("producao_mudando")
