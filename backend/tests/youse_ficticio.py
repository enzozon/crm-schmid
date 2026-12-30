"""Pacotes fictícios da Youse, montados com o próprio bot (spec 055), e o portal falso (059)."""

import json
import tempfile
import threading
import time
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from bot_youse_renda.contrato_crm import CARDS, CARDS_DINHEIRO, LoteYouse, MesYouse
from bot_youse_renda.csvs import CABECALHO_CANCELAMENTOS, CABECALHO_VENDAS
from bot_youse_renda.pacote import empacotar, nomes_do_mes
from bot_youse_renda.relatorios import ROTULOS

AGORA = datetime.now(UTC).replace(microsecond=0)
OUT, NOV = date(2026, 10, 1), date(2026, 11, 1)


def _csv(cabecalho: tuple[str, ...], *linhas: tuple[str, ...]) -> bytes:
    return "".join(
        ",".join(f'"{c}"' for c in linha) + "\n" for linha in (cabecalho, *linhas)
    ).encode()


def _br(valor: Decimal) -> str:
    return f"{valor:.2f}".replace(".", ",")


def mes(competencia: date, total: int = 1000, *, confere: bool = True) -> tuple[MesYouse, bytes]:
    """Uma venda nova de `total` reais (10% de imposto, 10 parcelas) e nenhum cancelamento."""
    emitido, liquido = Decimal(total), Decimal(total) * 9 / 10
    fim = (competencia + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    dia = f"{competencia:%d/%m/%Y}"
    vendas = _csv(
        CABECALHO_VENDAS,
        ("auto", "9000000000001", "Venda nova", "12", "10 vezes", dia, dia)
        + (_br(emitido / 10), _br(emitido), _br(emitido - liquido), _br(liquido), "0,00"),
    )
    return (
        MesYouse(
            competencia=competencia,
            periodo_fim=fim,
            fechado=True,
            vendas_novas=emitido / 10,
            premio_emitido=emitido,
            premio_liquido=liquido,
            apolices_ativas=competencia.month,
            vendas_realizadas=1,
            cotacoes_realizadas=20,
            renovacoes=0 if confere else 9,
            cancelamento_valor=Decimal(0),
            cancelamentos_qtd=0,
            conferencia="ok" if confere else "nao_confere",
            regras_falhas=[] if confere else ["renovacoes_x_csv"],
            avisos=[],
            csv_vendas_sha256=sha256(vendas).hexdigest(),
            csv_cancelamentos_sha256=sha256(_csv(CABECALHO_CANCELAMENTOS)).hexdigest(),
        ),
        vendas,
    )


def pacote(
    *meses: tuple[MesYouse, bytes], idade: int = 60, assessoria: str = "ASSESSORIA FICTICIA"
) -> bytes:
    """ZIP coletado há `idade` minutos."""
    with tempfile.TemporaryDirectory() as tmp:
        for m, vendas in meses:
            nome_vendas, nome_canc = nomes_do_mes(m)
            (Path(tmp) / nome_vendas).write_bytes(vendas)
            (Path(tmp) / nome_canc).write_bytes(_csv(CABECALHO_CANCELAMENTOS))
        lote = LoteYouse(
            coletado_em=AGORA - timedelta(minutes=idade),
            assessoria=assessoria,
            meses=[m for m, _ in meses],
        )
        return empacotar(lote, Path(tmp))


_LOGIN = """<!doctype html><meta charset="utf-8"><p>{texto}</p>
<form method="post" action="/sessao">
  <input name="usuario" data-autofill><input name="senha" type="password" data-autofill>
  <button>Entrar</button>
</form>{extra}"""

_RELATORIOS = """<!doctype html><meta charset="utf-8">
<p role="text" color="#FFFFFF">ASSESSORIA FICTICIA</p><h1>Relatórios</h1>
<input type="date" name="date.from" min="{minimo}" max="{maximo}">
<input type="date" name="date.end" min="{minimo}" max="{maximo}">
<button id="filtrar">Filtrar Busca</button><div id="filtros"></div>
{cards}
<button id="vendas">Baixar relatório de vendas</button>
<button id="cancelamentos">Baixar relatório de cancelamentos</button>
<script>
const $ = (s) => document.querySelector(s);
let mes = '';
{mutation}
{extra}
$('#filtrar').onclick = async () => {{
  const [ini, fim] = [$('[name="date.from"]').value, $('[name="date.end"]').value];
  $('#filtros').textContent = 'Carregando...';
  const r = await fetch(`/v1/portal/reports/sales?initial_date=${{ini}}&end_date=${{fim}}`);
  if (r.status === 401) {{ location.reload(); return; }}
  for (const [card, valor] of Object.entries(await r.json())) $('#' + card).textContent = valor;
  mes = ini.slice(0, 7);
  $('#filtros').textContent = `Filtros adicionados ${{ini}} ${{fim}}`;
}};
for (const tipo of ['vendas', 'cancelamentos'])
  $('#' + tipo).onclick = async () => {{  // como o portal real: a API dá o endereço do arquivo
    const r = await fetch(`/v1/portal/reports/${{tipo}}/download?mes=${{mes}}`);
    window.open((await r.json()).data.urlFile, '_self');
  }};
</script>"""


class PortalFalso:
    """Portal da Youse em loopback: relatórios, login e o que a guarda não pode deixar passar."""

    def __init__(self, *meses: tuple[MesYouse, bytes], minimo: date, maximo: date) -> None:
        self.meses = {f"{m.competencia:%Y-%m}": (m, vendas) for m, vendas in meses}
        self.minimo, self.maximo = minimo, maximo
        self.logado = True
        self.texto_login = ""
        self.texto_recusa = ""  # aparece só depois do envio
        self.login_aceito = True
        self.escreve = False  # a tela tenta uma mutation ao abrir
        self.sem_card: set[str] = set()
        self.derruba_sessao: set[str] = set()
        self.csv_vazio: set[str] = set()
        self.demora = 0.0  # segundos até a resposta do filtro
        self.script = ""  # roda ao abrir os relatórios
        self.extra_login = ""  # HTML a mais na tela de login
        self.status = 200  # o de /relatorios
        self.pedidos: list[str] = []  # "MÉTODO /caminho[?mes]"
        self.consultas: list[str] = []  # mês de cada filtro aplicado
        self.consultas_dias: list[str] = []  # dia de cada filtro de um dia só
        self.dias: dict[str, dict[str, Decimal | int]] = {}
        portal = self

        class Rotas(BaseHTTPRequestHandler):
            def log_message(self, *_: object) -> None:
                pass

            def _responder(
                self, corpo: str | bytes, tipo: str = "text/html", codigo: int = 200, **extra: str
            ) -> None:
                dados = corpo.encode() if isinstance(corpo, str) else corpo
                self.send_response(codigo)
                self.send_header("Content-Type", tipo)
                self.send_header("Content-Length", str(len(dados)))
                for nome, valor in extra.items():
                    self.send_header(nome.replace("_", "-"), valor)
                self.end_headers()
                self.wfile.write(dados)

            def do_POST(self) -> None:
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                portal.pedidos.append(f"POST {self.path}")
                if self.path == "/sessao" and portal.login_aceito:
                    portal.logado = True
                    self._responder("<p>Bem-vindo</p>")
                else:
                    portal.texto_login = portal.texto_recusa
                    self._responder(portal.tela())

            def do_PUT(self) -> None:
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                portal.pedidos.append(f"PUT {self.path}")
                self._responder("")

            def do_GET(self) -> None:
                partes = urlsplit(self.path)
                portal.pedidos.append(f"GET {partes.path}")
                busca = {k: v[0] for k, v in parse_qs(partes.query).items()}
                if partes.path == "/relatorios":
                    self._responder(portal.tela(), codigo=portal.status)
                elif partes.path == "/popup":  # aba nova que escreve assim que abre
                    self._responder(
                        "<script>fetch('/escrita-do-popup', {method: 'POST', body: 'x'})</script>"
                    )
                elif partes.path == "/v1/portal/reports/sales":
                    ini, fim = busca["initial_date"], busca["end_date"]
                    eh_dia = ini == fim
                    chave = ini if eh_dia else ini[:7]
                    (portal.consultas_dias if eh_dia else portal.consultas).append(chave)
                    time.sleep(portal.demora)
                    if chave in portal.derruba_sessao:
                        portal.logado = False
                    if portal.logado:
                        self._responder(portal.cards(chave), "application/json")
                    else:
                        self._responder("{}", "application/json", 401)
                elif partes.path.endswith("/download"):
                    tipo = partes.path.split("/")[-2]
                    arquivo = f"{portal.url}/csv/{tipo}?mes={busca['mes']}"
                    self._responder(json.dumps({"data": {"urlFile": arquivo}}), "application/json")
                elif partes.path.startswith("/csv/"):
                    tipo = partes.path.rsplit("/", 1)[1]
                    self._responder(
                        portal.csv(tipo, busca["mes"]),
                        "text/csv",
                        Content_Disposition=f'attachment; filename="{tipo}.csv"',
                    )
                else:
                    self._responder("", codigo=404)

        self._servidor = ThreadingHTTPServer(("127.0.0.1", 0), Rotas)
        self.url = f"http://127.0.0.1:{self._servidor.server_port}"
        threading.Thread(target=self._servidor.serve_forever, daemon=True).start()

    def fechar(self) -> None:
        self._servidor.shutdown()
        self._servidor.server_close()

    @property
    def envios(self) -> int:
        return self.pedidos.count("POST /sessao")

    def tela(self) -> str:
        if not self.logado:
            return _LOGIN.format(texto=self.texto_login, extra=self.extra_login)
        mutation = """fetch('/graphql', {method: 'POST', headers: {'content-type':
            'application/json'}, body: JSON.stringify({query: 'mutation { apagar(id: 1) }'})})
            .catch(() => 0);"""
        return _RELATORIOS.format(
            minimo=self.minimo,
            maximo=self.maximo,
            cards="".join(
                f'<div><p>{ROTULOS[nome]}</p><p id="{nome}">0</p></div>' for nome in CARDS
            ),
            mutation=mutation if self.escreve else "",
            extra=self.script,
        )

    def cards(self, chave: str) -> str:
        if len(chave) == 10:
            valores = self.dias.get(chave) or dict.fromkeys(CARDS, 0)
        else:
            valores = self.meses[chave][0].cards()
        textos = {
            nome: f"R$ {_br(Decimal(valor))}" if nome in CARDS_DINHEIRO else str(valor)
            for nome, valor in valores.items()
        }
        if chave in self.sem_card:
            textos["renovacoes"] = "indisponível"
        return json.dumps(textos)

    def csv(self, tipo: str, mes: str) -> bytes:
        if mes in self.csv_vazio:
            return b'"Coluna nova"\n'
        return self.meses[mes][1] if tipo == "vendas" else _csv(CABECALHO_CANCELAMENTOS)
