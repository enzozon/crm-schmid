"""Protótipo local do cadastro MAPFRE com destinatário e dados fictícios."""

import argparse
import json
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass
from email import policy
from email.message import EmailMessage
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, HTTPServer
from io import BytesIO
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit
from uuid import UUID

from pypdf import PdfReader

ANEXOS = {
    "formulario_mapfre.pdf": "Formulario MAPFRE",
    "contrato_social.pdf": "Contrato social",
    "cartao_cnpj.pdf": "Cartao CNPJ",
    "cartao_susep.pdf": "Cartao SUSEP",
}
PAR_DEMONSTRACAO = UUID("11111111-1111-4111-8111-111111111111")
PAR_EM_ANALISE = UUID("22222222-2222-4222-8222-222222222222")
PAR_SEM_ANEXO = UUID("33333333-3333-4333-8333-333333333333")
PRONTO = "pronto_para_envio"
ENVIADO = "enviado"
INDETERMINADO = "envio_indeterminado"
ROTA_PARES = "/cadastros/pares"
REMETENTE_MAPFRE = "hevelyn@tschmid.com.br"


@dataclass(frozen=True)
class Anexo:
    nome: str
    conteudo: bytes


@dataclass(frozen=True)
class PedidoMapfre:
    par_id: UUID
    razao_social: str
    cnpj: str
    susep: str
    socio_nome: str
    socio_cpf: str
    socio_email: str
    socio_telefone: str
    anexos: tuple[Anexo, ...]


@dataclass(frozen=True)
class Resultado:
    registrado: bool
    eml: bytes
    confirmacao_perdida: bool = False


@dataclass(frozen=True)
class EstadoCaixa:
    eml: bytes | None = None
    confirmacao_perdida: bool = False
    timeout_sem_aceite: bool = False


class RetornoPendente(RuntimeError):
    """O envio simulado existe e falta confirmar a atualização no CRM."""


class AguardandoReconciliacao(RuntimeError):
    """O par está bloqueado até a conferência do aceite no provedor simulado."""


def validar_pdf(nome: str, arquivo: bytes) -> None:
    try:
        with BytesIO(arquivo) as dados:
            leitor = PdfReader(dados, strict=True)
            if not len(leitor.pages):
                raise ValueError("Documento sem páginas.")
            for pagina in leitor.pages:
                conteudo = pagina.get_contents()
                if conteudo is not None:
                    # O leitor só interpreta o fluxo da página ao acessar as operações.
                    _ = conteudo.operations
    except Exception as erro:
        raise ValueError(f"Não foi possível abrir o PDF: {nome}.") from erro


def montar_email(pedido: PedidoMapfre) -> bytes:
    corretora = (
        ("RAZÃO SOCIAL", pedido.razao_social),
        ("CNPJ", pedido.cnpj),
        ("SUSEP", pedido.susep),
    )
    socio = (
        ("NOME", pedido.socio_nome),
        ("CPF", pedido.socio_cpf),
        ("E-MAIL", pedido.socio_email),
        ("TELEFONE", pedido.socio_telefone),
    )
    for rotulo, valor in (*corretora, *socio):
        if not isinstance(valor, str) or not valor.strip() or len(valor.splitlines()) != 1:
            raise ValueError(f"Campo obrigatório ausente ou inválido: {rotulo}")

    anexos = {anexo.nome: anexo.conteudo for anexo in pedido.anexos}
    if len(pedido.anexos) != len(ANEXOS) or anexos.keys() != ANEXOS.keys():
        raise ValueError("O pedido precisa conter exatamente um PDF de cada tipo exigido.")
    for nome, arquivo in anexos.items():
        validar_pdf(nome, arquivo)

    mensagem = EmailMessage(policy=policy.SMTP)
    mensagem["From"] = REMETENTE_MAPFRE
    mensagem["To"] = "mapfre@example.invalid"
    mensagem["Subject"] = "[SIMULAÇÃO] Solicitação de cadastro de corretora"
    mensagem["Message-ID"] = f"<mapfre.{pedido.par_id}@example.invalid>"
    mensagem["X-Par-Id"] = str(pedido.par_id)
    mensagem.set_content(
        "\n".join(
            [
                "Bom dia, Ana!",
                "",
                "Tudo bom?",
                "",
                "Solicito cadastro da corretora abaixo.",
                "",
                *(f"{rotulo}: {valor.strip()}" for rotulo, valor in corretora),
                "",
                "Dados do sócio para cadastro no Mapfre Negócios",
                "",
                *(f"{rotulo}: {valor.strip()}" for rotulo, valor in socio),
            ]
        )
    )
    for nome in ANEXOS:
        mensagem.add_attachment(
            anexos[nome],
            maintype="application",
            subtype="pdf",
            filename=nome,
        )
    return mensagem.as_bytes()


