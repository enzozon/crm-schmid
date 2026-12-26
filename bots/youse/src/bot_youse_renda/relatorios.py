"""Tela Gestão → Relatórios: filtro de período, leitura dos 9 cards e download dos dois CSVs.

Cuidados (design, seção 7.1):
- só lê os cards depois que "Filtros adicionados" mostra exatamente o período pedido, para nunca
  ler o resultado do filtro anterior;
- relê os cards depois dos downloads; se mudaram, refaz o mês (até 3 tentativas no total).
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

from playwright.sync_api import Page, Request
from playwright.sync_api import TimeoutError as PlaywrightTimeout

from bot_youse_renda.contrato_crm import CARDS, CARDS_DINHEIRO
from bot_youse_renda.csvs import ler_valor

# Ajustados na calibração com o portal real (design, seção 12).
SELETORES = {
    "data_inicial": "input[name='date.from']",
    "data_final": "input[name='date.end']",
    "filtrar": "button:has-text('Filtrar Busca')",
    "baixar_vendas": "text=/baixar relatório de vendas/i",
    "baixar_cancelamentos": "text=/baixar relatório de cancelamentos/i",
    "assessoria": "p[role=text][color='#FFFFFF']",
}
ROTULOS = {
    "vendas_novas": "Vendas Novas",
    "premio_emitido": "Prêmio Emitido",
    "premio_liquido": "Prêmio Líquido",
    "apolices_ativas": "Apólices Ativas",
    "vendas_realizadas": "Vendas Realizadas",
    "cotacoes_realizadas": "Cotações Realizadas",
    "renovacoes": "Renovações",
    "cancelamento_valor": "Cancelamento",
    "cancelamentos_qtd": "Cancelamentos",
}
# Clica e deixa o arquivo baixado no destino. Quem abre o navegador sabe por onde o arquivo chega.
Baixar = Callable[[Callable[[], None], Path], None]
TENTATIVAS = 3
ESPERA_CONSULTA_MS = 15_000
ASSENTAR_MS = 500

# Para cada rótulo, acha o menor container acima dele que tenha exatamente UM número: é o card.
# Só vale o que vem depois do título da página: o menu do topo também tem "Renovações", ao lado
# do contador de notificações.
# (O título de seção "Cancelamentos" também tem esse texto, mas a seção tem vários números.)
_LER_CARDS = r"""
(rotulos) => {
  const numero = /^(R\$\s?)?-?[\d.]+(,\d+)?$/;
  const textoDe = (e) => e.textContent.replace(/\u00a0/g, ' ').trim();
  const numeros = (el) => [...el.querySelectorAll('*')]
    .filter((e) => e.children.length === 0).map(textoDe).filter((t) => numero.test(t));
  const titulo = [...document.querySelectorAll('h1')].find((e) => textoDe(e) === 'Relatórios');
  if (!titulo) return {};
  const todos = [...document.querySelectorAll('body *')].filter(
    (e) => titulo.compareDocumentPosition(e) & Node.DOCUMENT_POSITION_FOLLOWING);
  const saida = {};
  for (const [campo, rotulo] of Object.entries(rotulos)) {
    for (const el of todos.filter((e) => textoDe(e) === rotulo)) {
      let alvo = el.parentElement;
      for (let i = 0; alvo && i < 4 && !(campo in saida); i++, alvo = alvo.parentElement) {
        const achados = numeros(alvo);
        if (achados.length === 1) saida[campo] = achados[0];
        else if (achados.length > 1) break;
      }
      if (campo in saida) break;
    }
  }
  return saida;
}
"""


class ErroPortal(RuntimeError):
    """Tela fora do esperado. A mensagem é só um código (sem dado)."""


class CardsInstaveis(ErroPortal):
    def __init__(self) -> None:
        super().__init__("cards_instaveis")


@dataclass(frozen=True)
class ColetaMes:
    inicio: date
    fim: date
    cards: dict[str, Decimal | int]
    csv_vendas: Path
    csv_cancelamentos: Path
    tentativas: int


def ler_assessoria(page: Page) -> str:
    alvo = page.locator(SELETORES["assessoria"]).first
    return alvo.inner_text().strip() if alvo.count() else ""


def ler_cards(page: Page) -> dict[str, Decimal | int]:
    brutos: dict[str, str] = page.evaluate(_LER_CARDS, ROTULOS)
    cards: dict[str, Decimal | int] = {}
    for nome in CARDS:
        if nome not in brutos:
            raise ErroPortal(f"card_ausente:{nome}")
        try:
            valor = ler_valor(brutos[nome])
        except ValueError as erro:
            raise ErroPortal(f"card_invalido:{nome}") from erro
        if nome in CARDS_DINHEIRO:
            cards[nome] = valor
        elif valor == valor.to_integral_value():
            cards[nome] = int(valor)
        else:
            raise ErroPortal(f"card_invalido:{nome}")
    return cards


def janela(page: Page) -> tuple[date, date]:
    """Primeiro e último dia que o campo de data do portal aceita."""
    limites = (("data_inicial", "min"), ("data_final", "max"))
    try:
        inicio, fim = (
            date.fromisoformat(page.locator(SELETORES[campo]).first.get_attribute(limite) or "")
            for campo, limite in limites
        )
    except ValueError:
        raise ErroPortal("janela_ausente") from None
    return inicio, fim


def filtrar(page: Page, inicio: date, fim: date) -> None:
    """Aplica o período e espera a tela confirmar exatamente esse período."""
    for campo, valor in (("data_inicial", inicio), ("data_final", fim)):
        caixa = page.locator(SELETORES[campo]).first
        caixa.fill(valor.isoformat())  # type=date: só aceita ISO
        # Fora do min/max do portal (até ontem; cerca de 6 meses atrás) o envio nem acontece.
        if not caixa.evaluate("(e) => e.checkValidity()"):
            raise ErroPortal(f"periodo_fora_do_limite:{campo}")
    # Espera a consulta que o clique dispara terminar. `networkidle` não serve aqui: ele já foi
    # atingido no carregamento e não espera de novo. Se o portal responder do cache (sem
    # requisição), segue depois de ESPERA_CONSULTA_MS, mas só se a consulta deste período já saiu
    # nesta página: clicado durante a carga, o portal engole a consulta, mostra o período novo e
    # deixa os números do anterior.
    # Exige as datas: ao abrir, o portal faz sozinho uma consulta do mês corrente.
    consulta = f"initial_date={inicio.isoformat()}&end_date={fim.isoformat()}"
    saiu: list[bool] = []  # lenta não é engolida: quem espera a resposta é o "Carregando..."

    def anotar(r: Request) -> None:
        if "/reports/" in r.url and consulta in r.url:
            saiu.append(True)

    page.on("request", anotar)
    try:
        with page.expect_request_finished(
            lambda r: "/reports/" in r.url and consulta in r.url, timeout=ESPERA_CONSULTA_MS
        ):
            page.locator(SELETORES["filtrar"]).first.click()
    except PlaywrightTimeout:
        if not saiu and not page.evaluate(
            """(consulta) => performance.getEntriesByType('resource')
              .some((r) => r.name.includes('/reports/') && r.name.includes(consulta))""",
            consulta,
        ):
            raise ErroPortal("consulta_nao_saiu") from None
    finally:
        page.remove_listener("request", anotar)
    # O período novo aparece antes do resultado, junto com "Carregando...": exige os dois sinais.
    esperado = f"{inicio.isoformat()}|{fim.isoformat()}"
    page.wait_for_function(
        """(esperado) => {
          const [ini, fim] = esperado.split('|');
          const corpo = document.body.innerText;
          if (corpo.includes('Carregando...')) return false;
          const i = corpo.indexOf('Filtros adicionados');
          if (i < 0) return false;
          const trecho = corpo.slice(i, i + 200);
          return trecho.includes(ini) && trecho.includes(fim);
        }""",
        arg=esperado,
    )
    page.wait_for_timeout(ASSENTAR_MS)  # deixa a tela pintar o resultado da consulta


def coletar_mes(page: Page, inicio: date, fim: date, pasta: Path, baixar: Baixar) -> ColetaMes:
    prefixo = f"{inicio:%Y-%m}"
    vendas = pasta / f"{prefixo}-vendas.csv"
    canc = pasta / f"{prefixo}-cancelamentos.csv"
    for tentativa in range(1, TENTATIVAS + 1):
        filtrar(page, inicio, fim)
        antes = ler_cards(page)
        baixar(page.locator(SELETORES["baixar_vendas"]).first.click, vendas)
        baixar(page.locator(SELETORES["baixar_cancelamentos"]).first.click, canc)
        filtrar(page, inicio, fim)
        if ler_cards(page) == antes:
            return ColetaMes(inicio, fim, antes, vendas, canc, tentativa)
    raise CardsInstaveis()
