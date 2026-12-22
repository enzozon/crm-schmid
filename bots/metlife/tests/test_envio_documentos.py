import json
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from threading import Thread

import pytest
from pypdf import PdfReader
from test_documentos import confirmar

from metlife_bot.acompanhamento import acompanhar
from metlife_bot.envio import DiarioEnvios, enviar_documentos, preparar_lote
from metlife_bot.portal_documental import PortalDocumental


@pytest.fixture
def pronto(pacote):
    confirmar(pacote)
    pacote[2].permitir_consolidacao = True
    return pacote


@pytest.fixture
def portal_docs():
    estado = {"uploads": 0, "modo": "ok", "recebidos": {}, "pedidos": []}
    protocolo = "2026.12.16000001"

    def pagina(status=False):
        inputs = "".join(
            '<input type="file" id="' + nome + '">'
            for nome in (
                "PJ_formulario_assinado",
                "PJ_comprovante_bancario",
                "PJ_comprovante_endereco",
                "PJ_contrato_social",
                "PJ_declaracao",
            )
        )
        html = (
            """<input id="nro_formulario"><input id="id_corretor" type="hidden">
        <button onclick="buscarIdCorretor();">Continuar</button>
        <button onclick="consultarProcesso();">Consultar</button>
        """
            + inputs
            + """
        <button id="bt_enviar_arquivos_PJ" onclick="enviar()">Enviar Documentos</button>
        <script>
        let corretor;
        async function buscarIdCorretor() {
          const r=await fetch('/BuscarIdCorretor',{method:'POST',body:new URLSearchParams(
            {nroAcesso:document.querySelector('#nro_formulario').value})});
          corretor=JSON.parse((await r.json()).data).data;
          document.querySelector('#id_corretor').value=corretor.IdCorretor;
        }
        async function enviar() {
          const f=new FormData();
          const ids=['PJ_formulario_assinado','PJ_comprovante_bancario','PJ_comprovante_endereco',
                     'PJ_contrato_social','PJ_declaracao'];
          ids.forEach((id,i)=>f.append('file['+i+']',document.getElementById(id).files[0]));
          f.append('tableName','CAD_CORRETOR_ARQUIVOS'); f.append('rowId','1,2,3,4,5');
          f.append('serverLogin','localhost'); f.append('userIdLogin','1');
          f.append('idCorretor',document.querySelector('#id_corretor').value);
          await fetch('/UploadFiles',{method:'POST',body:f});
        }
        async function consultarProcesso() {
          await fetch('/ConsultarProcesso',{method:'POST',body:new URLSearchParams(
            {nroAcesso:document.querySelector('#nro_formulario').value})});
        }
        </script>"""
        )
        if estado["modo"] == "segunda_identidade":
            html = html.replace("let corretor;", "let corretor; let segunda=Promise.resolve();")
            html = html.replace("const f=new FormData();", "await segunda; const f=new FormData();")
            html += """<script>
              document.querySelector('#PJ_declaracao').addEventListener('change',()=>{
                segunda=buscarIdCorretor();
              });
            </script>"""
        return html.encode()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            estado["pedidos"].append(("GET", self.path))
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            if self.path.startswith("/ImpressaoPJ"):
                cnpj = "11111111111111" if estado["modo"] == "print_errado" else "00000000000000"
                self.wfile.write(f"<p>{protocolo} Corretora Ficticia {cnpj}</p>".encode())
            else:
                self.wfile.write(pagina())

        def do_POST(self):
            estado["pedidos"].append(("POST", self.path))
            body = self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            if self.path == "/BuscarIdCorretor":
                data = {
                    "IdCorretor": 42,
                    "TipoPessoa": 2,
                    "CNPJ": "11111111111111"
                    if estado["modo"] == "identidade_errada"
                    else "00000000000000",
                    "NroAcesso": protocolo,
                    **{f"IdArquivo{i}": i for i in range(1, 6)},
                }
                estado["buscas"] = estado.get("buscas", 0) + 1
                if estado["modo"] == "segunda_identidade" and estado["buscas"] > 1:
                    data.pop("CNPJ")
                    data["IdCorretor"] = 99
                if estado["modo"] in {"sem_cnpj", "print_errado"}:
                    data.pop("CNPJ", None)
            elif self.path == "/ConsultarProcesso":
                data = {
                    "IdCorretor": 42,
                    "Fase1": "Etapa desconhecida",
                    "Fase2": "Análise especial",
                    "Fase3": "Aguardando",
                    "Cor1": "VERDE",
                    "Cor2": "AZUL",
                    "Cor3": "BRANCO",
                    "Observacao": "Nota ficticia",
                }
                if estado["modo"] == "status_outro_corretor":
                    data["IdCorretor"] = 99
            else:
                estado["uploads"] += 1
                estado["rawbody"] = body
                estado["content_type"] = self.headers["Content-Type"]
                if estado.get("antes"):
                    estado["antes"]()
                msg = BytesParser(policy=policy.default).parsebytes(
                    b"Content-Type: " + self.headers["Content-Type"].encode() + b"\r\n\r\n" + body
                )
                estado["recebidos"] = {
                    p.get_param("name", header="content-disposition"): p.get_payload(decode=True)
                    for p in msg.iter_parts()
                    if p.get_filename()
                }
                if estado["modo"] == "sem_recibo":
                    self.wfile.write(b"{}")
                    return
                data = {"IdCorretor": 42, "NroAcesso": protocolo, "QuantidadeArquivos": 5}
            self.wfile.write(
                json.dumps({"data": json.dumps({"resultado": "Success", "data": data})}).encode()
            )

        def log_message(self, *args):
            pass

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=servidor.serve_forever, daemon=True)
    thread.start()
    yield PortalDocumental(f"http://127.0.0.1:{servidor.server_port}/"), estado
    servidor.shutdown()
    servidor.server_close()
    thread.join()


