"""Spec 028: robô Bradesco de pré-credenciamento (preparar -> prévia -> aprovação -> enviar).

Só a página FALSA local (tests/fixtures/bradesco_falsa), servida aqui em 127.0.0.1, com
Receita, SUSEP, consulta-doc, CEP, anexos e cadastro/pj/ falsos. Nunca o site real do Bradesco,
nunca captcha. Só dados fictícios (CNPJ e CPF com DV gerados, `@exemplo.com`, PDFs sintéticos).
Os testes com navegador levam o marcador `navegador`.
"""

import base64
import hashlib
import json
import logging
import threading
import time
import uuid
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlsplit
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader, PdfWriter
from sqlalchemy import Engine, text

from app.publico.documentos import raiz_uploads
from app.robos import bradesco_cadastro as robo
from app.robos import excelsior as base
from app.robos import historico
from app.robos.catalogo import CATALOGO
from app.robos.mapfre import pasta_anexos
from app.robos.previa import UrlRecusada, caminho_print, raiz_prints
from tests.ia_falsa import IAFalsa
from tests.ia_falsa import ia_falsa as ia_falsa
from tests.test_producao_db import Pessoa
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import interno
from tests.test_publico_pedido import gerar_cpf, pedido
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites
from tests.test_robo_excelsior import chromium as chromium

PASTA = Path(__file__).parent / "fixtures" / "bradesco_falsa"
FUSO = ZoneInfo("America/Sao_Paulo")
SUSEP_PJ = "202012345"
SUSEP_PF = "100000001"
PROPOSTA = {
    "Automóvel Individual": ["produtoAuto"],
    "Automóvel Frota": ["produtoAuto"],
    "Residencial": ["produtoRE"],
    "Empresarial (abaixo de R$30MM de IS)": ["produtoRE"],
    "Empresarial (acima de R$30MM de IS)": ["produtoRE"],
    "RD Máquinas e Equipamentos": ["produtoRE"],
    "Saúde e benefícios": ["produtoSaude", "produtoDental", "produtoVida"],
    "Garantia": [],
    "Consórcio": [],
}
FIXOS: dict[str, Any] = {
    "sucursal_codigo": "617",
    "sucursal_nome": "VITORIA MERCADO",
    "sucursal_segmento": "CORPORATE_MERCADO",
    "sucursal_uf": "ES",
    "sucursal_cidade": "VITORIA",
    "proposta_por_foco": PROPOSTA,
    "bancos_duplicados": {"237": "Banco Bradesco"},
    "sondagem_hora": "10:00",
    "sondagem_max_dia": 30,
    "sondagem_conclui_sozinha": False,
}
PEDIDO_EXTRA: dict[str, Any] = {
    "susep": SUSEP_PJ,
    "logradouro": "Rua Ficticia",
    "numero": "100",
    "bairro": "Bairro Ficticio",
    "data_fundacao": date(2010, 3, 15),
    "capital_social": 10000,
    "inscricao_municipal": "12345",
    "foco": ["Automóvel Individual", "Saúde e benefícios"],
}


def sucursal(codigo: str, nome: str, canal: str, uf: str, cidade: str) -> dict[str, Any]:
    """Item do listaSucursais.json com as chaves do site (calibração de 13/12/2026)."""
    return {"codigoSucursal": codigo, "nomeSucursal": nome, "descricaoCanalVenda": canal,
            "enderecoUf": uf, "enderecoCidade": cidade, "logradouro": "AV FICTICIA",
            "enderecoNumero": "1"}  # fmt: skip


SUCURSAIS = [
    sucursal("617", "VITORIA MERCADO", "MERCADO", "ES", "VITORIA"),
    sucursal("618", "VITORIA REDE", "REDE", "ES", "VITORIA"),
    sucursal("619", "VITORIA DA CONQUISTA MERCADO", "MERCADO", "BA", "V.DA CONQUISTA"),
    sucursal("700", "BELO HORIZONTE CORPORATE", "CORPORATE", "MG", "BELO HORIZONTE"),
]
# como no site: o código se repete e a opção do select tem value = código
BANCOS = [
    {"codigo": "001", "descricao": "Banco Ficticio Um"},
    {"codigo": "237", "descricao": "Banco NEXT"},
    {"codigo": "237", "descricao": "Banco Bradesco"},
    {"codigo": "341", "descricao": "Banco Ficticio Itau"},
]
SIMPLES = [{"codigo": "01", "percentual": "2,00"}, {"codigo": "02", "percentual": "3,50"}]
PROTOCOLO = "12345"
# Service Worker malicioso: sobe um anexo assim que instala (fora do alcance do context.route)
SW_FALSO = """
self.addEventListener('install', (e) => e.waitUntil(
  fetch('/V2/bssi-bff-cadastro-api/v1/save-file/', {method: 'POST', body: '{}'}).catch(() => {})
));
"""


def pdf(n: int) -> bytes:
    """PDF sintético válido (leitura estrita), diferente para cada n."""
    escritor = PdfWriter()
    escritor.add_blank_page(width=100 + n, height=100 + n)
    saida = BytesIO()
    escritor.write(saida)
    return saida.getvalue()


# --- servidor da página falsa ---


class Falsa(ThreadingHTTPServer):
    chamadas: list[str]
    doc: str  # LIVRE | ANDAMENTO | CADASTRADO
    doc_status: int
    receita: str  # ok | falha
    receita_cpf: str  # ok | nao_localizado (CPF do sócio)
    susep_erro: str | None  # invalida | invalida_socio | indisponivel
    susep_atraso: float  # só na consulta do formulário
    ceps: dict[str, tuple[str, str] | None]
    cfg: dict[str, Any]
    uploads: list[tuple[str, str, bytes]]
    upload_falha: bool
    envios: list[Any]
    resposta_pj: str  # ok | timeout
    bundle_sem: str | None
    sucursais: list[dict[str, Any]]


class Manipulador(BaseHTTPRequestHandler):
    server: Falsa

    def log_message(self, *args: Any) -> None:
        pass

    def _json(self, corpo: Any, status: int = 200) -> None:
        dados = json.dumps(corpo).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(dados)))
        self.end_headers()
        self.wfile.write(dados)

    def _arquivo(self, dados: bytes, tipo: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(dados)))
        self.end_headers()
        self.wfile.write(dados)

    def do_GET(self) -> None:
        partes = urlsplit(self.path)
        caminho = partes.path
        nome = caminho.rsplit("/", 1)[-1]
        if caminho.startswith("/wcm/connect/"):  # como o site: o nome vem no cmpntname
            nome = dict(parse_qsl(partes.query)).get("cmpntname", "").removeprefix("assets/dados/")
        if caminho.endswith("/seja-um-corretor"):
            self.server.chamadas.append("pagina")
            self._arquivo((PASTA / "index.html").read_bytes(), "text/html; charset=utf-8")
        elif nome == "main.f4k3h4sh.js":
            self.server.chamadas.append("bundle")
            js = (PASTA / "main.js").read_text()
            if self.server.bundle_sem:
                js = js.replace(self.server.bundle_sem, "removido")
            self._arquivo(js.encode(), "application/javascript")
        elif nome == "sw-falso.js":
            self.server.chamadas.append("sw")
            self._arquivo(SW_FALSO.encode(), "application/javascript")
        elif nome == "falsa-config.json":
            self._json(self.server.cfg)
        elif nome == "listaSucursais.json":
            if "atraso" in dict(parse_qsl(partes.query)):
                time.sleep(2)
            self._json(self.server.sucursais)
        elif nome == "bancos.json":
            self._json(BANCOS)
        elif nome == "simples.json":
            self._json(SIMPLES)
        elif "/consulta_cep/" in caminho:
            self.server.chamadas.append("cep")
            local = self.server.ceps.get(nome, ("CIDADE FICTICIA", "ES"))
            if local is None:
                self._json({"erro": "cep"}, 404)
                return
            self._json(
                {"logradouro": "RUA DO CEP", "bairro": "BAIRRO DO CEP", "cidade": local[0],
                 "uf": local[1]}
            )  # fmt: skip
        else:
            self.send_error(404)

    def do_POST(self) -> None:
        tamanho = int(self.headers.get("Content-Length") or 0)
        try:
            corpo = json.loads(self.rfile.read(tamanho) or b"{}")
        except ValueError:
            corpo = {}
        op = urlsplit(self.path).path.split("/v1/", 1)[-1].strip("/")
        self.server.chamadas.append(op)
        servidor = self.server
        if op == "auth-fed":
            self._json({"token": "ficticio"})
        elif op == "consulta-rbrf":
            if len(str(corpo.get("documento") or "")) == 11 and servidor.receita_cpf != "ok":
                self._json({"codigo": "RBRF0001", "mensagem": "CPF/CNPJ NAO LOCALIZADO NA SRF"})
                return
            self._json({"erro": "falha"} if servidor.receita == "falha" else {"situacao": "ATIVA"})
        elif op == "consulta-susep":
            documento = str(corpo.get("documento") or "")
            if servidor.susep_erro == "invalida_socio":
                if len(documento) == 11:
                    self._json({"erro": "invalida"})
                    return
            elif servidor.susep_erro:
                self._json({"erro": servidor.susep_erro})
                return
            if corpo.get("formulario") and servidor.susep_atraso:
                time.sleep(servidor.susep_atraso)
            susep = SUSEP_PF if len(documento) == 11 else SUSEP_PJ
            self._json({"susep": susep, "ramo": "T"})
        elif op == "consulta-doc":
            if servidor.doc_status != 200:
                self._json({"erro": "status"}, servidor.doc_status)
                return
            self._json({"situacao": servidor.doc})
        elif op == "save-file":
            if servidor.upload_falha:
                self._json({"erro": "falhou"}, 500)
                return
            dados = base64.b64decode(corpo.get("conteudo") or "")
            servidor.uploads.append((str(corpo.get("tipo")), str(corpo.get("nome")), dados))
            self._json({"zidP8": str(uuid.uuid4())})
        elif op == "cadastro/pj":
            servidor.envios.append(corpo)
            if servidor.resposta_pj == "timeout":
                time.sleep(3)
            self._json({"ZNUM_PROTOC": "0000" + PROTOCOLO, "ZMSG_RETORNO": "OK"})
        else:
            self._json({"erro": "desconhecida"}, 400)


@pytest.fixture
def falsa() -> Iterator[Falsa]:
    servidor = Falsa(("127.0.0.1", 0), Manipulador)
    servidor.chamadas, servidor.uploads, servidor.envios = [], [], []
    servidor.doc, servidor.doc_status, servidor.receita = "LIVRE", 200, "ok"
    servidor.receita_cpf = "ok"
    servidor.susep_erro, servidor.susep_atraso, servidor.ceps, servidor.cfg = None, 0.0, {}, {}
    servidor.upload_falha, servidor.resposta_pj, servidor.bundle_sem = False, "ok", None
    servidor.sucursais = list(SUCURSAIS)
    fio = threading.Thread(target=servidor.serve_forever, daemon=True)
    fio.start()
    yield servidor
    servidor.shutdown()
    servidor.server_close()


