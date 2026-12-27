"""Portal falso da Ezze (spec 060, parte 3): só dado inventado, sem rede.

`Portal.responder` atende os dois hosts pelo `route` do contexto. A página imita a tela provada nas
sondas: rotas por hash, vue-select de corretora, duas datas (no corpo, meia-noite daqui em UTC),
Consultar, 15 por página, linhas em ordem diferente da resposta, botão que abre a apólice na mesma
aba e aba ENDOSSO, que pede sozinha as parcelas de cada endosso. A tela inicial não chama o host.
`visiveis` imita o corte visto em 26/12: o paginador termina antes do total que a resposta anuncia;
`cortes` faz o mesmo numa corretora só.
Também não visto: quanto a tela demora a se redesenhar depois da resposta (`redesenho`, em ms); o
que o paginador velho mostra enquanto isso (`reinicia`: já na página 1, "livre", "presa" ou "morta",
em que o clique não faz nada, ou "vazia", sem página nenhuma); e o paginador sem a página seguinte,
mas com o avançar ligado (`soLidas`).
Não visto no portal: o corpo do pedido da segunda página (o `NumeroPagina` daqui é inventado).
"""

import json
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from typing import Any
from urllib.parse import urlsplit

from playwright.sync_api import Route

BASE = "https://portal.ezzeseguros.com.br/PortalCorretorNovo/"
API = "https://bus.ezzeseguros.com.br/BarramentoAPI/api/"
VAZIO = "Não existe registro para ser apresentado pelo filtro informado!"
SEGURADO = "Beltrana Segurada Inventada"
CNPJ, CPF, CPF_SEGURADO = "11222333000181", "52998224725", "39053344705"
CORRETORAS = {
    9001: ("Corretora Modelo Ficticia", CNPJ),
    9002: ("Fulano Corretor Inventado", CPF),
    9003: ("Corretora Exemplo Ficticia", CNPJ),
}
ORDEM_NA_TELA = (9003, 9001, 9002)  # a tela ordena pelo nome; a resposta, não

PAGINA = """<!doctype html><meta charset="utf-8"><body><main></main><script>
const API = '__API__', main = document.querySelector('main');
const api = async (rota, corpo) => {
  const r = await fetch(API + rota, {method: 'POST', body: JSON.stringify(corpo),
    headers: {'content-type': 'application/json', authorization: 'Bearer ficticio'}});
  return [r.status, await r.json()];
};
const iso = d => d.split('/').reverse().join('-') + 'T03:00:00.000Z';
let escolhida = null, visiveis = Infinity, cortes = {};
let redesenho = 0, reinicia = '', soLidas = false, mostradas = 0;
async function apolices() {
  main.innerHTML = `<label>Nome corretor(a)</label><div class="corretor-autocomplete">
    <div class="vs__dropdown-toggle" style="width:200px;height:20px">escolha</div>
    <ul hidden></ul></div><input id="search-from"><input id="search-from">
    <button id="ok">Consultar</button><table><tbody></tbody></table>
    <ul class="pagination b-pagination"></ul>`;
  api('Ramo/consultar-ramo', {});  // o portal pede sozinho, para o filtro de ramo
  const [, r] = await api('Corretor/obter-corretores-assessoria', {});
  const lista = main.querySelector('.corretor-autocomplete ul');
  if (!lista) return;
  const itens = r.objetoRetorno.ConsultaCorretoresAssessoria;
  itens.sort((a, b) => __ORDEM__.indexOf(a.CodigoPessoa) - __ORDEM__.indexOf(b.CodigoPessoa));
  for (const c of itens) {
    const li = document.createElement('li');
    li.setAttribute('role', 'option');
    li.textContent = c.NomePessoa;
    li.onclick = () => { escolhida = c.CodigoPessoa; lista.hidden = true; };
    lista.append(li);
  }
  main.querySelector('.vs__dropdown-toggle').onclick = () => { lista.hidden = !lista.hidden; };
  main.querySelector('#ok').onclick = () => {
    if (reinicia && mostradas) {
      paginar(1, reinicia === 'vazia' ? 0 : mostradas, reinicia);
    }
    consultar(1);
  };
  mostradas = 0;
}
function paginar(n, total, estado) {
  const presa = estado === 'presa';
  const pag = main.querySelector('.pagination');
  pag.innerHTML = '';
  mostradas = total;
  const botao = (texto, alvo) => {
    const li = document.createElement('li');
    li.className = 'page-item' + (presa || alvo < 1 || alvo > total ? ' disabled' : '')
      + (texto === n ? ' active' : '');
    const b = document.createElement(alvo < 1 || alvo > total ? 'span' : 'button');
    b.textContent = texto;
    if (b.tagName === 'BUTTON') {
      // na página ativa o clique não faz nada
      b.onclick = () => { if (texto !== n && estado !== 'morta') consultar(alvo); };
      b.disabled = presa;
    }
    li.append(b);
    pag.append(li);
  };
  botao('«', n > 1 ? 1 : 0);
  botao('‹', n - 1);
  for (let i = 1; i <= (soLidas ? n : total); i++) botao(i, i);
  botao('›', n + 1);
}
async function consultar(n) {
  const [de, ate] = [...main.querySelectorAll('input')].map(e => iso(e.value));
  const pessoa = escolhida;
  const [status, r] = await api('Apolice/obter-apolices-por-corretor-ramo',
    {CodigoPessoaCorretor: pessoa, DataInicio: de, DataFim: ate, NumeroLinhas: 15,
      ...(n > 1 && {NumeroPagina: n})});
  if (redesenho) await new Promise(ok => setTimeout(ok, redesenho));
  const corpo = main.querySelector('tbody'), pag = main.querySelector('.pagination');
  if (!corpo) return;
  corpo.innerHTML = pag.innerHTML = '';
  mostradas = 0;
  if (status !== 200) return;
  for (const a of r.objetoRetorno.Apolices.reverse()) {
    const tr = document.createElement('tr');
    tr.innerHTML = `<td>${a.NumeroApolice}</td><td>${a.NomeProduto}</td>
      <td>${a.NomeSegurado}</td><td>${a.DataEmissao}</td><td><button>ver</button></td>`;
    tr.querySelector('button').onclick = () => {
      location.hash = `#/apolice/${pessoa}-${a.NumeroApolice}`;
    };
    corpo.append(tr);
  }
  paginar(n, Math.min(r.objetoRetorno.Paginacao[0].NumeroTotalPaginas, cortes[pessoa] ?? visiveis));
}
async function apolice(id) {
  const [pessoa, numero] = id.split('-');
  main.innerHTML = '<span id="aba">ENDOSSO</span>';
  main.querySelector('#aba').onclick = async () => {
    const [, r] = await api('Endosso/listar-endossos', {NumeroApolice: numero});
    for (const e of r.objetoRetorno?.Endossos ?? [])
      api('Endosso/listar-todas-parcelas-endossos', {IdEndosso: e.IdEndosso});
  };
  api('Apolice/obter-detalhe-apolice',
    {CodigoPessoaCorretor: Number(pessoa), NumeroApolice: numero});
  api('Corretor/obter-corretores-apolice', {NumeroApolice: numero});
}
function rota() {
  const h = location.hash;
  if (h === '#/apolices') apolices();
  else if (h.startsWith('#/apolice/')) apolice(h.slice(10));
  else main.innerHTML = '<p>inicio</p>';
}
addEventListener('hashchange', rota);
rota();
</script>""".replace("__API__", API).replace("__ORDEM__", str(list(ORDEM_NA_TELA)))


