import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from threading import Thread

import pytest
from pypdf import PdfReader

from metlife_bot.diario import Diario
from metlife_bot.geracao import PortalGeracao
from metlife_bot.modelos import SnapshotMetlife
from metlife_bot.operacoes import gerar
from metlife_bot.previa import preparar

PROTOCOLO = "2026.12.16000001"


@pytest.fixture
def portal_geracao(dados, tmp_path):
    dados["config"]["payload_cadastro"] = {
        "Nome": "Corretora Ficticia",
        "CNPJ": "00000000000000",
        "TipoPessoa": "2",
    }
    estado = {"posts": 0, "modo": "ok", "antes": None}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            if self.path.startswith("/ImpressaoPJ"):
                texto = (
                    ""
                    if estado["modo"] == "pdf_falha"
                    else (
                        f"<h1>Formulário {PROTOCOLO}</h1><p>Corretora Ficticia</p><p>00000000000000</p>"
                    )
                )
                self.wfile.write(texto.encode())
            else:
                self.wfile.write(b"""<a id="linkPJ" href="#pj">PJ</a><input id="PJ_razao_social">
                <input id="PJ_cnpj"><input id="PJ_controlador_1"><input id="PJ_controlador_cpf_1">
                <select id="PJ_controlador_qualificacao_1"><option>Controlador</option></select>
                <select id="PJ_controlador_pep_1"><option value="0">N&#227;o</option></select>
                <button id="PJ_imprimir" onclick="enviar()">Gerar Formul&#225;rio para Impress&#227;o</button>
                <script>async function enviar() {
                const corpo = new URLSearchParams({
                Nome: document.querySelector('#PJ_razao_social').value,
                CNPJ: document.querySelector('#PJ_cnpj').value, TipoPessoa:'2'});
                const r=await fetch('/CadastrarCorretor',{method:'POST',body:corpo});
                const j=JSON.parse((await r.json()).data);
                location.href='/ImpressaoPJ?nroAcesso='+j.data.NroAcesso;
                }</script>""")

        def do_POST(self):
            estado["posts"] += 1
            if estado["antes"]:
                estado["antes"]()
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            retorno = {"resultado": "Success", "data": {"NroAcesso": PROTOCOLO}}
            if estado["modo"] == "sem_protocolo":
                retorno = {"resultado": "Success", "data": {}}
            self.wfile.write(json.dumps({"data": json.dumps(retorno)}).encode())

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield PortalGeracao(f"http://127.0.0.1:{server.server_port}/"), estado
    server.shutdown()
    server.server_close()
    thread.join()


def test_gera_com_intencao_e_pdf_real(dados, portal_geracao, tmp_path):
    portal, estado = portal_geracao
    s = SnapshotMetlife(**dados)
    d = Diario(tmp_path / "diario.sqlite")
    estado["antes"] = lambda: estado.update(intencao=d.consultar(s.tenant_id, s.par_id).situacao)
    resultado = gerar(s, preparar(s).hash, d, portal, tmp_path / "artefatos")
    assert resultado.situacao == "confirmado"
    assert resultado.pdf_disponivel
    assert estado["intencao"] == "intencao"
    assert estado["posts"] == 1
    pdf = next((tmp_path / "artefatos").glob("*.pdf")).read_bytes()
    texto = "".join(p.extract_text() for p in PdfReader(BytesIO(pdf)).pages)
    assert PROTOCOLO in texto and "Corretora Ficticia" in texto
    assert d.consultar(s.tenant_id, s.par_id).pdf_sha256


def test_hash_divergente_nao_envia(dados, portal_geracao, tmp_path):
    portal, estado = portal_geracao
    with pytest.raises(ValueError, match="hash_divergente"):
        gerar(
            SnapshotMetlife(**dados), "0" * 64, Diario(tmp_path / "d.db"), portal, tmp_path / "pdf"
        )
    assert estado["posts"] == 0


def test_protocolo_salvo_antes_de_falha_no_pdf(dados, portal_geracao, tmp_path):
    portal, estado = portal_geracao
    s = SnapshotMetlife(**dados)
    d = Diario(tmp_path / "d.db")
    estado["modo"] = "pdf_falha"
    r = gerar(s, preparar(s).hash, d, portal, tmp_path / "pdf")
    assert r.situacao == "confirmado" and not r.pdf_disponivel
    assert d.consultar(s.tenant_id, s.par_id).protocolo == PROTOCOLO
    estado["modo"] = "ok"
    r = gerar(s, preparar(s).hash, d, portal, tmp_path / "pdf")
    assert r.pdf_disponivel
    assert estado["posts"] == 1


def test_resposta_inconclusiva_nunca_repete(dados, portal_geracao, tmp_path):
    portal, estado = portal_geracao
    s = SnapshotMetlife(**dados)
    d = Diario(tmp_path / "d.db")
    estado["modo"] = "sem_protocolo"
    r = gerar(s, preparar(s).hash, d, portal, tmp_path / "pdf")
    assert r.situacao == "indeterminado"
    s.versao = "v2"
    r = gerar(s, preparar(s).hash, d, portal, tmp_path / "pdf")
    assert r.situacao == "indeterminado"
    assert estado["posts"] == 1


