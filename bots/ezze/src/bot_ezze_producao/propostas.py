"""Abre as propostas de um mês e guarda, de cada uma, só a corretora, o prêmio e os números.

Só leitura: clica no dia da tabela, fecha a janela que abre e visita a tela de cada proposta. A
resposta traz dados do cliente: eles são descartados na leitura e nada da tela é lido.
"""

import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from playwright.sync_api import Error as ErroPlaywright
from playwright.sync_api import Locator, Page

from bot_ezze_producao.conferencia import STATUS_ESPERADOS
from bot_ezze_producao.painel import (
    LIMITE_CONSULTA_MS,
    LIMITE_OPCAO_MS,
    Consultas,
    ErroPortal,
    ate,
    no_dia,
    pedidos,
)
from bot_ezze_producao.respostas import (
    LinhaProposta,
    Mapa,
    Proposta,
    ler_lista,
    ler_mapa,
    ler_proposta,
)
from bot_ezze_producao.sessao import (
    API_LISTA,
    API_PROPOSTA,
    ASSENTAR_MS,
    MAPA,
    aguardar,
    botao_consultar,
    gravar,
)

ARQUIVO = "propostas.json"
_JANELA = "modal-container"


@dataclass(frozen=True)
class Registro:
    """Uma proposta já aberta, com o dia de emissão e a situação do Mapa."""

    emissao: date
    situacao: str
    proposta: Proposta


@dataclass
class Caderno:
    """As propostas já abertas, para não abrir de novo. Fica só neste computador."""

    registros: dict[int, Registro] = field(default_factory=dict)
    reaproveitadas: set[int] = field(default_factory=set)  # nesta rodada

    def achar(self, numero: int, emissao: date, situacao: str) -> Proposta | None:
        registro = self.registros.get(numero)
        if registro is None or (registro.emissao, registro.situacao) != (emissao, situacao):
            return None
        self.reaproveitadas.add(numero)
        return registro.proposta

    def esquecer(self, numeros: Iterable[int]) -> None:
        for numero in numeros:
            self.registros.pop(numero, None)
            self.reaproveitadas.discard(numero)

    def do_mes(self, inicio: date, fim: date) -> set[int]:
        return {n for n, r in self.registros.items() if inicio <= r.emissao <= fim}


def ler_caderno(pasta: Path) -> Caderno:
    """Ilegível é como vazio: as propostas são abertas de novo."""
    try:
        corpo = json.loads((pasta / ARQUIVO).read_bytes())
        return Caderno({int(n): _registro(int(n), r) for n, r in corpo.items()})
    except (OSError, ValueError, LookupError, TypeError, AttributeError, RecursionError):
        return Caderno()
    except InvalidOperation:  # Decimal(texto) não lança ValueError
        return Caderno()


def _registro(numero: int, dados: dict[str, Any]) -> Registro:
    proposta = Proposta(
        numero=numero,
        apolice=dados["apolice"],
        valor=Decimal(dados["valor"]),
        codigo=dados["codigo"],
        nome=dados["nome"],
        endosso=dados["endosso"],
    )
    return Registro(date.fromisoformat(dados["emissao"]), dados["situacao"], proposta)


def gravar_caderno(pasta: Path, caderno: Caderno) -> None:
    if not caderno.registros and not (pasta / ARQUIVO).exists():
        return
    corpo = {
        str(numero): {
            "emissao": r.emissao.isoformat(),
            "situacao": r.situacao,
            "apolice": r.proposta.apolice,
            "valor": str(r.proposta.valor),
            "codigo": r.proposta.codigo,
            "nome": r.proposta.nome,
            "endosso": r.proposta.endosso,
        }
        for numero, r in sorted(caderno.registros.items())
    }
    gravar(pasta / ARQUIVO, json.dumps(corpo, ensure_ascii=False, indent=1).encode())


def _seguro[T](page: Page, consultas: Consultas, passo: Callable[[], T]) -> T:
    """Um erro do Playwright pode repetir texto da tela: vira só um código."""
    feito: list[T] = []
    try:
        feito.append(passo())
    except ErroPlaywright:
        pass
    if not feito:
        page.wait_for_timeout(ASSENTAR_MS)
        ate(page, consultas, lambda: True, ASSENTAR_MS)  # a sessão explica melhor que o tempo
        raise ErroPortal("tempo_esgotado")
    return feito[0]


def _resposta(page: Page, consultas: Consultas, marca: int) -> bytes:
    if not ate(page, consultas, lambda: len(consultas.recebidas) > marca, LIMITE_CONSULTA_MS):
        raise ErroPortal("tempo_esgotado")
    status, corpo = consultas.recebidas[marca]
    if status != 200 or corpo is None:
        raise ErroPortal("proposta_erro", status)
    return corpo