def numero(n: int) -> str:
    return f"100000000{n:04d}"


@contextmanager
def rede_falsa() -> Iterator[tuple[str, list[str]]]:
    """Proxy que recusa tudo: endereço dele e cada pedido à Ezze que escapou do `route`.

    O que a janela manda ao ser fechada não passa pelo `route`; só aqui dá para ver."""
    escapou: list[str] = []

    class Recusa(BaseHTTPRequestHandler):
        def do_CONNECT(self) -> None:
            if "ezzeseguros.com.br" in self.path:
                escapou.append(self.path)
            self.send_error(502)

        do_GET = do_POST = do_CONNECT

        def log_message(self, *_: Any) -> None:
            pass

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Recusa)
    Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{servidor.server_port}", escapou
    finally:
        servidor.shutdown()
        servidor.server_close()


class Portal:
    """`apolices`: CodigoPessoa → [(número, emissão)]. `ganchos` troca a resposta de uma chamada:
    recebe o corpo e devolve (status, corpo), "sem_resposta" ou None para a resposta normal."""

    por_pagina = 15
    vazias = 0  # páginas sem apólice no fim, como no portal real
    linhas = 1  # por apólice na conta das páginas: o portal conta uma por endosso

    def __init__(self) -> None:
        self.apolices: dict[int, list[tuple[str, str]]] = {
            9001: [(numero(n), f"2026-12-0{n}") for n in (1, 2, 3)],
            9003: [(numero(4), "2026-11-20")],
        }
        self.endossos = 2  # por apólice
        self.pedidos: list[tuple[str, dict[str, Any]]] = []
        self.outros: list[tuple[str, str]] = []  # método e fim do caminho do que não é leitura
        self.ganchos: dict[str, Callable[[dict[str, Any]], Any]] = {}
        self.presas: list[Route] = []  # as sem resposta: o teste pode responder atrasado

    def contar(self) -> Counter[str]:
        return Counter(rota for rota, _ in self.pedidos)

    def abertas(self) -> list[str]:
        return [str(c["NumeroApolice"]) for r, c in self.pedidos if r == "obter-detalhe-apolice"]

    def responder(self, route: Route) -> None:
        pedido = route.request
        partes = urlsplit(pedido.url)
        if partes.hostname == "portal.ezzeseguros.com.br" and pedido.method == "GET":
            route.fulfill(content_type="text/html", body=PAGINA)
            return
        rota = partes.path.rsplit("/", 1)[-1]
        if partes.hostname != "bus.ezzeseguros.com.br" or not rota.startswith(
            ("obter", "listar", "consultar")
        ):
            self.outros.append((pedido.method, rota))
            route.fulfill(headers={"access-control-allow-origin": "*"}, body="{}")
            return
        corpo = json.loads(pedido.post_data or "{}")
        self.pedidos.append((rota, corpo))
        gancho = self.ganchos.get(rota)
        saida = gancho(corpo) if gancho else None
        if saida == "sem_resposta":
            self.presas.append(route)
            return
        status, dados = saida or self._normal(rota, corpo)
        route.fulfill(
            status=status,
            headers={"access-control-allow-origin": "*"},
            content_type="application/json",
            body=json.dumps(dados, ensure_ascii=False),
        )

    def _normal(self, rota: str, corpo: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        def ok(**objeto: Any) -> tuple[int, dict[str, Any]]:
            return 200, {"mensagemRetorno": "", "codigoHttp": 200, "objetoRetorno": objeto}

        if rota == "consultar-ramo":
            return ok(Ramos=[])
        if rota == "obter-corretores-assessoria":
            return ok(
                ConsultaCorretoresAssessoria=[
                    {"CodigoPessoa": c, "NomePessoa": n, "NumeroCpfCnpj": d, "Ativo": True}
                    for c, (n, d) in CORRETORAS.items()
                ]
            )
        if rota == "obter-apolices-por-corretor-ramo":
            achadas = [
                (n, dia)
                for n, dia in self.apolices.get(corpo["CodigoPessoaCorretor"], [])
                if corpo["DataInicio"][:10] <= dia <= corpo["DataFim"][:10]
            ]
            if not achadas:
                return 400, {"mensagemRetorno": VAZIO, "codigoHttp": 400}
            inicio = (corpo.get("NumeroPagina", 1) - 1) * self.por_pagina
            return ok(
                Apolices=[
                    {
                        "NumeroApolice": n,
                        "NomeProduto": "Produto Ficticio",
                        "NomeRamo": "Ramo Ficticio",
                        "NomeSegurado": SEGURADO,
                        "DataEmissao": dia,
                    }
                    for n, dia in achadas[inicio : inicio + self.por_pagina]
                ],
                Paginacao=[
                    {
                        "NumeroTotalPaginas": self.vazias
                        - (-len(achadas) * self.linhas // self.por_pagina)
                    }
                ],
            )
        if rota == "listar-todas-parcelas-endossos":
            return ok(
                Parcelas=[
                    {
                        "NumeroParcela": 1,
                        "DataVencimento": "2026-12-30",
                        "ValorParcela": 100.5,
                        "NomeStatusParcela": "Pendente",
                        "NumeroEndosso": corpo["IdEndosso"] % 10,
                    }
                ]
            )
        n = str(corpo["NumeroApolice"])
        dono, dia = next((c, d) for c, itens in self.apolices.items() for m, d in itens if m == n)
        if rota == "obter-detalhe-apolice":
            linha = {
                "NumeroApolice": n,
                "NomeProduto": "Produto Ficticio",
                "NomeRamo": "Ramo Ficticio",
                "DataEmissao": dia,
                "DataInicioVigencia": dia,
                "DataFimVigencia": "2027-12-01",
                "DescricaoStatus": "Emitida",
                "FormaPagamento": "Boleto",
                "ValorTotal": 100.5,
                "NomePessoa": SEGURADO,
                "NumeroCpfCnpj": CPF_SEGURADO,
            }
            return ok(DetalheApolice=[linha] * self.endossos)
        if rota == "listar-endossos":
            return ok(
                Endossos=[
                    {
                        "NumeroApolice": n,
                        "NumeroEndosso": e,
                        "IdEndosso": int(n[-4:]) * 10 + e,
                        "NomeTipoEndosso": "Cobrança" if e else "Apólice",
                        "DataEmissao": dia,
                        "ValorTotal": 100.5,
                        "SituacaoParcela": "Pendente",
                    }
                    for e in range(self.endossos)
                ]
            )
        assert rota == "obter-corretores-apolice"
        return ok(
            CorretoresApolice=[
                {
                    "NumeroApolice": int(n),
                    "PeComissao": 20.5,
                    "CorretorLider": "true",
                    "CodigoCorretor": dono,
                    "Nome": CORRETORAS[dono][0],
                }
            ]
        )