def test_lote_preserva_assinado_e_consolida_complementos(pronto):
    s, m, r, leitor, controle, _ = pronto
    lote = preparar_lote(s, m, r, leitor, controle)
    assert len(lote.arquivos) == 5
    assert lote.arquivos[0].conteudo == (leitor.raiz / m.documentos[0].arquivo).read_bytes()
    assert len(PdfReader(BytesIO(lote.arquivos[3].conteudo)).pages) == 2
    assert len(lote.hash) == 64


def test_envio_tem_intencao_duravel_e_nao_repete(pronto, portal_docs):
    s, m, r, leitor, controle, diario = pronto
    portal, estado = portal_docs
    lote = preparar_lote(s, m, r, leitor, controle)
    envios = DiarioEnvios(diario)
    estado["antes"] = lambda: estado.update(
        intencao=envios.consultar(s.tenant_id, s.par_id).situacao
    )
    result = enviar_documentos(s, m, r, leitor, controle, portal, lote.hash)
    assert result.situacao == "confirmado"
    assert estado["intencao"] == "intencao"
    assert estado["recebidos"]["file[0]"] == lote.arquivos[0].conteudo
    assert enviar_documentos(s, m, r, leitor, controle, portal, lote.hash).situacao == "confirmado"
    assert estado["uploads"] == 1


def test_sem_assinatura_bloqueia_antes_do_portal(pacote, portal_docs):
    s, m, r, leitor, controle, _ = pacote
    portal, estado = portal_docs
    with pytest.raises(ValueError):
        enviar_documentos(s, m, r, leitor, controle, portal, "a" * 64)
    assert estado["pedidos"] == []


def test_identidade_errada_impede_selecao_e_upload(pronto, portal_docs):
    s, m, r, leitor, controle, _ = pronto
    portal, estado = portal_docs
    estado["modo"] = "identidade_errada"
    lote = preparar_lote(s, m, r, leitor, controle)
    assert enviar_documentos(s, m, r, leitor, controle, portal, lote.hash).situacao == "abortado"
    assert estado["uploads"] == 0