def caixa_simulada(
    banco: Path,
    pedido: PedidoMapfre,
    *,
    simular_timeout: bool = False,
    simular_timeout_sem_aceite: bool = False,
) -> Resultado:
    """Simula o aceite durável pelo provedor antes de devolver a confirmação."""
    eml = montar_email(pedido)
    par_id = str(pedido.par_id)
    registrado = False
    with closing(sqlite3.connect(banco, timeout=10)) as conexao, conexao:
        conexao.execute("BEGIN IMMEDIATE")
        conexao.execute("""
            CREATE TABLE IF NOT EXISTS envios (
                par_id TEXT NOT NULL PRIMARY KEY,
                eml BLOB NOT NULL
            )
        """)
        conexao.execute(
            "CREATE TABLE IF NOT EXISTS confirmacoes_perdidas (par_id TEXT PRIMARY KEY)"
        )
        conexao.execute("CREATE TABLE IF NOT EXISTS timeouts_sem_aceite (par_id TEXT PRIMARY KEY)")
        estado = _ler_caixa(conexao, par_id)
        if estado.eml is None and not estado.confirmacao_perdida:
            if simular_timeout_sem_aceite and not estado.timeout_sem_aceite:
                # O provedor simulado registra um desfecho definitivo separado dos aceites.
                conexao.execute("INSERT INTO timeouts_sem_aceite VALUES (?)", (par_id,))
                conexao.execute("INSERT INTO confirmacoes_perdidas VALUES (?)", (par_id,))
                estado = EstadoCaixa(confirmacao_perdida=True, timeout_sem_aceite=True)
            else:
                conexao.execute("INSERT INTO envios VALUES (?, ?)", (par_id, eml))
                if simular_timeout:
                    conexao.execute("INSERT INTO confirmacoes_perdidas VALUES (?)", (par_id,))
                estado = EstadoCaixa(eml, simular_timeout, estado.timeout_sem_aceite)
                registrado = True
    if estado.eml is None:
        raise TimeoutError("O provedor simulado não retornou uma confirmação de aceite.")
    if registrado and simular_timeout:
        raise TimeoutError("O provedor aceitou a mensagem, mas a confirmação simulada se perdeu.")
    return Resultado(registrado, estado.eml, estado.confirmacao_perdida)


def _ler_caixa(conexao: sqlite3.Connection, par_id: str) -> EstadoCaixa:
    tabelas = {linha[0] for linha in conexao.execute("SELECT name FROM sqlite_schema")}
    linha = None
    if "envios" in tabelas:
        linha = conexao.execute("SELECT eml FROM envios WHERE par_id = ?", (par_id,)).fetchone()
    pendente = (
        "confirmacoes_perdidas" in tabelas
        and conexao.execute(
            "SELECT 1 FROM confirmacoes_perdidas WHERE par_id = ?",
            (par_id,),
        ).fetchone()
        is not None
    )
    sem_aceite = (
        "timeouts_sem_aceite" in tabelas
        and conexao.execute(
            "SELECT 1 FROM timeouts_sem_aceite WHERE par_id = ?",
            (par_id,),
        ).fetchone()
        is not None
    )
    return EstadoCaixa(linha[0] if linha else None, pendente, sem_aceite)


def _estado_caixa(banco: Path, par_id: UUID) -> EstadoCaixa:
    if not banco.exists():
        return EstadoCaixa()
    with closing(sqlite3.connect(banco.resolve().as_uri() + "?mode=ro", uri=True)) as conexao:
        conexao.execute("BEGIN")
        return _ler_caixa(conexao, str(par_id))


