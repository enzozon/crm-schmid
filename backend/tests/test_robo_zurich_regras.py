"""Regras do preparo Zurich sem banco: pedido e leitura dos anexos fictícios (spec 036)."""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import anthropic
import httpx2
import pytest
from bot_zurich.extracao import SISTEMA, ExtratorAnthropic
from bot_zurich.journal import Journal
from bot_zurich.modelos import Cadastro, Documento, Evidencia, Pendencia
from bot_zurich.orcamento_crm import ExtracaoOrcada, Reserva
from bot_zurich.preparo_crm import preparar_um
from bot_zurich.runtime_schmid import explicar
from bot_zurich.validacao import BANCOS_COM_DIGITO, arquivo_valido
from bot_zurich.worker import executar
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from app.robos import bradesco_cadastro
from app.robos.avisos import NOMES, montar
from app.robos.campos import descrever
from app.robos.canario_zurich import CRMFicticio, leitura_ficticia, pedido_ficticio
from app.robos.fila import SEGURADORAS
from app.robos.mapfre import pdf_ficticio

COMPROVANTE = "comprovante_bancario"


@pytest.mark.parametrize(
    ("campo", "orientacao"),
    [
        ("banco", "Confira ou troque o comprovante bancário."),
        ("domicilio_fiscal", "Confira ou troque a inscrição municipal."),
        ("banco_codigo", "Abra Editar dados do pedido e corrija o campo."),
    ],
)
def test_orientacao_zurich_para_campo_ausente(campo: str, orientacao: str) -> None:
    (erro,) = descrever("zurich", "campo_ausente", [campo])
    assert erro.como_corrigir == orientacao


def test_banco_do_comprovante_e_comparado_com_o_do_pedido() -> None:
    leitura = leitura_ficticia()
    leitura[COMPROVANTE]["banco_codigo"] = "001"
    crm = CRMFicticio(pedido_ficticio(), leitura)
    assert crm.preparar() == [("documento_divergente", f"{COMPROVANTE}.banco_codigo")]

    del leitura[COMPROVANTE]["banco_codigo"]
    assert CRMFicticio(pedido_ficticio(), leitura).preparar() == [
        ("evidencia_ausente", f"{COMPROVANTE}.banco_codigo")
    ]

    pedido = pedido_ficticio()
    pedido["bancario"]["banco_codigo"] = None  # o comprovante não responde pelo pedido
    assert CRMFicticio(pedido, leitura_ficticia()).preparar() == [("campo_ausente", "banco_codigo")]


@pytest.mark.parametrize(
    ("campo", "lido", "pendencias"),
    [
        ("cnpj", "11.222.333/0001-81", 0),
        ("cnpj", "11.222.333/0002-62", 1),
        ("razao_social", "CORRETORA FICTICIA LTDA.", 0),
        ("razao_social", "Corretora Fictícia, Ltda", 0),
        ("razao_social", "Corretora Fictícia S.A.", 1),
        ("razao_social", "Outra Corretora Ltda", 1),
        ("banco_codigo", "0341", 0),
    ],
)
def test_pontuacao_nao_e_divergencia(campo: str, lido: str, pendencias: int) -> None:
    leitura = leitura_ficticia()
    leitura[COMPROVANTE][campo] = lido
    assert CRMFicticio(pedido_ficticio(), leitura).preparar() == (
        [("documento_divergente", f"{COMPROVANTE}.{campo}")] * pendencias
    )


def test_prompt_pede_o_codigo_do_banco_e_a_razao_social_como_no_documento() -> None:
    assert "banco_codigo" in SISTEMA and "razao_social" in SISTEMA
    assert "sem o dígito verificador e sem pontuação" in SISTEMA