def test_resposta_upload_inconclusiva_nao_reenvia(pronto, portal_docs):
    s, m, r, leitor, controle, _ = pronto
    portal, estado = portal_docs
    estado["modo"] = "sem_recibo"
    lote = preparar_lote(s, m, r, leitor, controle)
    assert (
        enviar_documentos(s, m, r, leitor, controle, portal, lote.hash).situacao == "indeterminado"
    )
    assert (
        enviar_documentos(s, m, r, leitor, controle, portal, lote.hash).situacao == "indeterminado"
    )
    assert estado["uploads"] == 1


def test_consulta_preserva_status_e_historico_sem_concluir(pronto, portal_docs):
    s, _m, _, _, _, diario = pronto
    portal, estado = portal_docs
    result = acompanhar(s, diario, portal)
    assert result.fases[0] == "Etapa desconhecida"
    assert result.classificacao == "revisao_manual"
    assert result.observacao == "Nota ficticia"
    assert acompanhar(s, diario, portal).id != result.id
    assert diario.consultar(s.tenant_id, s.par_id).situacao == "confirmado"
    assert estado["uploads"] == 0


def test_producao_fechada_por_padrao(monkeypatch):
    monkeypatch.setattr("metlife_bot.portal_documental.PORTAL_REAL_HOMOLOGADO", True)
    with pytest.raises(ValueError, match="real_desligado"):
        PortalDocumental("https://docs.safee.com.br/WebForms/MetLife/Corretores/")


def test_consolidacao_precisa_autorizacao(pronto):
    s, m, r, leitor, controle, _ = pronto
    r.permitir_consolidacao = False
    with pytest.raises(ValueError, match="consolidacao"):
        preparar_lote(s, m, r, leitor, controle)


def test_lote_diferente_nao_e_reportado_como_enviado(pronto, portal_docs):
    import hashlib

    from test_documentos import pdf_ficticio

    s, m, r, leitor, controle, _ = pronto
    portal, estado = portal_docs
    lote = preparar_lote(s, m, r, leitor, controle)
    enviar_documentos(s, m, r, leitor, controle, portal, lote.hash)
    doc = m.documentos[2]
    novo = pdf_ficticio("Novo comprovante ficticio")
    (leitor.raiz / doc.arquivo).write_bytes(novo)
    doc.sha256 = hashlib.sha256(novo).hexdigest()
    doc.tamanho = len(novo)
    novo_lote = preparar_lote(s, m, r, leitor, controle)
    with pytest.raises(ValueError, match="outro_lote"):
        enviar_documentos(s, m, r, leitor, controle, portal, novo_lote.hash)
    assert estado["uploads"] == 1


def test_multipart_codificado_nao_pode_trocar_bytes_transmitidos(pronto, portal_docs):
    import base64
    from types import SimpleNamespace

    from metlife_bot.portal_documental import conferir_multipart

    s, m, r, leitor, controle, _ = pronto
    portal, estado = portal_docs
    lote = preparar_lote(s, m, r, leitor, controle)
    enviar_documentos(s, m, r, leitor, controle, portal, lote.hash)
    raw = estado["rawbody"].replace(
        b"Content-Type: application/pdf\r\n\r\n" + lote.arquivos[0].conteudo,
        b"Content-Type: application/pdf\r\nContent-Transfer-Encoding: base64\r\n\r\n"
        + base64.b64encode(lote.arquivos[0].conteudo),
        1,
    )
    assert raw != estado["rawbody"]
    request = SimpleNamespace(
        headers={"content-type": estado["content_type"]}, post_data_buffer=raw
    )
    identidade = {"IdCorretor": 42, **{f"IdArquivo{i}": i for i in range(1, 6)}}
    with pytest.raises(ValueError, match="multipart"):
        conferir_multipart(request, lote, identidade)


def test_revogacao_antes_da_intencao_bloqueia_envio(pronto, portal_docs):
    from uuid import UUID

    s, m, r, leitor, controle, _ = pronto
    portal, estado = portal_docs
    registro = controle.confirmar(s, m, leitor, revisor_id=UUID(int=9), signatarios=[1])
    lote = preparar_lote(s, m, r, leitor, controle)

    class Revogar:
        def enviar(self, *args):
            controle.revogar(
                registro.id, revisor_id=UUID(int=10), tenant_id=s.tenant_id, par_id=s.par_id
            )
            portal.enviar(*args)

    assert enviar_documentos(s, m, r, leitor, controle, Revogar(), lote.hash).situacao == "abortado"
    assert estado["uploads"] == 0