def _pedido_confere(textos: list[str], codigo: str, dia: date, inicio: date, fim: date) -> bool:
    """A lista pedida é a do dia e da situação clicados, com a mesma data de referência."""
    if len(textos) < 2:
        return False
    do_mapa, da_lista = json.loads(textos[-2]), json.loads(textos[-1])
    esperado = {
        "id_TipoAgrupamento": 1,
        "nr_Dia": dia.day,
        "nr_Mes": dia.month,
        "nr_Ano": dia.year,
        "id_TipoAglutinacao": do_mapa.get("id_TipoAglutinacao"),
    }
    return (
        all(da_lista.get(nome) == valor for nome, valor in esperado.items())
        and str(da_lista.get("id_StatusProposta")) == codigo
        and no_dia(da_lista.get("dt_InicioVigencia"), inicio)
        and no_dia(da_lista.get("dt_TerminoVigencia"), fim)
    )


def _celula(page: Page, situacao: str, coluna: int) -> Locator:
    """A célula do dia na linha da situação; a primeira da linha é o nome dela."""
    celulas = [
        linha.locator("td").locator("visible=true")
        for linha in page.locator("table#table tbody tr").all()
    ]
    da_situacao = [c for c in celulas if c.first.inner_text().strip() == situacao]
    if len(da_situacao) != 1:
        raise ErroPortal("tabela_ilegivel")
    return da_situacao[0].nth(1 + coluna)


def _fechar_janela(page: Page) -> None:
    janela = page.locator(_JANELA)
    janela.locator("button").filter(has_text="Cancelar").click()
    if not aguardar(page, lambda: janela.count() == 0, LIMITE_OPCAO_MS):
        raise ErroPortal("tempo_esgotado")


def _listar(
    page: Page, mapa: Mapa, situacao: str, codigo: str, coluna: int, periodo: tuple[date, date]
) -> list[int]:
    """Os números das propostas de um dia, em todas as páginas da janela."""
    dia = mapa.dias[coluna].data
    with Consultas(page, API_LISTA) as consultas:

        def ler() -> list[int]:
            conhecidos = pedidos(page)
            # o último pedido antes da lista é uma consulta do Mapa ou outra lista dele
            _celula(page, situacao, coluna).click()
            total, numeros = ler_lista(_resposta(page, consultas, 0))
            novos = pedidos(page)[len(conhecidos) :]
            if len(novos) != 1 or not _pedido_confere([*conhecidos, *novos], codigo, dia, *periodo):
                raise ErroPortal("filtro_nao_confere")
            pagina = 1
            while len(numeros) < total:
                pagina += 1
                atalho = page.locator(f"{_JANELA} .page-link").get_by_text(str(pagina), exact=True)
                atalho.click()
                _, mais = ler_lista(_resposta(page, consultas, pagina - 1))
                if not mais:
                    raise ErroPortal("lista_incompleta")
                numeros += mais
            _fechar_janela(page)
            return numeros

        numeros = _seguro(page, consultas, ler)
    if len(set(numeros)) != len(numeros):
        raise ErroPortal("lista_incompleta")
    return numeros


def _ir(page: Page, rota: str) -> None:
    """Muda a rota sem recarregar o site."""
    page.evaluate("(rota) => { location.hash = rota; }", rota)


def _abrir_proposta(page: Page, numero: int) -> Proposta:
    with Consultas(page, API_PROPOSTA, "GET") as consultas:

        def ler() -> Proposta:
            _ir(page, f"#/app/proposta/proposta.edit/{numero}")
            corpo = _resposta(page, consultas, 0)
            # de uma proposta direto para outra o site não carrega a segunda: volta ao Mapa
            _ir(page, MAPA.removeprefix("/"))
            pronto = botao_consultar(page)
            if not ate(page, consultas, lambda: pronto.count() > 0, LIMITE_CONSULTA_MS):
                raise ErroPortal("tempo_esgotado")
            return ler_proposta(corpo, numero)

        return _seguro(page, consultas, ler)


def coletar_propostas(
    page: Page, resposta: bytes, inicio: date, fim: date, caderno: Caderno
) -> tuple[list[LinhaProposta], set[str]]:
    """As apólices do mês, emitidas e canceladas, com a tabela por status já na tela.

    Devolve também os nomes dos campos do quadro Remuneração, só das que foram abertas agora.
    """
    mapa = ler_mapa(resposta)
    listadas: list[tuple[int, date, str]] = []
    for linha in mapa.linhas:
        situacao = linha.descricao.strip()
        if situacao not in STATUS_ESPERADOS:  # a conferência já acusa o mês
            continue
        for coluna, dia in enumerate(linha.dias):
            if dia.quantidade:
                numeros = _listar(page, mapa, situacao, linha.codigo, coluna, (inicio, fim))
                listadas += [(numero, dia.data, situacao) for numero in numeros]

    linhas: list[LinhaProposta] = []
    campos: set[str] = set()
    for numero, emissao, situacao in listadas:
        proposta = caderno.achar(numero, emissao, situacao)
        if proposta is None:
            proposta = _abrir_proposta(page, numero)
            campos |= set(proposta.campos)
            caderno.registros[numero] = Registro(emissao, situacao, proposta)
        if not proposta.endosso:  # o Mapa conta só apólices; a lista do dia pode trazer os dois
            linhas.append(
                LinhaProposta(emissao, situacao, proposta.valor, proposta.codigo, proposta.nome)
            )
    # o que saiu da lista do mês não vale mais
    caderno.esquecer(caderno.do_mes(inicio, fim) - {numero for numero, _, _ in listadas})
    return linhas, campos