@pytest.mark.parametrize(
    ("pedido_tem", "papel", "divergentes"),
    [
        ({}, {"conta": "12345-6"}, []),
        ({}, {"conta": "12.345-6", "digito": ""}, []),
        ({}, {"conta": "12.345"}, []),
        ({}, {"conta": "12345 – 6", "digito": "-6"}, []),
        ({}, {"agencia": "0001-9"}, []),
        ({"agencia_digito": "9"}, {"agencia": "0001-9"}, []),
        ({}, {"banco_codigo": "341-7"}, []),
        ({"conta": "12345-6"}, {}, []),
        ({"conta": "0012345"}, {"conta": "00.12345-6"}, []),
        # diferença real, inclusive a que só aparece no dígito ou nos zeros
        ({}, {"conta": "12346-6"}, ["conta"]),
        ({}, {"conta": "12345-7", "digito": ""}, ["digito"]),
        ({}, {"conta": "12345-7", "digito": "6"}, ["conta"]),
        ({"conta": "0012345"}, {"conta": "12345"}, ["conta"]),
        ({}, {"agencia": "1-9"}, ["agencia"]),
        ({"agencia_digito": "8"}, {"agencia": "0001-9"}, ["agencia_digito"]),
        ({}, {"banco_codigo": "001-9"}, ["banco_codigo"]),
        ({}, {"banco_codigo": "3417"}, ["banco_codigo"]),
    ],
)
def test_formato_da_conta_nao_e_divergencia_mas_conta_diferente_e(
    pedido_tem: dict[str, str], papel: dict[str, str], divergentes: list[str]
) -> None:
    pedido, leitura = pedido_ficticio(), leitura_ficticia()
    pedido["bancario"] |= pedido_tem
    leitura[COMPROVANTE] |= papel
    assert CRMFicticio(pedido, leitura).preparar() == [
        ("documento_divergente", f"{COMPROVANTE}.{campo}") for campo in divergentes
    ]


def test_digito_da_agencia_so_e_exigido_nos_bancos_que_usam() -> None:
    # a lista é cópia da do robô Bradesco, porque o pacote não importa os outros robôs
    assert BANCOS_COM_DIGITO == bradesco_cadastro.BANCOS_COM_DIGITO
    assert CRMFicticio(pedido_ficticio(), leitura_ficticia()).preparar() == []

    pedido, leitura = pedido_ficticio(), leitura_ficticia()
    pedido["bancario"]["banco_codigo"] = leitura[COMPROVANTE]["banco_codigo"] = "001"
    assert CRMFicticio(pedido, leitura).preparar() == [
        ("campo_ausente", "agencia_digito"),
        ("evidencia_ausente", f"{COMPROVANTE}.agencia_digito"),
    ]

    # o pedido traz o dígito e o comprovante não: só é falta onde o banco usa dígito
    pedido["bancario"]["agencia_digito"] = "1"
    assert CRMFicticio(pedido, leitura).preparar() == [
        ("evidencia_ausente", f"{COMPROVANTE}.agencia_digito")
    ]
    pedido, leitura = pedido_ficticio(), leitura_ficticia()
    pedido["bancario"]["agencia_digito"] = "1"
    assert CRMFicticio(pedido, leitura).preparar() == []
    leitura[COMPROVANTE]["agencia_digito"] = "2"
    assert CRMFicticio(pedido, leitura).preparar() == [
        ("documento_divergente", f"{COMPROVANTE}.agencia_digito")
    ]


def test_pendencia_certa_termina_antes_da_ia_com_a_lista_completa() -> None:
    pedido = pedido_ficticio()
    for campo in (
        "producao_zurich",
        "linha_negocio_zurich",
        "pep",
        "ranking_seguradoras",
        "patrimonio_liquido",
    ):
        del pedido["pedido"][campo]
    del pedido["config"]["valores_fixos"]["zurich"]
    crm = CRMFicticio(pedido, leitura_ficticia(), {COMPROVANTE: pdf_ficticio()})
    # patrimônio fica fora: o contrato social ainda pode responder
    assert set(crm.preparar()) == {
        ("campo_ausente", "producao_zurich"),
        ("campo_ausente", "produto"),
        ("campo_ausente", "ranking"),
        ("campo_ausente", "solicitante_nome"),
        ("campo_ausente", "solicitante_telefone"),
        ("documento_ausente", "contrato_social"),
        ("documento_ausente", "inscricao_municipal"),
    }
    assert crm.lidos == [] and crm.situacao == "revisao_manual"
    assert crm.motivo == "validacao_documental"


def test_patrimonio_do_pedido_vale_e_contrato_diferente_diverge() -> None:
    leitura = leitura_ficticia()
    leitura["contrato_social"] = {}  # contrato não fala de patrimônio
    crm = CRMFicticio(pedido_ficticio(), leitura)
    assert crm.preparar() == [] and crm.previa is not None
    assert {"etapa": "documental", "campo": "patrimonio_liquido", "valor": "5000"} in crm.previa

    leitura["contrato_social"] = {"patrimonio_liquido": "7000.00"}
    assert CRMFicticio(pedido_ficticio(), leitura).preparar() == [
        ("documento_divergente", "contrato_social.patrimonio_liquido")
    ]

    pedido = pedido_ficticio()
    pedido["pedido"]["patrimonio_liquido"] = None
    crm = CRMFicticio(pedido, leitura)
    assert crm.preparar() == [] and crm.previa is not None
    assert {"etapa": "documental", "campo": "patrimonio_liquido", "valor": "7000.00"} in crm.previa