def test_identidade_nao_pode_mudar_depois_da_selecao(pronto, portal_docs):
    s, m, r, leitor, controle, _ = pronto
    portal, estado = portal_docs
    estado["modo"] = "segunda_identidade"
    lote = preparar_lote(s, m, r, leitor, controle)
    assert enviar_documentos(s, m, r, leitor, controle, portal, lote.hash).situacao == "abortado"
    assert estado["uploads"] == 0
    assert estado["buscas"] == 1


def test_consulta_real_exige_interruptor_proprio(monkeypatch):
    monkeypatch.setattr("metlife_bot.portal_documental.PORTAL_REAL_HOMOLOGADO", True)
    portal = PortalDocumental(
        "https://docs.safee.com.br/WebForms/MetLife/Corretores/", envio_real_ativo=True
    )

    def proibido(*args, **kwargs):
        raise AssertionError("Nao pode abrir navegador")

    monkeypatch.setattr(portal, "_pagina", proibido)
    with pytest.raises(ValueError, match="consulta_real_desligada"):
        portal.consultar(None, "2026.12.16000001")


def test_multipart_com_bytes_extras_recusado(pronto, portal_docs):
    from types import SimpleNamespace

    from metlife_bot.portal_documental import conferir_multipart

    s, m, r, leitor, controle, _ = pronto
    portal, estado = portal_docs
    lote = preparar_lote(s, m, r, leitor, controle)
    enviar_documentos(s, m, r, leitor, controle, portal, lote.hash)
    request = SimpleNamespace(
        headers={"content-type": estado["content_type"]},
        post_data_buffer=b"nao aprovado\r\n" + estado["rawbody"] + b"nao aprovado",
    )
    identidade = {"IdCorretor": 42, **{f"IdArquivo{i}": i for i in range(1, 6)}}
    with pytest.raises(ValueError, match="multipart"):
        conferir_multipart(request, lote, identidade)


@pytest.mark.parametrize(
    "modo,resultado",
    [
        ("sem_cnpj", "confirmado"),
        ("print_errado", "abortado"),
    ],
)
def test_identidade_sem_cnpj_usa_impressao(pronto, portal_docs, modo, resultado):
    s, m, r, leitor, controle, _ = pronto
    portal, estado = portal_docs
    estado["modo"] = modo
    lote = preparar_lote(s, m, r, leitor, controle)
    assert enviar_documentos(s, m, r, leitor, controle, portal, lote.hash).situacao == resultado
    assert estado["uploads"] == (1 if resultado == "confirmado" else 0)


def test_status_de_outro_corretor_nao_e_aceito(pacote, portal_docs):
    s, _, _, _, _, diario = pacote
    portal, estado = portal_docs
    estado["modo"] = "status_outro_corretor"
    with pytest.raises(ValueError, match="consulta_inconclusiva"):
        acompanhar(s, diario, portal)
    assert estado["uploads"] == 0


def test_consulta_independe_de_assinaturas(pacote, portal_docs):
    s, _, _, _, _, diario = pacote
    result = acompanhar(s, diario, portal_docs[0])
    assert result.classificacao == "revisao_manual"


def test_consolidacao_recusa_estrutura_de_formulario(pronto):
    import hashlib

    from pypdf import PdfWriter
    from pypdf.generic import NameObject, NumberObject

    s, m, r, leitor, controle, _ = pronto
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer._root_object[NameObject("/AcroForm")] = NumberObject(7)
    buffer = BytesIO()
    writer.write(buffer)
    doc = next(d for d in m.documentos if d.tipo == "contrato_social")
    conteudo = buffer.getvalue()
    (leitor.raiz / doc.arquivo).write_bytes(conteudo)
    doc.sha256 = hashlib.sha256(conteudo).hexdigest()
    doc.tamanho = len(conteudo)
    with pytest.raises(ValueError, match="consolidacao"):
        preparar_lote(s, m, r, leitor, controle)