def test_producao_desligada_por_padrao(monkeypatch):
    monkeypatch.setattr("metlife_bot.geracao.PORTAL_REAL_HOMOLOGADO", True)
    with pytest.raises(ValueError, match="envio_real_desligado"):
        PortalGeracao("https://docs.safee.com.br/WebForms/MetLife/Corretores/Cadastro")


def test_payload_nao_aprovado_nao_sai(dados, portal_geracao, tmp_path):
    portal, estado = portal_geracao
    dados["config"]["payload_cadastro"]["Nome"] = "Outra Empresa Ficticia"
    s = SnapshotMetlife(**dados)
    d = Diario(tmp_path / "d.db")
    r = gerar(s, preparar(s).hash, d, portal, tmp_path / "pdf")
    assert estado["posts"] == 0
    assert r.situacao == "abortado"


def test_timeout_apos_intencao_fica_indeterminado(dados, tmp_path):
    class PortalTimeout:
        def cadastrar(self, snapshot, hash_aprovado, intencao, confirmar):
            intencao()
            raise TimeoutError("sem resposta")

    s = SnapshotMetlife(**dados)
    d = Diario(tmp_path / "d.db")
    r = gerar(s, preparar(s).hash, d, PortalTimeout(), tmp_path / "pdf")
    assert r.situacao == "indeterminado"
    assert d.consultar(s.tenant_id, s.par_id).situacao == "indeterminado"


def test_worker_antigo_nao_altera_reserva_nova(dados, tmp_path):
    s = SnapshotMetlife(**dados)
    d = Diario(tmp_path / "d.db")

    class PortalLeasePerdida:
        def cadastrar(self, snapshot, hash_aprovado, intencao, confirmar):
            antiga = d.consultar(s.tenant_id, s.par_id)
            agora = antiga.trava_ate + 1
            nova = d.reservar(s.tenant_id, s.par_id, "cadastro", "v2", "a" * 64, agora=agora)
            d.registrar_intencao(nova.id, agora=agora)

    r = gerar(s, preparar(s).hash, d, PortalLeasePerdida(), tmp_path / "pdf")
    assert r.situacao == "ocupado"
    assert d.consultar(s.tenant_id, s.par_id).situacao == "intencao"


def test_publicacao_pdf_concorrente_mantem_hash(dados, tmp_path, monkeypatch):
    import hashlib
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier, Event, Lock

    s = SnapshotMetlife(**dados)
    d = Diario(tmp_path / "d.db")
    op = d.reservar(s.tenant_id, s.par_id, "cadastro", s.versao, preparar(s).hash)
    d.registrar_intencao(op.id)
    d.confirmar(op.id, PROTOCOLO)
    barreira, segundo, mutex = Barrier(2), Event(), Lock()
    contagem = [0]
    original = d.registrar_pdf

    def registrar_invertido(operation_id, sha256):
        with mutex:
            contagem[0] += 1
            ordem = contagem[0]
        if ordem == 1:
            assert segundo.wait(5)
            original(operation_id, sha256)
        else:
            original(operation_id, sha256)
            segundo.set()

    monkeypatch.setattr(d, "registrar_pdf", registrar_invertido)

    class PortalPDF:
        def recuperar_pdf(self, nro_acesso, snapshot):
            import os

            barreira.wait(timeout=5)
            return b"%PDF-1.4 " + os.urandom(16) + b"\n%%EOF"

    with ThreadPoolExecutor(2) as executor:
        resultados = list(
            executor.map(
                lambda _: gerar(s, preparar(s).hash, d, PortalPDF(), tmp_path / "pdf"), [1, 2]
            )
        )
    assert all(r.pdf_disponivel for r in resultados)
    arquivo = next((tmp_path / "pdf").glob("*.pdf")).read_bytes()
    assert d.consultar(s.tenant_id, s.par_id).pdf_sha256 == hashlib.sha256(arquivo).hexdigest()


def test_cli_gera_pdf_sem_expor_dados(dados, portal_geracao, tmp_path, capsys):
    from metlife_bot.cli import main

    portal, estado = portal_geracao
    s = SnapshotMetlife(**dados)
    arquivo = tmp_path / "snapshot.json"
    arquivo.write_text(s.model_dump_json(), encoding="utf-8")
    codigo = main(
        [
            "gerar",
            str(arquivo),
            "--url-local",
            portal.url,
            "--hash-aprovado",
            preparar(s).hash,
            "--confirmar-geracao",
            "--diario",
            str(tmp_path / "diario.sqlite"),
            "--pasta-pdf",
            str(tmp_path / "pdf"),
        ]
    )
    saida = capsys.readouterr().out
    assert codigo == 0
    assert json.loads(saida)["pdf_disponivel"]
    assert "Corretora Ficticia" not in saida
    assert estado["posts"] == 1
