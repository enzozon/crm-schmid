"""Robô de cadastro da Youse (spec 038, #355): preparar, enviar, anexar e canário.

Só a página FALSA local (tests/fixtures/youse_falsa), servida em 127.0.0.1 com GraphQL e
armazenamento falsos. O portal real e o navegador da vistoria nunca são tocados. Dados fictícios.
"""

import hashlib
import json
import logging
import re
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import Page, sync_playwright
from sqlalchemy import Engine, text

from app.cadastros import listas
from app.publico.documentos import raiz_uploads
from app.robos import avisos, historico
from app.robos import excelsior as base
from app.robos import finalizar as fin
from app.robos import youse as robo
from app.robos.catalogo import CATALOGO
from app.robos.mapfre import pasta_anexos
from app.robos.previa import UrlRecusada
from tests.conftest import criar_inquilino
from tests.ia_falsa import IAFalsa
from tests.ia_falsa import ia_falsa as ia_falsa
from tests.test_cadastro_db import _alembic
from tests.test_producao_db import Pessoa
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import interno
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites
from tests.test_robo_excelsior import chromium as chromium
from tests.test_robo_youse_db import criar_par, servico_no_ar

FALSA = Path(__file__).parent / "fixtures" / "youse_falsa" / "index.html"
# O portal responde 200 no cadastro e só depois vai sozinho para a raiz, com o login (#439).
LOGIN_NA_RAIZ = """<body><script>setTimeout(() => {
  history.replaceState(null, "", "/");
  document.body.innerHTML = '<input name="username"><input name="password" type="password">';
}, 300)</script></body>"""
CRIADA = "corretora-ficticia-1"
EXTRA: dict[str, Any] = {
    "susep": "202012345",
    "contato_nome": "Contato Ficticio",
    "telefone": "2733330000",
    "logradouro": "Rua do Pedido",
    "numero": "100",
    "bairro": "Bairro do Pedido",
    "complemento": "Sala 1",
    "inscricao_municipal": "IM-123",
    "simples": True,
    "aliquota_iss": 3,
}
NAO = {"relacao_youse": False}


class Falsa(ThreadingHTTPServer):
    operacoes: list[str]  # operação GraphQL ou "PUT <arquivo>"
    criados: list[Any]  # variáveis de cada indicateBroker recebido
    arquivos: dict[str, bytes]
    modos: dict[str, Any]
    logada: bool
    cnpj: dict[str, Any]  # resposta da consulta de disponibilidade
    criar: str  # ok | recusa | muda | muda_e_cria | muda_fora_da_lista
    falha_upload: str  # trecho do nome do arquivo que falha no PUT


class Manipulador(BaseHTTPRequestHandler):
    server: Falsa

    def log_message(self, *args: Any) -> None:
        pass

    def _responder(self, dados: bytes, tipo: str, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(dados)))
        self.end_headers()
        self.wfile.write(dados)

    def _ler(self) -> bytes:
        return self.rfile.read(int(self.headers.get("Content-Length") or 0))

    def do_GET(self) -> None:
        if not self.path.startswith(("/corretoras", "/login")):
            self.send_error(404)
        elif not self.server.logada and self.path != "/login":
            self.send_response(302)
            self.send_header("Location", "/login")
            self.end_headers()
        elif corpo := self.server.modos.get("so_isto"):
            self._responder(corpo.encode(), "text/html; charset=utf-8")
        else:
            html = FALSA.read_text().replace("/*MODOS*/{}", json.dumps(self.server.modos))
            self._responder(html.encode(), "text/html; charset=utf-8")

    def do_PUT(self) -> None:
        nome = self.path.rsplit("/", 1)[-1]
        dados = self._ler()
        self.server.operacoes.append(f"PUT {nome}")
        if self.server.falha_upload and self.server.falha_upload in nome:
            self._responder(b"", "text/plain", 500)
            return
        self.server.arquivos[nome] = dados
        self._responder(b"", "text/plain")

    def do_POST(self) -> None:
        corpo = self._ler()
        if self.path != "/v1/portal/graphql":
            self.server.operacoes.append(f"POST {self.path}")
            self._responder(b"{}", "application/json")
            return
        pedido = json.loads(corpo)
        self.server.operacoes.append(pedido["operationName"])
        dados = self._resolver(pedido["operationName"], pedido["variables"])
        if pedido["operationName"] == "createBrokerEmployee" and self.server.modos.get(
            "cai_no_envio"
        ):
            self.server.logada = False  # o cadastro já entrou; a resposta se perde com a sessão
            self._responder(b"{}", "application/json", 401)
            return
        self._responder(json.dumps({"data": dados}).encode(), "application/json")

    def _resolver(self, operacao: str, v: dict[str, Any]) -> Any:
        srv = self.server
        existe = bool(srv.criados) and srv.criar not in ("recusa", "muda")
        if operacao == "queryCnpjValidator" and existe:
            return {
                "partnerDocumentAvailability": {
                    "available": False, "reason": "document_already_registered", "data": None,
                }
            }  # fmt: skip
        if operacao == "queryCnpjValidator":
            return {
                "partnerDocumentAvailability": {
                    "available": True,
                    "reason": None,
                    "data": {
                        "name": "CORRETORA FICTICIA LTDA",
                        "documentNumber": v["document"],
                        "regulatoryCode": "202012345",
                    },
                    **srv.cnpj,
                }
            }
        if operacao == "queryBanks":
            return {"banks": [{"name": "Banco", "code": c} for c in ("104", "341")]}
        if operacao == "GetZipcodeAddress":
            if srv.modos.get("sem_cep"):
                return {"zipcodeAddress": None}
            cidade = srv.modos.get("cidade", "CIDADE FICTÍCIA")
            return {
                "zipcodeAddress": {
                    "street": "Rua do CEP", "neighborhood": None,
                    "city": cidade, "state": "ES",
                    "complement": srv.modos.get("complemento_cep", ""),
                }
            }  # fmt: skip
        if operacao == "createBrokerEmployee":
            srv.criados.append(v)
            if srv.criar.startswith("muda"):
                time.sleep(3)
            if srv.criar in ("recusa", "muda"):
                erro = {"attribute": "base", "messages": [{"code": "x", "description": "não"}]}
                return {"indicateBroker": {"success": False, "broker": {"errors": [erro]}}}
            return {"indicateBroker": {"success": True, "broker": {"id": CRIADA, "errors": []}}}
        if operacao == "queryBrokers":
            na_lista = existe and srv.criar != "muda_fora_da_lista"
            aqui = na_lista and v["number"] == srv.modos.get("paginas", 1)  # sempre na última
            numero = srv.criados[0]["documentNumber"] if aqui else "0" * 14
            return {
                "adminBrokers": {
                    "nodes": [{"id": CRIADA, "documentNumber": numero}],
                    "pageInfo": {
                        "totalCount": srv.modos.get("paginas", 1),
                        "totalPages": srv.modos.get("paginas", 1),
                    },
                }
            }
        if operacao == "GetDocumentTabs":
            maximo = {"operating_agreement": 2}
            return {
                "partnerActivities": [
                    {
                        "id": f"atividade-{nome}",
                        "origin": "x",
                        "data": {"fileName": nome, "maxFiles": maximo.get(nome, 1)},
                        "childrenActivities": [
                            {"data": {"mediaItemId": a}} for a in srv.arquivos if a.startswith(tipo)
                        ],
                    }
                    for tipo, nome in robo.DOCUMENTOS.items()
                ]
            }
        if operacao == "brokerDocumentUpload":
            metadados = json.loads(v["metadata"])["metadata"]
            nome = metadados["x-amz-meta-broker-document-group-type"]
            url = f"http://127.0.0.1:{srv.server_address[1]}/s3/{nome}"
            return {"createBrokerDocumentUpload": {"success": True, "uploadUrl": url}}
        return {}


@pytest.fixture
def falsa() -> Iterator[Falsa]:
    servidor = Falsa(("127.0.0.1", 0), Manipulador)
    servidor.operacoes, servidor.criados, servidor.arquivos = [], [], {}
    servidor.modos, servidor.cnpj, servidor.logada = {}, {}, True
    servidor.criar, servidor.falha_upload = "ok", ""
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    yield servidor
    servidor.shutdown()
    servidor.server_close()


