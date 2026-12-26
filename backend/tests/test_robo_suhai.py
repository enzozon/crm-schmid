"""Spec 027: robô Suhai (preparar -> prévia com hash -> aprovação -> enviar pela barreira de rede).

Só a página FALSA local (tests/fixtures/suhai_falsa), servida aqui em 127.0.0.1, com schema,
condicionais, upload e submitPublicForm falsos. Nunca o formulário real da Suhai, nunca captcha
resolvido. Só dados fictícios (CPF e CNPJ com DV válido, `@exemplo.com`, PDFs sintéticos,
"ASSESSORIA EXEMPLO LTDA"). Os testes com navegador levam o marcador `navegador`.
"""

import hashlib
import json
import logging
import os
import threading
import time
import uuid
from collections.abc import Iterator
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import Error as PlaywrightError
from sqlalchemy import Engine, text

from app.publico.documentos import raiz_uploads
from app.robos import excelsior as base
from app.robos import finalizar as fin
from app.robos import suhai as robo
from app.robos.catalogo import CATALOGO
from app.robos.mapfre import pasta_anexos
from app.robos.previa import UrlRecusada, caminho_print, rastreador
from tests.test_producao_db import Pessoa
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import interno
from tests.test_publico_pedido import CNPJ_B, gerar_cpf, pedido
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites
from tests.test_robo_excelsior import chromium as chromium

FALSA = Path(__file__).parent / "fixtures" / "suhai_falsa" / "index.html"
ASSESSORIA = "ASSESSORIA EXEMPLO LTDA"
EMAIL_ASSESSORIA = "assessoria@exemplo.com"
FIXOS = {
    "como_conheceu": "Assessoria",
    "assessoria_nome": ASSESSORIA,
    "assessoria_email": EMAIL_ASSESSORIA,
}
PEDIDO_EXTRA: dict[str, Any] = {
    "susep": "202012345",
    "logradouro": "Rua Ficticia",
    "numero": "100",
    "bairro": "Bairro Ficticio",
    "data_fundacao": date(2010, 3, 15),
    "nome_fantasia": None,
}
CELULAR = "27900000000"
PROTOCOLO = "1234567890"
PDF = b"%PDF-1.4 ficticio rg\n%%EOF"


def _schema(mudou: bool = False) -> dict[str, Any]:
    opcoes = {
        "como_nos_conheceu": ["Convite Suhai", "Assessoria", "LinkedIn"],
        "lista_nome_assessoria": ["OUTRA ASSESSORIA FICTICIA", ASSESSORIA],
        "estado": list(robo.UF_NOME.values()),
        "uf": sorted(robo.UF_NOME),
        "banco": ["001 - Banco Ficticio Um", "341 - Banco Ficticio Itau", "260 - Banco Roxo"],
        "retem_inss_com_outra_seguradora": ["SIM", "NÃO"],
        "copy_of_possui_cadastro_ccm": ["Sim", "Não"],
        "possui_outra_corretora_cadastrada_na_suhai": ["Sim", "Não"],
    }
    campos = [
        {
            "id": c.field_id,
            "type": c.schema,
            "required": c.obrigatorio,
            "displayState": "hidden" if c.condicional else None,
            "options": opcoes.get(c.field_id),
        }
        for c in robo.CAMPOS
    ] + [
        {"id": a, "type": "attachment", "required": obrigatorio, "displayState": None}
        for a, obrigatorio in robo.ANEXOS
    ]
    if mudou:
        campos[5]["type"] = "short_text"  # CNPJ deixou de ser documento
    return {"data": {"publicForm": {"formFields": campos}}}


VISIVEIS = {
    "lista_nome_assessoria": ("como_nos_conheceu", "Assessoria"),
    "e_mail_da_assessoria": ("como_nos_conheceu", "Assessoria"),
    "c_digo_ccm": ("copy_of_possui_cadastro_ccm", "Sim"),
    "qual_seguradora_retem_o_inss": ("retem_inss_com_outra_seguradora", "SIM"),
    "cnpj_da_seguradora_que_retem_o_inss": ("retem_inss_com_outra_seguradora", "SIM"),
    **{
        c.field_id: ("possui_outra_corretora_cadastrada_na_suhai", "Sim")
        for c in robo.CAMPOS
        if c.campo.startswith("outra_corretora_cnpj")
    },
}


class Falsa(ThreadingHTTPServer):
    chamadas: list[str]  # operação ou rota de cada requisição recebida
    condicionais: list[Any]  # currentFieldValues de cada getConditionalFields
    submetidos: list[Any]  # filledFields de cada submitPublicForm
    s3: list[tuple[str, bytes]]
    schema_mudou: bool
    upload_falha: bool
    resposta: str  # ok | erro | timeout
    lentas: int  # quantos getConditionalFields demoram `atraso` segundos
    atraso: float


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

    def do_GET(self) -> None:
        partes = urlsplit(self.path)
        if partes.path.startswith("/public/form/"):
            self.server.chamadas.append("pagina")
            dados = FALSA.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(dados)))
            self.end_headers()
            self.wfile.write(dados)
        elif partes.path == "/sw.js":
            self.server.chamadas.append("sw")
            dados = b"self.addEventListener('fetch', () => {});"
            self.send_response(200)
            self.send_header("Content-Type", "text/javascript")
            self.send_header("Content-Length", str(len(dados)))
            self.end_headers()
            self.wfile.write(dados)
        elif partes.path == "/upload_attachments/new":
            self.server.chamadas.append("upload")
            if self.server.upload_falha:
                self._json({"erro": "falhou"}, 500)
                return
            nome = parse_qs(partes.query)["objectName"][0]
            porta = self.server.server_address[1]
            self._json({"url": f"http://127.0.0.1:{porta}/s3/{uuid.uuid4()}/{nome}"})
        else:
            self.send_error(404)

    def do_PUT(self) -> None:
        tamanho = int(self.headers.get("Content-Length") or 0)
        self.server.chamadas.append("s3")
        self.server.s3.append((self.path.rsplit("/", 1)[-1], self.rfile.read(tamanho)))
        self._json({})

    def do_POST(self) -> None:
        tamanho = int(self.headers.get("Content-Length") or 0)
        corpo = json.loads(self.rfile.read(tamanho) or b"{}")
        if self.path != "/public_api":  # qualquer outro endereço: só registra
            self.server.chamadas.append(f"outro:{self.path}:{corpo.get('operationName')}")
            self._json({})
            return
        operacao = corpo.get("operationName")
        self.server.chamadas.append(str(operacao))
        variaveis = corpo.get("variables") or {}
        if operacao == "getPublicFormPublicAPI":
            self._json(_schema(self.server.schema_mudou))
        elif operacao == "getConditionalFields":
            self.server.condicionais.append(corpo)
            if self.server.lentas > 0:
                self.server.lentas -= 1
                time.sleep(self.server.atraso)
            atuais = {v["fieldId"]: v["fieldValue"] for v in variaveis["currentFieldValues"]}
            campos = [
                {
                    "id": fid,
                    "displayState": None if atuais.get(gatilho) == valor else "hidden",
                }
                for fid, (gatilho, valor) in VISIVEIS.items()
            ]
            self._json({"data": {"publicForm": {"formFields": campos}}})
        elif operacao == "submitPublicForm":
            self.server.submetidos.append(variaveis.get("filledFields"))
            if self.server.resposta == "timeout":
                time.sleep(3)
            if self.server.resposta == "erro":
                self._json({"errors": [{"message": "falhou"}]})
            else:
                self._json({"data": {"submitPublicForm": {"repoItem": {"id": PROTOCOLO}}}})
        else:
            self._json({"errors": [{"message": "operação desconhecida"}]}, 400)


