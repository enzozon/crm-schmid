from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from metlife_bot.modelos import SnapshotMetlife
from metlife_bot.portal import PortalMetlife


@pytest.fixture
def servidor(request):
    recebidas = []
    html = """<a id="linkPJ" href="#pj">PJ</a><div id="pj">
    <input id="PJ_razao_social"><input id="PJ_cnpj">
    <select id="PJ_rendimento"><option value="">Selecione</option>
    <option value="">até R$ 100.000,00</option></select>
    <input id="PJ_controlador_1"><input id="PJ_controlador_cpf_1">
    <select id="PJ_controlador_qualificacao_1"><option>Controlador</option></select>
    <select id="PJ_controlador_pep_1"><option value="0">Não</option></select></div>
    <script>
    fetch('/CadastrarCorretor', {method:'POST', body:'tentativa'}).catch(()=>{});
    fetch('/UploadFiles').catch(()=>{});
    fetch('https://example.invalid/').catch(()=>{});
    </script>"""

    if getattr(request, "param", "") == "invertido":
        html = html.replace('value="0">Não', 'value="0">Sim')

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            recebidas.append(("GET", self.path))
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(html.encode())

        def do_POST(self):
            recebidas.append(("POST", self.path))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}/", recebidas
    server.shutdown()
    server.server_close()
    thread.join()


def test_previa_rele_campos_e_bloqueia_escritas(dados, servidor):
    url, recebidas = servidor
    dados["dados_pj"]["PJ_rendimento"] = "até R$ 100.000,00"
    previa = PortalMetlife(url).preencher(SnapshotMetlife(**dados))
    assert previa.campos["PJ_rendimento"] == "até R$ 100.000,00"
    assert previa.campos["PJ_razao_social"] == "Corretora Ficticia"
    assert recebidas == [("GET", "/")]


def test_layout_alterado_interrompe(dados, servidor):
    dados["dados_pj"]["PJ_campo_inexistente"] = "x"
    with pytest.raises(ValueError, match="campo_desconhecido"):
        PortalMetlife(servidor[0]).preencher(SnapshotMetlife(**dados))


@pytest.mark.parametrize("servidor", ["invertido"], indirect=True)
def test_pep_com_rotulo_invertido_interrompe(dados, servidor):
    with pytest.raises(ValueError, match="opcao_alterada"):
        PortalMetlife(servidor[0]).preencher(SnapshotMetlife(**dados))


@pytest.mark.parametrize(
    "url",
    [
        "https://docs.safee.com.br/WebForms/MetLife/Corretores/Cadastro",
        "http://localhost/",
        "http://127.0.0.1/?acao=gravar",
    ],
)
def test_mvp_recusa_destino_real_ou_ambiguo(url):
    with pytest.raises(ValueError, match="url_local"):
        PortalMetlife(url)