def test_respostas_novas_do_formulario_sao_lidas_do_pedido() -> None:
    pedido = pedido_ficticio()
    crm = CRMFicticio(pedido, leitura_ficticia())
    assert crm.preparar() == [] and crm.previa is not None
    previa = {c["campo"]: c["valor"] for c in crm.previa}
    assert (previa["producao_zurich"], previa["dispensa_judicial"]) == ("100", "Não")
    # #368: natureza fixa 10.01 e PEP da resposta do pedido
    assert (previa["codigo_natureza_servico"], previa["pep"]) == ("10.01", "Não")

    pedido["pedido"]["ranking_seguradoras"] = []  # respondeu que ainda não tem
    assert CRMFicticio(pedido, leitura_ficticia()).preparar() == []
    pedido["pedido"]["ranking_seguradoras"] = [
        {"seguradora": "Seguradora Fictícia", "percentual": 70}
    ]
    assert CRMFicticio(pedido, leitura_ficticia()).preparar() == [("ranking_invalido", "ranking")]


def test_pdf_fora_do_padrao_abre_e_ilegivel_diz_qual() -> None:
    bom = pdf_ficticio()
    torto = bom.replace(b"startxref\n", b"startxref\n9")
    arquivos = {"contrato_social": torto, COMPROVANTE: bom, "inscricao_municipal": bom}
    assert CRMFicticio(pedido_ficticio(), leitura_ficticia(), arquivos).preparar() == []

    arquivos |= {"contrato_social": b"isto nao e pdf", COMPROVANTE: b"%PDF-1.7 cortado"}
    crm = CRMFicticio(pedido_ficticio(), leitura_ficticia(), arquivos)
    assert crm.preparar() == [
        ("arquivo_invalido", "contrato_social"),
        ("arquivo_invalido", COMPROVANTE),
    ]
    assert crm.lidos == []


@pytest.mark.parametrize("problema", ["sha", "sumiu", "grande", "quarentena"])
def test_anexo_sem_integridade_vira_pendencia_com_o_tipo(problema: str) -> None:
    class CRM(CRMFicticio):
        def baixar(self, tenant: UUID, pedido: UUID, documento: UUID) -> bytes:
            if self.ids[documento] == "contrato_social":
                if problema == "sumiu":
                    raise FileNotFoundError
                if problema == "grande":
                    raise ValueError("tamanho_documento_invalido")
            return super().baixar(tenant, pedido, documento)

    crm = CRM(pedido_ficticio(), leitura_ficticia())
    contrato = crm.snapshot["documentos"][0]
    if problema == "sha":
        contrato["sha256"] = "0" * 64
    if problema == "quarentena":
        contrato["situacao"] = "quarentena"
    assert crm.preparar() == [("integridade", "contrato_social")]
    assert crm.lidos == [] and crm.motivo == "validacao_documental"


def test_explicacao_mostra_divergencias_primeiro_e_conta_o_que_cortou() -> None:
    faltas = [Pendencia(codigo="campo_ausente", campo=f"campo_{n:02}") for n in range(20)]
    divergente = Pendencia(codigo="documento_divergente", campo="comprovante_bancario.conta")
    frase = explicar([*faltas, divergente])
    assert frase.startswith("Pendências: documento_divergente (comprovante_bancario.conta); ")
    assert len(frase) <= 300
    mostradas = frase.count("(")
    assert 0 < mostradas < 21 and frase.endswith(f"; e mais {21 - mostradas}")
    assert explicar([divergente]) == "Pendências: documento_divergente (comprovante_bancario.conta)"


@pytest.mark.parametrize(
    ("status", "devolve"), [(400, True), (401, True), (408, False), (500, False), (None, False)]
)
def test_erro_certo_da_api_devolve_a_reserva(status: int | None, devolve: bool) -> None:
    acertos: list[dict[str, int] | None] = []

    class Falha(Exception):
        status_code = status

    class Orcamento:
        def reservar(self, tenant: UUID, documento: Documento) -> Reserva | None:
            return SimpleNamespace()  # type: ignore[return-value]

        def acertar(self, reserva: Reserva, tokens: dict[str, int] | None) -> None:
            acertos.append(tokens)

    def provedor(_doc: Documento) -> Any:
        raise Falha

    with pytest.raises(Falha):
        ExtracaoOrcada(provedor, Orcamento())(UUID(int=1), SimpleNamespace())  # type: ignore[arg-type]
    assert acertos == [{"entrada": 0, "saida": 0} if devolve else None]