def pdf_ficticio(titulo: str) -> bytes:
    """Monta uma página PDF de demonstração com texto ASCII fixo."""
    texto = (
        f"BT /F1 20 Tf 72 720 Td ({titulo}) Tj "
        "0 -34 Td /F1 12 Tf (Documento ficticio - somente simulacao.) Tj ET"
    ).encode("ascii")
    objetos = (
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Length {len(texto)} >>\nstream\n".encode("ascii") + texto + b"\nendstream",
    )
    pdf = bytearray(b"%PDF-1.4\n")
    posicoes = []
    for numero, objeto in enumerate(objetos, start=1):
        posicoes.append(len(pdf))
        pdf.extend(f"{numero} 0 obj\n".encode("ascii") + objeto + b"\nendobj\n")
    inicio_xref = len(pdf)
    total = len(objetos) + 1
    pdf.extend(f"xref\n0 {total}\n0000000000 65535 f \n".encode("ascii"))
    for posicao in posicoes:
        pdf.extend(f"{posicao:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        f"trailer\n<< /Size {total} /Root 1 0 R >>\nstartxref\n{inicio_xref}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return bytes(pdf)


def pedido_ficticio(par_id: UUID) -> PedidoMapfre:
    return PedidoMapfre(
        par_id=par_id,
        razao_social="Corretora Exemplo de Testes Ltda.",
        cnpj="00.000.000/0000-00",
        susep="DEMO-SUSEP",
        socio_nome="Sócio de Demonstração",
        socio_cpf="000.000.000-00",
        socio_email="socio@example.invalid",
        socio_telefone="(00) 00000-0000",
        anexos=tuple(Anexo(nome, pdf_ficticio(titulo)) for nome, titulo in ANEXOS.items()),
    )


def _recursos_crm() -> dict[str, tuple[str, bytes]]:
    recursos = {}
    for par_id, status, retirar_anexo in (
        (PAR_DEMONSTRACAO, PRONTO, None),
        (PAR_EM_ANALISE, "em_analise", None),
        (PAR_SEM_ANEXO, PRONTO, "cartao_susep.pdf"),
    ):
        pedido = pedido_ficticio(par_id)
        caminho = f"{ROTA_PARES}/{par_id}"
        documentos = [anexo for anexo in pedido.anexos if anexo.nome != retirar_anexo]
        metadados = {
            "par_id": str(par_id),
            "seguradora": "mapfre",
            "status": status,
            "dados": {
                "razao_social": pedido.razao_social,
                "cnpj": pedido.cnpj,
                "susep": pedido.susep,
                "socio_nome": pedido.socio_nome,
                "socio_cpf": pedido.socio_cpf,
                "socio_email": pedido.socio_email,
                "socio_telefone": pedido.socio_telefone,
            },
            "anexos": [anexo.nome for anexo in documentos],
        }
        recursos[caminho] = ("application/json", json.dumps(metadados).encode("utf-8"))
        for anexo in documentos:
            recursos[f"{caminho}/anexos/{anexo.nome}"] = ("application/pdf", anexo.conteudo)
    return recursos


@contextmanager
def servir_http_local(rotas):
    """Disponibiliza o servidor apenas na máquina local e encerra ao sair."""
    with HTTPServer(("127.0.0.1", 0), rotas) as servidor:
        thread = Thread(target=servidor.serve_forever, kwargs={"poll_interval": 0.05})
        thread.start()
        try:
            yield f"http://127.0.0.1:{servidor.server_port}"
        finally:
            servidor.shutdown()
            thread.join()


def api_crm_ficticia(banco_crm: Path):
    """Prepara as rotas e o estado persistente do CRM da simulação."""
    recursos = _recursos_crm()
    with closing(sqlite3.connect(banco_crm)) as conexao, conexao:
        conexao.execute("CREATE TABLE IF NOT EXISTS pares_enviados (par_id TEXT PRIMARY KEY)")
        conexao.execute("CREATE TABLE IF NOT EXISTS pares_prontos (par_id TEXT PRIMARY KEY)")
        conexao.execute("CREATE TABLE IF NOT EXISTS pares_indeterminados (par_id TEXT PRIMARY KEY)")

    def status_atual(conexao, pedido):
        par_id = pedido["par_id"]
        (enviado, indeterminado, pronto) = conexao.execute(
            """
            SELECT EXISTS(SELECT 1 FROM pares_enviados WHERE par_id = :id),
                   EXISTS(SELECT 1 FROM pares_indeterminados WHERE par_id = :id),
                   EXISTS(SELECT 1 FROM pares_prontos WHERE par_id = :id)
        """,
            {"id": par_id},
        ).fetchone()
        if enviado:
            return ENVIADO
        if indeterminado:
            return INDETERMINADO
        return PRONTO if pronto else pedido["status"]

    class Rotas(BaseHTTPRequestHandler):
        def do_GET(self):
            recurso = recursos.get(self.path)
            if recurso is None:
                self.send_error(404)
                return
            tipo, corpo = recurso
            if tipo == "application/json":
                pedido = json.loads(corpo)
                with closing(sqlite3.connect(banco_crm)) as conexao:
                    pedido["status"] = status_atual(conexao, pedido)
                corpo = json.dumps(pedido).encode("utf-8")
            self._responder(tipo, corpo)

        def do_POST(self):
            caminho = self.path.removesuffix("/status")
            recurso = recursos.get(caminho)
            if caminho == self.path or recurso is None or recurso[0] != "application/json":
                self.send_error(404)
                return

            tamanho = self.headers.get("Content-Length", "")
            if not tamanho.isdigit() or int(tamanho) > 100:
                self.send_error(400)
                return
            try:
                dados = json.loads(self.rfile.read(int(tamanho)))
            except ValueError:
                self.send_error(400)
                return
            reconciliacao = dados in (
                {"para": ENVIADO, "reconciliar": True},
                {"para": PRONTO, "reconciliar": True},
            )
            if not reconciliacao and dados not in (
                {"para": PRONTO},
                {"para": ENVIADO},
                {"para": INDETERMINADO},
            ):
                self.send_error(422)
                return

            pedido = json.loads(recurso[1])
            para = dados["para"]
            with closing(sqlite3.connect(banco_crm)) as conexao, conexao:
                atual = status_atual(conexao, pedido)
                if (atual, para) == ("em_analise", PRONTO):
                    conexao.execute("INSERT INTO pares_prontos VALUES (?)", (pedido["par_id"],))
                elif (atual, para) == (PRONTO, INDETERMINADO):
                    conexao.execute(
                        "INSERT INTO pares_indeterminados VALUES (?)", (pedido["par_id"],)
                    )
                elif (atual, para, reconciliacao) == (INDETERMINADO, PRONTO, True):
                    conexao.execute(
                        "DELETE FROM pares_indeterminados WHERE par_id = ?",
                        (pedido["par_id"],),
                    )
                elif para == ENVIADO and (atual, reconciliacao) in (
                    (PRONTO, False),
                    (INDETERMINADO, True),
                ):
                    conexao.execute("INSERT INTO pares_enviados VALUES (?)", (pedido["par_id"],))
                elif atual != para:
                    self.send_error(409)
                    return
            retorno = {"par_id": pedido["par_id"], "status": para}
            self._responder("application/json", json.dumps(retorno).encode("utf-8"))

        def _responder(self, tipo: str, corpo: bytes):
            self.send_response(200)
            self.send_header("Content-Type", tipo)
            self.send_header("Content-Length", str(len(corpo)))
            self.end_headers()
            self.wfile.write(corpo)

        def log_message(self, formato, *args):
            return

    return servir_http_local(Rotas)


def _consultar_crm(conexao: HTTPConnection, caminho: str, tipo: str, recurso: str) -> bytes:
    conexao.request("GET", caminho, headers={"Accept": tipo})
    with conexao.getresponse() as resposta:
        if resposta.status == 404:
            raise ValueError(f"{recurso} não encontrado na API fictícia.")
        if resposta.status != 200 or resposta.headers.get_content_type() != tipo:
            raise ValueError(f"Resposta inválida da API fictícia para {recurso}.")
        return resposta.read()


def _alterar_status(conexao: HTTPConnection, caminho: str, par_id: UUID, dados: dict) -> None:
    conexao.request(
        "POST",
        f"{caminho}/status",
        body=json.dumps(dados),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
    )
    with conexao.getresponse() as resposta:
        if resposta.status != 200:
            raise ValueError(f"O CRM fictício respondeu HTTP {resposta.status}.")
        if json.load(resposta) != {"par_id": str(par_id), "status": dados["para"]}:
            raise ValueError("O CRM fictício não confirmou o status solicitado para este par.")


def _marcar_enviado(conexao: HTTPConnection, caminho: str, par_id: UUID) -> None:
    _alterar_status(conexao, caminho, par_id, {"para": ENVIADO})


def _marcar_indeterminado(conexao: HTTPConnection, caminho: str, par_id: UUID) -> None:
    _alterar_status(conexao, caminho, par_id, {"para": INDETERMINADO})


def _conexao_crm(api_url: str) -> HTTPConnection:
    destino = urlsplit(api_url)
    if destino.scheme != "http" or destino.hostname != "127.0.0.1" or destino.port is None:
        raise ValueError("A API fictícia deve usar HTTP em 127.0.0.1 com porta local.")
    return HTTPConnection(destino.hostname, destino.port, timeout=5)


def reconciliar_envio(caixa: Path, api_url: str, par_id: UUID) -> str:
    """Reconcilia apenas com um desfecho definitivo registrado pelo provedor simulado."""
    if not caixa.exists():
        raise ValueError("O provedor simulado ainda não confirmou um desfecho para este par.")
    with closing(sqlite3.connect(caixa, timeout=10)) as banco, banco:
        banco.execute("BEGIN IMMEDIATE")
        estado = _ler_caixa(banco, str(par_id))
        if estado.eml is not None and estado.confirmacao_perdida:
            para = ENVIADO
        elif estado.eml is None and estado.timeout_sem_aceite:
            para = PRONTO
            banco.execute("DELETE FROM confirmacoes_perdidas WHERE par_id = ?", (str(par_id),))
        else:
            raise ValueError("O provedor simulado ainda não confirmou um desfecho para este par.")

    with closing(_conexao_crm(api_url)) as conexao:
        _alterar_status(
            conexao,
            f"{ROTA_PARES}/{par_id}",
            par_id,
            {"para": para, "reconciliar": True},
        )
    return para


def validar_resposta_crm(pedido: object) -> None:
    """Recusa um contrato incompleto antes de qualquer efeito de envio."""
    campos = {
        "razao_social",
        "cnpj",
        "susep",
        "socio_nome",
        "socio_cpf",
        "socio_email",
        "socio_telefone",
    }
    if not isinstance(pedido, dict):
        raise ValueError("Resposta do CRM precisa ser um objeto.")
    if not all(isinstance(pedido.get(k), str) for k in ("par_id", "seguradora", "status")):
        raise ValueError("Identidade ou status inválido na resposta do CRM.")
    if not isinstance(pedido.get("anexos"), list) or not all(
        isinstance(nome, str) for nome in pedido["anexos"]
    ):
        raise ValueError("Lista de anexos inválida na resposta do CRM.")
    dados = pedido.get("dados")
    if not isinstance(dados, dict) or set(dados) != campos:
        raise ValueError("Os sete campos MAPFRE estão incompletos na resposta do CRM.")
    if not all(isinstance(valor, str) for valor in dados.values()):
        raise ValueError("Os campos MAPFRE precisam ser texto.")


def processar_par(
    caixa: Path,
    api_url: str,
    par_id: UUID,
    *,
    simular_timeout: bool = False,
    simular_timeout_sem_aceite: bool = False,
) -> Resultado:
    """Consulta o par e baixa os PDFs antes de chamar a montagem do e-mail."""

    caminho = f"{ROTA_PARES}/{par_id}"
    with closing(_conexao_crm(api_url)) as conexao:
        pedido = json.loads(_consultar_crm(conexao, caminho, "application/json", "Par"))
        validar_resposta_crm(pedido)
        if pedido["par_id"] != str(par_id) or pedido["seguradora"] != "mapfre":
            raise ValueError("O par retornado pela API não corresponde à solicitação MAPFRE.")
        estado = _estado_caixa(caixa, par_id)
        if pedido["status"] == INDETERMINADO:
            # Só a reconciliação explícita remove a pendência de um timeout sem aceite.
            if (
                estado.eml is not None
                or estado.confirmacao_perdida
                or not estado.timeout_sem_aceite
            ):
                raise AguardandoReconciliacao
            try:
                _alterar_status(conexao, caminho, par_id, {"para": PRONTO, "reconciliar": True})
            except (OSError, HTTPException, ValueError) as erro:
                raise RetornoPendente(
                    "A liberação local ainda precisa de confirmação pelo CRM."
                ) from erro
            pedido["status"] = PRONTO
        if pedido["status"] not in (PRONTO, ENVIADO):
            raise ValueError(f"Status {pedido['status']}; o par precisa estar {PRONTO}.")

        if pedido["status"] == ENVIADO:
            if estado.eml is None:
                raise ValueError(
                    "O par consta como Enviado, mas a mensagem original não está nesta caixa."
                )
            return Resultado(False, estado.eml)

        resultado = Resultado(False, estado.eml, estado.confirmacao_perdida) if estado.eml else None
        try:
            if resultado is None and not estado.confirmacao_perdida:
                resultado = _registrar_pedido_pronto(
                    caixa,
                    conexao,
                    caminho,
                    par_id,
                    pedido,
                    simular_timeout=simular_timeout,
                    simular_timeout_sem_aceite=simular_timeout_sem_aceite,
                )
        except TimeoutError:
            estado = _estado_caixa(caixa, par_id)
            if not estado.confirmacao_perdida:
                raise

        if estado.confirmacao_perdida or (resultado is not None and resultado.confirmacao_perdida):
            try:
                _marcar_indeterminado(conexao, caminho, par_id)
            except (OSError, HTTPException, ValueError) as erro:
                raise RetornoPendente(
                    "A confirmação se perdeu. Repita para registrar o estado indeterminado."
                ) from erro
            raise AguardandoReconciliacao

        try:
            _marcar_enviado(conexao, caminho, par_id)
        except (OSError, HTTPException, ValueError) as erro:
            raise RetornoPendente(
                "Mensagem preservada na caixa local. Repita para confirmar o status."
            ) from erro
        return resultado


def _registrar_pedido_pronto(
    caixa,
    conexao,
    caminho,
    par_id,
    pedido,
    *,
    simular_timeout: bool,
    simular_timeout_sem_aceite: bool,
) -> Resultado:
    nomes = pedido["anexos"]
    faltam = ANEXOS.keys() - set(nomes)
    if faltam:
        raise ValueError(f"Anexos obrigatórios ausentes: {', '.join(sorted(faltam))}.")
    if len(nomes) != len(ANEXOS):
        raise ValueError("A API precisa listar exatamente os quatro anexos obrigatórios.")

    anexos = []
    for nome in ANEXOS:
        arquivo = _consultar_crm(conexao, f"{caminho}/anexos/{nome}", "application/pdf", nome)
        anexos.append(Anexo(nome, arquivo))
    return caixa_simulada(
        caixa,
        PedidoMapfre(par_id=par_id, anexos=tuple(anexos), **pedido["dados"]),
        simular_timeout=simular_timeout,
        simular_timeout_sem_aceite=simular_timeout_sem_aceite,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--par-id", type=UUID, default=PAR_DEMONSTRACAO)
    parser.add_argument(
        "--caixa", type=Path, required=True, help="Banco SQLite local da simulação."
    )
    parser.add_argument("--eml", type=Path, help="Caminho para exportar a mensagem original.")
    args = parser.parse_args()

    banco_crm = args.caixa.with_name(f"{args.caixa.name}.crm.sqlite3")
    try:
        with api_crm_ficticia(banco_crm) as url:
            resultado = processar_par(args.caixa, url, args.par_id)
    except RetornoPendente as erro:
        parser.exit(3, f"RETORNO PENDENTE | par_id={args.par_id} | {erro}\n")
    except AguardandoReconciliacao:
        parser.exit(
            3, f"AGUARDANDO RECONCILIAÇÃO | par_id={args.par_id} | status_crm={INDETERMINADO}\n"
        )
    except (OSError, HTTPException, ValueError) as erro:
        parser.exit(2, f"PEDIDO BLOQUEADO | par_id={args.par_id} | {erro}\n")
    if args.eml:
        try:
            with args.eml.open("xb") as arquivo:
                arquivo.write(resultado.eml)
        except FileExistsError:
            if args.eml.read_bytes() != resultado.eml:
                parser.error("Já existe um arquivo diferente no caminho de --eml.")
    estado = "ENVIO SIMULADO REGISTRADO" if resultado.registrado else "DUPLICADO IGNORADO"
    print(f"{estado} | par_id={args.par_id} | status_crm={ENVIADO}")


if __name__ == "__main__":
    main()