@pytest.fixture(autouse=True)
def sem_espera(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(robo, "ESPERAS_RETENTATIVA", (0.0, 0.0))
    monkeypatch.setattr(robo, "ESPERA_LIMITE_S", 0.0)
    monkeypatch.setattr(robo, "ATRASO_TECLA_MS", 0)


def url_da(falsa: Falsa) -> str:
    return f"http://127.0.0.1:{falsa.server_address[1]}/clientes/atendimento/seja-um-corretor"


def preparar(owner_engine: Engine, falsa: Falsa) -> str | None:
    return robo.preparar_um(owner_engine, robo.preencher_no_navegador(url_da(falsa), "test"))


def enviar(owner_engine: Engine, falsa: Falsa) -> str | None:
    return robo.enviar_um(owner_engine, robo.enviar_no_navegador(url_da(falsa), "test"))


# --- dados ---


def _owner(owner_engine: Engine, sql: str, **params: Any) -> Any:
    with owner_engine.begin() as conn:
        return conn.execute(text(sql), params)


def config(owner_engine: Engine, **mudar: Any) -> None:
    fixos = {**FIXOS, **mudar}
    _owner(
        owner_engine,
        "UPDATE seguradora_config SET valores_fixos = CAST(:f AS jsonb), versao = versao + 1"
        " WHERE seguradora = 'bradesco'",
        f=json.dumps({k: v for k, v in fixos.items() if v is not None}),
    )


def documento(
    owner_engine: Engine,
    tipo: str,
    conteudo: bytes,
    socio: int | None = None,
    par: str | None = None,
) -> None:
    """Documento ok no storage temporário (CRM_RAIZ do conftest), com tamanho e SHA-256."""
    linha = _owner(
        owner_engine,
        "SELECT s.tenant_id, s.pedido_id, (SELECT id FROM pedido_socios WHERE pedido_id ="
        " s.pedido_id AND ordem = :o) AS socio FROM pedido_seguradoras s"
        " WHERE s.seguradora = 'bradesco'"
        " AND (CAST(:par AS uuid) IS NULL OR s.id = CAST(:par AS uuid))",
        o=socio or 0,
        par=par,
    ).one()
    chave = f"{linha.tenant_id}/{uuid.uuid4()}"
    caminho = raiz_uploads() / chave
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_bytes(conteudo)
    _owner(
        owner_engine,
        "INSERT INTO pedido_documentos (tenant_id, pedido_id, tipo, storage_chave, mime, tamanho,"
        " sha256, situacao, socio_id) VALUES (:t, :p, :tipo, :c, 'application/pdf', :n, :h,"
        " 'ok', :s)",
        t=linha.tenant_id,
        p=linha.pedido_id,
        tipo=tipo,
        c=chave,
        n=len(conteudo),
        h=hashlib.sha256(conteudo).digest(),
        s=linha.socio,
    )


def pedido_update(owner_engine: Engine, **campos: Any) -> None:
    sets = ", ".join(f"{c} = :{c}" for c in campos)
    _owner(owner_engine, f"UPDATE pedidos_cadastro SET {sets}", **campos)


def completar(owner_engine: Engine) -> None:
    """Dados, configuração e documentos que deixam todo par Bradesco pronto para envio."""
    pedido_update(owner_engine, **PEDIDO_EXTRA)
    _owner(owner_engine, "UPDATE pedido_socios SET susep = :s WHERE ordem = 1", s=SUSEP_PF)
    config(owner_engine)
    _owner(owner_engine, "UPDATE pedido_seguradoras SET status = 'pronto_para_envio'")
    pares = _owner(
        owner_engine, "SELECT id::text FROM pedido_seguradoras WHERE seguradora = 'bradesco'"
    ).scalars()
    for p in list(pares):
        for n, tipo in enumerate(
            (
                "cartao_cnpj",
                "contrato_social",
                "contrato_social",
                "comprovante_susep",
                "inscricao_municipal",
            ),
            1,
        ):
            documento(owner_engine, tipo, pdf(n), par=p)
        for n, tipo in enumerate(("socio_rg", "socio_cpf", "socio_susep"), 6):
            documento(owner_engine, tipo, pdf(n), socio=1, par=p)
        documento(owner_engine, "socio_rg", pdf(9), socio=2, par=p)


@pytest.fixture
def par(portal: TestClient, tenant: uuid.UUID, owner_engine: Engine) -> str:
    resposta = portal.post("/publico/pedidos", json=pedido(seguradoras=("bradesco",)))
    assert resposta.status_code == 201, resposta.text
    completar(owner_engine)
    return str(
        _owner(
            owner_engine, "SELECT id FROM pedido_seguradoras WHERE seguradora = 'bradesco'"
        ).scalar_one()
    )


@pytest.fixture
def disparado(par: str, equipe: dict[str, Pessoa]) -> str:
    resposta = interno(equipe["gestor"]).post(f"/cadastros/pares/{par}/robo")
    assert resposta.status_code == 201, resposta.text
    return par


def ligar(owner_engine: Engine) -> None:
    _owner(owner_engine, "UPDATE seguradora_config SET envio_real_ativo = true")
    canario(owner_engine, "ok")


def canario(owner_engine: Engine, situacao: str) -> None:
    _owner(
        owner_engine,
        "SELECT robo_registrar_canario(tenant_id, 'bradesco', :s, :ok, true, '{}', NULL)"
        " FROM seguradora_config WHERE seguradora = 'bradesco'",
        s=situacao,
        ok=situacao == "ok",
    )


def previa_de(pessoa: Pessoa, par_id: str) -> dict[str, Any]:
    resposta = interno(pessoa).get(f"/cadastros/pares/{par_id}/previa")
    assert resposta.status_code == 200, resposta.text
    return dict(resposta.json())


def aprovar(owner_engine: Engine, gestor: Pessoa, par_id: str) -> None:
    ligar(owner_engine)
    previa = previa_de(gestor, par_id)
    resposta = interno(gestor).post(
        f"/cadastros/pares/{par_id}/robo/confirmar",
        json={"execucao_previa_id": previa["id"], "previa_hash": previa["previa_sha256"]},
    )
    assert resposta.status_code == 202, resposta.text


def execucao(owner_engine: Engine, etapa: str) -> Any:
    with owner_engine.connect() as conn:
        return (
            conn.execute(
                text(
                    "SELECT * FROM robo_execucoes WHERE etapa = :e ORDER BY criado_em DESC LIMIT 1"
                ),
                {"e": etapa},
            )
            .mappings()
            .one()
        )


def status_par(owner_engine: Engine, par_id: str) -> tuple[str, str | None]:
    linha = _owner(
        owner_engine,
        "SELECT status::text, protocolo_seguradora FROM pedido_seguradoras WHERE id = :p",
        p=par_id,
    ).one()
    return linha[0], linha[1]


def stub(valores: robo.Valores) -> robo.Previa:
    """Preencher sem navegador."""
    return [{"etapa": "empresa", "campo": "razao_social", "valor": valores["razao_social"]}]


def nunca(_valores: robo.Valores) -> robo.Previa:
    raise AssertionError("o navegador não devia abrir")


# --- regras puras ---

# não cabe em 40 nem abreviada
LONGA = "Corretora de Seguros Ficticia & Associados do Vale Ltda"


def _socio(n: int, **mudar: Any) -> dict[str, Any]:
    d: dict[str, Any] = {
        "id": str(uuid.uuid4()),
        "tipo": "com_susep" if n == 1 else "sem_susep",
        "cpf": gerar_cpf(f"{n:03d}456789"),
        "nome": f"Socio Ficticio {n}",
        "nascimento": "1980-05-20",
        "rg": "12.345-67",
        "rg_orgao": "SSP",
        "rg_uf": "ES",
        "rg_emissao": "2000-01-10",
        "quota": 5000.0,
        "celular": "(27) 90000-0000",
        "telefone_fixo": None,
        "email": f"socio{n}@exemplo.com",
        "cep": "29000-000",
        "logradouro": "Rua Ficticia",
        "numero": "10",
        "complemento": None,
        "bairro": "Centro",
        "cidade": "Cidade Ficticia",
        "uf": "ES",
        "susep": SUSEP_PF if n == 1 else None,
    }
    d.update(mudar)
    return d


def _snap(socios: list[dict[str, Any]] | None = None, **pedido_mudar: Any) -> dict[str, Any]:
    return {
        "par": {"seguradora": "bradesco"},
        "pedido": {
            "razao_social": "Corretora Ficticia Ltda",
            "cnpj": "11.222.333/0001-81",
            "susep": SUSEP_PJ,
            "data_fundacao": "2010-03-15",
            "capital_social": 10000.0,
            "inscricao_municipal": "1.234-5",
            "cep": "01001-000",
            "logradouro": "Rua Ficticia",
            "numero": "100",
            "bairro": "Centro",
            "cidade": "Cidade Ficticia",
            "uf": "ES",
            "email": "contato@exemplo.com",
            "whatsapp": "27900000000",
            "telefone": "2733334444",
            "simples": True,
            "aliquota_iss": 2,
            "foco": ["Automóvel Individual"],
            **pedido_mudar,
        },
        "bancario": {"banco_codigo": "341", "agencia": "0001", "conta": "12345", "digito": "6"},
        "socios": socios if socios is not None else [_socio(1), _socio(2)],
        "config": {"versao": 1, "valores_fixos": FIXOS},
    }


@pytest.mark.parametrize(
    ("entrada", "saida"),
    [
        ("Seguros & Cia. Ltda.", "Seguros Cia Ltda"),
        ("Corretora São João Ação  Ltda", "Corretora Sao Joao Acao Ltda"),
        ("A" * 40, "A" * 40),
    ],
)
def test_razao_social_transformada(entrada: str, saida: str) -> None:
    assert robo.razao_social(entrada) == saida


@pytest.mark.parametrize(
    ("entrada", "saida"),
    [
        # 48 caracteres: precisa das duas trocas
        ("CORRETORA DE SEGUROS FICTICIA DO VALE VERDE LTDA",
         "CORR DE SEG FICTICIA DO VALE VERDE LTDA"),
        # 40: não mexe
        ("Corretora de Seguros Ficticia Verde Ltda", "Corretora de Seguros Ficticia Verde Ltda"),
        # 41: a primeira troca basta, "Seguros" fica
        ("Corretora de Seguros Ficticia Verdes Ltda", "CORR de Seguros Ficticia Verdes Ltda"),
        # palavra repetida: troca todas; "Segurosul" não é palavra inteira
        ("Seguros e Seguros Segurosul Ficticia Verde", "SEG e SEG Segurosul Ficticia Verde"),
        # acento sai antes de abreviar
        ("Administração e Serviços Ficticios do Vale Verde Ltda",
         "ADM e SERV Ficticios do Vale Verde Ltda"),
    ],
)  # fmt: skip
def test_razao_social_abreviada(entrada: str, saida: str) -> None:
    assert robo.razao_social(entrada) == saida


def test_razao_social_longa_e_mascaras() -> None:
    with pytest.raises(base.Parada, match="razao_social_longa"):
        robo.razao_social(LONGA)
    v = robo.montar_valores(_snap(numero="S/N"))
    assert v["numero"] == "SN" and v["cnpj"] == "11222333000181" and v["cep"] == "01001000"
    assert v["inscricao_municipal"] == "12345" and v["capital"] == "1000000"
    assert v["telefone"] == "2733334444" and v["celular"] == "27900000000"
    assert v["socios"][0]["rg"] == "1234567" and v["socios"][0]["quota"] == "500000"
    assert v["produtos"] == ["produtoAuto"] and v["aliquota"] == 2
    with pytest.raises(robo.Motivo) as erro:
        robo.montar_valores(_snap(complemento="SALA 1001 BLOCO B"))
    assert erro.value.motivo == "formato_invalido" and erro.value.campos == ["complemento"]
    with pytest.raises(robo.Motivo) as erro:
        robo.montar_valores(_snap(socios=[_socio(1, rg="12-34/AB*"), _socio(2)]))
    assert erro.value.campos == ["socio_1.rg"]
    futura = date(date.today().year + 1, 1, 1).isoformat()
    with pytest.raises(base.Parada, match="formato_invalido"):
        robo.montar_valores(_snap(data_fundacao=futura))


@pytest.mark.parametrize(
    ("banco", "digito", "motivo"),
    [("001", None, "agencia_digito_ausente"), ("237", "", "agencia_digito_ausente"),
     ("41", None, "agencia_digito_ausente"), ("237", "7", None), ("341", None, None)],
)  # fmt: skip
def test_digito_da_agencia(banco: str, digito: str | None, motivo: str | None) -> None:
    snap = _snap()
    snap["bancario"] |= {"banco_codigo": banco, "agencia_digito": digito}
    if motivo is None:
        v = robo.montar_valores(snap)
        assert v["agencia_digito"] == digito and v["banco"] == banco.zfill(3)
        assert v["banco_rotulo"] == ("Banco Bradesco" if banco == "237" else None)
    else:
        with pytest.raises(base.Parada, match=motivo):
            robo.montar_valores(snap)


@pytest.mark.parametrize(
    ("tipos", "ok"),
    [
        (["com_susep"], True),
        (["com_susep", "sem_susep", "sem_susep"], True),
        (["responsavel_tecnico", "sem_susep"], True),
        (["responsavel_tecnico"], False),
        (["com_susep", "com_susep"], False),
        (["com_susep", "responsavel_tecnico", "sem_susep"], False),
        (["sem_susep"], False),
    ],
)
def test_composicao_societaria(tipos: list[str], ok: bool) -> None:
    socios = [{"tipo": t} for t in tipos]
    if ok:
        robo.conferir_composicao(socios)
    else:
        with pytest.raises(base.Parada, match="composicao_societaria_invalida"):
            robo.conferir_composicao(socios)


def test_quotas_capital_e_socios() -> None:
    with pytest.raises(base.Parada, match="capital_diferente_das_quotas"):
        robo.montar_valores(_snap(socios=[_socio(1), _socio(2, quota=4999.99)]))
    with pytest.raises(base.Parada, match="capital_ausente"):
        robo.montar_valores(_snap(capital_social=None))
    with pytest.raises(robo.Motivo) as falta:
        robo.montar_valores(_snap(socios=[]))
    assert falta.value.motivo == "faltam_dados_socios"
    with pytest.raises(robo.Motivo) as falta:
        robo.montar_valores(_snap(socios=[_socio(1, rg_emissao=None), _socio(2)]))
    assert falta.value.campos == ["socio_1.rg_emissao"]
    with pytest.raises(base.Parada, match="socio_susep_ausente"):
        robo.montar_valores(_snap(socios=[_socio(1, susep="123"), _socio(2)]))
    rt = [_socio(1, tipo="responsavel_tecnico", quota=0), _socio(2, quota=10000.0)]
    v = robo.montar_valores(_snap(socios=rt))
    assert v["socios"][0]["quota"] is None and v["socios"][0]["tipo"] == "3"
    with pytest.raises(base.Parada, match="socios_demais"):
        robo.montar_valores(_snap(socios=[_socio(n) for n in range(1, 17)]))
    with pytest.raises(base.Parada, match="filial_nao_suportada"):
        robo.montar_valores(_snap(cnpj="11222333000262"))


def test_proposta_pelo_foco() -> None:
    v = robo.montar_valores(_snap(foco=["Saúde e benefícios", "Residencial"]))
    assert v["produtos"] == ["produtoVida", "produtoRE", "produtoSaude", "produtoDental"]
    with pytest.raises(base.Parada, match="proposta_vazia"):
        robo.montar_valores(_snap(foco=["Garantia"]))
    with pytest.raises(base.Parada, match="config_incompleta"):
        robo.conferir_fixos({**FIXOS, "proposta_por_foco": {"Garantia": ["produtoGarantia"]}})
    with pytest.raises(base.Parada, match="config_incompleta"):
        robo.conferir_fixos({**FIXOS, "sucursal_nome": ""})


def test_banco_repetido_escolhido_pelo_nome() -> None:
    """O select do site tem value = código, repetido (237 NEXT e Bradesco): vai pelo índice."""

    class Pagina:
        def evaluate(self, _js: str) -> list[list[str]]:
            return [["", "SELECIONE"], ["237", " 237 - Banco NEXT "],
                    ["237", " 237 - Banco Bradesco "]]  # fmt: skip

    v = {"banco": "237", "banco_rotulo": "Banco Bradesco"}
    assert robo._opcao_banco(Pagina(), v) == 2  # type: ignore[arg-type]
    with pytest.raises(base.Parada, match="banco_ambiguo"):
        robo._opcao_banco(Pagina(), v | {"banco_rotulo": None})  # type: ignore[arg-type]


def test_protocolo_e_modal() -> None:
    assert robo.protocolo_de((200, {"ZNUM_PROTOC": "000012345"}), "12345") == "12345"
    assert robo.protocolo_de((200, {"ZNUM_PROTOC": "0042"}), None) == "42"
    assert robo.protocolo_de((200, {}), "77") == "77"
    for resposta, tela in (((200, {"ZNUM_PROTOC": "1"}), "2"), ((500, {}), "1"), (None, None)):
        with pytest.raises(robo.Indeterminado):
            robo.protocolo_de(resposta, tela)
    assert robo.motivo_do_modal("O capital social deve ser igual à soma das quotas.") == (
        "capital_diferente_das_quotas"
    )
    assert robo.motivo_do_modal("Composição societária inválida.") == (
        "composicao_societaria_invalida"
    )
    assert robo.motivo_do_modal("Anexe todos os documentos.") == "documento_ausente"
    # textos do bundle do site
    real = "Total do capital da empresa, diferente da somatória do capital dos sócios."
    assert robo.motivo_do_modal(real) == "capital_diferente_das_quotas"
    assert robo.motivo_do_modal("Outro erro.") == "validacao_recusada"


def test_trava_de_rede_por_etapa() -> None:
    rede = robo.Rede("www.bradescoseguros.com.br", "production")
    site = "https://www.bradescoseguros.com.br/clientes/atendimento/"
    bff = "https://susc.bradescoseguros.com.br/V2/bssi-bff-cadastro-api/v1/"
    assert rede.decidir(site + "seja-um-corretor", "GET") == "seguir"
    assert rede.decidir(bff + "consulta-doc/", "POST") == "seguir"
    assert rede.decidir(bff + "consulta-susep", "POST") == "seguir"
    assert rede.decidir(bff + "consulta_cep/29000000", "GET") == "seguir"
    assert rede.decidir("https://fonts.exemplo.com/a.woff", "GET") == "abortar"
    # telemetria de terceiros que o portal manda a cada página: aborta sem trava_rede
    assert rede.decidir("https://www.google-analytics.com/collect", "POST") == "abortar"
    assert rede.decidir("https://bf1.bf.dynatrace.com/bf", "POST") == "abortar"
    assert rede.decidir(site + "outro-post", "POST") == "barrar"
    # host do Bradesco fora da lista: barrado, mesmo sendo POST "qualquer"
    assert rede.decidir("https://api.bradescoseguros.com.br/x", "POST") == "barrar"
    assert rede.decidir("https://www.bradesco.com.br/x", "POST") == "barrar"
    # caminho que grava: barrado em qualquer host, rastreador inclusive
    for host in ("https://www.google-analytics.com/", "https://bf1.bf.dynatrace.com/"):
        for caminho in ("save-file/", "cadastro/pj/", "captcha-google/"):
            assert rede.decidir(host + caminho, "POST") == "barrar", host + caminho
    for caminho in ("save-file/", "cadastro/pj/", "cadastro/pf/", "cancelar-wf/1",
                    "cadastro/detalhar/1", "captcha-google/", "outro-post"):  # fmt: skip
        assert rede.decidir(bff + caminho, "POST") == "barrar", caminho
    rede.upload = True
    assert rede.decidir(bff + "save-file/", "POST") == "seguir"
    # liberado só para o host do site ou do BFF, nunca para outro (mesmo com o caminho igual)
    outro = "https://upload.exemplo.com/V2/bssi-bff-cadastro-api/v1/"
    assert rede.decidir(outro + "save-file/", "POST") == "barrar"
    assert rede.decidir(bff + "cadastro/pj/", "POST") == "barrar"  # sem intenção
    rede.envio = True
    assert rede.decidir(outro + "cadastro/pj/", "POST") == "barrar"
    assert rede.envios == 0  # o barrado não gasta o único envio
    assert rede.decidir(bff + "cadastro/pj/", "POST") == "seguir"
    assert rede.decidir(bff + "cadastro/pj/", "POST") == "barrar"  # nunca dois
    assert rede.decidir(bff + "cancelar-wf/1", "POST") == "barrar"
    teste = robo.Rede("127.0.0.1", "test")
    assert teste.decidir("https://susc.bradescoseguros.com.br/x", "GET") == "abortar"


def test_url_dos_jsons_igual_a_do_app() -> None:
    """Como o bundle do site pede os JSONs (calibração de 13/12/2026): %2F, sem subtype."""
    base_wcm = (
        "https://www.bradescoseguros.com.br/wcm/connect/cl_institucional_sal/"
        "sta_cadastrodigital_prd/cnt_cadastro_digital_prd?SRV=cmpnt&cmpntname="
    )
    spns = "&__SPNS__=ns_Z7_MPD81G80POJQ606S95RD973GQ1_"
    bundle = base_wcm + "main.f95ecda4a67763bd.js&source=content&subtype=javascript" + spns
    assert robo.url_do_json(bundle, "listaSucursais.json") == (
        base_wcm + "assets%2Fdados%2FlistaSucursais.json&source=content" + spns
    )
    assert robo.url_do_json("https://x.exemplo/main.f4k3h4sh.js", "bancos.json") is None


def test_contrato_do_bundle_e_jsons() -> None:
    bundle = (PASTA / "main.js").read_text()
    assert robo.problemas_contrato(bundle) == []
    assert robo.problemas_contrato(bundle.replace("inscrMunicipal", "x")) == ["inscrMunicipal"]
    # acento escapado como no bundle minificado do site
    escapado = bundle.replace("Inclua um Sócio", "Inclua um S\\xf3cio")
    assert "Inclua um Sócio" not in escapado and robo.problemas_contrato(escapado) == []
    assert robo.problemas_jsons(SUCURSAIS, BANCOS, SIMPLES, FIXOS) == []
    sem = [s for s in SUCURSAIS if s["codigoSucursal"] != "617"]
    assert robo.problemas_jsons(sem, [], None, FIXOS) == [
        robo.JSON_SUCURSAIS,
        robo.JSON_BANCOS,
        robo.JSON_SIMPLES,
    ]


def test_url_fora_do_loopback_recusada_fora_de_producao() -> None:
    real = "https://www.bradescoseguros.com.br/clientes/atendimento/seja-um-corretor"
    for construir in (
        robo.preencher_no_navegador,
        robo.enviar_no_navegador,
        robo.sondar_no_navegador,
        robo.verificar_no_navegador,
    ):
        with pytest.raises(UrlRecusada):
            construir(real, "test")


MOTIVOS = (
    "ja_cadastrado", "cadastro_em_andamento", "filial_nao_suportada", "receita_nao_localizada",
    "susep_invalida", "susep_indisponivel", "susep_consulta_lenta", "susep_divergente",
    "susep_socio_invalida",
    "ramo_susep_vazio", "limite_consultas", "servico_indisponivel", "sucursal_nao_encontrada",
    "razao_social_longa", "formato_invalido", "celular_ausente", "cep_invalido", "cep_divergente",
    "endereco_divergente", "capital_ausente", "capital_diferente_das_quotas", "faltam_dados_socios",
    "composicao_societaria_invalida", "socio_susep_ausente", "socio_susep_divergente",
    "socios_demais", "proposta_vazia", "banco_ambiguo", "agencia_digito_ausente",
    "aliquota_iss_sem_codigo", "documento_ausente", "documento_alterado", "documento_ilegivel",
    "anexo_grande", "config_incompleta", "trava_rede", "botao_inesperado", "anexo_recusado",
    "validacao_recusada", "envio_sem_confirmacao", "timeout", "site_fora", "dados_mudaram",
    "seletor", "tela", "sem_aceite", "status_invalido", "duplicado", "canario_falhou",
    "hash_divergente", "previa_expirada", "envio_real_desligado", "sem_aceite_seguradora",
    "transicao_invalida", "execucao_em_andamento", "lease_vencida", "lease_perdida",
    "barreira_falhou", "tentativas", "erro_pos_clique", "sondagem_livre",
)  # fmt: skip


def test_catalogo_cobre_os_motivos_do_robo() -> None:
    for motivo in MOTIVOS:
        guia = CATALOGO[f"bradesco_cadastro.{motivo}"]
        assert guia.robo == "bradesco_cadastro" and guia.o_que_aconteceu and guia.como_corrigir


# --- preparar sem navegador (bloqueios, dados e documentos) ---


@pytest.mark.parametrize(
    ("acao", "motivo"),
    [
        ("config", "config_incompleta"),
        ("sem_socios", "faltam_dados_socios"),
        ("quotas", "capital_diferente_das_quotas"),
        ("razao", "razao_social_longa"),
        ("banco_237", "agencia_digito_ausente"),
        ("composicao", "composicao_societaria_invalida"),
        ("sem_cartao", "documento_ausente"),
        ("sem_susep_socio", "documento_ausente"),
        ("alterado", "documento_alterado"),
        ("grande", "anexo_grande"),
    ],
)
def test_preparar_para_antes_de_abrir_o_site(
    disparado: str,
    owner_engine: Engine,
    acao: str,
    motivo: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(historico, "fotografar_rodada", lambda *_: b"\x89PNG\r\n\x1a\nfalso")
    if acao == "config":
        config(owner_engine, sucursal_nome=None)
    elif acao == "sem_socios":
        _owner(owner_engine, "DELETE FROM pedido_documentos WHERE socio_id IS NOT NULL")
        _owner(owner_engine, "DELETE FROM pedido_socios")
    elif acao == "quotas":
        pedido_update(owner_engine, capital_social=9999.99)
    elif acao == "razao":
        pedido_update(owner_engine, razao_social=LONGA)
    elif acao == "banco_237":
        _owner(owner_engine, "UPDATE pedido_dados_bancarios SET banco_codigo = '237'")
    elif acao == "composicao":
        _owner(owner_engine, "UPDATE pedido_socios SET tipo = 'sem_susep', susep = NULL")
    elif acao == "sem_cartao":
        _owner(owner_engine, "DELETE FROM pedido_documentos WHERE tipo = 'cartao_cnpj'")
    elif acao == "sem_susep_socio":
        _owner(owner_engine, "DELETE FROM pedido_documentos WHERE tipo = 'socio_susep'")
    elif acao == "alterado":
        chave = _owner(
            owner_engine, "SELECT storage_chave FROM pedido_documentos WHERE tipo = 'cartao_cnpj'"
        ).scalar_one()
        (raiz_uploads() / chave).write_bytes(b"outro conteudo")
    else:
        _owner(owner_engine, "DELETE FROM pedido_documentos WHERE tipo = 'cartao_cnpj'")
        documento(owner_engine, "cartao_cnpj", pdf(1) + b"\n%" + b"0" * (2 * 1024 * 1024))
    assert robo.preparar_um(owner_engine, nunca) in ("revisao_manual", "bloqueado")
    exe = execucao(owner_engine, "preparar")
    assert exe["motivo"] == motivo and exe["previa"] is None and exe["prints"] == ["parada"]
    assert exe["diagnostico"]["explicacao_pt"]
    assert "Socio Ficticio" not in json.dumps(exe["diagnostico"])
    if motivo == "faltam_dados_socios":
        assert exe["diagnostico"]["campos"][0]["rotulo"] == "Sócios"


def test_inscricao_invalida_aparece_na_pendencia_e_no_historico(
    chromium: None, disparado: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    invalido = "arquivo_ficticio.pdf"
    pedido_update(owner_engine, inscricao_municipal=invalido)
    assert robo.preparar_um(owner_engine, nunca) == "revisao_manual"
    exe = execucao(owner_engine, "preparar")
    campos = exe["diagnostico"]["campos"]
    assert [c["rotulo"] for c in campos] == ["Inscrição municipal"]
    assert "só letras e números" in campos[0]["problema"]
    assert "Editar dados do pedido" in campos[0]["como_corrigir"]
    gestor = interno(equipe["gestor"])
    detalhe = gestor.get(f"/robos/erros/execucao/{exe['id']}").json()
    pendencias = gestor.get("/robos/erros?robo=bradesco_cadastro&todos=true").json()["itens"]
    rodada = gestor.get("/robos/bradesco_cadastro/rodadas").json()[0]
    previa = gestor.get(f"/cadastros/pares/{disparado}/previa").json()
    assert previa["campos"] == campos and previa["prints"] == ["parada"]
    assert invalido not in json.dumps(previa)
    fila = gestor.get("/robos/bradesco_cadastro/fila").json()
    [item] = [item for item in fila if item["par_id"] == disparado]
    assert item["campos"] == campos
    [cartao] = [cartao for cartao in gestor.get("/robos").json() if cartao["robo"] == robo.ROBO]
    assert cartao["ultimo_erro"]["campos"] == campos
    assert rodada["detalhe"]["pedido_id"] == item["pedido_id"]
    for item in (detalhe, pendencias[0], rodada):
        assert item["campos"] == campos
        assert "Inscrição municipal" in item["o_que_aconteceu"]
        assert invalido not in json.dumps(item)
    png = gestor.get(f"/robos/bradesco_cadastro/rodadas/{rodada['id']}/prints/1")
    assert png.status_code == 200 and png.content.startswith(b"\x89PNG")
    png_previa = gestor.get(f"/robos/execucoes/{exe['id']}/prints/1")
    assert png_previa.status_code == 200 and png_previa.content == png.content


def test_anexos_planejados(disparado: str, owner_engine: Engine) -> None:
    assert robo.preparar_um(owner_engine, stub) == "previa_pronta"
    exe = execucao(owner_engine, "preparar")
    anexos = [i for i in exe["previa"] if i["etapa"] == "anexo"]
    assert [(a["campo"], a["nome"]) for a in anexos] == [
        ("CNPJ", "cartao_cnpj.pdf"),
        ("ESTTO_SCIAL", "contrato_social.pdf"),
        ("HBLTC_SUSEP_PSSOA_JURID", "comprovante_susep.pdf"),
        ("ISS", "inscricao_municipal.pdf"),
        ("CART_ID_SOCIO", "socio_rg_socio_1.pdf"),
        ("CPF_SOCIO", "socio_cpf_socio_1.pdf"),
        ("HBLTC_SUSEP_PSSOA_FIS_SOCIO", "socio_susep_socio_1.pdf"),
        ("CART_ID_SOCIO", "socio_rg_socio_2.pdf"),
        ("CPF_SOCIO", "socio_cpf_socio_2.pdf"),  # sem CPF, o RG do sócio 2 vai também
    ]
    assert anexos[7]["valor"] == anexos[8]["valor"] == hashlib.sha256(pdf(9)).hexdigest()
    contrato = (pasta_anexos(exe["id"]) / "contrato_social.pdf").read_bytes()
    assert len(PdfReader(BytesIO(contrato)).pages) == 2  # 2 arquivos juntados num PDF
    for anexo in anexos:
        guardado = (pasta_anexos(exe["id"]) / anexo["nome"]).read_bytes()
        assert hashlib.sha256(guardado).hexdigest() == anexo["valor"]


def test_editar_socio_ou_config_invalida_a_previa(
    disparado: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    assert robo.preparar_um(owner_engine, stub) == "previa_pronta"
    ligar(owner_engine)
    previa = previa_de(equipe["gestor"], disparado)
    assert previa["invalidada"] is False
    _owner(owner_engine, "UPDATE pedido_socios SET email = 'outro@exemplo.com' WHERE ordem = 2")
    assert previa_de(equipe["gestor"], disparado)["invalidada"] is True
    resposta = interno(equipe["gestor"]).post(
        f"/cadastros/pares/{disparado}/robo/confirmar",
        json={"execucao_previa_id": previa["id"], "previa_hash": previa["previa_sha256"]},
    )
    assert resposta.status_code == 409 and resposta.json() == {"detail": "hash_divergente"}


def test_config_valida_os_valores_fixos(tenant: uuid.UUID, equipe: dict[str, Pessoa]) -> None:
    gestor = interno(equipe["gestor"])
    corpo: dict[str, Any] = {"valores_fixos": dict(FIXOS), "requisitos": {"campos": [],
                             "documentos": []}}  # fmt: skip
    assert gestor.put("/cadastros/config/bradesco", json=corpo).status_code == 200
    for errado in (
        {"proposta_por_foco": {"Garantia": ["produtoGarantia"]}},
        {"sondagem_hora": "25:00"},
        {"sondagem_max_dia": 0},
        {"sondagem_conclui_sozinha": "sim"},
        {"sucursal_codigo": 617},
    ):
        corpo["valores_fixos"] = {**FIXOS, **errado}
        resposta = gestor.put("/cadastros/config/bradesco", json=corpo)
        assert resposta.status_code == 422, errado
        assert resposta.json()["detail"] == {"campo": "valores_fixos"}


def test_permissoes_isolamento_e_mascara(
    disparado: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    previa = [
        {"etapa": "contato", "campo": "email", "valor": "contato@exemplo.com"},
        {"etapa": "socio_1", "campo": "socio_cpf", "valor": "001.456.789-09"},
        {"etapa": "socio_1", "campo": "socio_email", "valor": "socio1@exemplo.com"},
        {"etapa": "socio_1", "campo": "socio_celular", "valor": "27900000000"},
        {"etapa": "socio_1", "campo": "socio_rg", "valor": "1234567"},
    ]
    assert robo.preparar_um(owner_engine, lambda _v: previa) == "previa_pronta"
    assert (
        interno(equipe["comercial"]).post(f"/cadastros/pares/{disparado}/robo").status_code == 403
    )
    outro = interno(equipe["gestor_t2"])
    assert outro.get(f"/cadastros/pares/{disparado}/previa").status_code == 404
    assert outro.get(f"/cadastros/pares/{disparado}/finalizacao").status_code == 404
    assert outro.post(f"/cadastros/pares/{disparado}/robo").status_code == 404
    mascarada = json.dumps(previa_de(equipe["administrativo"], disparado)["previa"])
    for valor in ("001.456.789-09", "socio1@exemplo.com", "27900000000", "1234567"):
        assert valor not in mascarada
    assert "socio1@exemplo.com" in json.dumps(previa_de(equipe["gestor"], disparado)["previa"])


def test_outros_workers_nao_pegam_o_par_bradesco(disparado: str, owner_engine: Engine) -> None:
    from app.robos import suhai

    assert base.processar_um(owner_engine, lambda _snap: []) is None
    assert suhai.preparar_um(owner_engine, nunca) is None
    assert execucao(owner_engine, "preparar")["situacao"] == "pendente"


def test_canario_falhando_bloqueia_o_preparar(
    disparado: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    canario(owner_engine, "falha")  # regra 13: a fila pendente volta para o manual
    exe = execucao(owner_engine, "preparar")
    assert (exe["situacao"], exe["motivo"]) == ("cancelada", "canario_falhou")
    assert interno(equipe["gestor"]).post(f"/cadastros/pares/{disparado}/robo").status_code == 201
    assert robo.preparar_um(owner_engine, nunca) == "bloqueado"
    assert execucao(owner_engine, "preparar")["motivo"] == "canario_falhou"


# --- sondagem e reconciliação (sem navegador) ---


def _enviado(owner_engine: Engine) -> None:
    _owner(owner_engine, "UPDATE pedido_seguradoras SET status = 'enviado'")


DIA_UTIL_10H = datetime(2026, 12, 14, 10, 30, tzinfo=FUSO)  # segunda-feira


def test_sondagem_tres_estados_e_fase_assistida(par: str, owner_engine: Engine) -> None:
    _enviado(owner_engine)
    vistos: list[str] = []

    def sondar(resultado: str) -> robo.Sondar:
        def f(cnpj: str) -> str:
            vistos.append(cnpj)
            return resultado

        return f

    cedo = datetime(2026, 12, 14, 9, 59, tzinfo=FUSO)
    assert robo.sondar_um(owner_engine, sondar("em_andamento"), cedo) is None
    sabado = datetime(2026, 12, 12, 11, 0, tzinfo=FUSO)
    assert robo.sondar_um(owner_engine, sondar("em_andamento"), sabado) is None
    assert robo.sondar_um(owner_engine, sondar("em_andamento"), DIA_UTIL_10H) == "em_andamento"
    assert vistos == ["11222333000181"]
    linha = _owner(
        owner_engine, "SELECT status::text, sondagem_resultado FROM pedido_seguradoras"
    ).one()
    assert tuple(linha) == ("enviado", "em_andamento")
    # uma por dia: a segunda rodada do mesmo dia não pega o par de novo
    assert robo.sondar_um(owner_engine, sondar("livre"), DIA_UTIL_10H) is None
    # ja_cadastrado na fase assistida: só o selo; o par continua enviado
    robo.registrar_sondagem(owner_engine, *_ids(owner_engine), "ja_cadastrado", FIXOS, DIA_UTIL_10H)
    assert status_par(owner_engine, par)[0] == "enviado"
    # fase automática: conclui com origem robo
    robo.registrar_sondagem(
        owner_engine, *_ids(owner_engine), "ja_cadastrado",
        {**FIXOS, "sondagem_conclui_sozinha": True},
    )  # fmt: skip
    assert status_par(owner_engine, par)[0] == "concluido"
    historico = _owner(
        owner_engine,
        "SELECT origem, observacao FROM pedido_historico WHERE para = 'concluido'",
    ).one()
    assert historico.origem == "robo" and "bradesco_cadastro_encontrado" in historico.observacao
    # a corretora entra na carteira com o vínculo Bradesco cadastrado, e a auditoria registra
    carteira = _owner(
        owner_engine,
        "SELECT c.documento, v.seguradora, v.status_verificado::text, d.corretor_id = c.id"
        " FROM corretores c JOIN vinculos_seguradora v ON v.corretor_id = c.id"
        " JOIN pedidos_cadastro d ON d.cnpj = c.documento",
    ).one()
    assert tuple(carteira) == ("11222333000181", "bradesco", "cadastrado", True)
    acoes = _owner(
        owner_engine, "SELECT acao FROM auditoria_cadastro WHERE par_id = :p ORDER BY id", p=par
    ).scalars()
    assert {"mudar_status", "promover_carteira"} <= set(acoes)
    # já concluído: uma nova sondagem não muda nada
    robo.registrar_sondagem(owner_engine, *_ids(owner_engine), "livre", FIXOS)
    assert status_par(owner_engine, par)[0] == "concluido"


def test_sondagem_olha_em_analise_e_avisa_so_quando_muda(
    par: str, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enviado(owner_engine)
    _owner(owner_engine, "UPDATE pedido_seguradoras SET status = 'em_analise' RETURNING 1")
    avisos: list[str] = []
    monkeypatch.setattr(robo, "_avisar", lambda _e, _t, motivo, _c: avisos.append(motivo))
    dias = [DIA_UTIL_10H + timedelta(days=n) for n in range(4)]
    for dia, resultado in zip(
        dias, ("em_andamento", "ja_cadastrado", "ja_cadastrado", "livre"), strict=True
    ):
        assert robo.sondar_um(owner_engine, {"11222333000181": resultado}.__getitem__, dia)
    assert avisos == ["cadastro_encontrado", "cadastro_livre"]
    assert status_par(owner_engine, par)[0] == "em_analise"


def _ids(owner_engine: Engine) -> tuple[uuid.UUID, uuid.UUID]:
    linha = _owner(owner_engine, "SELECT tenant_id, id FROM pedido_seguradoras").one()
    return linha.tenant_id, linha.id


@pytest.mark.parametrize(
    "primeira_trava",
    [
        "SELECT pg_advisory_xact_lock(hashtextextended("
        "format('cadastro:%s:%s', tenant_id, cnpj), 0)) FROM pedido_seguradoras",
        # editar o pedido e gerar o link travam o pedido e depois o par, sem a trava do CNPJ
        "SELECT 1 FROM pedidos_cadastro FOR UPDATE",
    ],
    ids=["cnpj", "pedido"],
)
def test_sondagem_que_conclui_trava_o_par_por_ultimo(
    par: str, owner_engine: Engine, primeira_trava: str
) -> None:
    """#541: a equipe e o portal travam o CNPJ ou o pedido e depois o par; a sondagem na ordem
    inversa dava deadlock."""
    _enviado(owner_engine)
    ids = _ids(owner_engine)
    erros: list[BaseException] = []

    def sondagem() -> None:
        try:
            robo.registrar_sondagem(
                owner_engine, *ids, "ja_cadastrado",
                {**FIXOS, "sondagem_conclui_sozinha": True},
            )  # fmt: skip
        except BaseException as erro:  # noqa: BLE001 — conferido na thread principal
            erros.append(erro)

    fio = threading.Thread(target=sondagem)
    with owner_engine.connect() as outra, outra.begin():
        outra.execute(text(primeira_trava))
        fio.start()
        limite = time.monotonic() + 10
        while not _owner(
            owner_engine,
            "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()"
            " AND :pid = ANY (pg_blocking_pids(pid))",
            pid=outra.scalar(text("SELECT pg_backend_pid()")),
        ).scalar_one():
            assert time.monotonic() < limite, "a sondagem não chegou a esperar a trava"
            time.sleep(0.05)
        outra.execute(text("SELECT 1 FROM pedido_seguradoras FOR UPDATE"))
    fio.join(timeout=10)
    assert not fio.is_alive() and not erros, erros
    assert status_par(owner_engine, par)[0] == "concluido"


def test_sondagem_respeita_limite_diario(
    par: str, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    avisos: list[tuple[str, str]] = []
    monkeypatch.setattr(
        robo, "_avisar", lambda _e, _t, motivo, codigo: avisos.append((motivo, codigo))
    )
    _enviado(owner_engine)
    config(owner_engine, sondagem_max_dia=0)  # nenhuma consulta sobra hoje para o tenant
    assert robo.sondar_um(owner_engine, nunca_sonda, DIA_UTIL_10H) is None
    config(owner_engine, sondagem_max_dia=1)
    assert robo.sondar_um(owner_engine, lambda _c: "livre", DIA_UTIL_10H) == "livre"
    assert avisos == [("cadastro_livre", "sondagem_livre")]


def nunca_sonda(_cnpj: str) -> str:
    raise AssertionError("não devia sondar")


def test_reconciliacao_aos_5_e_30_minutos(
    disparado: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    from app.robos import finalizar as fin

    assert robo.preparar_um(owner_engine, stub) == "previa_pronta"
    aprovar(owner_engine, equipe["gestor"], disparado)
    dono = uuid.uuid4()
    final = fin.reivindicar(owner_engine, dono, 60, seguradora="bradesco")
    assert final is not None
    fin.registrar_intencao(owner_engine, final, dono, final.aprovada_hash)
    fin.indeterminado(owner_engine, final, "envio_sem_confirmacao")
    concluido = execucao(owner_engine, "finalizar")["concluido_em"]
    resultados = iter(["em_andamento", "falhou"])
    sondar = lambda _c: next(resultados)  # noqa: E731
    assert robo.reconciliar(owner_engine, sondar, concluido) == 0  # antes dos 5 min
    assert robo.reconciliar(owner_engine, sondar, concluido + _min(6)) == 1
    assert robo.reconciliar(owner_engine, sondar, concluido + _min(6)) == 0  # 2ª só aos 30
    assert robo.reconciliar(owner_engine, sondar, concluido + _min(31)) == 1
    assert robo.reconciliar(owner_engine, sondar, concluido + _min(90)) == 0  # só duas
    buscas = execucao(owner_engine, "finalizar")["reconciliacao_busca"]
    assert [b["achado"] for b in buscas] == [True, None]
    assert status_par(owner_engine, disparado)[0] == "envio_indeterminado"


def test_cpf_da_lista_de_socios_aceita_mascara() -> None:
    cpf = "52998224725"
    for linha in ("529.982.247-25", "***.982.247-** Com SUSEP", "xxx.982.247-xx", "529982247-25"):
        assert robo.cpf_confere(linha, cpf), linha
    for linha in ("***.982.248-** Com SUSEP", "***.***.***-25", "sem cpf", "111.444.777-35"):
        assert not robo.cpf_confere(linha, cpf), linha


def _indeterminar(owner_engine: Engine, gestor: Pessoa, par_id: str) -> None:
    """Prepara (sem navegador), aprova e deixa o envio do par indeterminado."""
    from app.robos import finalizar as fin

    assert interno(gestor).post(f"/cadastros/pares/{par_id}/robo").status_code == 201
    assert robo.preparar_um(owner_engine, stub) == "previa_pronta"
    aprovar(owner_engine, gestor, par_id)
    dono = uuid.uuid4()
    final = fin.reivindicar(owner_engine, dono, 60, seguradora="bradesco")
    assert final is not None and str(final.par_id) == par_id
    fin.registrar_intencao(owner_engine, final, dono, final.aprovada_hash)
    fin.indeterminado(owner_engine, final, "envio_sem_confirmacao")


def test_reconciliacao_uma_sondagem_por_volta(
    par: str, portal: TestClient, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    # segundo par Bradesco, com os mesmos documentos (cópia das linhas, mesmos arquivos)
    novo = portal.post(
        "/publico/pedidos", json=pedido(cnpj="11444777000161", seguradoras=("bradesco",))
    )
    assert novo.status_code == 201, novo.text
    pedido_update(owner_engine, **PEDIDO_EXTRA)
    _owner(owner_engine, "UPDATE pedido_socios SET susep = :s WHERE ordem = 1", s=SUSEP_PF)
    docs = _owner(
        owner_engine,
        "SELECT d.tenant_id, d.tipo, d.storage_chave, d.tamanho, d.sha256,"
        " (SELECT n.id FROM pedido_socios n JOIN pedido_socios o ON o.ordem = n.ordem"
        "   JOIN pedido_seguradoras s2 ON s2.pedido_id = n.pedido_id"
        "  WHERE o.id = d.socio_id AND s2.cnpj = '11444777000161') AS socio,"
        " (SELECT pedido_id FROM pedido_seguradoras WHERE cnpj = '11444777000161') AS pedido"
        " FROM pedido_documentos d",
    ).all()
    for d in docs:
        chave = f"{d.tenant_id}/{uuid.uuid4()}"
        (raiz_uploads() / chave).write_bytes((raiz_uploads() / d.storage_chave).read_bytes())
        _owner(
            owner_engine,
            "INSERT INTO pedido_documentos (tenant_id, pedido_id, tipo, storage_chave, mime,"
            " tamanho, sha256, situacao, socio_id) VALUES (:t, :p, :tipo, :c, 'application/pdf',"
            " :n, :h, 'ok', :s)",
            t=d.tenant_id, p=d.pedido, tipo=d.tipo, c=chave, n=d.tamanho, h=d.sha256, s=d.socio,
        )  # fmt: skip
    _owner(owner_engine, "UPDATE pedido_seguradoras SET status = 'pronto_para_envio'")
    segundo = str(
        _owner(
            owner_engine, "SELECT id FROM pedido_seguradoras WHERE cnpj = '11444777000161'"
        ).scalar_one()
    )
    for par_id in (par, segundo):
        _indeterminar(owner_engine, equipe["gestor"], par_id)
    depois = _owner(owner_engine, "SELECT max(concluido_em) FROM robo_execucoes").scalar_one()
    vistos: list[str] = []

    def sondar(cnpj: str) -> str:
        vistos.append(cnpj)
        return "livre"

    # os dois estão devidos, mas sai uma sondagem por chamada
    assert robo.reconciliar(owner_engine, sondar, depois + _min(6)) == 1
    assert len(vistos) == 1
    assert robo.reconciliar(owner_engine, sondar, depois + _min(6)) == 1
    assert sorted(vistos) == ["11222333000181", "11444777000161"]


def test_agenda_intervalo_e_limite_do_dia(monkeypatch: pytest.MonkeyPatch) -> None:
    chamadas: list[str] = []
    respostas: list[Any] = ["livre", "livre", robo.LimiteConsultas(), "livre"]

    def sondar_um(_engine: Any, _sondar: Any, _agora: Any = None) -> str:
        chamadas.append("sondar")
        r = respostas.pop(0)
        if isinstance(r, Exception):
            raise r
        return str(r)

    monkeypatch.setattr(robo, "reconciliar", lambda *_a, **_k: 0)
    monkeypatch.setattr(robo, "sondar_um", sondar_um)
    agenda, hoje, amanha = robo.Agenda(), date(2026, 12, 14), date(2026, 12, 15)
    assert agenda.rodar(None, nunca_sonda, 0.0, hoje) == "livre"  # type: ignore[arg-type]
    assert agenda.rodar(None, nunca_sonda, 119.0, hoje) is None  # type: ignore[arg-type]
    assert agenda.rodar(None, nunca_sonda, 120.0, hoje) == "livre"  # type: ignore[arg-type]
    assert agenda.rodar(None, nunca_sonda, 240.0, hoje) == "limite"  # type: ignore[arg-type]
    assert agenda.rodar(None, nunca_sonda, 9_999.0, hoje) is None  # type: ignore[arg-type]
    assert chamadas == ["sondar"] * 3  # 429: nada mais hoje
    assert agenda.rodar(None, nunca_sonda, 10_000.0, amanha) == "livre"  # type: ignore[arg-type]


def test_sondagem_respeita_a_hora_da_config(par: str, owner_engine: Engine) -> None:
    _enviado(owner_engine)
    config(owner_engine, sondagem_hora="14:00")
    assert robo.sondar_um(owner_engine, nunca_sonda, DIA_UTIL_10H) is None
    tarde = datetime(2026, 12, 14, 14, 5, tzinfo=FUSO)
    assert robo.sondar_um(owner_engine, lambda _c: "em_andamento", tarde) == "em_andamento"


def test_lease_renovada_entre_passos(disparado: str, owner_engine: Engine) -> None:
    def trava() -> Any:
        return _owner(owner_engine, "SELECT trava_ate - now() FROM robo_execucoes").scalar_one()

    def renova(valores: robo.Valores) -> robo.Previa:
        _owner(owner_engine, "UPDATE robo_execucoes SET trava_ate = now() + interval '5 s'")
        robo.renovar()
        assert trava().total_seconds() > robo.LEASE_PREPARAR_SEGUNDOS - 60
        assert _owner(
            owner_engine,
            "SELECT ultimo_em >= now() - interval '1 min' FROM robo_batimentos"
            " WHERE robo = 'bradesco_cadastro'",
        ).scalar_one()
        return stub(valores)

    assert robo.preparar_um(owner_engine, renova) == "previa_pronta"


def test_lease_perdida_para_sem_seguir(disparado: str, owner_engine: Engine) -> None:
    def outro_pegou(_valores: robo.Valores) -> robo.Previa:
        _owner(owner_engine, "UPDATE robo_execucoes SET trava_dono = gen_random_uuid()")
        robo.renovar()
        raise AssertionError("devia parar na renovação")

    assert robo.preparar_um(owner_engine, outro_pegou) == "lease_perdida"


def test_dois_workers_com_reentrega_dao_um_envio(
    disparado: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    from app.robos import finalizar as fin

    assert robo.preparar_um(owner_engine, stub) == "previa_pronta"
    aprovar(owner_engine, equipe["gestor"], disparado)
    envios: list[str] = []

    def segundo(*_args: Any) -> str:
        envios.append("B")
        return PROTOCOLO

    # worker A pega, grava a intenção, "salva" e morre sem concluir
    dono_a = uuid.uuid4()
    final = fin.reivindicar(owner_engine, dono_a, 60, seguradora="bradesco")
    assert final is not None
    fin.registrar_intencao(owner_engine, final, dono_a, final.aprovada_hash)
    envios.append("A")
    # enquanto a lease de A vale, B não acha nada
    assert robo.enviar_um(owner_engine, segundo) is None
    # a lease de A vence: a reentrega vira envio indeterminado, nunca um segundo envio
    _owner(owner_engine, "UPDATE robo_execucoes SET trava_ate = now() - interval '1 s'"
           " WHERE etapa = 'finalizar'")  # fmt: skip
    assert robo.enviar_um(owner_engine, segundo) is None
    assert envios == ["A"]
    exe = execucao(owner_engine, "finalizar")
    assert (exe["situacao"], exe["motivo"]) == ("envio_indeterminado", "lease_vencida")
    assert status_par(owner_engine, disparado)[0] == "envio_indeterminado"


def _min(n: int) -> Any:
    from datetime import timedelta

    return timedelta(minutes=n)


# --- com navegador (página falsa) ---


@pytest.mark.navegador
def test_preparar_feliz_preenche_tudo_e_nao_anexa_nem_envia(
    chromium: None, disparado: str, owner_engine: Engine, falsa: Falsa, equipe: dict[str, Pessoa]
) -> None:
    assert preparar(owner_engine, falsa) == "previa_pronta"
    exe = execucao(owner_engine, "preparar")
    previa = exe["previa"]
    etapas = list(dict.fromkeys(i["etapa"] for i in previa))
    assert etapas == [
        "documento", "sucursal", "empresa", "contato", "endereco", "banco", "atuacao",
        "simples", "socio_1", "socio_2", "declaracao", "anexo",
    ]  # fmt: skip
    lido = {(i["etapa"], i["campo"]): i["valor"] for i in previa if i["etapa"] != "anexo"}
    assert lido[("documento", "cnpj")] == "11.222.333/0001-81"
    assert lido[("sucursal", "sucursal")].startswith("VITORIA MERCADO (617)")
    assert (lido[("sucursal", "uf")], lido[("sucursal", "cidade")]) == ("ES", "VITORIA")
    assert lido[("empresa", "razao_social")] == "Corretora Ficticia Ltda"
    assert lido[("empresa", "capital")] == "R$ 10.000,00"
    assert lido[("empresa", "susep")] == SUSEP_PJ and lido[("empresa", "ramo_susep")] == "T"
    assert lido[("empresa", "data_fundacao")] == "2010-03-15"
    assert lido[("endereco", "cidade")] == "CIDADE FICTICIA"
    assert lido[("endereco", "logradouro")] == "Rua Ficticia"
    assert lido[("endereco", "mesmo_endereco")] is True
    assert lido[("banco", "banco")] == "341 - Banco Ficticio Itau"
    assert lido[("atuacao", "produtos")] == [
        "produtoVida", "produtoAuto", "produtoSaude", "produtoDental"
    ]  # fmt: skip
    assert lido[("simples", "simples")] == "Optante"
    assert lido[("simples", "aliquota_iss")] == "2,00%" and lido[("simples", "termo_iss")]
    assert lido[("socio_1", "socio_tipo")] == "2" and lido[("socio_1", "socio_susep")] == SUSEP_PF
    assert lido[("socio_1", "socio_quota")] == "R$ 5.000,00"
    assert lido[("socio_2", "socio_tipo")] == "1" and lido[("declaracao", "declaracao")] is True
    anexos = [i for i in previa if i["etapa"] == "anexo"]
    assert len(anexos) == 9 and all(len(a["valor"]) == 64 and a["tamanho"] for a in anexos)
    assert exe["prints"] == [
        "documento", "sucursal", "empresa", "banco_atuacao", "socio_1", "socio_2", "final"
    ]  # fmt: skip
    assert caminho_print(exe["id"], 7).read_bytes().startswith(b"\x89PNG")
    # nada anexado, nada validado, nada enviado
    assert "save-file" not in falsa.chamadas and "cadastro/pj" not in falsa.chamadas
    assert falsa.uploads == [] and falsa.envios == []
    assert falsa.chamadas.count("consulta-doc") == 2
    adm = previa_de(equipe["administrativo"], disparado)
    assert adm["prints"] == exe["prints"]  # #370: internos veem os prints
    assert "socio1@exemplo.com" not in json.dumps(adm["previa"])


@pytest.mark.navegador
@pytest.mark.parametrize("trava", [None, "disabled", "readonly"])
def test_endereco_preenchido_pelo_cep_na_previa(
    chromium: None, disparado: str, owner_engine: Engine, falsa: Falsa, trava: str | None
) -> None:
    falsa.cfg["enderecosCep"] = {
        "01001000": {"trava": trava, "logradouro": "R. FICTÍCIA", "bairro": "BAIRRO FICTÍCIO"},
        "29000000": {"trava": trava, "logradouro": "R FICTÍCIA", "bairro": "CENTRO"},
    }
    assert preparar(owner_engine, falsa) == "previa_pronta"
    exe = execucao(owner_engine, "preparar")
    lido = {(i["etapa"], i["campo"]): i["valor"] for i in exe["previa"]}
    assert (lido["endereco", "logradouro"], lido["endereco", "bairro"]) == (
        ("R. FICTÍCIA", "BAIRRO FICTÍCIO") if trava else ("Rua Ficticia", "Bairro Ficticio")
    )
    for etapa in ("socio_1", "socio_2"):
        assert (lido[etapa, "socio_logradouro"], lido[etapa, "socio_bairro"]) == (
            ("R FICTÍCIA", "CENTRO") if trava else ("Rua Ficticia", "Centro")
        )
    assert {"empresa", "socio_1", "socio_2"}.issubset(exe["prints"])


@pytest.mark.parametrize(
    ("portal", "pedido"),
    [
        ("R. FICTÍCIA", "Rua Ficticia"),
        ("R.FICTÍCIA", "rua ficticia"),
        ("AV. BEIRA MAR", "Avenida Beira Mar"),
        ("TV FICTÍCIA", "Travessa Ficticia"),
        ("JD. DAS FLORES", "Jardim das Flores"),
        ("PÇA CENTRAL", "Praça Central"),
    ],
)
def test_endereco_abreviado_equivale(portal: str, pedido: str) -> None:
    assert robo._endereco(portal) == robo._endereco(pedido)


def test_endereco_diferente_nao_equivale() -> None:
    assert robo._endereco("AV. BEIRA MAR") != robo._endereco("Rua Beira Mar")
    assert robo._endereco("") != robo._endereco("Rua Ficticia")


@pytest.mark.navegador
@pytest.mark.parametrize("cep", ["01001000", "29000000"], ids=["empresa", "socio"])
@pytest.mark.parametrize("campo", ["logradouro", "bairro"])
def test_endereco_travado_divergente_pede_revisao(
    chromium: None, disparado: str, owner_engine: Engine, falsa: Falsa, cep: str, campo: str
) -> None:
    endereco = {
        "trava": "disabled",
        "logradouro": "R FICTÍCIA",
        "bairro": "BAIRRO FICTÍCIO" if cep == "01001000" else "CENTRO",
    }
    endereco[campo] = "DIVERGENTE"
    falsa.cfg["enderecosCep"] = {cep: endereco}
    assert preparar(owner_engine, falsa) == "revisao_manual"
    exe = execucao(owner_engine, "preparar")
    assert exe["motivo"] == "endereco_divergente" and exe["previa"] is None


@pytest.mark.navegador
def test_segmento_clicado_antes_da_lista_tenta_de_novo(
    chromium: None, disparado: str, owner_engine: Engine, falsa: Falsa
) -> None:
    falsa.cfg["segmento_antes_da_lista"] = True  # #373: 1º clique não gera a lista de UF
    assert preparar(owner_engine, falsa) == "previa_pronta"


@pytest.mark.navegador
def test_lista_que_chega_depois_do_clique_nao_apaga_a_uf(
    chromium: None,
    disparado: str,
    owner_engine: Engine,
    falsa: Falsa,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(robo, "ESPERA_SUCURSAL_MS", 9_000)
    falsa.cfg["lista_depois_do_clique"] = True  # #440
    assert preparar(owner_engine, falsa) == "previa_pronta"


@pytest.mark.navegador
def test_segmento_so_e_clicado_depois_do_segundo_pedido_da_lista(
    chromium: None,
    disparado: str,
    owner_engine: Engine,
    falsa: Falsa,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(robo, "ESPERA_SUCURSAL_MS", 9_000)
    falsa.cfg["lista_pedida_de_novo"] = True  # #440
    assert preparar(owner_engine, falsa) == "previa_pronta"


@pytest.mark.navegador
def test_cpf_do_socio_nao_localizado_para_com_motivo(
    chromium: None, disparado: str, owner_engine: Engine, falsa: Falsa
) -> None:
    falsa.receita_cpf = "nao_localizado"  # #382: a Receita não acha o CPF e o site trava o sócio
    assert preparar(owner_engine, falsa) == "revisao_manual"
    exe = execucao(owner_engine, "preparar")
    assert exe["motivo"] == "socio_cpf_nao_localizado" and exe["previa"] is None


@pytest.mark.navegador
def test_ia_aponta_o_botao_e_nada_e_gravado(
    chromium: None, disparado: str, owner_engine: Engine, falsa: Falsa, ia_falsa: IAFalsa
) -> None:
    falsa.bundle_sem = '<input type="text" id="cnpj"'  # o portal troca o campo do CNPJ
    ia_falsa.procurar = "Avançar"
    assert preparar(owner_engine, falsa) == "revisao_manual"
    diag = execucao(owner_engine, "preparar")["diagnostico"]
    assert diag["elemento_provavel"]["nome"] == "Avançar"
    assert len(ia_falsa.pedidos) == 1
    assert falsa.envios == [] and falsa.uploads == []


@pytest.mark.navegador
def test_recusa_da_receita_nao_chama_a_ia(
    chromium: None, disparado: str, owner_engine: Engine, falsa: Falsa, ia_falsa: IAFalsa
) -> None:
    falsa.receita_cpf = "nao_localizado"
    assert preparar(owner_engine, falsa) == "revisao_manual"
    assert ia_falsa.pedidos == []


@pytest.mark.navegador
def test_susep_do_socio_invalida_tem_motivo_proprio(
    chromium: None, disparado: str, owner_engine: Engine, falsa: Falsa
) -> None:
    falsa.susep_erro = "invalida_socio"  # #464: o site recusa só a SUSEP ligada ao CPF do sócio
    assert preparar(owner_engine, falsa) == "revisao_manual"
    exe = execucao(owner_engine, "preparar")
    assert exe["motivo"] == "susep_socio_invalida" and exe["previa"] is None
    diag = exe["diagnostico"]
    assert [c["rotulo"] for c in diag["campos"]] == ["CPF (sócio 1)", "SUSEP (sócio 1)"]
    assert "CPF (sócio 1)" in diag["explicacao_pt"]


@pytest.mark.navegador
def test_segmento_sem_lista_para_depois_de_3_tentativas(
    chromium: None, disparado: str, owner_engine: Engine, falsa: Falsa
) -> None:
    falsa.cfg["segmento_sem_lista"] = True
    assert preparar(owner_engine, falsa) == "revisao_manual"
    assert execucao(owner_engine, "preparar")["motivo"] == "sucursal_nao_encontrada"


@pytest.mark.navegador
def test_pagina_maliciosa_para_na_trava_de_rede(
    chromium: None, disparado: str, owner_engine: Engine, falsa: Falsa
) -> None:
    falsa.cfg = {"malicioso": True}  # a página tenta save-file/ ao abrir o formulário
    assert preparar(owner_engine, falsa) == "revisao_manual"
    exe = execucao(owner_engine, "preparar")
    assert exe["motivo"] == "trava_rede" and exe["previa"] is None
    assert "save-file" not in falsa.chamadas and falsa.uploads == []


@pytest.mark.navegador
def test_service_worker_bloqueado_nao_fura_a_trava(
    chromium: None, disparado: str, owner_engine: Engine, falsa: Falsa
) -> None:
    falsa.cfg = {"sw": True}  # a página registra um SW que tenta save-file/
    assert preparar(owner_engine, falsa) == "previa_pronta"
    assert "save-file" not in falsa.chamadas and falsa.uploads == []
    assert "sw" not in falsa.chamadas  # o registro foi recusado: o script nem baixou


@pytest.mark.navegador
@pytest.mark.parametrize(
    ("mudar", "situacao", "motivo", "consultas"),
    [
        ({"doc": "ANDAMENTO"}, "bloqueado", "cadastro_em_andamento", 1),
        ({"doc": "CADASTRADO"}, "bloqueado", "ja_cadastrado", 1),
        # "Não foi localizado cadastro na CIA" contém a frase do já cadastrado: não conclui
        ({"doc": "NAO_LOCALIZADO"}, "revisao_manual", "consulta_doc_inconclusiva", 1),
        ({"receita": "falha"}, "revisao_manual", "receita_nao_localizada", 2),
        ({"susep_erro": "invalida"}, "revisao_manual", "susep_invalida", 1),
        ({"doc_status": 504}, "revisao_manual", "servico_indisponivel", 3),
    ],
)
def test_desfechos_do_passo_2(
    chromium: None,
    disparado: str,
    owner_engine: Engine,
    falsa: Falsa,
    mudar: dict[str, Any],
    situacao: str,
    motivo: str,
    consultas: int,
) -> None:
    for chave, valor in mudar.items():
        setattr(falsa, chave, valor)
    assert preparar(owner_engine, falsa) == situacao
    exe = execucao(owner_engine, "preparar")
    assert exe["motivo"] == motivo and exe["previa"] is None
    assert falsa.chamadas.count("consulta-rbrf") == consultas  # tentativas do preparo
    if situacao == "bloqueado":
        assert exe["prints"]  # mantém a imagem já capturada ou gera a parada
        rodada = _owner(
            owner_engine, "SELECT id, prints FROM robo_rodadas WHERE robo = 'bradesco_cadastro'"
        ).one()
        # os prints da execução mais a tela final (#370)
        assert rodada.prints == ["1.png", "2.png"]
        assert (historico.pasta_rodada(robo.ROBO, rodada.id) / "1.png").is_file()
    assert "save-file" not in falsa.chamadas


@pytest.mark.navegador
@pytest.mark.parametrize(
    ("ajuste", "motivo"),
    [
        ("sucursal", "sucursal_nao_encontrada"),
        ("cep", "cep_divergente"),
        ("susep", "susep_divergente"),
    ],
)
def test_conferencias_na_pagina(
    chromium: None,
    disparado: str,
    owner_engine: Engine,
    falsa: Falsa,
    ajuste: str,
    motivo: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(robo, "ESPERA_SUCURSAL_MS", 3_000)
    if ajuste == "sucursal":
        falsa.sucursais = [s for s in SUCURSAIS if s["codigoSucursal"] != "617"]
    elif ajuste == "cep":
        falsa.ceps = {"01001000": ("OUTRA CIDADE", "SP")}
    else:
        pedido_update(owner_engine, susep="202099999")
    assert preparar(owner_engine, falsa) == "revisao_manual"
    exe = execucao(owner_engine, "preparar")
    assert exe["motivo"] == motivo and exe["prints"][-1] == "falha"


@pytest.mark.navegador
def test_envio_feliz_sobe_anexos_valida_e_salva_uma_vez(
    chromium: None,
    disparado: str,
    owner_engine: Engine,
    falsa: Falsa,
    equipe: dict[str, Pessoa],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    assert preparar(owner_engine, falsa) == "previa_pronta"
    preparo = execucao(owner_engine, "preparar")
    aprovar(owner_engine, equipe["gestor"], disparado)
    falsa.chamadas.clear()
    assert enviar(owner_engine, falsa) == "enviado"
    assert enviar(owner_engine, falsa) is None
    assert len(falsa.envios) == 1 and falsa.chamadas.count("cadastro/pj") == 1
    # cada sócio preenchido uma vez só no envio: Receita do CNPJ + 1 por sócio; SUSEP do CNPJ
    # (passo 2 e formulário) + 1 do sócio com SUSEP
    assert falsa.chamadas.count("consulta-rbrf") == 3
    assert falsa.chamadas.count("consulta-susep") == 3
    exe = execucao(owner_engine, "finalizar")
    assert exe["protocolo_seguradora"] == PROTOCOLO and exe["intencao_clique_em"] is not None
    assert status_par(owner_engine, disparado) == ("enviado", PROTOCOLO)
    # ordem: anexos da empresa, depois cada sócio com os dele; os bytes aprovados
    anexos = [i for i in preparo["previa"] if i["etapa"] == "anexo"]
    assert [nome for _, nome, _ in falsa.uploads] == [a["nome"] for a in anexos]
    for (_, _, dados), anexo in zip(falsa.uploads, anexos, strict=True):
        assert hashlib.sha256(dados).hexdigest() == anexo["valor"]
    primeiro_upload = falsa.chamadas.index("save-file")
    assert "cadastro/pj" not in falsa.chamadas[:primeiro_upload]
    assert falsa.chamadas[-1] == "cadastro/pj"
    assert not pasta_anexos(preparo["id"]).exists()
    for valor in ("socio1@exemplo.com", "27900000000", "Socio Ficticio", "11222333000181",
                  "11.222.333/0001-81", "Corretora Ficticia", "socio_rg_socio_1"):  # fmt: skip
        assert valor not in caplog.text


@pytest.mark.navegador
def test_modal_no_validar_aborta_sem_salvar(
    chromium: None, disparado: str, owner_engine: Engine, falsa: Falsa, equipe: dict[str, Pessoa]
) -> None:
    assert preparar(owner_engine, falsa) == "previa_pronta"
    aprovar(owner_engine, equipe["gestor"], disparado)
    falsa.cfg = {"modal": "capital"}
    assert enviar(owner_engine, falsa) == "abortada"
    exe = execucao(owner_engine, "finalizar")
    assert exe["motivo"] == "capital_diferente_das_quotas" and exe["intencao_clique_em"] is None
    assert exe["diagnostico"]["anexos_orfaos"] is True and falsa.envios == []
    assert status_par(owner_engine, disparado)[0] == "pronto_para_envio"


@pytest.mark.navegador
def test_timeout_depois_do_salvar_fica_indeterminado(
    chromium: None,
    disparado: str,
    owner_engine: Engine,
    falsa: Falsa,
    equipe: dict[str, Pessoa],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(robo, "ESPERA_PROTOCOLO_MS", 1_000)
    assert preparar(owner_engine, falsa) == "previa_pronta"
    aprovar(owner_engine, equipe["gestor"], disparado)
    falsa.resposta_pj = "timeout"
    assert enviar(owner_engine, falsa) == "envio_indeterminado"
    assert execucao(owner_engine, "finalizar")["motivo"] == "envio_sem_confirmacao"
    assert status_par(owner_engine, disparado)[0] == "envio_indeterminado"
    assert enviar(owner_engine, falsa) is None and len(falsa.envios) == 1


@pytest.mark.navegador
def test_lista_de_sucursais_aos_poucos(
    chromium: None, disparado: str, owner_engine: Engine, falsa: Falsa
) -> None:
    outra = sucursal("616", "VITORIA OUTRA", "CORPORATE", "ES", "VITORIA")
    falsa.sucursais = [outra, *SUCURSAIS]  # a 617 chega depois de outra da mesma cidade
    falsa.cfg = {"lista_lenta": True}
    assert preparar(owner_engine, falsa) == "previa_pronta"
    lido = {i["campo"]: i["valor"] for i in execucao(owner_engine, "preparar")["previa"]}
    assert lido["sucursal"].startswith("VITORIA MERCADO (617)")


@pytest.mark.navegador
def test_falha_ao_gravar_o_envio_guarda_o_protocolo(
    chromium: None,
    disparado: str,
    owner_engine: Engine,
    falsa: Falsa,
    equipe: dict[str, Pessoa],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.robos import finalizar as fin

    assert preparar(owner_engine, falsa) == "previa_pronta"
    aprovar(owner_engine, equipe["gestor"], disparado)

    def banco_caiu(*_args: Any) -> None:
        raise RuntimeError("banco fora")

    monkeypatch.setattr(fin, "concluir", banco_caiu)
    assert enviar(owner_engine, falsa) == "envio_indeterminado"
    assert len(falsa.envios) == 1
    exe = execucao(owner_engine, "finalizar")
    assert exe["motivo"] == "envio_sem_confirmacao"
    assert exe["diagnostico"]["protocolo_lido"] == PROTOCOLO
    assert status_par(owner_engine, disparado)[0] == "envio_indeterminado"


@pytest.mark.navegador
def test_dados_mudaram_depois_da_aprovacao_nao_anexa(
    chromium: None, disparado: str, owner_engine: Engine, falsa: Falsa, equipe: dict[str, Pessoa]
) -> None:
    assert preparar(owner_engine, falsa) == "previa_pronta"
    aprovar(owner_engine, equipe["gestor"], disparado)
    pedido_update(owner_engine, bairro="Outro Bairro")
    assert enviar(owner_engine, falsa) == "abortada"
    assert execucao(owner_engine, "finalizar")["motivo"] == "hash_divergente"
    assert falsa.uploads == [] and falsa.envios == []


@pytest.mark.navegador
def test_sondagem_no_navegador_para_no_passo_3(chromium: None, falsa: Falsa) -> None:
    sondar = robo.sondar_no_navegador(url_da(falsa), "test")
    for doc, esperado in (("ANDAMENTO", "em_andamento"), ("CADASTRADO", "ja_cadastrado"),
                          ("LIVRE", "livre"), ("NAO_LOCALIZADO", "falhou")):  # fmt: skip
        falsa.doc = doc
        assert sondar("11222333000181") == esperado
    assert "consulta_cep" not in falsa.chamadas and "save-file" not in falsa.chamadas
    assert falsa.chamadas.count("consulta-doc") == 4  # nunca o "Continuar" da sucursal
    falsa.doc_status = 429
    with pytest.raises(robo.LimiteConsultas):
        sondar("11222333000181")


@pytest.mark.navegador
def test_canario_confere_pagina_jsons_e_bundle(
    chromium: None, par: str, owner_engine: Engine, falsa: Falsa, equipe: dict[str, Pessoa]
) -> None:
    def ok() -> bool:
        return bool(
            _owner(
                owner_engine,
                "SELECT robo_canario_ok(tenant_id, 'bradesco') FROM seguradora_config"
                " WHERE seguradora = 'bradesco'",
            ).scalar_one()
        )

    verificar = robo.verificar_no_navegador(url_da(falsa), "test")
    assert robo.verificar_canario(owner_engine, verificar) == (1, True) and ok()
    assert "bundle" in falsa.chamadas
    falsa.bundle_sem = "inscrMunicipal"
    assert robo.verificar_canario(owner_engine, verificar) == (1, False) and not ok()
    ultima = _owner(
        owner_engine,
        "SELECT seletores_falhos FROM robo_canario_execucoes ORDER BY executado_em DESC LIMIT 1",
    ).scalar_one()
    assert ultima == ["inscrMunicipal"]
    assert not {"consulta-doc", "consulta-rbrf", "save-file"} & set(falsa.chamadas)
    # canário falhando bloqueia o disparo do preparar
    assert interno(equipe["gestor"]).post(f"/cadastros/pares/{par}/robo").status_code == 201
    assert robo.preparar_um(owner_engine, nunca) == "bloqueado"
    assert execucao(owner_engine, "preparar")["motivo"] == "canario_falhou"


@pytest.mark.navegador
def test_historico_guarda_os_prints_da_previa_e_a_tela_final(
    chromium: None, disparado: str, owner_engine: Engine, falsa: Falsa, equipe: dict[str, Pessoa]
) -> None:
    assert preparar(owner_engine, falsa) == "previa_pronta"
    pasta_previa = raiz_prints() / str(execucao(owner_engine, "preparar")["id"])
    originais = [(pasta_previa / f"{n}.png").read_bytes() for n in range(1, 8)]
    aprovar(owner_engine, equipe["gestor"], disparado)
    assert enviar(owner_engine, falsa) == "enviado"
    with owner_engine.connect() as conn:
        linhas = conn.execute(
            text(
                "SELECT id, tenant_id, prints FROM robo_rodadas WHERE robo = 'bradesco_cadastro'"
                " ORDER BY terminada_em"
            )
        ).all()
    assert [len(r.prints) for r in linhas] == [8, 1]  # 7 da prévia + tela final; envio
    assert {r.tenant_id for r in linhas} == {equipe["gestor"].tenant}
    pasta = historico.pasta_rodada(robo.ROBO, linhas[0].id)
    assert [(pasta / f"{n}.png").read_bytes() for n in range(1, 8)] == originais