def test_aviso_do_celular_conhece_todos_os_robos() -> None:
    assert set(SEGURADORAS) <= set(NOMES)
    aviso = montar("zurich", "falha_final", "extracao_indisponivel")
    assert aviso.startswith("Robô Zurich: falhou.\nLeitura documental indisponível")


def test_arquivo_valido_recusa_pdf_sem_pagina() -> None:
    doc = Documento(
        id=UUID(int=1),
        tipo="contrato_social",
        mime="application/pdf",
        conteudo=b"",
        sha256="0" * 64,
        evidencias={},
    )
    assert arquivo_valido(doc) is False


def test_preparo_bate_ao_comecar_e_antes_de_cada_leitura(monkeypatch: pytest.MonkeyPatch) -> None:
    crm = CRMFicticio(pedido_ficticio(), leitura_ficticia())
    batidas: list[int] = []
    monkeypatch.setattr(crm, "bater", lambda: batidas.append(len(crm.lidos)), raising=False)
    assert crm.preparar() == []
    assert batidas == [0, 0, 1, 2]


PEDIDO_IA = httpx2.Request("POST", "http://ia.exemplo.test")


def _status(codigo: int) -> anthropic.APIStatusError:
    return anthropic.APIStatusError(
        "falha fictícia", response=httpx2.Response(codigo, request=PEDIDO_IA), body=None
    )


class CRMInstavel(CRMFicticio):
    """A leitura falha com os erros da lista, um por tentativa, e depois funciona."""

    def __init__(self, *erros: Exception) -> None:
        super().__init__(pedido_ficticio(), leitura_ficticia())
        self.erros = list(erros)
        self.batidas = 0

    def bater(self) -> None:
        self.batidas += 1

    def extrair(self, tenant: UUID, documento: Documento) -> dict[str, Evidencia]:
        lido = super().extrair(tenant, documento)
        if self.erros:
            raise self.erros.pop(0)
        return lido


