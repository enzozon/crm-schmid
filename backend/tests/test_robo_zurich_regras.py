"""Regras do preparo Zurich sem banco: pedido e leitura dos anexos fictícios (spec 036)."""

from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from bot_zurich.extracao import SISTEMA
from bot_zurich.modelos import Documento, Pendencia
from bot_zurich.orcamento_crm import ExtracaoOrcada, Reserva
from bot_zurich.runtime_schmid import explicar
from bot_zurich.validacao import BANCOS_COM_DIGITO, arquivo_valido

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