@pytest.fixture(autouse=True)
def esperas_curtas(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(base, "ESPERAS_RETENTATIVA", ())
    monkeypatch.setattr(robo, "ESPERA_CAMPO_MS", 4_000)
    monkeypatch.setattr(robo, "DEPOIS_DA_FALHA_S", 1.0)


@contextmanager
def aba_local() -> Iterator[Page]:
    with sync_playwright() as pw:
        navegador = pw.chromium.launch(headless=True)
        try:
            yield navegador.new_page()
        finally:
            navegador.close()


def url_da(falsa: Falsa) -> str:
    return f"http://127.0.0.1:{falsa.server_address[1]}"


def preparar(owner_engine: Engine, falsa: Falsa) -> str | None:
    return robo.preparar_um(
        owner_engine, robo.preencher_no_navegador(url_da(falsa), "test", aba_local)
    )


def enviar(owner_engine: Engine, falsa: Falsa) -> str | None:
    return robo.enviar_um(owner_engine, robo.enviar_no_navegador(url_da(falsa), "test", aba_local))


def sql(owner_engine: Engine, comando: str, **params: Any) -> Any:
    with owner_engine.begin() as conn:
        return conn.execute(text(comando), params)


def documento(
    owner_engine: Engine, tipo: str, conteudo: bytes, pedido_id: uuid.UUID | None = None
) -> None:
    linha = sql(
        owner_engine,
        "SELECT tenant_id, id FROM pedidos_cadastro WHERE id = coalesce(:p, id)",
        p=pedido_id,
    ).one()
    chave = f"{linha.tenant_id}/{uuid.uuid4()}"
    caminho = raiz_uploads() / chave
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_bytes(conteudo)
    sql(
        owner_engine,
        "INSERT INTO pedido_documentos (tenant_id, pedido_id, tipo, storage_chave, mime, tamanho,"
        " sha256, situacao) VALUES (:t, :p, :tipo, :c, 'application/pdf', :n, :h, 'ok')",
        t=linha.tenant_id,
        p=linha.id,
        tipo=tipo,
        c=chave,
        n=len(conteudo),
        h=hashlib.sha256(conteudo).digest(),
    )


def mudar_pedido(owner_engine: Engine, **campos: Any) -> None:
    sets = ", ".join(f"{c} = :{c}" for c in campos)
    sql(owner_engine, f"UPDATE pedidos_cadastro SET {sets}", **campos)


@pytest.fixture
def par(portal: TestClient, tenant: uuid.UUID, owner_engine: Engine) -> str:
    par_id = criar_par(portal, owner_engine, tenant, **NAO)["youse"]
    mudar_pedido(owner_engine, **EXTRA)
    sql(owner_engine, "UPDATE pedido_dados_bancarios SET agencia_digito = '9'")
    for tipo in robo.DOCUMENTOS:
        documento(owner_engine, tipo, f"%PDF-1.4 {tipo} ficticio\n%%EOF".encode())
    servico_no_ar(owner_engine)
    return par_id


def disparar(pessoa: Pessoa, par_id: str) -> None:
    resposta = interno(pessoa).post(f"/cadastros/pares/{par_id}/robo")
    assert resposta.status_code == 201, resposta.text


@pytest.fixture
def disparado(par: str, equipe: dict[str, Pessoa]) -> str:
    disparar(equipe["gestor"], par)
    return par


def aprovar(owner_engine: Engine, gestor: Pessoa, par_id: str, esperado: int = 202) -> None:
    """Liga o envio só neste banco de teste e aprova a prévia vigente."""
    sql(owner_engine, "UPDATE seguradora_config SET envio_real_ativo = true")
    sql(
        owner_engine,
        "SELECT robo_registrar_canario(tenant_id, 'youse', 'ok', true, true, '{}', NULL)"
        " FROM seguradora_config WHERE seguradora = 'youse'",
    )
    previa = interno(gestor).get(f"/cadastros/pares/{par_id}/previa").json()
    resposta = interno(gestor).post(
        f"/cadastros/pares/{par_id}/robo/confirmar",
        json={"execucao_previa_id": previa["id"], "previa_hash": previa["previa_sha256"]},
    )
    assert resposta.status_code == esperado, resposta.text


def execucao(owner_engine: Engine, etapa: str) -> Any:
    return (
        sql(
            owner_engine,
            "SELECT * FROM robo_execucoes WHERE etapa = :e ORDER BY criado_em DESC LIMIT 1",
            e=etapa,
        )
        .mappings()
        .one()
    )


def status(owner_engine: Engine) -> str:
    return str(sql(owner_engine, "SELECT status::text FROM pedido_seguradoras").scalar_one())


def nunca(_valores: robo.Valores, _snap: dict[str, Any]) -> robo.Previa:
    raise AssertionError("o navegador não devia abrir")


def nunca_envia(_envio: robo.Envio) -> robo.Enviar:
    def proibido(*_args: Any) -> str:
        raise AssertionError("o navegador não devia abrir")

    return proibido


def canario_vermelho(owner_engine: Engine) -> None:
    """Só a linha: robo_registrar_canario já cancelaria a fila, e aqui quem barra é o robô."""
    sql(
        owner_engine,
        "INSERT INTO robo_canario_execucoes (tenant_id, seguradora, situacao, etapa1_ok,"
        " fixtures_ok) SELECT tenant_id, 'youse', 'falha', false, false FROM pedidos_cadastro",
    )


@pytest.fixture
def retratos(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """O que iria à IA em cada falha."""
    vistos: list[str] = []
    monkeypatch.setattr(
        base,
        "diagnosticar_falhas",
        lambda _e, _id, falhas: vistos.extend(f.retrato for f in falhas),
    )
    return vistos


# --- regras puras ---


def _snap(**pedido: Any) -> dict[str, Any]:
    return {
        "par": {"seguradora": "youse"},
        "aceite": {"ciencia": True},
        "pedido": {
            "cnpj": "11222333000181", "razao_social": "Corretora Ficticia Ltda",
            "email": "contato@exemplo.com", "cep": "01001000", "cidade": "Cidade Ficticia",
            "uf": "ES", "whatsapp": "27900000000", **EXTRA, **NAO, **pedido,
        },
        "bancario": {
            "banco_codigo": "341", "agencia": "0001", "agencia_digito": "9",
            "conta": "12345", "digito": "6",
        },
        "socios": [
            {"responsavel": True, "nome": "Socio Ficticio", "email": "socio@exemplo.com",
             "celular": "(27) 90000-0000"}
        ],
    }  # fmt: skip


def test_valores_saem_do_pedido_com_as_decisoes_do_enzo() -> None:
    v = robo.montar_valores(_snap())
    assert v["inscricao_estadual"] == "ISENTO"
    assert (v["administrador_nome"], v["administrador_email"], v["administrador_telefone"]) == (
        "Contato Ficticio",
        "contato@exemplo.com",
        "2733330000",
    )
    assert (v["responsavel_nome"], v["responsavel_telefone"]) == ("Socio Ficticio", "27900000000")
    assert v["comercial_logradouro"] == v["fiscal_logradouro"] == "Rua do Pedido"
    assert (v["simples"], v["porte"], v["aliquota_simples"]) == ("true", "me", "3")
    assert (v["relacionamento"], v["relacionamento_nome"]) == ("false", None)


@pytest.mark.parametrize(
    ("pedido", "banco", "motivo"),
    [
        ({"aliquota_iss": 1}, {}, "aliquota_fora_da_faixa"),
        ({}, {"digito": "X"}, "digito_conta_x"),
        ({}, {"banco_codigo": "104"}, "caixa_operacao"),
        ({}, {"agencia": "12345"}, "conta_fora_do_formato"),
    ],
)
def test_dado_que_a_youse_nao_aceita_para(
    pedido: dict[str, Any], banco: dict[str, Any], motivo: str
) -> None:
    snap = _snap(**pedido)
    snap["bancario"].update(banco)
    with pytest.raises(base.Parada) as parada:
        robo.montar_valores(snap)
    assert parada.value.motivo == motivo


def test_faltas_listam_so_nomes_de_campo() -> None:
    snap = _snap(
        numero=None, simples=None, telefone=None, whatsapp=None, relacao_youse=True,
        relacao_youse_tipo="Parentesco", relacao_youse_nome=" ",
    )  # fmt: skip
    snap["bancario"]["agencia_digito"] = None
    with pytest.raises(robo.Faltam) as falta:
        robo.montar_valores(snap)
    assert falta.value.campos == [
        "numero", "agencia_digito", "telefone", "simples", "relacao_youse_nome",
        "relacao_youse_area",
    ]  # fmt: skip


@pytest.mark.parametrize(("no_pedido", "enviado"), [(None, "0"), (" ", "0"), ("5", "5")])
def test_sicredi_sem_digito_da_agencia_vai_zero(no_pedido: str | None, enviado: str) -> None:
    snap = _snap()
    snap["bancario"].update(banco_codigo="748", agencia_digito=no_pedido)
    assert robo.montar_valores(snap)["agencia_digito"] == enviado
    assert snap["bancario"]["agencia_digito"] == no_pedido  # o pedido não muda


def test_sem_complemento_vai_vazio_para_a_previa_e_para_a_barreira() -> None:
    valores = robo.montar_valores(_snap(complemento=None))
    assert (valores["comercial_complemento"], valores["fiscal_complemento"]) == ("", "")
    previa: robo.Previa = [{"etapa": "e", "campo": "fiscal_complemento", "valor": ""}]
    assert robo.divergencias({"address": {"complement": "Sala do CEP"}}, previa) == [
        "fiscal_complemento"
    ]
    for vazio in ("", None):
        assert robo.divergencias({"address": {"complement": vazio}}, previa) == []


@pytest.mark.parametrize(
    "aceites",
    [[], [("term", True)], [("term", True), ("policy", False)], [("term", True), ("term", True)]],
)
def test_previa_sem_os_dois_aceites_para(aceites: list[tuple[str, bool]]) -> None:
    previa = [{"etapa": "termo", "campo": c, "valor": v} for c, v in aceites]
    with pytest.raises(base.Parada) as parada:
        robo.conferir_leitura(previa, {})
    assert parada.value.motivo == "formulario_mudou"
    completa = [{"etapa": "termo", "campo": c, "valor": True} for c in robo.TERMOS]
    robo.conferir_leitura(completa, {})


def test_sem_declaracao_nunca_supoe_nao() -> None:
    with pytest.raises(base.Parada) as parada:
        robo.conferir_antes(_snap(relacao_youse=None), "pronto_para_envio")
    assert parada.value.motivo == "sem_relacionamento"


def test_url_fora_do_loopback_recusada_fora_de_producao() -> None:
    for criar in (
        robo.preencher_no_navegador,
        robo.enviar_no_navegador,
        robo.verificar_no_navegador,
    ):
        with pytest.raises(UrlRecusada):
            criar("https://parcerias.youse.com.br", "test", aba_local)


def test_catalogo_cobre_os_motivos_do_robo() -> None:
    fonte = Path(str(robo.__file__)).read_text()
    motivos = set(re.findall(r'"(?:revisao_manual|bloqueado|abortada)", "([a-z_]+)"', fonte))
    motivos |= set(robo.RECUSAS.values()) | set(re.findall(r'motivo = "([a-z_]+)"', fonte))
    motivos -= {"revisao_manual", "seguradora_sem_robo"}  # a fila nunca entrega
    assert len(motivos) > 25
    for motivo in motivos:
        guia = CATALOGO[f"youse.{motivo}"]
        assert guia.robo == "youse" and guia.o_que_aconteceu and guia.como_corrigir


# --- preparar sem navegador ---


def test_para_antes_de_abrir_o_site(
    disparado: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    mudar_pedido(owner_engine, numero=None)
    assert robo.preparar_um(owner_engine, nunca) == "revisao_manual"
    exe = execucao(owner_engine, "preparar")
    assert exe["motivo"] == "faltam_dados" and "numero" in exe["diagnostico"]["explicacao_pt"]
    mudar_pedido(owner_engine, numero="100")
    disparar(equipe["gestor"], disparado)
    sql(owner_engine, "DELETE FROM pedido_documentos WHERE tipo = 'contrato_social'")
    assert robo.preparar_um(owner_engine, nunca) == "revisao_manual"
    assert execucao(owner_engine, "preparar")["motivo"] == "documento_ausente"


def test_pedido_antigo_sem_declaracao_nao_gera_previa(disparado: str, owner_engine: Engine) -> None:
    mudar_pedido(owner_engine, relacao_youse=None)
    assert robo.preparar_um(owner_engine, nunca) == "revisao_manual"
    assert execucao(owner_engine, "preparar")["motivo"] == "sem_relacionamento"


def test_canario_em_falha_barra_o_preparo(disparado: str, owner_engine: Engine) -> None:
    canario_vermelho(owner_engine)
    assert robo.preparar_um(owner_engine, nunca) == "bloqueado"
    assert execucao(owner_engine, "preparar")["motivo"] == "canario_falhou"


# --- preparar na página falsa ---


@pytest.mark.navegador
def test_marca_aceites_sem_area_clicavel_sem_abrir_os_links(chromium: None, falsa: Falsa) -> None:
    with aba_local() as page:
        page.goto(f"{url_da(falsa)}/corretoras/cadastro")
        page.locator('[name="documentNumber"]').fill("0" * 14)
        for nome in ("commercialEmail", "stateTaxId", "municipalTaxId"):
            page.locator(f'[name="{nome}"]').fill("teste")
        page.get_by_role("button", name="CONTINUAR").click()

        abas_abertas: list[Page] = []
        page.context.on("page", lambda aba: abas_abertas.append(aba))
        robo._aceitar_termos(page)

        assert page.locator('[name="term"]').is_checked()
        assert page.locator('[name="policy"]').is_checked()
        assert abas_abertas == []
        assert page.context.pages == [page]


@pytest.mark.navegador
def test_preparar_preenche_tudo_e_nao_deixa_sair_mutation_nem_arquivo(
    chromium: None,
    disparado: str,
    owner_engine: Engine,
    falsa: Falsa,
    equipe: dict[str, Pessoa],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    falsa.modos["indiscreta"] = True  # a página tenta cadastrar, gravar rascunho e subir arquivo
    assert preparar(owner_engine, falsa) == "previa_pronta"
    assert set(falsa.operacoes) == {
        "queryCnpjValidator", "queryBanks", "GetZipcodeAddress", "POST /oauth/token",
    }  # fmt: skip
    # só a renovação da sessão; a que levava um campo a mais não saiu
    assert falsa.operacoes.count("POST /oauth/token") == 1
    assert "barrada antes do envio" in caplog.text
    exe = execucao(owner_engine, "preparar")
    lida = {i["campo"]: i["valor"] for i in exe["previa"] if i["etapa"] != "anexo"}
    assert lida["razao_social"] == "CORRETORA FICTICIA LTDA"
    assert lida["inscricao_estadual"] == "ISENTO"
    assert (lida["fiscal_logradouro"], lida["comercial_bairro"]) == (
        "Rua do CEP",
        "Bairro do Pedido",
    )
    assert (lida["comercial_numero"], lida["fiscal_complemento"]) == ("100", "Sala 1")
    assert (lida["banco"], lida["operacao"], lida["relacionamento"]) == ("341", "001", "false")
    assert (lida["term"], lida["policy"]) == (True, True)
    assert [i["campo"] for i in exe["previa"] if i["etapa"] == "anexo"] == list(
        robo.DOCUMENTOS.values()
    )
    assert exe["prints"] == ["cadastrais", "contatos", "banco", "enderecos", "relacionamento"]
    mascarada = interno(equipe["administrativo"]).get(f"/cadastros/pares/{disparado}/previa").text
    for valor in ("contato@exemplo.com", "socio1@exemplo.com", "27900000000", "2733330000"):
        assert valor not in caplog.text and valor not in mascarada
    # os prints têm dado pessoal: só os papéis internos (#370)
    url = f"/robos/execucoes/{exe['id']}/prints/1"
    for papel in ("gestor", "administrativo", "comercial"):
        assert interno(equipe[papel]).get(url).status_code == 200
    # outro tenant não vê nada
    outro = interno(equipe["gestor_t2"])
    assert outro.get(f"/cadastros/pares/{disparado}/previa").status_code == 404
    assert outro.get(url).status_code == 404


@pytest.mark.navegador
def test_complemento_que_o_cep_traz_nao_vai_escondido(
    chromium: None, disparado: str, owner_engine: Engine, falsa: Falsa, equipe: dict[str, Pessoa]
) -> None:
    mudar_pedido(owner_engine, complemento=None)
    falsa.modos["complemento_cep"] = "Sala do CEP"
    assert preparar(owner_engine, falsa) == "previa_pronta"
    lida = {i["campo"]: i["valor"] for i in execucao(owner_engine, "preparar")["previa"]}
    assert (lida["comercial_complemento"], lida["fiscal_complemento"]) == ("", "")
    aprovar(owner_engine, equipe["gestor"], disparado)
    assert enviar(owner_engine, falsa) == "enviado"
    (criado,) = falsa.criados
    assert criado["address"]["complement"] == criado["basic"]["commercialAddress"]["complement"]
    assert criado["address"]["complement"] == ""


@pytest.mark.navegador
def test_relacionamento_sim_preenche_os_detalhes(
    chromium: None, disparado: str, owner_engine: Engine, falsa: Falsa
) -> None:
    mudar_pedido(
        owner_engine,
        relacao_youse=True,
        relacao_youse_tipo="Parentesco",
        relacao_youse_nome="Pessoa Ficticia",
        relacao_youse_area="Area Ficticia",
        simples=False,
    )
    assert preparar(owner_engine, falsa) == "previa_pronta"
    lida = {i["campo"]: i["valor"] for i in execucao(owner_engine, "preparar")["previa"]}
    assert (lida["relacionamento"], lida["relacionamento_nome"], lida["simples"]) == (
        "true",
        "Pessoa Ficticia",
        "false",
    )
    assert "aliquota_simples" not in lida and "porte" not in lida


@pytest.mark.navegador
@pytest.mark.parametrize(
    ("razao", "motivo"),
    [*robo.RECUSAS.items(), ("razao_nova", "tela")],
)
def test_cnpj_indisponivel_para_com_o_motivo(
    chromium: None, disparado: str, owner_engine: Engine, falsa: Falsa, razao: str, motivo: str
) -> None:
    falsa.cnpj = {"available": False, "reason": razao, "data": None}
    assert preparar(owner_engine, falsa) == "revisao_manual"
    exe = execucao(owner_engine, "preparar")
    assert (exe["motivo"], exe["previa"]) == (motivo, None)
    assert falsa.operacoes == ["queryCnpjValidator"]


@pytest.mark.navegador
@pytest.mark.parametrize(
    ("modo", "motivo"),
    [
        ({"outro_termo": True}, "termo_na_tela"),
        ({"trava_termo": True}, "formulario_mudou"),
        ({"sem_termo": True}, "formulario_mudou"),
        ({"termo_duplicado": True}, "formulario_mudou"),
        ({"sem_cep": True}, "cep_invalido"),
        ({"cidade": "Outra Cidade"}, "endereco_divergente"),
    ],
)
def test_pagina_que_exige_gente_para(
    chromium: None,
    disparado: str,
    owner_engine: Engine,
    falsa: Falsa,
    modo: dict[str, Any],
    motivo: str,
) -> None:
    falsa.modos = modo
    assert preparar(owner_engine, falsa) == "revisao_manual"
    exe = execucao(owner_engine, "preparar")
    assert (exe["motivo"], exe["previa"]) == (motivo, None)
    assert exe["prints"][-1] == "falha"
    assert falsa.criados == []


@pytest.mark.navegador
def test_sem_login_avisa_e_nao_gasta_tentativa(
    chromium: None,
    disparado: str,
    owner_engine: Engine,
    falsa: Falsa,
    caplog: pytest.LogCaptureFixture,
) -> None:
    falsa.logada = False
    assert preparar(owner_engine, falsa) == "bloqueado"
    exe = execucao(owner_engine, "preparar")
    assert (exe["motivo"], exe["tentativas"]) == ("sem_login", 0)
    assert CATALOGO["youse.sem_login"].titulo == "Entre no portal da Youse"
    assert "login_endpoint_desconhecido" in caplog.text
    assert falsa.operacoes == []


def _nomes(owner_engine: Engine) -> list[str]:
    """Todo nome do pedido, inclusive o do sócio que não assina."""
    sql(
        owner_engine,
        "UPDATE pedido_socios SET nome = 'Outra Socia Inventada' WHERE NOT responsavel",
    )
    mudar_pedido(owner_engine, nome_fantasia="Fantasia Inventada")
    socios = sql(owner_engine, "SELECT nome FROM pedido_socios").scalars().all()
    assert len(socios) > 1
    return [*socios, "Contato Ficticio", "Fantasia Inventada", "CORRETORA FICTICIA LTDA"]


@pytest.mark.navegador
def test_retrato_do_preparo_nao_leva_nome_a_ia(
    chromium: None, disparado: str, owner_engine: Engine, falsa: Falsa, retratos: list[str]
) -> None:
    nomes = _nomes(owner_engine)
    falsa.modos = {"nomes": nomes, "sem_termo": True}
    assert preparar(owner_engine, falsa) == "revisao_manual"
    (retrato,) = retratos
    assert "PRÓXIMO" in retrato
    for nome in nomes:
        assert nome.lower() not in retrato.lower()


@pytest.mark.navegador
def test_ia_aponta_o_botao_de_envio_e_nada_e_gravado(
    chromium: None, disparado: str, owner_engine: Engine, falsa: Falsa, ia_falsa: IAFalsa
) -> None:
    falsa.modos = {"sem_termo": True}
    ia_falsa.procurar = "PRÓXIMO"
    assert preparar(owner_engine, falsa) == "revisao_manual"
    exe = execucao(owner_engine, "preparar")
    provavel = exe["diagnostico"]["elemento_provavel"]
    assert provavel["nome"] == "PRÓXIMO" and provavel["alerta_envio"] is True
    assert len(ia_falsa.pedidos) == 1 and falsa.criados == []


@pytest.mark.navegador
@pytest.mark.parametrize("recusa", [{"sem_cep": True}, {"outro_termo": True}])
def test_recusa_ou_termo_nao_chama_a_ia(
    chromium: None,
    disparado: str,
    owner_engine: Engine,
    falsa: Falsa,
    ia_falsa: IAFalsa,
    recusa: dict[str, Any],
) -> None:
    falsa.modos = recusa
    assert preparar(owner_engine, falsa) == "revisao_manual"
    assert ia_falsa.pedidos == []


# --- enviar e anexar ---


@pytest.fixture
def aprovado(
    chromium: None, disparado: str, owner_engine: Engine, falsa: Falsa, equipe: dict[str, Pessoa]
) -> str:
    assert preparar(owner_engine, falsa) == "previa_pronta"
    aprovar(owner_engine, equipe["gestor"], disparado)
    falsa.operacoes.clear()
    return disparado


@pytest.mark.navegador
def test_duas_aprovacoes_geram_um_unico_cadastro(
    batidas: list[str],
    aprovado: str,
    owner_engine: Engine,
    falsa: Falsa,
    equipe: dict[str, Pessoa],
) -> None:
    preparo = execucao(owner_engine, "preparar")
    # R16: uma batida por passo, no preparo e no envio
    assert batidas == ["youse"] * len(preparo["tempos"][0]["passos"]) and len(batidas) > 3
    aprovar(owner_engine, equipe["gestor"], aprovado, esperado=409)
    batidas.clear()
    assert enviar(owner_engine, falsa) == "enviado"
    assert set(batidas) == {"youse"} and len(batidas) > 3
    assert enviar(owner_engine, falsa) is None
    aprovar(owner_engine, equipe["gestor"], aprovado, esperado=409)
    (criado,) = falsa.criados
    assert criado["documentNumber"] and criado["stateTaxId"] == "ISENTO"
    assert criado["responsible"]["phone1"] == "55 2733330000"
    assert criado["basic"]["relationships"] == []
    assert sorted(falsa.arquivos) == [
        "cartao_cnpj_1.pdf", "comprovante_susep_1.pdf", "contrato_social_1.pdf",
    ]  # fmt: skip
    exe = execucao(owner_engine, "finalizar")
    assert exe["provedor_rascunho_id"] == exe["protocolo_seguradora"] == CRIADA
    assert sorted(exe["documentos_enviados"]) == sorted(falsa.arquivos)
    assert status(owner_engine) == "enviado"
    assert not pasta_anexos(preparo["id"]).exists()


@pytest.mark.navegador
def test_documento_que_falhou_so_anexa_de_novo(
    aprovado: str, owner_engine: Engine, falsa: Falsa, equipe: dict[str, Pessoa]
) -> None:
    falsa.falha_upload = "comprovante_susep"
    assert enviar(owner_engine, falsa) == "faltam_documentos"
    exe = execucao(owner_engine, "finalizar")
    assert (exe["situacao"], exe["motivo"]) == ("faltam_documentos", "upload_falhou")
    assert sorted(exe["documentos_enviados"]) == ["cartao_cnpj_1.pdf", "contrato_social_1.pdf"]
    assert status(owner_engine) == "pronto_para_envio"
    # nem uma nova aprovação cria outro cadastro
    aprovar(owner_engine, equipe["gestor"], aprovado, esperado=409)
    # a prévia já venceu e os bytes do preparo saíram: valem os do storage, se forem os mesmos
    pasta = pasta_anexos(execucao(owner_engine, "preparar")["id"])
    for arquivo in pasta.iterdir():
        arquivo.unlink()
    with owner_engine.begin() as conn:
        conn.execute(text("ALTER TABLE robo_execucoes DISABLE TRIGGER robo_previa_imutavel"))
        conn.execute(
            text(
                "UPDATE robo_execucoes SET expira_em = now() - interval '1 minute'"
                " WHERE etapa = 'preparar'"
            )
        )
        conn.execute(text("ALTER TABLE robo_execucoes ENABLE TRIGGER robo_previa_imutavel"))
    falsa.falha_upload = ""
    falsa.operacoes.clear()
    disparar(equipe["gestor"], aprovado)
    assert execucao(owner_engine, "finalizar")["id"] == exe["id"]  # a mesma execução volta
    assert robo.preparar_um(owner_engine, nunca) is None
    assert enviar(owner_engine, falsa) == "enviado"
    assert falsa.operacoes == [
        "GetDocumentTabs", "brokerDocumentUpload", "PUT comprovante_susep_1.pdf",
    ]  # fmt: skip
    assert len(falsa.criados) == 1 and status(owner_engine) == "enviado"


@pytest.mark.navegador
def test_retrato_dos_anexos_nao_leva_nome_a_ia(
    aprovado: str,
    owner_engine: Engine,
    falsa: Falsa,
    equipe: dict[str, Pessoa],
    retratos: list[str],
) -> None:
    falsa.falha_upload = "contrato_social"
    assert enviar(owner_engine, falsa) == "faltam_documentos"
    nomes = _nomes(owner_engine)
    falsa.modos = {"nomes": nomes, "sem_entrada": True}
    disparar(equipe["gestor"], aprovado)
    assert enviar(owner_engine, falsa) == "faltam_documentos"
    (retrato,) = retratos
    assert "Enviar Documentos" in retrato
    for nome in nomes:
        assert nome.lower() not in retrato.lower()
    # sócios já expurgados: não há o que filtrar, então nenhum texto da página entra
    sql(owner_engine, "DELETE FROM pedido_socios")
    disparar(equipe["gestor"], aprovado)
    assert enviar(owner_engine, falsa) == "faltam_documentos"
    assert "<button" in retratos[1] and "Enviar Documentos" not in retratos[1]
    assert "Inventada" not in retratos[1]


@pytest.mark.navegador
def test_nova_tentativa_sem_login_continua_faltando_documento(
    aprovado: str, owner_engine: Engine, falsa: Falsa, equipe: dict[str, Pessoa]
) -> None:
    falsa.falha_upload = "contrato_social"
    assert enviar(owner_engine, falsa) == "faltam_documentos"
    falsa.logada = False
    disparar(equipe["gestor"], aprovado)
    assert enviar(owner_engine, falsa) == "faltam_documentos"
    assert execucao(owner_engine, "finalizar")["motivo"] == "sem_login"
    # o arquivo chegou por fora, sem o robô confirmar: gente confere, nada é reenviado
    falsa.logada, falsa.falha_upload = True, ""
    falsa.arquivos |= {"contrato_social_a.pdf": b"x", "contrato_social_b.pdf": b"y"}
    disparar(equipe["gestor"], aprovado)
    assert enviar(owner_engine, falsa) == "faltam_documentos"
    assert execucao(owner_engine, "finalizar")["motivo"] == "documento_parcial"
    # "não enviado" não é mais uma saída; concluir à mão é
    cliente = interno(equipe["gestor"])
    url = f"/cadastros/pares/{aprovado}/reconciliar"
    recusa = cliente.post(url, json={"para": "pronto_para_envio", "observacao": "Conferido"})
    assert recusa.status_code in (409, 422), recusa.text
    ok = cliente.post(
        url, json={"para": "enviado", "observacao": "Conferido", "protocolo_seguradora": CRIADA}
    )
    assert ok.status_code == 200, ok.text
    assert status(owner_engine) == "enviado" and len(falsa.criados) == 1


@pytest.mark.navegador
@pytest.mark.parametrize(
    ("resposta", "situacao", "motivo", "consta"),
    [
        ("recusa", "envio_indeterminado", "envio_recusado", False),
        ("muda", "envio_indeterminado", "envio_sem_confirmacao", False),
        ("muda_fora_da_lista", "envio_indeterminado", "envio_sem_confirmacao", True),
        # achou o CNPJ na última página da lista e seguiu para os documentos
        ("muda_e_cria", "enviado", None, True),
    ],
)
def test_resposta_incerta_consulta_a_lista_e_nunca_reenvia(
    aprovado: str,
    owner_engine: Engine,
    falsa: Falsa,
    monkeypatch: pytest.MonkeyPatch,
    resposta: str,
    situacao: str,
    motivo: str | None,
    consta: bool,
    batidas: list[str],
) -> None:
    monkeypatch.setattr(robo, "ESPERA_ENVIO_MS", 1_000)
    falsa.criar, falsa.modos["paginas"] = resposta, 3
    assert enviar(owner_engine, falsa) == situacao
    exe = execucao(owner_engine, "finalizar")
    assert (exe["situacao"], exe["motivo"]) == (situacao, motivo)
    assert falsa.operacoes.count("queryBrokers") == 3 and len(falsa.criados) == 1
    depois = falsa.operacoes[falsa.operacoes.index("createBrokerEmployee") :]
    assert depois.count("queryCnpjValidator") == 1
    assert [b["achado"] for b in exe["reconciliacao_busca"]] == [consta]
    assert status(owner_engine) == situacao
    # a busca na carteira ainda é o trecho entre o clique e a confirmação: não bate o ponto
    assert set(batidas) == {"youse"}
    assert enviar(owner_engine, falsa) is None and len(falsa.criados) == 1


@pytest.mark.navegador
def test_sessao_que_cai_depois_do_cadastro_sair_nunca_reenvia(
    aprovado: str, owner_engine: Engine, falsa: Falsa
) -> None:
    falsa.modos["cai_no_envio"] = True
    assert enviar(owner_engine, falsa) == "envio_indeterminado"
    exe = execucao(owner_engine, "finalizar")
    assert (exe["situacao"], exe["motivo"]) == ("envio_indeterminado", "envio_sem_confirmacao")
    assert status(owner_engine) == "envio_indeterminado"
    assert enviar(owner_engine, falsa) is None
    assert len(falsa.criados) == 1 and falsa.operacoes.count("createBrokerEmployee") == 1


@pytest.mark.navegador
def test_envio_diferente_da_previa_nao_sai(
    aprovado: str, owner_engine: Engine, falsa: Falsa, caplog: pytest.LogCaptureFixture
) -> None:
    falsa.modos["adultera"] = True
    assert enviar(owner_engine, falsa) == "abortada"
    exe = execucao(owner_engine, "finalizar")
    assert (exe["motivo"], exe["intencao_clique_em"]) == ("valor_divergente", None)
    assert falsa.criados == [] and "outro@exemplo.com" not in caplog.text
    assert status(owner_engine) == "pronto_para_envio"


@pytest.mark.navegador
def test_fora_do_simples_com_o_defeito_do_site_nao_sai(
    chromium: None, disparado: str, owner_engine: Engine, falsa: Falsa, equipe: dict[str, Pessoa]
) -> None:
    """O site manda "optante" para quem respondeu "não": o robô prefere não enviar."""
    mudar_pedido(owner_engine, simples=False)
    falsa.modos["simples_errado"] = True
    assert preparar(owner_engine, falsa) == "previa_pronta"
    aprovar(owner_engine, equipe["gestor"], disparado)
    assert enviar(owner_engine, falsa) == "abortada"
    assert execucao(owner_engine, "finalizar")["motivo"] == "valor_divergente"
    assert falsa.criados == []


@pytest.mark.navegador
def test_pagina_mudou_depois_da_aprovacao_nao_sai(
    aprovado: str, owner_engine: Engine, falsa: Falsa
) -> None:
    falsa.cnpj = {
        "data": {"name": "OUTRO NOME", "documentNumber": "", "regulatoryCode": "202012345"}
    }
    assert enviar(owner_engine, falsa) == "abortada"
    assert execucao(owner_engine, "finalizar")["motivo"] == "hash_divergente"
    assert falsa.criados == []


def _stub_previa(valores: robo.Valores, _snap: dict[str, Any]) -> robo.Previa:
    return [
        {"etapa": c.etapa, "campo": c.campo, "valor": valores[c.campo]}
        for c in robo.CAMPOS
        if valores.get(c.campo) is not None
    ]


def _cair_depois_de_criar(owner_engine: Engine, gestor: Pessoa, par_id: str) -> None:
    """O serviço cai entre criar e anexar."""
    assert robo.preparar_um(owner_engine, _stub_previa) == "previa_pronta"
    aprovar(owner_engine, gestor, par_id)
    dono = uuid.uuid4()
    final = fin.reivindicar(owner_engine, dono, 1, seguradora="youse")
    assert final is not None
    fin.registrar_intencao(owner_engine, final, dono, final.aprovada_hash)
    sql(
        owner_engine,
        "UPDATE robo_execucoes SET trava_ate = now() - interval '1 second',"
        " provedor_rascunho_id = :c WHERE id = :id",
        c=CRIADA,
        id=final.id,
    )
    assert fin.reivindicar(owner_engine, uuid.uuid4(), seguradora="youse") is None


def test_queda_depois_de_criar_vira_faltam_documentos(
    disparado: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    """O recuperador não chama de envio incerto."""
    _cair_depois_de_criar(owner_engine, equipe["gestor"], disparado)
    assert execucao(owner_engine, "finalizar")["situacao"] == "faltam_documentos"
    assert status(owner_engine) == "pronto_para_envio"
    (item,) = interno(equipe["gestor"]).get("/robos/youse/fila").json()
    assert (item["etapa"], item["motivo"]) == (
        "esperando",
        "faltam_documentos",
    )
    assert item["situacao"] == "bloqueado"


def test_faltam_documentos_prende_o_status_ate_anexar_ou_reconciliar(
    disparado: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    _cair_depois_de_criar(owner_engine, equipe["gestor"], disparado)
    cliente = interno(equipe["gestor"])

    def mudar(para: str) -> int:
        corpo = {"para": para, "observacao": "Teste"}
        return cliente.post(f"/cadastros/pares/{disparado}/status", json=corpo).status_code

    assert [mudar("em_analise"), mudar("cancelado")] == [409, 409]
    # o disparo em lote aceita o caso: a mesma execução volta para só anexar
    exe = execucao(owner_engine, "finalizar")
    lote = cliente.post("/robos/youse/disparar", json={"par_ids": [disparado]})
    assert lote.json() == {"disparados": 1, "ignorados": []}, lote.text
    de_novo = execucao(owner_engine, "finalizar")
    assert (de_novo["id"], de_novo["situacao"]) == (exe["id"], "pendente")
    assert mudar("em_analise") == 409  # nem durante a nova tentativa
    assert status(owner_engine) == "pronto_para_envio"


def test_par_movido_durante_o_envio_continua_visivel_e_reconcilia(
    disparado: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    _cair_depois_de_criar(owner_engine, equipe["gestor"], disparado)
    # a equipe moveu o par antes de o id da corretora ser gravado
    sql(owner_engine, "UPDATE pedido_seguradoras SET status = 'em_analise'")
    cliente = interno(equipe["gestor"])
    (item,) = cliente.get("/robos/youse/fila").json()
    assert (item["etapa"], item["situacao"], item["motivo"], item["faltas"]) == (
        "esperando",
        "bloqueado",
        "faltam_documentos",
        [],
    )
    url = f"/cadastros/pares/{disparado}/reconciliar"
    recusa = cliente.post(url, json={"para": "pronto_para_envio", "observacao": "Conferido"})
    assert recusa.status_code in (409, 422), recusa.text
    ok = cliente.post(
        url, json={"para": "enviado", "observacao": "Conferido", "protocolo_seguradora": CRIADA}
    )
    assert ok.status_code == 200, ok.text
    assert status(owner_engine) == "enviado"


def test_descida_com_nova_tentativa_na_fila_deixa_o_par_para_conferir(
    disparado: str,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _cair_depois_de_criar(owner_engine, equipe["gestor"], disparado)
    disparar(equipe["gestor"], disparado)
    monkeypatch.setenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", "1")
    try:
        desce = _alembic("downgrade", "0063")
        assert desce.returncode == 0, desce.stderr
        assert execucao(owner_engine, "finalizar")["situacao"] == "envio_indeterminado"
        assert status(owner_engine) == "envio_indeterminado"
    finally:
        sobe = _alembic("upgrade", "head")
        assert sobe.returncode == 0, sobe.stderr


@pytest.mark.parametrize("mudanca", ["tipos_trocados", "contrato_a_mais"])
def test_anexos_do_storage_precisam_ser_a_lista_aprovada(
    disparado: str, owner_engine: Engine, equipe: dict[str, Pessoa], mudanca: str
) -> None:
    """Os mesmos bytes em outro documento, ou repetidos, não são o que o gestor aprovou."""
    assert robo.preparar_um(owner_engine, _stub_previa) == "previa_pronta"
    aprovar(owner_engine, equipe["gestor"], disparado)
    preparo = execucao(owner_engine, "preparar")
    for arquivo in pasta_anexos(preparo["id"]).iterdir():
        arquivo.unlink()
    final = fin.reivindicar(owner_engine, uuid.uuid4(), 60, seguradora="youse")
    assert final is not None
    pedido = sql(owner_engine, "SELECT id FROM pedidos_cadastro").scalar_one()
    todos = robo._anexos_aprovados(owner_engine, final, pedido, preparo["previa"])
    assert len(todos) == 3
    if mudanca == "tipos_trocados":
        sql(
            owner_engine,
            "UPDATE pedido_documentos SET tipo = CASE tipo WHEN 'cartao_cnpj'"
            " THEN 'comprovante_susep' ELSE 'cartao_cnpj' END"
            " WHERE tipo IN ('cartao_cnpj', 'comprovante_susep')",
        )
    else:
        documento(owner_engine, "contrato_social", todos[0].dados)
    with pytest.raises(base.Parada) as parada:
        robo._anexos_aprovados(owner_engine, final, pedido, preparo["previa"])
    assert parada.value.motivo == "documento_alterado"


def test_so_o_gestor_aprova_o_envio(
    disparado: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    assert robo.preparar_um(owner_engine, _stub_previa) == "previa_pronta"
    aprovar(owner_engine, equipe["administrativo"], disparado, esperado=403)
    assert robo.enviar_um(owner_engine, nunca_envia) is None


def test_canario_em_falha_barra_o_envio_e_os_anexos(
    disparado: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    assert robo.preparar_um(owner_engine, _stub_previa) == "previa_pronta"
    aprovar(owner_engine, equipe["gestor"], disparado)
    canario_vermelho(owner_engine)
    assert robo.enviar_um(owner_engine, nunca_envia) == "abortada"
    exe = execucao(owner_engine, "finalizar")
    assert (exe["motivo"], exe["intencao_clique_em"]) == ("canario_falhou", None)


def test_canario_em_falha_barra_a_nova_tentativa_de_anexar(
    disparado: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    _cair_depois_de_criar(owner_engine, equipe["gestor"], disparado)
    disparar(equipe["gestor"], disparado)
    canario_vermelho(owner_engine)
    assert robo.enviar_um(owner_engine, nunca_envia) == "faltam_documentos"
    assert execucao(owner_engine, "finalizar")["motivo"] == "canario_falhou"


def test_pausa_no_meio_da_nova_tentativa_de_anexar_volta_a_fila(
    disparado: str, equipe: dict[str, Pessoa], owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _cair_depois_de_criar(owner_engine, equipe["gestor"], disparado)
    disparar(equipe["gestor"], disparado)
    reivindicar = fin.reivindicar

    def pausar_depois(*args: Any, **kwargs: Any) -> Any:
        item = reivindicar(*args, **kwargs)
        sql(owner_engine, "UPDATE seguradora_config SET robo_pausado_motivo = 'teste'")
        return item

    monkeypatch.setattr(fin, "reivindicar", pausar_depois)
    assert robo.enviar_um(owner_engine, nunca_envia) == "pendente"
    exe = execucao(owner_engine, "finalizar")
    assert (exe["situacao"], exe["motivo"]) == ("pendente", None)
    assert exe["intencao_clique_em"] is not None and exe["provedor_rascunho_id"] is not None


def test_envio_desligado_nao_anexa_nem_cria(
    disparado: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    assert robo.preparar_um(owner_engine, _stub_previa) == "previa_pronta"
    aprovar(owner_engine, equipe["gestor"], disparado)
    sql(owner_engine, "UPDATE seguradora_config SET envio_real_ativo = false")
    assert robo.enviar_um(owner_engine, nunca_envia) == "abortada"
    assert execucao(owner_engine, "finalizar")["motivo"] == "envio_real_desligado"


# --- rede e canário ---


class _Pedido:
    def __init__(
        self,
        corpo: str | None,
        metodo: str = "POST",
        tipo: str = "application/json",
        url: str = "https://partner-gw-api.youse.com.br/v1/portal/graphql",
    ):
        self.method, self.post_data, self.headers = metodo, corpo, {"content-type": tipo}
        self.url = url


@pytest.mark.parametrize(
    ("pedido", "classe"),
    [
        (_Pedido(None, "GET"), None),
        (_Pedido("x", "PUT"), "arquivo"),
        (_Pedido("x", tipo="multipart/form-data; boundary=a"), "arquivo"),
        (_Pedido('{"query": "query a { b }"}'), "consulta"),
        (_Pedido('{"operationName": "a", "extensions": {}}'), "mutation"),  # consulta guardada
        (_Pedido('[{"query": "query a { b }"}, {"query": "mutation c { d }"}]'), "mutation"),
        (_Pedido('{"query": "mutation x($a: I) { indicateBroker(input: $a) { id } }"}'),
         "indicateBroker"),
        (_Pedido('{"query": "mutation x($a: I) { indicateBroker(input: $a) { id } y(z: 1) }"}'),
         "mutation"),
        (_Pedido("grant_type=refresh_token", tipo="application/x-www-form-urlencoded"), "outro"),
        (_Pedido('{"query": "mutation @live { d }"}'), "mutation"),
        (_Pedido('{"query": "mutation # nota\\n { d }"}'), "mutation"),
        (_Pedido('{"query": "# query\\nmutation,x@a(b: 1) { d }"}'), "mutation"),
        (_Pedido('{"query": "query a { b } mutation @x { d }"}'), "mutation"),
        (_Pedido('{"query": "subscription { d }"}'), "mutation"),
        (_Pedido('{"query": "rascunho", "email": "x"}'), "mutation"),  # REST, não GraphQL
        (_Pedido('[{"query": "query a { b }"}, {"email": "x"}]'), "mutation"),
        (_Pedido('{"query": "# mutation\\n{ b(c: \\"} mutation\\") }"}'), "consulta"),
        (_Pedido('{"query": "query a($b: I = {c: 1}) @d { ...F } fragment F on G { h }"}'),
         "consulta"),
    ],
)  # fmt: skip
def test_classe_de_cada_requisicao(pedido: Any, classe: str | None) -> None:
    assert robo.operacao(pedido) == classe


FORM = "application/x-www-form-urlencoded"
SESSAO = "https://parcerias.youse.com.br/oauth/token"


@pytest.mark.parametrize(
    ("pedido", "sai"),
    [
        (_Pedido("grant_type=refresh_token&refresh_token=x", tipo=FORM, url=SESSAO), True),
        (_Pedido('{"grant_type": "refresh_token", "refresh_token": "x"}', url=SESSAO), True),
        (_Pedido("", url="https://parcerias.youse.com.br/api/session/refresh"), True),
        (_Pedido("grant_type=refresh_token&email=x", tipo=FORM, url=SESSAO), False),
        (_Pedido("grant_type=password&client_id=y", tipo=FORM, url=SESSAO), False),
        (_Pedido('{"grant_type": "refresh_token", "scope": {"email": "x"}}', url=SESSAO), False),
        (_Pedido("grant_type=refresh_token", tipo=FORM, url=SESSAO + "?email=x"), False),
        (_Pedido("grant_type=refresh_token", tipo=FORM, url="https://exemplo.com/token"), False),
        (_Pedido('{"email": "x"}', url="https://parcerias.youse.com.br/v1/rascunho"), False),
        (_Pedido("", url="https://parcerias.youse.com.br/v1/rascunho"), False),
        (_Pedido("x", "PUT", url=SESSAO), False),
        (_Pedido("x", "PATCH", url=SESSAO), False),
    ],
)  # fmt: skip
def test_no_preparo_so_sai_a_renovacao_da_sessao(pedido: Any, sai: bool) -> None:
    assert robo._leitura_liberada(pedido, robo.operacao(pedido), "production") is sai


COGNITO = "https://cognito-idp.sa-east-1.amazonaws.com/"
ALVO = "AWSCognitoIdentityProviderService.InitiateAuth"
RENOVA: dict[str, Any] = {
    "ClientId": "cliente-ficticio",
    "AuthFlow": "REFRESH_TOKEN_AUTH",
    "AuthParameters": {"REFRESH_TOKEN": "token-ficticio", "DEVICE_KEY": "aparelho-ficticio"},
}
SO_TOKEN = {"REFRESH_TOKEN": "token-ficticio"}


def _cognito(
    corpo: Any = RENOVA, url: str = COGNITO, alvo: str | None = ALVO, metodo: str = "POST"
) -> _Pedido:
    texto = corpo if isinstance(corpo, str) else json.dumps(corpo)
    pedido = _Pedido(texto, metodo, "application/x-amz-json-1.1", url)
    if alvo is not None:
        pedido.headers["x-amz-target"] = alvo
    return pedido


class _Rota:
    def __init__(self, pedido: _Pedido) -> None:
        self.request = pedido
        self.saiu: bool | None = None

    def continue_(self) -> None:
        self.saiu = True

    def abort(self) -> None:
        self.saiu = False


@pytest.mark.parametrize("guarda", ["leitura", "envio", "anexando"])
@pytest.mark.parametrize(
    ("pedido", "sai"),
    [
        (_cognito(), True),
        (_cognito(RENOVA | {"AuthParameters": SO_TOKEN}), True),
        # o portal manda null quando o aparelho não está registrado
        (_cognito(RENOVA | {"AuthParameters": SO_TOKEN | {"DEVICE_KEY": None}}), True),
        (_cognito(RENOVA | {"AuthParameters": {"REFRESH_TOKEN": None}}), False),
        # endereço
        (_cognito(url=COGNITO.replace("https", "http")), False),
        (_cognito(url=COGNITO.replace("sa-east-1", "us-east-1")), False),
        (_cognito(url="https://amazonaws.com/"), False),
        (_cognito(url="https://x.cognito-idp.sa-east-1.amazonaws.com/"), False),
        (_cognito(url="https://cognito-idp.sa-east-1.amazonaws.com.exemplo.com/"), False),
        (_cognito(url="https://cognito-idp.sa-east-1.amazonaws.com:8443/"), False),
        (_cognito(url="https://a:b@cognito-idp.sa-east-1.amazonaws.com/"), False),
        (_cognito(url=COGNITO + "token"), False),
        (_cognito(url=COGNITO + "?a=b"), False),
        # alvo
        (_cognito(alvo=None), False),
        (_cognito(alvo=ALVO.replace("InitiateAuth", "SignUp")), False),
        (_cognito(alvo=ALVO.replace("InitiateAuth", "AdminInitiateAuth")), False),
        (_cognito(alvo=ALVO.replace("InitiateAuth", "RespondToAuthChallenge")), False),
        # corpo
        (_cognito(RENOVA | {"AuthFlow": "USER_PASSWORD_AUTH"}), False),
        (_cognito(RENOVA | {"AuthFlow": "USER_SRP_AUTH"}), False),
        (_cognito(RENOVA | {"AuthFlow": ["REFRESH_TOKEN_AUTH"]}), False),
        (_cognito(RENOVA | {"ClientMetadata": {"a": "b"}}), False),
        (_cognito(RENOVA | {"ClientId": {"a": "b"}}), False),
        (_cognito(RENOVA | {"AuthParameters": SO_TOKEN | {"USERNAME": "x"}}), False),
        (_cognito(RENOVA | {"AuthParameters": SO_TOKEN | {"PASSWORD": "x"}}), False),
        (_cognito(RENOVA | {"AuthParameters": SO_TOKEN | {"DEVICE_KEY": {"a": "b"}}}), False),
        (_cognito(RENOVA | {"AuthParameters": {}}), False),
        (_cognito(RENOVA | {"AuthParameters": "x"}), False),
        (_cognito({k: v for k, v in RENOVA.items() if k != "ClientId"}), False),
        (_cognito([RENOVA]), False),
        (_cognito('{"AuthFlow": "USER_PASSWORD_AUTH", ' + json.dumps(RENOVA)[1:]), False),
        (_cognito("AuthFlow=REFRESH_TOKEN_AUTH"), False),
        (_cognito(""), False),
        (_cognito('{"query": "mutation x { d }"}'), False),
        (_cognito(metodo="DELETE"), False),
    ],
)  # fmt: skip
def test_guardas_liberam_so_a_renovacao_no_cognito(
    pedido: Any, sai: bool, guarda: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    nunca: Any = None  # nenhum passo do envio pode ser chamado
    rota: Any = _Rota(pedido)
    if guarda == "leitura":
        robo._guarda_de_leitura("production")(rota)
    else:
        envio = robo.Envio(armado=True, anexando=guarda == "anexando")
        robo._guarda_de_envio(envio, nunca, "production")(rota)
    assert rota.saiu is sai
    assert "ficticio" not in caplog.text


def test_fora_de_producao_o_cognito_nao_sai() -> None:
    pedido: Any = _cognito()
    assert not robo._leitura_liberada(pedido, robo.operacao(pedido), "test")


@pytest.mark.navegador
@pytest.mark.parametrize(
    ("pagina", "motivo"),
    [(LOGIN_NA_RAIZ, "sem_login"), ("<body>Outra tela</body>", "formulario_mudou")],
)
def test_sessao_vencida_nao_e_formulario_mudado(
    chromium: None, falsa: Falsa, pagina: str, motivo: str
) -> None:
    falsa.modos["so_isto"] = pagina
    with pytest.raises(base.Parada) as parada:
        robo.verificar_no_navegador(url_da(falsa), "test", aba_local)()
    assert parada.value.motivo == motivo


@pytest.mark.navegador
def test_canario_nao_digita_nem_clica(
    chromium: None, par: str, owner_engine: Engine, falsa: Falsa
) -> None:
    def ok() -> bool:
        return bool(
            sql(
                owner_engine,
                "SELECT robo_canario_ok(tenant_id, 'youse') FROM seguradora_config"
                " WHERE seguradora = 'youse'",
            ).scalar_one()
        )

    verificar: Callable[[], list[str]] = robo.verificar_no_navegador(
        url_da(falsa), "test", aba_local
    )
    assert robo.verificar_canario(owner_engine, verificar) and ok()
    assert falsa.operacoes == []
    # sem login não é defeito da página: não registra falha, que cancelaria a fila
    falsa.logada = False
    with pytest.raises(base.Parada):
        robo.verificar_canario(owner_engine, verificar)
    assert ok()
    assert not robo.verificar_canario(owner_engine, lambda: ["continuar"]) and not ok()


@pytest.mark.parametrize("consulta", ["procurar", "_atividades"])
def test_timeout_da_consulta_reconfere_login(
    chromium: None, falsa: Falsa, consulta: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    falsa.modos["so_isto"] = LOGIN_NA_RAIZ
    monkeypatch.setattr(robo, "ESPERA_PAGINA_MS", 1200)
    with aba_local() as pagina, pytest.raises(base.Parada, match="sem_login"):
        getattr(robo, consulta)(pagina, url_da(falsa), "ficticio")


def test_cai_no_preenchimento_sem_login_nem_print(
    chromium: None, falsa: Falsa, monkeypatch: pytest.MonkeyPatch
) -> None:
    prints: list[str] = []
    falsa.modos["expira_depois_do_cnpj"] = True
    monkeypatch.setattr(robo, "ESPERA_CAMPO_MS", 1200)
    monkeypatch.setattr(historico, "fotografar_final", lambda _page: prints.append("final"))
    monkeypatch.setattr(base, "_print_da_falha", lambda _page: prints.append("falha"))
    comecar = robo.preencher_no_navegador(url_da(falsa), "test", aba_local)
    with pytest.raises(base.Parada, match="sem_login"):
        comecar({"cnpj": "11122233000181"}, {})
    assert not prints
    assert falsa.operacoes == ["queryCnpjValidator"]


def test_cada_rodada_de_envio_leva_o_motivo_da_propria_execucao(
    disparado: str,
    portal: TestClient,
    tenant: uuid.UUID,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#333: dois workers do robô; o segundo roda no meio do envio do primeiro."""
    monkeypatch.setattr("app.robos.mapfre.fotografar_html", lambda _: b"\x89PNG\r\n\x1a\nficticio")
    sql(owner_engine, "DELETE FROM robo_rodadas")
    primeiro = sql(owner_engine, "SELECT id FROM pedidos_cadastro").scalar_one()
    pares = criar_par(portal, owner_engine, tenant, cnpj="11444777000161", **NAO)
    assert pares["youse"]  # dois pares Youse agora; o dicionário guarda um deles
    mudar_pedido(owner_engine, **EXTRA)
    sql(owner_engine, "UPDATE pedido_dados_bancarios SET agencia_digito = '9'")
    segundo, par_2 = sql(
        owner_engine,
        "SELECT pedido_id, id FROM pedido_seguradoras WHERE pedido_id <> :p",
        p=primeiro,
    ).one()
    for tipo in robo.DOCUMENTOS:
        documento(owner_engine, tipo, f"%PDF-1.4 {tipo} ficticio 2\n%%EOF".encode(), segundo)
    disparar(equipe["gestor"], str(par_2))
    for _ in range(2):
        assert robo.preparar_um(owner_engine, _stub_previa) == "previa_pronta"
    for par_id in (disparado, str(par_2)):
        aprovar(owner_engine, equipe["gestor"], par_id)

    def parar(motivo: str, antes: Callable[[], object] = lambda: None) -> Any:
        def para(_envio: robo.Envio) -> robo.Enviar:
            def enviar_falso(*_args: Any) -> str:
                antes()
                raise base.Parada("abortada", motivo)

            return enviar_falso

        return para

    def outro_worker() -> None:
        assert robo.enviar_um(owner_engine, parar("documento_parcial")) == "abortada"

    primeira = parar("formulario_mudou", outro_worker)
    assert robo.enviar_um(owner_engine, primeira) == "abortada"

    gravados = sql(
        owner_engine,
        "SELECT p.pedido_id::text, e.motivo FROM robo_execucoes e JOIN pedido_seguradoras p"
        " ON p.id = e.par_id WHERE e.etapa = 'finalizar'",
    ).all()
    historicos = sql(
        owner_engine,
        "SELECT detalhe->>'pedido_id', motivo FROM robo_rodadas WHERE resumo LIKE 'envio:%'",
    ).all()
    assert sorted(map(tuple, historicos)) == sorted(map(tuple, gravados))
    assert {m for _, m in historicos} == {"formulario_mudou", "documento_parcial"}
    sql(owner_engine, "DELETE FROM robo_rodadas")


# --- trava do Chrome 9224 (spec 059, regra 7) ---


class Laco:
    """O laço do serviço sem navegador: cada uso anota se a trava estava com o robô."""

    def __init__(self) -> None:
        self.usos: list[tuple[str, bool]] = []

    def usar(self, nome: str) -> None:
        try:
            with listas.trava_chrome(espera=0):
                self.usos.append((nome, False))
        except listas.FalhaLista:
            self.usos.append((nome, True))

    def rodar(self) -> int:
        return robo.main(["--uma-vez"])


@pytest.fixture
def laco(owner_engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Laco:
    laco = Laco()
    monkeypatch.setattr(listas, "_TRAVA_CHROME", tmp_path / "chrome.trava")
    monkeypatch.setattr(robo, "abrir_engine", lambda _url: owner_engine)
    monkeypatch.setattr("app.robos.canario.dia_util", lambda _dia: True)
    monkeypatch.setattr(robo, "limpar_anexos", lambda: None)
    monkeypatch.setattr(robo, "limpar_prints", lambda: None)
    monkeypatch.setattr(base, "limpar_falhas", lambda _pasta: None)

    def preencher(valores: robo.Valores, snap: dict[str, Any]) -> robo.Previa:
        laco.usar("preparo")
        return _stub_previa(valores, snap)

    def para(_envio: robo.Envio) -> robo.Enviar:
        def enviar_falso(*args: Any) -> str:
            laco.usar("envio")
            args[3].criado(CRIADA)
            return CRIADA

        return enviar_falso

    def verificar() -> list[str]:
        laco.usar("canario")
        return []

    monkeypatch.setattr(robo, "preencher_no_navegador", lambda *_args: preencher)
    monkeypatch.setattr(robo, "enviar_no_navegador", lambda *_args: para)
    monkeypatch.setattr(robo, "verificar_no_navegador", lambda *_args: verificar)
    monkeypatch.setattr(time, "sleep", lambda _segundos: None)
    return laco


def _contar(owner_engine: Engine, tabela: str) -> int:
    return int(sql(owner_engine, f"SELECT count(*) FROM {tabela}").scalar_one())


def _rodar_voltas(monkeypatch: pytest.MonkeyPatch, voltas: list[tuple[int, bool]]) -> None:
    """Uma volta do laço por item: (minuto em que roda, trava presa por outro comando)."""

    class Fim(BaseException):
        pass

    agora = [0.0]
    presa: list[Any] = []
    fila = list(voltas)

    def proxima() -> None:
        if presa:
            presa.pop().__exit__(None, None, None)
        if not fila:
            raise Fim
        minuto, ocupada = fila.pop(0)
        agora[0] = minuto * 60.0
        if ocupada:
            presa.append(listas.trava_chrome(espera=0))
            presa[0].__enter__()

    monkeypatch.setattr(time, "monotonic", lambda: agora[0])
    monkeypatch.setattr(time, "sleep", lambda _segundos: proxima())
    proxima()
    with pytest.raises(Fim):
        robo.main([])


@pytest.fixture
def avisados(limpa_auth: None, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    tenant_id = criar_inquilino(owner_engine, "Time Fictício")
    sql(
        owner_engine,
        "INSERT INTO seguradora_config (tenant_id, seguradora, requisitos)"
        " VALUES (:t, 'youse', '{}')",
        t=tenant_id,
    )
    enviados: list[str] = []

    def enviar_falso(texto: str, _cliente: Any = None) -> bool:
        enviados.append(texto)
        return True

    monkeypatch.setattr(avisos, "configuracao", lambda: ("token-ficticio", "1"))
    monkeypatch.setattr(avisos, "enviar", enviar_falso)
    return enviados


def test_chrome_preso_ha_mais_de_90_minutos_avisa_uma_vez_no_dia(
    laco: Laco, avisados: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _rodar_voltas(monkeypatch, [(0, True), (90, True)])
    assert avisados == []
    _rodar_voltas(monkeypatch, [(0, True), (91, True), (200, True)])
    [texto] = avisados
    assert "Robô Youse" in texto and "há mais de 90 minutos" in texto


def test_chrome_preso_conta_o_dia_desde_a_meia_noite(
    laco: Laco, avisados: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    desdes: list[datetime] = []
    original = avisos.avisar

    def espiar(*args: Any, **kwargs: Any) -> bool:
        desdes.append(kwargs["desde"])
        return original(*args, **kwargs)

    monkeypatch.setattr(avisos, "avisar", espiar)
    _rodar_voltas(monkeypatch, [(0, True), (91, True), (200, True)])
    meia_noite = datetime.now(avisos.FUSO).replace(hour=0, minute=0, second=0, microsecond=0)
    assert desdes and all(d == meia_noite for d in desdes)


def test_envio_falho_so_tenta_de_novo_depois_de_15_minutos(
    laco: Laco, avisados: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    tentativas: list[str] = []

    def falhar(texto: str, _cliente: Any = None) -> bool:
        tentativas.append(texto)
        return False

    monkeypatch.setattr(avisos, "enviar", falhar)
    _rodar_voltas(monkeypatch, [(0, True), (91, True), (92, True), (100, True), (106, True)])
    assert len(tentativas) == 2


def test_chrome_preso_so_avisa_tenant_com_youse(
    laco: Laco, avisados: list[str], owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    sem_youse = criar_inquilino(owner_engine, "Sem Youse")
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO seguradora_config (tenant_id, seguradora) VALUES (:t, 'excelsior')"
                " ON CONFLICT DO NOTHING"
            ),
            {"t": sem_youse},
        )
    destinos: list[Any] = []
    original = avisos.avisar

    def espiar(engine: Engine, tenant: Any, *args: Any, **kwargs: Any) -> bool:
        destinos.append(tenant)
        return original(engine, tenant, *args, **kwargs)

    monkeypatch.setattr(avisos, "avisar", espiar)
    _rodar_voltas(monkeypatch, [(0, True), (91, True)])
    assert destinos and sem_youse not in destinos


def test_conseguir_a_trava_zera_a_contagem(
    laco: Laco, avisados: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _rodar_voltas(monkeypatch, [(0, True), (60, False), (61, True), (150, True)])
    assert avisados == []


def test_falha_ao_avisar_nao_derruba_o_robo(
    laco: Laco, avisados: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def quebrar(*_args: Any, **_kwargs: Any) -> bool:
        raise RuntimeError("banco fora")

    monkeypatch.setattr(avisos, "avisar", quebrar)
    _rodar_voltas(monkeypatch, [(0, True), (91, True), (92, False)])
    assert ("canario", True) in laco.usos  # seguiu até a volta com a trava livre


def test_so_chrome_ocupado_adia_a_volta(laco: Laco, monkeypatch: pytest.MonkeyPatch) -> None:
    def outra_falha(*_args: Any) -> str:
        raise listas.FalhaLista("registro_invalido")

    monkeypatch.setattr(robo, "preparar_um", outra_falha)
    assert laco.rodar() == 1  # vai para o `except` geral, como falha da volta


def test_chrome_ocupado_deixa_o_preparo_na_fila(
    disparado: str, owner_engine: Engine, laco: Laco
) -> None:
    antes = dict(execucao(owner_engine, "preparar"))
    tabelas = ("robo_canario_execucoes", "robo_rodadas")
    contagem = [_contar(owner_engine, t) for t in tabelas]
    with listas.trava_chrome(espera=0):
        assert laco.rodar() == 0
    assert laco.usos == []
    assert dict(execucao(owner_engine, "preparar")) == antes
    assert (antes["situacao"], antes["tentativas"], antes["motivo"]) == ("pendente", 0, None)
    # nem falha de canário, nem rodada com erro no histórico
    assert [_contar(owner_engine, t) for t in tabelas] == contagem
    # o robô segue batendo o ponto, sem erro
    assert sql(
        owner_engine,
        "SELECT resultado, ultimo_em > now() - interval '1 minute' FROM robo_batimentos"
        " WHERE robo = 'youse' AND etapa = 'ciclo'",
    ).one() == ("ok", True)

    assert laco.rodar() == 0
    assert laco.usos == [("canario", True), ("preparo", True)]
    assert execucao(owner_engine, "preparar")["situacao"] == "previa_pronta"
    with listas.trava_chrome(espera=0):  # solta no fim
        pass


def test_chrome_ocupado_nao_comeca_o_envio_nem_repete(
    disparado: str, owner_engine: Engine, equipe: dict[str, Pessoa], laco: Laco
) -> None:
    assert robo.preparar_um(owner_engine, _stub_previa) == "previa_pronta"
    aprovar(owner_engine, equipe["gestor"], disparado)
    antes = dict(execucao(owner_engine, "finalizar"))
    with listas.trava_chrome(espera=0):
        for _ in range(3):
            assert laco.rodar() == 0
    assert laco.usos == []
    assert dict(execucao(owner_engine, "finalizar")) == antes
    assert (antes["situacao"], antes["tentativas"]) == ("pendente", 0)
    assert antes["intencao_clique_em"] is None and antes["iniciado_em"] is None

    for _ in range(2):
        assert laco.rodar() == 0
    assert [uso for uso in laco.usos if uso[0] == "envio"] == [("envio", True)]


def test_canario_adiado_pela_trava_nao_gasta_retentativa(
    par: str, owner_engine: Engine, laco: Laco, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No mesmo processo: ocupado numa volta, o canário roda na seguinte."""
    trava = listas.trava_chrome(espera=0)
    trava.__enter__()
    esperas: list[float] = []

    class Fim(BaseException):
        pass

    def dormir(segundos: float) -> None:
        esperas.append(segundos)
        if len(esperas) == 2:
            raise Fim
        assert laco.usos == []
        trava.__exit__(None, None, None)

    monkeypatch.setattr(time, "sleep", dormir)
    with pytest.raises(Fim):
        robo.main([])
    assert laco.usos == [("canario", True)]
    assert esperas == [30.0, 30.0]  # só o intervalo do laço: a trava não segura o batimento


def test_volta_com_trabalho_pausa_com_a_trava_solta(
    disparado: str, laco: Laco, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A leitura dos portais tenta a trava a cada 5 s: com fila cheia, precisa de uma brecha."""
    esperas: list[float] = []

    class Fim(BaseException):
        pass

    def dormir(segundos: float) -> None:
        with listas.trava_chrome(espera=0):  # solta durante a espera
            esperas.append(segundos)
        if len(esperas) == 2:
            raise Fim

    monkeypatch.setattr(time, "sleep", dormir)
    with pytest.raises(Fim):
        robo.main([])
    assert laco.usos == [("canario", True), ("preparo", True)]
    assert esperas == [6.0, 30.0]  # pausa curta depois do trabalho; sem trabalho, o intervalo