@pytest.fixture
def esperas(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    feitas: list[float] = []
    monkeypatch.setattr("bot_zurich.preparo_crm.time.sleep", feitas.append)
    return feitas


def test_falha_passageira_no_preparo_refaz_so_a_leitura_que_falhou(esperas: list[float]) -> None:
    crm = CRMInstavel(_status(503), anthropic.APITimeoutError(PEDIDO_IA))
    assert crm.preparar() == [] and crm.situacao == "previa_pronta"
    assert esperas == [10.0, 30.0]
    primeiro, *resto = crm.lidos
    assert resto[:2] == [primeiro] * 2 and len(crm.lidos) == 5  # três anexos, um lido 3 vezes
    assert crm.batidas == 1 + len(crm.lidos)  # um ao começar, um por leitura


def test_falha_que_persiste_para_na_terceira_tentativa(esperas: list[float]) -> None:
    crm = CRMInstavel(*[anthropic.APIConnectionError(request=PEDIDO_IA)] * 9)
    crm.preparar()
    assert (crm.situacao, crm.motivo) == ("revisao_manual", "extracao_indisponivel")
    assert esperas == [10.0, 30.0] and len(crm.lidos) == 3


class CRMFalhaPorDocumento(CRMFicticio):
    """A primeira leitura de cada um dos primeiros documentos falha; a segunda funciona."""

    def __init__(self, documentos: int) -> None:
        super().__init__(pedido_ficticio(), leitura_ficticia())
        self.falham = set(list(self.arquivos)[:documentos])

    def extrair(self, tenant: UUID, documento: Documento) -> dict[str, Evidencia]:
        lido = super().extrair(tenant, documento)
        if documento.tipo in self.falham:
            self.falham.remove(documento.tipo)
            raise _status(503)
        return lido


def test_as_duas_esperas_valem_para_a_execucao_inteira(esperas: list[float]) -> None:
    crm = CRMFalhaPorDocumento(2)
    assert crm.preparar() == [] and crm.situacao == "previa_pronta"
    assert esperas == [10.0, 30.0] and len(crm.lidos) == 5
    # no terceiro documento já não há espera: não recomeça de 10 s
    esperas.clear()
    crm = CRMFalhaPorDocumento(3)
    crm.preparar()
    assert (crm.situacao, crm.motivo) == ("revisao_manual", "extracao_indisponivel")
    assert esperas == [10.0, 30.0] and len(crm.lidos) == 5


def _resposta_500(_pedido: httpx2.Request) -> httpx2.Response:
    return httpx2.Response(500, json={"error": {"message": "falha fictícia"}})


def _levantar(tipo: type[httpx2.TransportError]) -> Any:
    def responder(pedido: httpx2.Request) -> httpx2.Response:
        raise tipo("falha fictícia", request=pedido)

    return responder


@pytest.mark.parametrize(
    ("falha", "devolve"),
    [
        (_levantar(httpx2.ConnectError), True),
        (_levantar(httpx2.ConnectTimeout), True),
        (_levantar(httpx2.ReadTimeout), False),
        (_levantar(httpx2.WriteTimeout), False),
        (_levantar(httpx2.ReadError), False),
        (_levantar(httpx2.RemoteProtocolError), False),
        (_resposta_500, False),
    ],
    ids=["conectar", "prazo_conectar", "prazo_ler", "prazo_enviar", "queda", "cortou", "500"],
)
def test_so_a_conexao_que_nao_abriu_devolve_a_reserva(
    falha: Any, devolve: bool, esperas: list[float]
) -> None:
    """Teto para uma leitura; o SDK de verdade monta a causa do erro."""
    crm = CRMFicticio(pedido_ficticio(), leitura_ficticia())
    falhou = False

    class Orcamento:
        livre = True

        def reservar(self, tenant: UUID, documento: Documento) -> Reserva | None:
            if not self.livre:
                return None
            self.livre = False
            return Reserva(tenant, date.today(), Decimal(1))

        def acertar(self, reserva: Reserva, tokens: dict[str, int] | None) -> None:
            self.livre = tokens is not None

    with anthropic.Anthropic(
        api_key="chave-ficticia",
        max_retries=0,
        http_client=httpx2.Client(transport=httpx2.MockTransport(falha)),
    ) as cliente:
        extrator = ExtratorAnthropic(cliente, "modelo-ficticio")

        def provedor(documento: Documento) -> tuple[dict[str, Evidencia], dict[str, int]]:
            nonlocal falhou
            if not falhou:
                falhou = True
                return extrator.extrair(documento)
            return crm.extrair(UUID(int=1), documento), {"entrada": 0, "saida": 0}

        preparar_um(crm, ExtracaoOrcada(provedor, Orcamento()), date.today())
    assert esperas == [10.0]
    if devolve:
        assert crm.situacao == "previa_pronta" and len(crm.lidos) == 3
    else:
        assert crm.motivo == "extracao_indisponivel" and crm.lidos == []


@pytest.mark.parametrize("erro", [_status(400), _status(401), ValueError("orcamento_indisponivel")])
def test_falha_definitiva_nao_se_repete(erro: Exception, esperas: list[float]) -> None:
    crm = CRMInstavel(erro)
    crm.preparar()
    assert crm.motivo == "extracao_indisponivel" and esperas == [] and len(crm.lidos) == 1


@pytest.mark.parametrize("falha", [ConnectionError(), TimeoutError(), _status(503)])
def test_envio_com_falha_de_rede_tem_uma_so_tentativa(
    falha: Exception, esperas: list[float], monkeypatch: pytest.MonkeyPatch
) -> None:
    prontos: list[tuple[Cadastro, list[Documento]]] = []

    def espiar(c: Cadastro, docs: list[Documento]) -> list[dict[str, Any]]:
        prontos.append((c, docs))
        return []

    monkeypatch.setattr("bot_zurich.preparo_crm.montar_previa", espiar)
    CRMFicticio(pedido_ficticio(), leitura_ficticia()).preparar()
    ((cadastro, docs),) = prontos

    class Portal:
        envios = 0

        def abrir(self, _c: Cadastro, _protocolo: str | None) -> None: ...

        def criar(self, _c: Cadastro) -> str:
            return "PROT-FICT"

        def preencher(self, _c: Cadastro, _protocolo: str) -> None: ...

        def anexar(self, _d: Documento, _protocolo: str) -> None: ...

        def enviar(self, _c: Cadastro, _protocolo: str) -> bool:
            self.envios += 1
            raise falha

    portal = Portal()
    journal = Journal(create_engine("sqlite://", poolclass=StaticPool))
    journal.criar_schema()
    for _ in range(2):  # nem na mesma rodada, nem na seguinte
        fim = executar(cadastro, docs, portal, journal, date.today(), autorizado=True)
        assert (fim.situacao, fim.protocolo) == ("reconciliar", "PROT-FICT")
    assert portal.envios == 1 and esperas == []