@pytest.fixture
def falsa() -> Iterator[Falsa]:
    servidor = Falsa(("127.0.0.1", 0), Manipulador)
    servidor.chamadas, servidor.condicionais, servidor.submetidos, servidor.s3 = [], [], [], []
    servidor.schema_mudou = servidor.upload_falha = False
    servidor.resposta, servidor.lentas, servidor.atraso = "ok", 0, 0.0
    fio = threading.Thread(target=servidor.serve_forever, daemon=True)
    fio.start()
    yield servidor
    servidor.shutdown()
    servidor.server_close()


@pytest.fixture(autouse=True)
def sem_espera(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(robo, "ESPERAS_RETENTATIVA", (0.0, 0.0))
    monkeypatch.setattr(robo, "ESPERA_CAPTCHA_MS", 3_000)


def url_da(falsa: Falsa, **modos: str) -> str:
    consulta = "&".join(f"{k}={v}" for k, v in modos.items())
    return f"http://127.0.0.1:{falsa.server_address[1]}/public/form/sNjIU2vu" + (
        f"?{consulta}" if consulta else ""
    )


def preparar(owner_engine: Engine, falsa: Falsa, **modos: str) -> str | None:
    return robo.preparar_um(
        owner_engine, robo.preencher_no_navegador(url_da(falsa, **modos), "test")
    )


def enviar(owner_engine: Engine, falsa: Falsa, **modos: str) -> str | None:
    return robo.enviar_um(owner_engine, robo.enviar_no_navegador(url_da(falsa, **modos), "test"))


# --- dados ---


def _owner(owner_engine: Engine, sql: str, **params: Any) -> Any:
    with owner_engine.begin() as conn:
        return conn.execute(text(sql), params)


def config(owner_engine: Engine, **mudar: Any) -> None:
    fixos = {**FIXOS, **mudar}
    _owner(
        owner_engine,
        "UPDATE seguradora_config SET valores_fixos = CAST(:f AS jsonb), versao = versao + 1"
        " WHERE seguradora = 'suhai'",
        f=json.dumps({k: v for k, v in fixos.items() if v is not None}),
    )


def documento(
    owner_engine: Engine,
    tipo: str,
    conteudo: bytes,
    socio: bool = False,
    mime: str = "application/pdf",
) -> None:
    """Documento ok no storage temporário (CRM_RAIZ do conftest), com tamanho e SHA-256."""
    linha = _owner(
        owner_engine,
        "SELECT s.tenant_id, s.pedido_id, (SELECT id FROM pedido_socios WHERE pedido_id ="
        " s.pedido_id AND responsavel) AS socio FROM pedido_seguradoras s"
        " WHERE s.seguradora = 'suhai'",
    ).one()
    chave = f"{linha.tenant_id}/{uuid.uuid4()}"
    caminho = raiz_uploads() / chave
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_bytes(conteudo)
    _owner(
        owner_engine,
        "INSERT INTO pedido_documentos (tenant_id, pedido_id, tipo, storage_chave, mime, tamanho,"
        " sha256, situacao, socio_id) VALUES (:t, :p, :tipo, :c, :m, :n, :h, 'ok', :s)",
        t=linha.tenant_id,
        p=linha.pedido_id,
        tipo=tipo,
        c=chave,
        m=mime,
        n=len(conteudo),
        h=hashlib.sha256(conteudo).digest(),
        s=linha.socio if socio else None,
    )


def pedido_update(owner_engine: Engine, **campos: Any) -> None:
    sets = ", ".join(f"{c} = :{c}" for c in campos)
    _owner(owner_engine, f"UPDATE pedidos_cadastro SET {sets}", **campos)


@pytest.fixture
def par(portal: TestClient, tenant: uuid.UUID, owner_engine: Engine) -> str:
    _owner(
        owner_engine,
        "INSERT INTO seguradora_config (tenant_id, seguradora, requisitos) VALUES"
        " (:t, 'suhai', CAST(:r AS jsonb))",
        t=tenant,
        r=json.dumps({"campos": [], "documentos": []}),
    )
    resposta = portal.post("/publico/pedidos", json=pedido(seguradoras=("suhai",)))
    assert resposta.status_code == 201, resposta.text
    pedido_update(owner_engine, **PEDIDO_EXTRA)
    config(owner_engine)
    _owner(owner_engine, "UPDATE pedido_seguradoras SET status = 'pronto_para_envio'")
    documento(owner_engine, "socio_rg", PDF, socio=True)
    documento(owner_engine, "socio_cpf", b"%PDF-1.4 ficticio cpf\n%%EOF", socio=True)
    documento(owner_engine, "contrato_social", b"%PDF-1.4 contrato 1\n%%EOF")
    documento(owner_engine, "contrato_social", b"%PDF-1.4 contrato 2\n%%EOF")
    return str(
        _owner(
            owner_engine, "SELECT id FROM pedido_seguradoras WHERE seguradora = 'suhai'"
        ).scalar_one()
    )


@pytest.fixture
def disparado(par: str, equipe: dict[str, Pessoa]) -> str:
    resposta = interno(equipe["gestor"]).post(f"/cadastros/pares/{par}/robo")
    assert resposta.status_code == 201, resposta.text
    return par


def ligar(owner_engine: Engine) -> None:
    """Envio real e canário verdes sem mudar a versão da config (não invalida a prévia)."""
    _owner(owner_engine, "UPDATE seguradora_config SET envio_real_ativo = true")
    _owner(
        owner_engine,
        "SELECT robo_registrar_canario(tenant_id, 'suhai', 'ok', true, true, '{}', NULL)"
        " FROM seguradora_config WHERE seguradora = 'suhai'",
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
    """Preencher sem navegador: os campos como o robô os poria."""
    return [
        {"etapa": c.etapa, "campo": c.campo, "valor": valores[c.campo]}
        for c in robo.CAMPOS
        if valores.get(c.campo) is not None and c.campo != "banco"
    ]


def nunca(_valores: robo.Valores) -> robo.Previa:
    raise AssertionError("o navegador não devia abrir")


# --- regras puras ---


def _snap(**pedido_mudar: Any) -> dict[str, Any]:
    return {
        "pedido": {
            "razao_social": "Corretora Ficticia Ltda",
            "cnpj": "11222333000181",
            "susep": "202012345",
            "cep": "01001000",
            "logradouro": "Rua Ficticia",
            "numero": "100",
            "bairro": "Centro",
            "cidade": "Cidade Ficticia",
            "uf": "ES",
            "email": "contato@exemplo.com",
            "whatsapp": CELULAR,
            "inscricao_municipal": "1.234.567-8",
            "simples": True,
            "data_fundacao": "2010-03-15",
            "retem_inss": False,
            "outra_corretora": False,
            "outras_corretoras_cnpj": [],
            **pedido_mudar,
        },
        "bancario": {"banco_codigo": "341", "agencia": "0123", "conta": "12345", "digito": "6"},
        "socios": [
            {
                "id": str(uuid.uuid4()),
                "responsavel": True,
                "nome": "Socio Ficticio",
                "cpf": "52998224725",
                "email": "socio@exemplo.com",
                "celular": "(27) 91111-2222",
            }
        ],
        "config": {"valores_fixos": FIXOS},
    }


@pytest.mark.parametrize(
    ("cidade", "uf", "inscricao", "possui", "codigo"),
    [
        ("São Paulo", "SP", "1.234.567-8", "Sim", "12345678"),
        ("SAO PAULO", "SP", "12345678", "Sim", "12345678"),
        ("Campinas", "SP", "1.234.567-8", "Não", None),
        ("São Paulo", "SP", None, "Não", None),
        ("São Paulo", "RJ", "123", "Não", None),
    ],
)
def test_ccm_so_no_municipio_de_sao_paulo(
    cidade: str, uf: str, inscricao: str | None, possui: str, codigo: str | None
) -> None:
    valores = robo.montar_valores(_snap(cidade=cidade, uf=uf, inscricao_municipal=inscricao))
    assert (valores["possui_ccm"], valores["codigo_ccm"]) == (possui, codigo)


def test_valores_montados_do_snapshot() -> None:
    v = robo.montar_valores(_snap(whatsapp=None, telefone="+55 27 98888-7777"))
    assert v["nome_fantasia"] == "Corretora Ficticia Ltda"  # vazio usa a razão social
    assert v["data_fundacao"] == "03/15/2010"  # o site é MM/DD/AAAA
    assert v["celular"] == "27988887777" and v["master_celular"] == "27911112222"
    assert v["estado"] == "Espírito Santo" and v["retem_inss"] == "NÃO"
    assert v["outra_corretora"] == "Não" and v["outra_corretora_cnpj_1"] is None
    assert v["banco_codigo"] == "341" and v["banco"] is None
    com = robo.montar_valores(
        _snap(
            retem_inss=True,
            retem_inss_seguradora="Seguradora Ficticia",
            retem_inss_cnpj=CNPJ_B,
            outra_corretora=True,
            outras_corretoras_cnpj=[CNPJ_B, "01234567000100"],
        )
    )
    assert com["retem_inss"] == "SIM" and com["retem_inss_cnpj"] == CNPJ_B
    assert [com[f"outra_corretora_cnpj_{n}"] for n in (1, 2, 3)] == [
        CNPJ_B,
        "01234567000100",
        None,
    ]


@pytest.mark.parametrize(
    ("mudar", "motivo"),
    [
        ({"numero": "S/N"}, "numero_nao_numerico"),
        ({"numero": "12A"}, "numero_nao_numerico"),
        ({"whatsapp": "2733334444", "telefone": None}, "celular_ausente"),
        (
            {"outras_corretoras_cnpj": ["1", "2", "3", "4"], "outra_corretora": True},
            "outras_corretoras_demais",
        ),  # noqa: E501
        ({"data_fundacao": None}, "faltam_dados_socios"),
        ({"retem_inss": True}, "faltam_dados_socios"),
        ({"outra_corretora": None}, "faltam_dados_socios"),
    ],
)
def test_motivos_de_dado(mudar: dict[str, Any], motivo: str) -> None:
    with pytest.raises(base.Parada) as parada:
        robo.montar_valores(_snap(**mudar))
    assert parada.value.motivo == motivo


def test_faltam_dados_lista_so_nomes() -> None:
    snap = _snap(data_fundacao=None)
    snap["socios"] = []
    with pytest.raises(robo.Faltam) as falta:
        robo.montar_valores(snap)
    assert falta.value.campos == ["socio_responsavel", "data_fundacao"]
    snap = _snap()
    snap["bancario"]["digito"] = "X"
    with pytest.raises(base.Parada, match="digito_conta_x"):
        robo.montar_valores(snap)


def test_schema_confere_campos_e_opcoes() -> None:
    v = robo.montar_valores(_snap())
    robo.conferir_schema(_schema(), v)
    assert v["banco"] == "341 - Banco Ficticio Itau"
    with pytest.raises(base.Parada, match="formulario_mudou"):
        robo.conferir_schema(_schema(mudou=True), robo.montar_valores(_snap()))
    v = robo.montar_valores(_snap())
    v["banco_codigo"] = "999"
    with pytest.raises(base.Parada, match="banco_nao_listado"):
        robo.conferir_schema(_schema(), v)
    v = robo.montar_valores(_snap())
    v["assessoria_nome"] = "ASSESSORIA INEXISTENTE"
    with pytest.raises(base.Parada, match="assessoria_nao_listada"):
        robo.conferir_schema(_schema(), v)
    assert robo.problemas_canario(_schema(), FIXOS) == []
    assert robo.problemas_canario(_schema(mudou=True), FIXOS) == ["cnpj"]


def test_barreira_compara_por_tipo() -> None:
    previa = [
        {"etapa": "empresa", "campo": "razao_social", "valor": "Corretora Ficticia Ltda"},
        {"etapa": "empresa", "campo": "cnpj", "valor": "11.222.333/0001-81"},
        {"etapa": "endereco", "campo": "cep", "valor": "01001000"},
        {"etapa": "contato", "campo": "celular", "valor": "BR 27 90000-0000"},
        {"etapa": "fundacao", "campo": "data_fundacao", "valor": "03/15/2010"},
        {"etapa": "ccm", "campo": "possui_ccm", "valor": "Não"},
        {"etapa": "anexo", "campo": robo.ANEXO_RG, "valor": "ab", "nome": "rg_socio.pdf"},
    ]
    filled: list[dict[str, Any]] = [
        {"fieldId": "raz_o_social", "fieldValue": "Corretora Ficticia Ltda"},
        {"fieldId": "cnpj", "fieldValue": "11222333000181"},
        {"fieldId": "cep", "fieldValue": 1001000},
        {"fieldId": "n_mero_celular", "fieldValue": "+55 27 90000-0000"},
        {"fieldId": "informar_a_data_de_funda_o_da_corretora", "fieldValue": "2010-03-15"},
        {"fieldId": "copy_of_possui_cadastro_ccm", "fieldValue": "Não"},
        {"fieldId": robo.ANEXO_RG, "fieldValue": ["http://s3/rg_socio.pdf"]},
        {"fieldId": "c_digo_ccm", "fieldValue": ""},
    ]
    assert robo.divergencias(filled, previa) == ([], True)
    adulterado = [dict(f) for f in filled]
    adulterado[0]["fieldValue"] = "Outra Ltda"
    adulterado[2]["fieldValue"] = 1001001
    adulterado[6]["fieldValue"] = []
    adulterado[7]["fieldValue"] = "123"
    erradas, _ = robo.divergencias(adulterado, previa)
    assert erradas == ["raz_o_social", "cep", robo.ANEXO_RG, "c_digo_ccm"]
    assert robo.divergencias(filled[1:], previa)[0] == ["raz_o_social"]
    assert robo.divergencias("lixo", previa)[0] == ["filledFields"]


def test_barreira_data_por_ano_mes_dia() -> None:
    previa = [{"etapa": "fundacao", "campo": "data_fundacao", "valor": "03/05/2010"}]

    def data(valor: Any) -> list[str]:
        filled = [{"fieldId": "informar_a_data_de_funda_o_da_corretora", "fieldValue": valor}]
        return robo.divergencias(filled, previa)[0]

    assert data("2010-03-05") == [] and data("03/05/2010") == []
    assert data("2010-03-05T00:00:00.000Z") == []
    assert data("2010-05-03") != []  # dia e mês trocados
    assert data("05/03/2010") != [] and data("2010-03") != [] and data(None) != []


def test_barreira_anexo_sem_arquivo_aceita_vazio() -> None:
    previa = [{"etapa": "anexo", "campo": robo.ANEXO_RG, "valor": "ab", "nome": "rg_socio.pdf"}]
    base_filled = [{"fieldId": robo.ANEXO_RG, "fieldValue": ["http://s3/rg_socio.pdf"]}]
    vazios: tuple[Any, ...] = (None, "", [])
    for vazio in vazios:
        filled = [*base_filled, {"fieldId": robo.ANEXO_SIMPLES, "fieldValue": vazio}]
        assert robo.divergencias(filled, previa)[0] == []
    filled = [*base_filled, {"fieldId": robo.ANEXO_SIMPLES, "fieldValue": ["http://s3/x.pdf"]}]
    assert robo.divergencias(filled, previa)[0] == [robo.ANEXO_SIMPLES]


def test_rastreadores_bloqueados() -> None:
    site = "app.pipefy.com"
    for url in (
        "https://api-js.mixpanel.com/track",
        "https://faro-collector-prod-us-central-0.grafana.net/collect/x",
        "https://faro.exemplo.invalid/collect",
        "https://app.pipefy.com/analytics/track_event",
    ):
        assert rastreador(url, site), url
    assert not rastreador("https://app.pipefy.com/public_api", site)


def test_limpar_traces_so_os_da_suhai_com_mais_de_24h() -> None:
    pasta = base.pasta_falhas()
    velho, novo, outro = (pasta / str(uuid.uuid4()) for _ in range(3))
    for d in (velho, novo, outro):
        d.mkdir(parents=True)
    (velho / robo.TRACE).write_bytes(b"x")
    (novo / robo.TRACE).write_bytes(b"x")
    (outro / "trace.zip").write_bytes(b"x")  # Excelsior: retenção dela
    antigo = time.time() - 25 * 3600
    for arquivo in (velho / robo.TRACE, outro / "trace.zip"):
        os.utime(arquivo, (antigo, antigo))
    assert robo.limpar_traces() == 1
    assert not (velho / robo.TRACE).exists()
    assert (novo / robo.TRACE).exists() and (outro / "trace.zip").exists()


# Pipefy real: input readonly para fill() e lista virtualizada (a opção só existe após digitar)
COMBOBOX_NAO_EDITAVEL = """<input id="c" role="combobox" readonly><ul role="listbox" hidden></ul>
<script>
const c = document.querySelector('#c'), lista = document.querySelector('ul');
let digitado = '';
c.addEventListener('click', () => { lista.hidden = false; lista.innerHTML = '<li role=option>A'; });
c.addEventListener('keydown', (e) => {
  digitado += e.key;
  lista.innerHTML = digitado === 'Zeta' ? '<li role=option>Zeta</li>' : '';
});
lista.addEventListener('click', (e) => { c.value = e.target.textContent; });
</script>"""


@pytest.mark.usefixtures("chromium")
def test_select_nao_editavel_filtra_pelo_teclado() -> None:
    from playwright.sync_api import sync_playwright

    campo = next(c for c in robo.CAMPOS if c.tipo == "Select")
    with sync_playwright() as pw:
        navegador = pw.chromium.launch(headless=True)
        page = navegador.new_page()
        page.set_content(COMBOBOX_NAO_EDITAVEL.replace('id="c"', f'id="{campo.seletor[1:]}"')
                         .replace("#c", campo.seletor))  # fmt: skip
        robo._select(page, campo, "Zeta")
        assert page.input_value(campo.seletor) == "Zeta"
        navegador.close()


def test_url_fora_do_loopback_recusada_fora_de_producao() -> None:
    for construir in (
        robo.preencher_no_navegador,
        robo.enviar_no_navegador,
        robo.verificar_no_navegador,
    ):
        with pytest.raises(UrlRecusada):
            construir("https://app.pipefy.com/public/form/sNjIU2vu", "test")


def test_catalogo_cobre_os_motivos_do_robo() -> None:
    motivos = {
        "duplicado", "config_incompleta", "faltam_dados_socios", "outras_corretoras_demais",
        "celular_ausente", "numero_nao_numerico", "digito_conta_x", "documento_ausente",
        "documento_alterado", "documento_invalido", "banco_nao_listado", "assessoria_nao_listada",
        "formulario_mudou", "campo_nao_apareceu", "dados_mudaram", "upload_falhou",
        "valor_divergente", "captcha_desafio", "captcha_sem_resposta", "envio_sem_confirmacao",
        "envio_recusado", "site_fora", "timeout", "seletor", "tela", "hash_divergente",
        "previa_expirada", "envio_real_desligado", "canario_falhou", "sem_aceite_seguradora",
        "transicao_invalida", "lease_vencida", "lease_perdida", "barreira_falhou", "tentativas",
        "erro_pos_clique", "sem_aceite", "status_invalido",
    }  # fmt: skip
    for motivo in motivos:
        guia = CATALOGO[f"suhai.{motivo}"]
        assert guia.robo == "suhai" and guia.o_que_aconteceu and guia.como_corrigir


# --- preparar sem navegador (bloqueios, dados e documentos) ---


@pytest.mark.parametrize(
    ("acao", "motivo"),
    [
        ("config", "config_incompleta"),
        ("socios", "faltam_dados_socios"),
        ("numero", "numero_nao_numerico"),
        ("digito", "digito_conta_x"),
        ("celular", "celular_ausente"),
        ("sem_rg_cpf", "documento_ausente"),
        ("sem_contrato", "documento_ausente"),
        ("simples_sp", "documento_ausente"),
        ("alterado", "documento_alterado"),
    ],
)
def test_preparar_para_antes_de_abrir_o_site(
    disparado: str,
    owner_engine: Engine,
    falsa: Falsa,
    acao: str,
    motivo: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.robos.mapfre.fotografar_html", lambda _: b"print local")
    if acao == "config":
        config(owner_engine, como_conheceu="LinkedIn")
    elif acao == "socios":
        _owner(owner_engine, "DELETE FROM pedido_documentos WHERE socio_id IS NOT NULL")
        _owner(owner_engine, "DELETE FROM pedido_socios")
    elif acao == "numero":
        pedido_update(owner_engine, numero="S/N")
    elif acao == "digito":
        _owner(owner_engine, "UPDATE pedido_dados_bancarios SET digito = 'X'")
    elif acao == "celular":
        pedido_update(owner_engine, whatsapp="2733334444", telefone=None)
    elif acao == "sem_rg_cpf":
        _owner(owner_engine, "DELETE FROM pedido_documentos WHERE tipo LIKE 'socio_%'")
    elif acao == "sem_contrato":
        _owner(owner_engine, "DELETE FROM pedido_documentos WHERE tipo = 'contrato_social'")
    elif acao == "simples_sp":
        pedido_update(owner_engine, cidade="São Paulo", uf="SP", simples=True)
    else:
        chave = _owner(
            owner_engine, "SELECT storage_chave FROM pedido_documentos WHERE tipo = 'socio_rg'"
        ).scalar_one()
        (raiz_uploads() / chave).write_bytes(b"outro conteudo")
    assert preparar(owner_engine, falsa) in ("revisao_manual", "bloqueado")
    exe = execucao(owner_engine, "preparar")
    assert exe["motivo"] == motivo and exe["previa"] is None
    assert falsa.chamadas == []  # a página falsa não recebeu nada
    assert exe["diagnostico"]["explicacao_pt"]
    if motivo == "faltam_dados_socios":
        assert exe["diagnostico"]["campos"][0]["rotulo"] == "Sócio responsável"
    if motivo == "numero_nao_numerico":
        assert exe["diagnostico"]["campos"][0]["rotulo"] == "Número"
        assert _owner(
            owner_engine, "SELECT prints FROM robo_rodadas WHERE robo='suhai'"
        ).scalar_one() == ["1.png"]


def test_rg_sozinho_vai_nos_dois_campos(disparado: str, owner_engine: Engine) -> None:
    _owner(owner_engine, "DELETE FROM pedido_documentos WHERE tipo = 'socio_cpf'")
    assert robo.preparar_um(owner_engine, stub) == "previa_pronta"
    anexos = [i for i in execucao(owner_engine, "preparar")["previa"] if i["etapa"] == "anexo"]
    assert [(a["campo"], a["nome"]) for a in anexos] == [
        (robo.ANEXO_RG, "rg_socio.pdf"),
        (robo.ANEXO_CPF, "cpf_socio.pdf"),
        (robo.ANEXO_CONTRATO, "contrato_social_1.pdf"),
        (robo.ANEXO_CONTRATO, "contrato_social_2.pdf"),
    ]
    assert anexos[0]["valor"] == anexos[1]["valor"] == hashlib.sha256(PDF).hexdigest()
    assert anexos[0]["tamanho"] == len(PDF) and anexos[0]["mime"] == "application/pdf"


def test_simples_fora_de_sao_paulo_segue_e_anexa_se_houver(
    disparado: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    pedido_update(owner_engine, cidade="Campinas", uf="SP", simples=True)
    assert robo.preparar_um(owner_engine, stub) == "previa_pronta"
    campos = {i["campo"] for i in execucao(owner_engine, "preparar")["previa"]}
    assert robo.ANEXO_SIMPLES not in campos
    documento(owner_engine, "declaracao_simples", b"%PDF-1.4 simples\n%%EOF")
    pedido_update(owner_engine, cidade="São Paulo")
    assert interno(equipe["gestor"]).post(f"/cadastros/pares/{disparado}/robo").status_code == 201
    assert robo.preparar_um(owner_engine, stub) == "previa_pronta"
    campos = {i["campo"] for i in execucao(owner_engine, "preparar")["previa"]}
    assert robo.ANEXO_SIMPLES in campos


def test_editar_socio_invalida_a_previa(
    disparado: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    assert robo.preparar_um(owner_engine, stub) == "previa_pronta"
    ligar(owner_engine)
    previa = previa_de(equipe["gestor"], disparado)
    assert previa["invalidada"] is False
    _owner(owner_engine, "UPDATE pedido_socios SET email = 'outro@exemplo.com' WHERE responsavel")
    assert previa_de(equipe["gestor"], disparado)["invalidada"] is True
    resposta = interno(equipe["gestor"]).post(
        f"/cadastros/pares/{disparado}/robo/confirmar",
        json={"execucao_previa_id": previa["id"], "previa_hash": previa["previa_sha256"]},
    )
    assert resposta.status_code == 409 and resposta.json() == {"detail": "hash_divergente"}


def test_mudar_config_invalida_a_previa(
    disparado: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    assert robo.preparar_um(owner_engine, stub) == "previa_pronta"
    config(owner_engine, assessoria_email="outra@exemplo.com")
    assert previa_de(equipe["gestor"], disparado)["invalidada"] is True


def test_worker_da_excelsior_nao_pega_o_par_suhai(disparado: str, owner_engine: Engine) -> None:
    assert base.processar_um(owner_engine, lambda _snap: []) is None
    assert execucao(owner_engine, "preparar")["situacao"] == "pendente"


def test_config_valida_o_email_da_assessoria(tenant: uuid.UUID, equipe: dict[str, Pessoa]) -> None:
    gestor = interno(equipe["gestor"])
    fixos = {**FIXOS, "assessoria_email": "sem-arroba"}
    corpo = {"valores_fixos": fixos, "requisitos": {"campos": [], "documentos": []}}
    resposta = gestor.put("/cadastros/config/suhai", json=corpo)
    assert resposta.status_code == 422 and resposta.json()["detail"] == {"campo": "valores_fixos"}
    fixos["assessoria_email"] = ""  # placeholder: o preparo dá config_incompleta
    assert gestor.put("/cadastros/config/suhai", json=corpo).status_code == 200
    fixos["assessoria_email"] = EMAIL_ASSESSORIA
    assert gestor.put("/cadastros/config/suhai", json=corpo).status_code == 200


def test_permissoes_e_isolamento(
    disparado: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    assert robo.preparar_um(owner_engine, stub) == "previa_pronta"
    assert (
        interno(equipe["comercial"]).post(f"/cadastros/pares/{disparado}/robo").status_code == 403
    )
    assert (
        interno(equipe["comercial"]).get(f"/cadastros/pares/{disparado}/previa").status_code == 403
    )
    outro = interno(equipe["gestor_t2"])
    assert outro.get(f"/cadastros/pares/{disparado}/previa").status_code == 404
    assert outro.get(f"/cadastros/pares/{disparado}/finalizacao").status_code == 404
    assert outro.post(f"/cadastros/pares/{disparado}/robo").status_code == 404
    assert EMAIL_ASSESSORIA not in json.dumps(outro.get("/cadastros/config").json())
    adm = interno(equipe["administrativo"])
    assert EMAIL_ASSESSORIA not in json.dumps(adm.get("/cadastros/config").json())
    mascarada = json.dumps(previa_de(equipe["administrativo"], disparado)["previa"])
    for valor in (EMAIL_ASSESSORIA, CELULAR, "socio1@exemplo.com", gerar_cpf("001456789")):
        assert valor not in mascarada


def test_queda_antes_e_depois_da_intencao(
    disparado: str, owner_engine: Engine, equipe: dict[str, Pessoa], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert robo.preparar_um(owner_engine, stub) == "previa_pronta"
    aprovar(owner_engine, equipe["gestor"], disparado)
    # antes da intenção: o worker some; a lease vence e nada saiu
    assert fin.reivindicar(owner_engine, uuid.uuid4(), 1, seguradora="suhai") is not None
    _owner(owner_engine, "UPDATE robo_execucoes SET trava_ate = now() - interval '1 second'")
    assert fin.reivindicar(owner_engine, uuid.uuid4(), seguradora="suhai") is None
    exe = execucao(owner_engine, "finalizar")
    assert (exe["situacao"], exe["motivo"]) == ("abortada", "lease_vencida")
    assert status_par(owner_engine, disparado)[0] == "pronto_para_envio"
    # depois da intenção: envio_indeterminado, nunca reenvia
    aprovar(owner_engine, equipe["gestor"], disparado)
    dono = uuid.uuid4()
    final = fin.reivindicar(owner_engine, dono, 1, seguradora="suhai")
    assert final is not None
    fin.registrar_intencao(owner_engine, final, dono, final.aprovada_hash)
    _owner(owner_engine, "UPDATE robo_execucoes SET trava_ate = now() - interval '1 second'")
    assert fin.reivindicar(owner_engine, uuid.uuid4(), seguradora="suhai") is None
    assert execucao(owner_engine, "finalizar")["situacao"] == "envio_indeterminado"
    assert status_par(owner_engine, disparado)[0] == "envio_indeterminado"
    assert robo.enviar_um(owner_engine, lambda _e: pytest.fail("reenviou")) is None


# --- com navegador (página falsa) ---


@pytest.mark.navegador
def test_preparar_feliz_preenche_tudo_e_nao_envia_nada(
    chromium: None, disparado: str, owner_engine: Engine, falsa: Falsa, equipe: dict[str, Pessoa]
) -> None:
    assert preparar(owner_engine, falsa) == "previa_pronta"
    exe = execucao(owner_engine, "preparar")
    previa = exe["previa"]
    campos = [i for i in previa if i["etapa"] not in ("anexo", "aviso")]
    ordem = [c.campo for c in robo.CAMPOS]
    assert [i["campo"] for i in campos] == sorted((i["campo"] for i in campos), key=ordem.index)
    lido = {i["campo"]: i["valor"] for i in campos}
    assert lido["como_conheceu"] == "Assessoria" and lido["assessoria_nome"] == ASSESSORIA
    assert lido["assessoria_email"] == EMAIL_ASSESSORIA
    assert lido["nome_fantasia"] == "Corretora Ficticia Ltda"
    assert lido["cnpj"] == "11.222.333/0001-81" and lido["cep"] == "01001000"
    assert lido["estado"] == "Espírito Santo" and lido["uf"] == "ES"
    assert lido["possui_ccm"] == "Não" and "codigo_ccm" not in lido
    assert lido["celular"] == "BR 27 90000-0000"
    assert lido["banco"] == "341 - Banco Ficticio Itau" and lido["agencia"] == "0001"
    assert (
        lido["master_nome"] == "Socio Ficticio 1" and lido["master_email"] == "socio1@exemplo.com"
    )
    assert lido["retem_inss"] == "NÃO" and lido["outra_corretora"] == "Não"
    assert lido["data_fundacao"] == "03/15/2010"
    anexos = [i for i in previa if i["etapa"] == "anexo"]
    assert len(anexos) == 4 and all(i["tamanho"] and len(i["valor"]) == 64 for i in anexos)
    for anexo in anexos:
        guardado = (pasta_anexos(exe["id"]) / anexo["nome"]).read_bytes()
        assert hashlib.sha256(guardado).hexdigest() == anexo["valor"]
    assert exe["prints"] == [
        "assessoria_empresa",
        "endereco_ccm",
        "contato_banco",
        "master_tributos",
        "final",
    ]
    assert caminho_print(exe["id"], 5).read_bytes().startswith(b"\x89PNG")
    passos = {p["passo"] for p in exe["tempos"][0]["passos"]}
    assert {"abrir", "schema", "assessoria", "fundacao", "previa", "prints"} <= passos
    # nada anexado, nada enviado: só o schema e as condicionais chegaram ao "Pipefy"
    assert set(falsa.chamadas) == {"pagina", "getPublicFormPublicAPI", "getConditionalFields"}
    assert falsa.submetidos == [] and falsa.s3 == []
    # as condicionais só levam os gatilhos: nada de CPF, e-mail, celular ou bancários
    saidos = json.dumps(falsa.condicionais)
    for valor in (gerar_cpf("001456789"), "socio1@exemplo.com", "contato@exemplo.com", "12345"):
        assert valor not in saidos
    for corpo in falsa.condicionais:
        ids = {v["fieldId"] for v in corpo["variables"]["currentFieldValues"]}
        assert ids <= robo.GATILHOS
    adm = previa_de(equipe["administrativo"], disparado)
    assert adm["prints"] == exe["prints"]  # #370: internos veem os prints
    assert EMAIL_ASSESSORIA not in json.dumps(adm["previa"])


@pytest.mark.navegador
def test_retem_inss_ccm_e_outras_corretoras(
    chromium: None, disparado: str, owner_engine: Engine, falsa: Falsa
) -> None:
    pedido_update(
        owner_engine,
        cidade="São Paulo",
        uf="SP",
        inscricao_municipal="1.234.567-8",
        simples=False,
        retem_inss=True,
        retem_inss_seguradora="Seguradora Ficticia",
        retem_inss_cnpj=CNPJ_B,
        outra_corretora=True,
        outras_corretoras_cnpj=["11444777000161", "11222333000181"],
    )
    assert preparar(owner_engine, falsa) == "previa_pronta"
    lido = {i["campo"]: i["valor"] for i in execucao(owner_engine, "preparar")["previa"]}
    assert (lido["possui_ccm"], lido["codigo_ccm"]) == ("Sim", "12345678")
    assert lido["retem_inss"] == "SIM" and lido["retem_inss_cnpj"] == "11.444.777/0001-61"
    assert lido["outra_corretora_cnpj_2"] == "11222333000181"
    assert "outra_corretora_cnpj_3" not in lido and lido["estado"] == "São Paulo"


@pytest.mark.navegador
def test_cpf_invalido_no_site(
    chromium: None,
    disparado: str,
    owner_engine: Engine,
    falsa: Falsa,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    montar = robo.montar_valores

    def com_cpf_invalido(snap: dict[str, Any]) -> robo.Valores:
        valores = montar(snap)
        valores["master_cpf"] = "11111111112"
        return valores

    monkeypatch.setattr(robo, "montar_valores", com_cpf_invalido)
    assert preparar(owner_engine, falsa) == "revisao_manual"
    exe = execucao(owner_engine, "preparar")
    assert exe["motivo"] == "documento_invalido" and exe["previa"] is None


@pytest.mark.navegador
def test_schema_mudou(chromium: None, disparado: str, owner_engine: Engine, falsa: Falsa) -> None:
    falsa.schema_mudou = True
    assert preparar(owner_engine, falsa) == "revisao_manual"
    assert execucao(owner_engine, "preparar")["motivo"] == "formulario_mudou"
    assert "getConditionalFields" not in falsa.chamadas  # parou antes de preencher


@pytest.mark.navegador
def test_condicional_lenta_e_refeita(
    chromium: None,
    disparado: str,
    owner_engine: Engine,
    falsa: Falsa,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(robo, "ESPERA_CONDICIONAL_MS", 1_500)
    falsa.lentas, falsa.atraso = 1, 3.0
    assert preparar(owner_engine, falsa) == "previa_pronta"
    tempos = execucao(owner_engine, "preparar")["tempos"]
    assert [t["motivo"] for t in tempos] == ["campo_nao_apareceu", None]


@pytest.mark.navegador
def test_zeros_perdidos_enviam_e_marcam_o_diagnostico(
    chromium: None, disparado: str, owner_engine: Engine, falsa: Falsa, equipe: dict[str, Pessoa]
) -> None:
    """Regra 7, só a camada 2: o preparo não mede (as condicionais não levam os números)."""
    assert preparar(owner_engine, falsa, zeros="perde") == "previa_pronta"
    assert not any(i["etapa"] == "aviso" for i in execucao(owner_engine, "preparar")["previa"])
    aprovar(owner_engine, equipe["gestor"], disparado)
    assert enviar(owner_engine, falsa, zeros="perde") == "enviado"
    assert execucao(owner_engine, "finalizar")["diagnostico"]["zeros_perdidos"] is True


@pytest.mark.navegador
def test_envio_feliz_sai_uma_vez(
    chromium: None,
    disparado: str,
    owner_engine: Engine,
    falsa: Falsa,
    equipe: dict[str, Pessoa],
    caplog: pytest.LogCaptureFixture,
    batidas: list[str],
) -> None:
    caplog.set_level(logging.DEBUG)
    assert preparar(owner_engine, falsa) == "previa_pronta"
    preparo = execucao(owner_engine, "preparar")
    # R16: uma batida por passo, no preparo e no envio
    assert batidas == ["suhai"] * len(preparo["tempos"][0]["passos"]) and len(batidas) > 3
    aprovar(owner_engine, equipe["gestor"], disparado)
    batidas.clear()
    assert enviar(owner_engine, falsa) == "enviado"
    assert set(batidas) == {"suhai"} and len(batidas) > 3
    assert enviar(owner_engine, falsa) is None
    assert len(falsa.submetidos) == 1
    with owner_engine.connect() as conn:
        (rodada,) = conn.execute(
            text(
                "SELECT tenant_id, resumo FROM robo_rodadas"
                " WHERE robo = 'suhai' AND resumo LIKE 'envio:%'"
            )
        ).all()
    assert rodada.tenant_id == equipe["gestor"].tenant
    exe = execucao(owner_engine, "finalizar")
    assert exe["protocolo_seguradora"] == PROTOCOLO and exe["intencao_clique_em"] is not None
    assert status_par(owner_engine, disparado) == ("enviado", PROTOCOLO)
    # os bytes guardados no preparo, um arquivo por vez, com o nome canônico
    anexos = [i for i in preparo["previa"] if i["etapa"] == "anexo"]
    assert [nome for nome, _ in falsa.s3] == [a["nome"] for a in anexos]
    for (_, dados), anexo in zip(falsa.s3, anexos, strict=True):
        assert hashlib.sha256(dados).hexdigest() == anexo["valor"]
    enviados = {f["fieldId"]: f["fieldValue"] for f in falsa.submetidos[0]}
    assert len(enviados[robo.ANEXO_CONTRATO]) == 2
    assert not pasta_anexos(preparo["id"]).exists()
    for valor in ("socio1@exemplo.com", "27900000000", "90000-0000", EMAIL_ASSESSORIA,
                  "rg_socio", "contrato_social_1", "Socio Ficticio"):  # fmt: skip
        assert valor not in caplog.text


@pytest.mark.navegador
@pytest.mark.parametrize(
    ("captcha", "motivo"), [("desafio", "captcha_desafio"), ("mudo", "captcha_sem_resposta")]
)  # noqa: E501
def test_captcha_aborta_sem_enviar_e_libera_o_manual(
    chromium: None,
    disparado: str,
    owner_engine: Engine,
    falsa: Falsa,
    equipe: dict[str, Pessoa],
    captcha: str,
    motivo: str,
) -> None:
    assert preparar(owner_engine, falsa) == "previa_pronta"
    aprovar(owner_engine, equipe["gestor"], disparado)
    assert enviar(owner_engine, falsa, captcha=captcha) == "abortada"
    exe = execucao(owner_engine, "finalizar")
    assert exe["motivo"] == motivo and exe["intencao_clique_em"] is None
    assert falsa.submetidos == [] and "submitPublicForm" not in falsa.chamadas
    assert exe["diagnostico"]["causa"] == "captcha" and exe["diagnostico"]["anexos_orfaos"] is True
    assert status_par(owner_engine, disparado)[0] == "pronto_para_envio"
    resposta = interno(equipe["administrativo"]).post(
        f"/cadastros/pares/{disparado}/status",
        json={"para": "enviado", "observacao": "enviado à mão pela prévia"},
    )
    assert resposta.status_code == 200, resposta.text
    assert status_par(owner_engine, disparado)[0] == "enviado"


@pytest.mark.navegador
def test_barreira_barra_filled_fields_adulterado(
    chromium: None, disparado: str, owner_engine: Engine, falsa: Falsa, equipe: dict[str, Pessoa]
) -> None:
    assert preparar(owner_engine, falsa) == "previa_pronta"
    aprovar(owner_engine, equipe["gestor"], disparado)
    assert enviar(owner_engine, falsa, adultera="1") == "abortada"
    exe = execucao(owner_engine, "finalizar")
    assert exe["motivo"] == "valor_divergente" and exe["intencao_clique_em"] is None
    assert falsa.submetidos == []  # a mutation foi abortada na rota


@pytest.mark.navegador
def test_timeout_depois_da_mutation_fica_indeterminado(
    chromium: None,
    disparado: str,
    owner_engine: Engine,
    falsa: Falsa,
    equipe: dict[str, Pessoa],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(robo, "ESPERA_CONFIRMACAO_MS", 1_000)
    assert preparar(owner_engine, falsa) == "previa_pronta"
    aprovar(owner_engine, equipe["gestor"], disparado)
    falsa.resposta = "timeout"
    assert enviar(owner_engine, falsa) == "envio_indeterminado"
    assert execucao(owner_engine, "finalizar")["motivo"] == "envio_sem_confirmacao"
    assert status_par(owner_engine, disparado)[0] == "envio_indeterminado"
    assert enviar(owner_engine, falsa) is None and len(falsa.submetidos) == 1


@pytest.mark.navegador
def test_resposta_com_erro_fica_indeterminado(
    chromium: None, disparado: str, owner_engine: Engine, falsa: Falsa, equipe: dict[str, Pessoa]
) -> None:
    assert preparar(owner_engine, falsa) == "previa_pronta"
    aprovar(owner_engine, equipe["gestor"], disparado)
    falsa.resposta = "erro"
    assert enviar(owner_engine, falsa) == "envio_indeterminado"
    assert execucao(owner_engine, "finalizar")["motivo"] == "envio_recusado"


@pytest.mark.navegador
def test_upload_falhou_aborta_e_marca_orfaos(
    chromium: None,
    disparado: str,
    owner_engine: Engine,
    falsa: Falsa,
    equipe: dict[str, Pessoa],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(robo, "ESPERA_UPLOAD_MS", 1_000)
    assert preparar(owner_engine, falsa) == "previa_pronta"
    aprovar(owner_engine, equipe["gestor"], disparado)
    falsa.upload_falha = True
    assert enviar(owner_engine, falsa) == "abortada"
    exe = execucao(owner_engine, "finalizar")
    assert exe["motivo"] == "upload_falhou" and exe["diagnostico"]["anexos_orfaos"] is True
    assert falsa.submetidos == []


@pytest.mark.navegador
def test_falha_no_preenchimento_do_envio_grava_o_passo_preencher(
    chromium: None,
    disparado: str,
    owner_engine: Engine,
    falsa: Falsa,
    equipe: dict[str, Pessoa],
    monkeypatch: pytest.MonkeyPatch,
    batidas: list[str],
) -> None:
    assert preparar(owner_engine, falsa) == "previa_pronta"
    aprovar(owner_engine, equipe["gestor"], disparado)
    batidas.clear()

    def cai(*_: Any) -> None:
        raise PlaywrightError("campo fictício não respondeu")

    monkeypatch.setattr(robo, "ler_previa", cai)  # depois da última seção
    assert enviar(owner_engine, falsa) == "abortada"
    assert execucao(owner_engine, "finalizar")["passo"] == "preencher"
    assert len(batidas) > 3  # as seções continuam batendo


@pytest.mark.navegador
def test_dados_mudaram_depois_da_aprovacao_nao_anexa(
    chromium: None, disparado: str, owner_engine: Engine, falsa: Falsa, equipe: dict[str, Pessoa]
) -> None:
    assert preparar(owner_engine, falsa) == "previa_pronta"
    aprovar(owner_engine, equipe["gestor"], disparado)
    pedido_update(owner_engine, bairro="Outro Bairro")
    assert enviar(owner_engine, falsa) == "abortada"
    assert execucao(owner_engine, "finalizar")["motivo"] == "hash_divergente"
    assert "upload" not in falsa.chamadas and falsa.submetidos == []


@pytest.mark.navegador
def test_service_worker_bloqueado(
    chromium: None, disparado: str, owner_engine: Engine, falsa: Falsa
) -> None:
    assert preparar(owner_engine, falsa, sw="1") == "previa_pronta"
    assert not any(c.startswith("outro:/sw-ativo") for c in falsa.chamadas)


@pytest.mark.navegador
def test_mutation_por_outro_endpoint_e_barrada(
    chromium: None, disparado: str, owner_engine: Engine, falsa: Falsa, equipe: dict[str, Pessoa]
) -> None:
    assert preparar(owner_engine, falsa) == "previa_pronta"
    aprovar(owner_engine, equipe["gestor"], disparado)
    assert enviar(owner_engine, falsa, outro_endpoint="1") == "abortada"
    exe = execucao(owner_engine, "finalizar")
    assert exe["motivo"] == "requisicao_inesperada" and exe["intencao_clique_em"] is None
    assert not any(c.startswith("outro:/graphql") for c in falsa.chamadas)
    assert falsa.submetidos == []


@pytest.mark.navegador
def test_submit_atrasado_depois_do_captcha_nao_sai(
    chromium: None,
    disparado: str,
    owner_engine: Engine,
    falsa: Falsa,
    equipe: dict[str, Pessoa],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # o print do captcha demora: o submit atrasado da página chega enquanto o robô ainda está nela
    monkeypatch.setattr(base, "_print_local", lambda page, _nome: page.wait_for_timeout(1500))
    assert preparar(owner_engine, falsa) == "previa_pronta"
    aprovar(owner_engine, equipe["gestor"], disparado)
    assert enviar(owner_engine, falsa, captcha="atrasado") == "abortada"
    exe = execucao(owner_engine, "finalizar")
    assert exe["motivo"] == "captcha_desafio" and exe["intencao_clique_em"] is None
    assert falsa.submetidos == [] and "submitPublicForm" not in falsa.chamadas


@pytest.mark.navegador
def test_erro_na_barreira_vira_barreira_falhou(
    chromium: None,
    disparado: str,
    owner_engine: Engine,
    falsa: Falsa,
    equipe: dict[str, Pessoa],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert preparar(owner_engine, falsa) == "previa_pronta"
    aprovar(owner_engine, equipe["gestor"], disparado)

    def quebra(_filled: Any, _previa: Any) -> tuple[list[str], bool]:
        raise RuntimeError("falha fictícia")

    monkeypatch.setattr(robo, "divergencias", quebra)
    assert enviar(owner_engine, falsa) == "abortada"
    exe = execucao(owner_engine, "finalizar")
    assert exe["motivo"] == "barreira_falhou" and exe["intencao_clique_em"] is None
    assert falsa.submetidos == []


@pytest.mark.navegador
def test_canario(chromium: None, par: str, owner_engine: Engine, falsa: Falsa) -> None:
    def ok() -> bool:
        return bool(
            _owner(
                owner_engine,
                "SELECT robo_canario_ok(tenant_id, 'suhai') FROM seguradora_config"
                " WHERE seguradora = 'suhai'",
            ).scalar_one()
        )

    verificar = robo.verificar_no_navegador(url_da(falsa), "test")
    assert robo.verificar_canario(owner_engine, verificar) == (1, True) and ok()
    falsa.schema_mudou = True
    assert robo.verificar_canario(owner_engine, verificar) == (1, False) and not ok()
    assert "getConditionalFields" not in falsa.chamadas and falsa.submetidos == []


def test_agenda_do_canario_retenta_em_15_min_no_maximo_3_por_dia() -> None:
    agenda, hoje, t = robo.AgendaCanario(), date(2026, 12, 14), 0.0
    assert agenda.devido(t)
    for espera in (900, 900, 900, 86400):
        agenda.registrar(False, t, hoje)
        assert not agenda.devido(t + espera - 1) and agenda.devido(t + espera)
        t += espera
    agenda.registrar(False, t, date(2026, 12, 15))  # dia novo: conta de novo
    assert agenda.devido(t + 900)
    agenda.registrar(True, t + 900, date(2026, 12, 15))
    assert not agenda.devido(t + 900 + 86399) and agenda.devido(t + 900 + 86400)
