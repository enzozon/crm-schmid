"""Spec 025: robô MAPFRE (preparar -> prévia com hash -> aprovação -> enviar -> reconciliar).

Só o TransporteFalso (caixa em memória, destinatário `.invalid`): nenhum e-mail real, nenhuma
chamada de rede. Dados, CPF e CNPJ fictícios. Prints e conversão de imagem sem navegador
(funções falsas), exceto onde marcado `navegador`.
"""

import hashlib
import json
import logging
import re
import uuid
import zipfile
from datetime import timedelta
from email import message_from_bytes, policy
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
from pypdf import PdfReader, PdfWriter
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app.publico.documentos import raiz_uploads
from app.robos import excelsior, finalizar
from app.robos import mapfre as robo
from app.robos import mapfre_email as me
from app.robos.previa import caminho_print
from app.robos.transporte import TransporteDesligado, TransporteFalso
from tests.test_cadastro_db import _alembic
from tests.test_producao_db import Pessoa, entrar
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import interno
from tests.test_publico_pedido import pedido
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites
from tests.test_robo_excelsior import chromium as chromium

# fictícios: CPF com DV válido, endereços em domínio reservado
CPF_ACESSO = "52998224725"
FIXOS = {
    "remetente": "remetente.ficticia@exemplo.invalid",
    "destinatario": "cadastro.ficticio@exemplo.invalid",
    "saudacao": "Bom dia, Fulana!",
    "assunto": "Solicitação de cadastro de corretora",
    "assessoria_nome": "Assessoria Ficticia",
    "assessoria_documento": "11444777000161",
    "agencia_cadastro": "AG-FICT-1",
    "descricao_solicitacao": "Cadastro de corretora ficticia",
    "deseja_email_contato": "Sim",
}
SOCIO = {
    "responsavel": True,
    "nome": "Pessoa Acesso Ficticia",
    "cpf": CPF_ACESSO,
    "email": "acesso.ficticio@exemplo.invalid",
    "celular": "27911112222",
}
NOMES_FICHA = [
    "nomeCorretora",
    "cnpjCorretora",
    "susep",
    "cep",
    "endereco",
    "numeroEndereco",
    "bairroEndereco",
    "cidadeEndereco",
    "complementoEndereco",
    "ufEndereco",
    "telefone",
    "email",
    "agenciaCadastro",
    "banco",
    "agencia",
    "numero_conta",
    "cnpjAssessoria",
    "nomeAssessoria",
    "descricaoSolicitacao",
    "desejaEmailContato",
    "emailAdicionalContato",
]
PEDIDO_EXTRA = {
    "logradouro": "Rua Ficticia",
    "numero": "100",
    "bairro": "Bairro Ficticio",
    "inscricao_municipal": "IM-FICT-1",
    "telefone": "2733334444",
    "contato_nome": "Contato Ficticio",
}
PNG_FALSO = b"\x89PNG\r\n\x1a\nfalso"


def pdf(paginas: int = 1) -> bytes:
    escritor = PdfWriter()
    for _ in range(paginas):
        escritor.add_blank_page(width=200, height=200)
    saida = BytesIO()
    escritor.write(saida)
    return saida.getvalue()


def foto(_html: str) -> bytes:
    return PNG_FALSO


def converter(_dados: bytes, _mime: str) -> bytes:
    return pdf(1)


def _owner(owner_engine: Engine, sql: str, **params: Any) -> Any:
    with owner_engine.begin() as conn:
        return conn.execute(text(sql), params)


def documento(
    owner_engine: Engine, par: str, tipo: str, conteudo: bytes, mime: str = me.PDF
) -> Path:
    """Documento ok no storage temporário (CRM_RAIZ do conftest), com tamanho e SHA-256."""
    linha = _owner(
        owner_engine,
        "SELECT tenant_id, pedido_id FROM pedido_seguradoras WHERE id = :p",
        p=par,
    ).one()
    chave = f"{linha.tenant_id}/{uuid.uuid4()}"
    caminho = raiz_uploads() / chave
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_bytes(conteudo)
    _owner(
        owner_engine,
        "INSERT INTO pedido_documentos (tenant_id, pedido_id, tipo, storage_chave, mime, tamanho,"
        " sha256, situacao) VALUES (:t, :p, :tipo, :c, :m, :n, :h, 'ok')",
        t=linha.tenant_id,
        p=linha.pedido_id,
        tipo=tipo,
        c=chave,
        m=mime,
        n=len(conteudo),
        h=hashlib.sha256(conteudo).digest(),
    )
    return caminho


def config(owner_engine: Engine, **mudar: Any) -> None:
    fixos = {**FIXOS, **mudar}
    _owner(
        owner_engine,
        "UPDATE seguradora_config SET valores_fixos = CAST(:f AS jsonb), versao = versao + 1"
        " WHERE seguradora = 'mapfre'",
        f=json.dumps({k: v for k, v in fixos.items() if v is not None}),
    )


@pytest.fixture
def par(portal: TestClient, tenant: uuid.UUID, owner_engine: Engine) -> str:
    resposta = portal.post("/publico/pedidos", json=pedido(seguradoras=("mapfre",)))
    assert resposta.status_code == 201, resposta.text
    sets = ", ".join(f"{c} = :{c}" for c in PEDIDO_EXTRA)
    _owner(owner_engine, f"UPDATE pedidos_cadastro SET {sets}", **PEDIDO_EXTRA)
    config(owner_engine)
    _owner(owner_engine, "DELETE FROM pedido_socios")
    _owner(
        owner_engine,
        "INSERT INTO pedido_socios (tenant_id, pedido_id, ordem, tipo, responsavel, cpf, nome,"
        " nascimento, rg, rg_orgao, rg_uf, rg_emissao, quota, celular, email, cep, logradouro,"
        " numero, bairro, cidade, uf)"
        " SELECT tenant_id, id, 1, 'sem_susep', :responsavel, :cpf, :nome, '1980-01-01',"
        " 'RG-FICT', 'SSP', 'ES', '2000-01-01', 100, :celular, :email, '01001000',"
        " 'Rua Ficticia', '1', 'Centro', 'Cidade Ficticia', 'ES' FROM pedidos_cadastro",
        **SOCIO,
    )
    _owner(owner_engine, "UPDATE pedido_seguradoras SET status = 'pronto_para_envio'")
    par_id = str(
        _owner(
            owner_engine, "SELECT id FROM pedido_seguradoras WHERE seguradora = 'mapfre'"
        ).scalar_one()
    )
    documento(owner_engine, par_id, "cartao_cnpj", pdf())
    documento(owner_engine, par_id, "comprovante_susep", pdf())
    documento(owner_engine, par_id, "contrato_social", pdf(2))
    return par_id


@pytest.fixture
def disparado(par: str, equipe: dict[str, Pessoa]) -> str:
    resposta = interno(equipe["gestor"]).post(f"/cadastros/pares/{par}/robo")
    assert resposta.status_code == 201, resposta.text
    return par


@pytest.fixture
def pronta(disparado: str, owner_engine: Engine) -> str:
    assert robo.preparar_um(owner_engine, foto, converter=converter) == "previa_pronta"
    return disparado


def test_preparo_bate_o_ponto_a_cada_passo(
    disparado: str, owner_engine: Engine, batidas: list[str]
) -> None:
    assert robo.preparar_um(owner_engine, foto, converter=converter) == "previa_pronta"
    passos = execucao(owner_engine, "preparar")["tempos"][0]["passos"]
    assert batidas == ["mapfre"] * len(passos) and len(passos) > 3


def ligar(owner_engine: Engine, canario_ok: bool = True) -> None:
    """Envio real e canário verdes sem mudar a versão da config (não invalida a prévia)."""
    _owner(owner_engine, "UPDATE seguradora_config SET envio_real_ativo = true")
    _owner(
        owner_engine,
        "SELECT robo_registrar_canario(tenant_id, 'mapfre', :s, :ok, true, '{}', NULL)"
        " FROM seguradora_config WHERE seguradora = 'mapfre'",
        s="ok" if canario_ok else "falha",
        ok=canario_ok,
    )


def previa_de(pessoa: Pessoa, par_id: str) -> dict[str, Any]:
    resposta = interno(pessoa).get(f"/cadastros/pares/{par_id}/previa")
    assert resposta.status_code == 200, resposta.text
    return dict(resposta.json())


@pytest.fixture
def aprovada(pronta: str, owner_engine: Engine, equipe: dict[str, Pessoa]) -> str:
    ligar(owner_engine)
    previa = previa_de(equipe["gestor"], pronta)
    resposta = interno(equipe["gestor"]).post(
        f"/cadastros/pares/{pronta}/robo/confirmar",
        json={"execucao_previa_id": previa["id"], "previa_hash": previa["previa_sha256"]},
    )
    assert resposta.status_code == 202, resposta.text
    return pronta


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


# --- preparar ---


def test_preparar_monta_previa_com_email_ficha_anexos_e_prints(
    pronta: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    exe = execucao(owner_engine, "preparar")
    previa = exe["previa"]
    por_etapa = {n: [c for c in previa if c["etapa"] == n] for n in (1, 2, 3, 4)}
    email = {c["campo"]: c["valor"] for c in por_etapa[1]}
    assert email["de"] == FIXOS["remetente"] and email["para"] == FIXOS["destinatario"]
    assert email["assunto"] == FIXOS["assunto"]
    assert email["corpo"].startswith("Bom dia, Fulana!")
    assert "CPF: 529.982.247-25" in email["corpo"]
    assert me.TITULO_ACESSO in email["corpo"]
    assert [c["campo"] for c in por_etapa[2]] == [
        "razao_social",
        "cnpj",
        "susep",
        "acesso_nome",
        "acesso_cpf",
        "acesso_email",
        "acesso_telefone",
    ]
    assert len(por_etapa[3]) == 21
    assert [c["campo"] for c in por_etapa[4]] == list(me.ANEXOS)
    pasta = robo.pasta_anexos(exe["id"])
    for anexo in por_etapa[4]:
        dados = (pasta / anexo["campo"]).read_bytes()
        assert anexo["valor"] == hashlib.sha256(dados).hexdigest()
        assert anexo["tamanho"] == len(dados)
    assert len(PdfReader(BytesIO((pasta / "contrato_social.pdf").read_bytes())).pages) == 2
    ficha = load_workbook(BytesIO((pasta / me.FICHA).read_bytes()))[me.ABA_FICHA]
    assert [ficha.cell(row=1, column=i).value for i in range(1, 22)] == NOMES_FICHA
    assert ficha.cell(row=2, column=1).value == "Corretora Ficticia Ltda"
    assert exe["prints"] == ["email", "ficha"]
    assert caminho_print(exe["id"], 1).read_bytes() == PNG_FALSO
    assert {p["passo"] for p in exe["tempos"][0]["passos"]} >= {"snapshot", "email", "prints"}

    gestor = previa_de(equipe["gestor"], pronta)
    assert gestor["situacao"] == "previa_pronta" and gestor["prints"] == ["email", "ficha"]
    adm = previa_de(equipe["administrativo"], pronta)
    mascarados = {c["campo"]: c["valor"] for c in adm["previa"]}
    for valor in (CPF_ACESSO, "529.982.247-25", "27911112222", "acesso.ficticio", "2733334444"):
        assert valor not in json.dumps(adm["previa"], ensure_ascii=False)
    assert mascarados["corpo"] == "•••" and mascarados["acesso_cpf"].startswith("•••")
    assert adm["prints"] == exe["prints"]  # #370: internos veem os prints


def _modelo(cabecalhos: list[str], aba_nome: str = "Formulário") -> Workbook:
    livro = Workbook()
    aba = livro.active
    assert aba is not None
    aba.title = aba_nome
    aba.append(cabecalhos)
    return livro


def _bytes(livro: Workbook) -> bytes:
    saida = BytesIO()
    livro.save(saida)
    return saida.getvalue()


def test_colunas_da_ficha_sao_as_21_da_emenda_na_ordem() -> None:
    assert [r for _, r in me.COLUNAS] == NOMES_FICHA
    assert me.ABA_FICHA == "Formulário"


def test_ficha_a_partir_do_modelo_ficticio(
    disparado: str, owner_engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cabecalhos = [f"{nome} * (id{i})" for i, nome in enumerate(NOMES_FICHA)]
    modelo = _modelo(cabecalhos)
    modelo["Formulário"]["A5"] = "rodapé do modelo fictício"
    caminho = tmp_path / "modelo-ficticio.xlsx"
    modelo.save(caminho)
    monkeypatch.setenv("MAPFRE_FICHA_MODELO", str(caminho))
    assert robo.preparar_um(owner_engine, foto, converter=converter) == "previa_pronta"
    gerada = robo.pasta_anexos(execucao(owner_engine, "preparar")["id"]) / me.FICHA
    ficha = load_workbook(BytesIO(gerada.read_bytes()))[me.ABA_FICHA]
    assert ficha["A5"].value == "rodapé do modelo fictício"
    assert [ficha.cell(row=1, column=i).value for i in range(1, 22)] == cabecalhos
    assert re.fullmatch(r"\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}", str(ficha.cell(row=2, column=2).value))
    valores = {r: ficha.cell(row=2, column=i).value for i, r in enumerate(NOMES_FICHA, start=1)}
    assert valores["agenciaCadastro"] == "AG-FICT-1"
    assert valores["descricaoSolicitacao"] == FIXOS["descricao_solicitacao"]
    assert valores["desejaEmailContato"] == "Sim"
    assert not valores["emailAdicionalContato"]


@pytest.mark.parametrize(
    ("cabecalhos", "aba"),
    [
        (["Outra coluna"], "Formulário"),
        (NOMES_FICHA, "Formulário 2"),
        ([*NOMES_FICHA, "coluna a mais"], "Formulário"),
    ],
)
def test_modelo_errado_e_config_incompleta(cabecalhos: list[str], aba: str) -> None:
    linhas = me.linhas_ficha(robo.FICTICIO)
    with pytest.raises(me.Recusa, match="config_incompleta"):
        me.gerar_ficha(linhas, _bytes(_modelo(cabecalhos, aba)))


def _pacote(socios: list[dict[str, Any]]) -> me.Pacote:
    snap = {**robo.FICTICIO, "socios": socios, "config": {"valores_fixos": FIXOS}}
    return me.montar_pacote(snap, {n: b"x" for n in me.ANEXOS[1:]}, b"ficha")


def test_bloco_de_acesso_vem_do_socio_responsavel() -> None:
    outro = {**SOCIO, "responsavel": False, "nome": "Outro Socio Ficticio"}
    corpo = _pacote([outro, SOCIO]).corpo
    assert "NOME: Pessoa Acesso Ficticia" in corpo and "Outro Socio" not in corpo
    assert "CPF: 529.982.247-25" in corpo and "TELEFONE: 27911112222" in corpo
    assert "E-MAIL: acesso.ficticio@exemplo.invalid" in corpo


@pytest.mark.parametrize(
    "socios",
    [
        [],
        [{**SOCIO, "responsavel": False}],
        [{**SOCIO, "nome": ""}],
        [{**SOCIO, "cpf": None}],
        [{**SOCIO, "cpf": "12345678900"}],
        [{**SOCIO, "email": " "}],
        [{**SOCIO, "celular": None}],
        [{**SOCIO, "nome": "linha 1\nCPF: outra"}],
        [{**SOCIO, "email": "sem-arroba"}],
        [{**SOCIO, "celular": "(27) 9111-222"}],
        [{**SOCIO, "celular": "nao informado"}],
    ],
)
def test_socio_responsavel_incompleto(socios: list[dict[str, Any]]) -> None:
    with pytest.raises(me.Recusa, match="socio_responsavel_incompleto"):
        _pacote(socios)


@pytest.mark.parametrize(
    "sql",
    ["DELETE FROM pedido_socios", "UPDATE pedido_socios SET celular = ''"],
)
def test_preparo_sem_socio_responsavel_vai_para_revisao(
    disparado: str, owner_engine: Engine, sql: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(robo, "fotografar_html", foto)
    _owner(owner_engine, sql)
    assert robo.preparar_um(owner_engine, foto, converter=converter) == "revisao_manual"
    exe = execucao(owner_engine, "preparar")
    assert exe["motivo"] == "socio_responsavel_incompleto" and exe["previa"] is None
    assert not robo.pasta_anexos(exe["id"]).exists()
    assert "sócio responsável" in exe["diagnostico"]["explicacao_pt"]
    rotulo = "Celular (sócio 1)" if sql.startswith("UPDATE") else "Sócio responsável"
    assert [campo["rotulo"] for campo in exe["diagnostico"]["campos"]] == [rotulo]
    assert _owner(
        owner_engine, "SELECT prints FROM robo_rodadas WHERE robo='mapfre'"
    ).scalar_one() == ["1.png"]


def test_falha_ao_fotografar_preserva_o_preparo(
    disparado: str, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    def falha(_html: str) -> bytes:
        raise RuntimeError("falha fictícia do navegador")

    monkeypatch.setattr(robo, "fotografar_html", falha)
    assert robo.preparar_um(owner_engine, falha, converter=converter) == "previa_pronta"
    exe = execucao(owner_engine, "preparar")
    assert exe["previa"] and exe["prints"] is None
    assert (
        _owner(owner_engine, "SELECT prints FROM robo_rodadas WHERE robo='mapfre'").scalar_one()
        == []
    )


@pytest.mark.parametrize(
    ("fixos", "socios", "motivo"),
    [
        ({**FIXOS, "agencia_cadastro": ""}, [SOCIO], "config_incompleta"),
        (FIXOS, [], "socio_responsavel_incompleto"),
    ],
)
def test_montar_confere_config_e_socio_antes_da_ficha(
    fixos: dict[str, Any], socios: list[dict[str, Any]], motivo: str
) -> None:
    pedido_sem_cep = {**robo.FICTICIO["pedido"], "cep": ""}
    snap = {
        **robo.FICTICIO,
        "pedido": pedido_sem_cep,
        "socios": socios,
        "config": {"valores_fixos": fixos},
    }
    docs = [me.Documento(tipo, me.PDF, pdf()) for tipo in me.DOCUMENTOS]
    with pytest.raises(excelsior.Parada) as parada:
        robo.montar(snap, docs, converter)
    assert parada.value.motivo == motivo


@pytest.mark.parametrize("email", ["sem-arroba", "a@exemplo.invalid\nBcc: x", 1])
def test_email_adicional_contato_invalido(email: Any) -> None:
    with pytest.raises(me.Recusa, match="config_incompleta"):
        me.conferir_fixos({**FIXOS, "email_adicional_contato": email})
    me.conferir_fixos({**FIXOS, "email_adicional_contato": ""})
    me.conferir_fixos({**FIXOS, "email_adicional_contato": "extra@exemplo.invalid"})


def test_chaves_antigas_de_acesso_na_config_sao_ignoradas() -> None:
    me.conferir_fixos({**FIXOS, "acesso_cpf": "12345678900", "acesso_email": "x"})


def test_documentos_juntados_convertidos_e_recusados() -> None:
    docs = [
        me.Documento("contrato_social", me.PDF, pdf(1)),
        me.Documento("contrato_social", me.PDF, pdf(2)),
        me.Documento("cartao_cnpj", "image/jpeg", b"jpeg-ficticio"),
        me.Documento("comprovante_susep", me.PDF, pdf(1)),
    ]
    anexos = me.montar_documentos(docs, converter)
    assert len(PdfReader(BytesIO(anexos["contrato_social.pdf"])).pages) == 3
    assert set(anexos) == set(me.DOCUMENTOS.values())
    with pytest.raises(me.Recusa, match="documento_ausente"):
        me.montar_documentos(docs[:3], converter)
    truncado = [*docs[:3], me.Documento("comprovante_susep", me.PDF, pdf(1)[:40])]
    with pytest.raises(me.Recusa, match="documento_ilegivel"):
        me.montar_documentos(truncado, converter)


def test_documento_repetido_entra_uma_vez_no_anexo() -> None:
    contrato, alteracao = pdf(1), pdf(2)
    fotos = iter(range(1, 5))

    def converter_variavel(_dados: bytes, _mime: str) -> bytes:
        return pdf(next(fotos))  # a conversão da mesma foto nem sempre dá os mesmos bytes

    docs = [
        me.Documento("contrato_social", me.PDF, contrato),
        me.Documento("contrato_social", me.PDF, contrato),
        me.Documento("cartao_cnpj", "image/jpeg", b"jpeg-ficticio"),
        me.Documento("cartao_cnpj", "image/jpeg", b"jpeg-ficticio"),
        me.Documento("comprovante_susep", me.PDF, contrato),
    ]
    anexos = me.montar_documentos(docs, converter_variavel)
    assert anexos["contrato_social.pdf"] == anexos["cartao_susep.pdf"] == contrato
    assert len(PdfReader(BytesIO(anexos["cartao_cnpj.pdf"])).pages) == 1
    # diferentes seguem juntos, na ordem
    juntado = PdfReader(BytesIO(me._juntar([contrato, alteracao, contrato])))
    assert len(juntado.pages) == 3


@pytest.mark.parametrize(
    ("mudar", "motivo"),
    [
        ({"agencia_cadastro": None}, "config_incompleta"),
        ({"descricao_solicitacao": " "}, "config_incompleta"),
        ({"deseja_email_contato": None}, "config_incompleta"),
        ({"destinatario": "sem-arroba"}, "config_incompleta"),
        ({"saudacao": "linha 1\nlinha 2"}, "config_incompleta"),
    ],
)
def test_config_incompleta_para_antes_dos_arquivos(
    disparado: str,
    owner_engine: Engine,
    mudar: dict[str, Any],
    motivo: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.robos.historico.fotografar_rodada", lambda *_: PNG_FALSO)
    config(owner_engine, **mudar)
    assert robo.preparar_um(owner_engine, foto, converter=converter) == "revisao_manual"
    exe = execucao(owner_engine, "preparar")
    assert exe["motivo"] == motivo and exe["previa"] is None and exe["prints"] == ["parada"]
    assert not robo.pasta_anexos(exe["id"]).exists()
    assert exe["diagnostico"]["explicacao_pt"].startswith("Falta destinatário")


def test_documento_alterado_no_storage(disparado: str, owner_engine: Engine) -> None:
    chave = _owner(
        owner_engine, "SELECT storage_chave FROM pedido_documentos WHERE tipo = 'cartao_cnpj'"
    ).scalar_one()
    (raiz_uploads() / chave).write_bytes(pdf(3))
    assert robo.preparar_um(owner_engine, foto, converter=converter) == "revisao_manual"
    assert execucao(owner_engine, "preparar")["motivo"] == "documento_alterado"


def test_sem_documento_e_pedido_duplicado(disparado: str, owner_engine: Engine) -> None:
    _owner(owner_engine, "DELETE FROM pedido_documentos WHERE tipo = 'comprovante_susep'")
    assert robo.preparar_um(owner_engine, foto, converter=converter) == "revisao_manual"
    assert execucao(owner_engine, "preparar")["motivo"] == "documento_ausente"


def test_worker_da_excelsior_nao_pega_o_par_mapfre(disparado: str, owner_engine: Engine) -> None:
    assert excelsior.processar_um(owner_engine, lambda _snap: []) is None
    assert execucao(owner_engine, "preparar")["situacao"] == "pendente"


def test_mudanca_depois_da_previa_invalida_e_recusa_aprovacao(
    pronta: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    ligar(owner_engine)
    previa = previa_de(equipe["gestor"], pronta)
    _owner(owner_engine, "UPDATE pedido_socios SET nome = 'Outra Pessoa Ficticia'")
    assert previa_de(equipe["gestor"], pronta)["invalidada"] is True
    resposta = interno(equipe["gestor"]).post(
        f"/cadastros/pares/{pronta}/robo/confirmar",
        json={"execucao_previa_id": previa["id"], "previa_hash": previa["previa_sha256"]},
    )
    assert resposta.status_code == 409 and resposta.json() == {"detail": "hash_divergente"}


# --- enviar ---


def test_envio_feliz_sai_uma_vez_com_message_id_fixo(
    aprovada: str, owner_engine: Engine, equipe: dict[str, Pessoa], batidas: list[str]
) -> None:
    caixa = TransporteFalso()
    assert robo.enviar_um(owner_engine, caixa) == "enviado"
    assert batidas == ["mapfre"] * 2  # R16: antes de cada consulta à caixa
    assert robo.enviar_um(owner_engine, caixa) is None
    with owner_engine.connect() as conn:
        (rodada,) = conn.execute(
            text(
                "SELECT tenant_id, resumo FROM robo_rodadas"
                " WHERE robo = 'mapfre' AND resumo LIKE 'envio:%'"
            )
        ).all()
    assert rodada.tenant_id == equipe["gestor"].tenant
    assert len(caixa.enviados) == 1 and not caixa.rascunhos
    exe = execucao(owner_engine, "finalizar")
    mensagem = message_from_bytes(caixa.enviados[0], policy=policy.default)
    assert mensagem["Message-ID"] == me.message_id(exe["id"]) == exe["protocolo_seguradora"]
    assert mensagem["X-CRM-Execucao"] == str(exe["id"])
    assert status_par(owner_engine, aprovada) == ("enviado", me.message_id(exe["id"]))
    previa = {c["campo"]: c for c in execucao(owner_engine, "preparar")["previa"]}
    anexos = {p.get_filename(): p.get_content() for p in mensagem.iter_attachments()}
    assert list(anexos) == list(me.ANEXOS)
    for nome, dados in anexos.items():
        assert hashlib.sha256(dados).hexdigest() == previa[nome]["valor"]
    corpo = mensagem.get_body(("plain",))
    assert corpo is not None
    assert corpo.get_content().replace("\r\n", "\n").strip() == previa["corpo"]["valor"]
    assert exe["intencao_clique_em"] is not None
    assert caixa.chamadas.index("criar_rascunho") < caixa.chamadas.index("enviar_rascunho")


def test_dados_mudaram_depois_da_aprovacao_aborta_sem_enviar(
    aprovada: str, owner_engine: Engine
) -> None:
    caixa = TransporteFalso()
    _owner(owner_engine, "UPDATE pedidos_cadastro SET susep = 'SUSEP-OUTRA'")
    assert robo.enviar_um(owner_engine, caixa) == "abortada"
    exe = execucao(owner_engine, "finalizar")
    assert exe["motivo"] == "hash_divergente" and exe["intencao_clique_em"] is None
    assert caixa.enviados == [] and "criar_rascunho" not in caixa.chamadas
    assert status_par(owner_engine, aprovada)[0] == "pronto_para_envio"
    assert exe["diagnostico"]["explicacao_pt"] == "Os dados mudaram depois da prévia aprovada."


def test_anexo_guardado_trocado_aborta(aprovada: str, owner_engine: Engine) -> None:
    preparo = execucao(owner_engine, "preparar")
    (robo.pasta_anexos(preparo["id"]) / "cartao_cnpj.pdf").write_bytes(pdf(4))
    caixa = TransporteFalso()
    assert robo.enviar_um(owner_engine, caixa) == "abortada"
    assert execucao(owner_engine, "finalizar")["motivo"] == "hash_divergente"
    assert caixa.enviados == []


@pytest.mark.parametrize(
    ("modo", "motivo"),
    [("timeout_antes", "transporte_fora"), ("auth_revogado", "transporte_auth")],
)
def test_falha_antes_da_intencao_nao_envia(
    aprovada: str, owner_engine: Engine, modo: Any, motivo: str
) -> None:
    caixa = TransporteFalso(modo=modo)
    assert robo.enviar_um(owner_engine, caixa) == "abortada"
    exe = execucao(owner_engine, "finalizar")
    assert exe["motivo"] == motivo and exe["intencao_clique_em"] is None
    assert caixa.enviados == [] and not caixa.rascunhos
    assert status_par(owner_engine, aprovada)[0] == "pronto_para_envio"


def test_destinatario_fora_do_teste_e_recusado_antes_do_envio(
    pronta: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    # a caixa falsa só aceita `.invalid`; a config é a do preparo, então muda antes de preparar
    config(owner_engine, destinatario="alguem@exemplo.com")
    _owner(owner_engine, "DELETE FROM robo_execucoes")
    assert interno(equipe["gestor"]).post(f"/cadastros/pares/{pronta}/robo").status_code == 201
    assert robo.preparar_um(owner_engine, foto, converter=converter) == "previa_pronta"
    ligar(owner_engine)
    previa = previa_de(equipe["gestor"], pronta)
    interno(equipe["gestor"]).post(
        f"/cadastros/pares/{pronta}/robo/confirmar",
        json={"execucao_previa_id": previa["id"], "previa_hash": previa["previa_sha256"]},
    )
    caixa = TransporteFalso()
    assert robo.enviar_um(owner_engine, caixa) == "abortada"
    assert execucao(owner_engine, "finalizar")["motivo"] == "transporte_recusou"
    assert caixa.enviados == []


def test_timeout_depois_do_envio_reconcilia_por_enviados(
    aprovada: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    caixa = TransporteFalso(modo="timeout_depois_enviou")
    assert robo.enviar_um(owner_engine, caixa) == "envio_indeterminado"
    exe = execucao(owner_engine, "finalizar")
    assert exe["motivo"] == "envio_sem_confirmacao"
    assert status_par(owner_engine, aprovada)[0] == "envio_indeterminado"
    cedo = exe["concluido_em"] + timedelta(seconds=30)
    assert robo.reconciliar(owner_engine, caixa, agora=cedo) == 0
    assert robo.reconciliar(owner_engine, caixa, agora=cedo + timedelta(minutes=1)) == 1
    exe = execucao(owner_engine, "finalizar")
    assert (exe["situacao"], exe["motivo"]) == ("enviado", "reconciliado_auto")
    assert status_par(owner_engine, aprovada) == ("enviado", me.message_id(exe["id"]))
    assert len(caixa.enviados) == 1
    final = interno(equipe["gestor"]).get(f"/cadastros/pares/{aprovada}/finalizacao").json()
    assert [b["achado"] for b in final["reconciliacao_busca"]] == [True]


def test_sem_envio_nunca_reenvia_e_fica_com_o_humano(
    aprovada: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    caixa = TransporteFalso(modo="timeout_depois_nao_enviou")
    assert robo.enviar_um(owner_engine, caixa) == "envio_indeterminado"
    fim = execucao(owner_engine, "finalizar")["concluido_em"]
    for minutos in (1, 5, 15, 60):
        assert robo.reconciliar(owner_engine, caixa, agora=fim + timedelta(minutes=minutos)) == 0
    assert robo.enviar_um(owner_engine, caixa) is None
    assert caixa.enviados == [] and caixa.chamadas.count("enviar_rascunho") == 1
    final = interno(equipe["gestor"]).get(f"/cadastros/pares/{aprovada}/finalizacao").json()
    assert [b["achado"] for b in final["reconciliacao_busca"]] == [False, False, False]
    resposta = interno(equipe["gestor"]).post(
        f"/cadastros/pares/{aprovada}/reconciliar",
        json={"para": "pronto_para_envio", "observacao": "conferido: não está em Enviados"},
    )
    assert resposta.status_code == 200, resposta.text
    assert status_par(owner_engine, aprovada)[0] == "pronto_para_envio"


def test_recusa_definitiva_depois_da_intencao_fica_indeterminado(
    aprovada: str, owner_engine: Engine
) -> None:
    assert robo.enviar_um(owner_engine, TransporteFalso(modo="recusa_4xx")) == "envio_indeterminado"
    assert execucao(owner_engine, "finalizar")["motivo"] == "transporte_recusou"


def test_rascunho_de_envio_abortado_e_apagado(aprovada: str, owner_engine: Engine) -> None:
    caixa = TransporteFalso()
    caixa.rascunhos["rascunho-orfao"] = b"x"
    exe = execucao(owner_engine, "finalizar")
    _owner(
        owner_engine,
        "UPDATE robo_execucoes SET situacao = 'abortada', provedor_rascunho_id = 'rascunho-orfao'"
        " WHERE id = :id",
        id=exe["id"],
    )
    assert robo.limpar_rascunhos(owner_engine, caixa) == 1
    assert not caixa.rascunhos
    assert execucao(owner_engine, "finalizar")["provedor_rascunho_id"] is None


def test_pausa_depois_do_rascunho_devolve_a_fila_e_apaga(
    aprovada: str, owner_engine: Engine
) -> None:
    caixa = TransporteFalso()
    criar = caixa.criar_rascunho

    def pausar_e_criar(eml: bytes) -> str:
        _owner(owner_engine, "UPDATE seguradora_config SET robo_pausado_motivo = 'teste'")
        return criar(eml)

    caixa.criar_rascunho = pausar_e_criar  # type: ignore[method-assign]
    assert robo.enviar_um(owner_engine, caixa) == "pendente"
    assert not caixa.rascunhos
    exe = execucao(owner_engine, "finalizar")
    assert (exe["situacao"], exe["motivo"], exe["diagnostico"]) == ("pendente", None, None)
    assert robo.limpar_rascunhos(owner_engine, caixa) == 1
    assert robo.enviar_um(owner_engine, caixa) is None
    caixa.criar_rascunho = criar  # type: ignore[method-assign]
    _owner(owner_engine, "UPDATE seguradora_config SET robo_pausado_motivo = NULL")
    assert robo.enviar_um(owner_engine, caixa) == "enviado"


def test_log_nao_leva_dados_pessoais(
    disparado: str,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    assert robo.preparar_um(owner_engine, foto, converter=converter) == "previa_pronta"
    ligar(owner_engine)
    previa = previa_de(equipe["gestor"], disparado)
    interno(equipe["gestor"]).post(
        f"/cadastros/pares/{disparado}/robo/confirmar",
        json={"execucao_previa_id": previa["id"], "previa_hash": previa["previa_sha256"]},
    )
    assert robo.enviar_um(owner_engine, TransporteFalso()) == "enviado"
    texto = caplog.text
    for valor in (CPF_ACESSO, "529.982.247-25", "27911112222", "exemplo.invalid", "Fulana"):
        assert valor not in texto


# --- canário, transporte e permissões ---


def test_canario(par: str, owner_engine: Engine) -> None:
    def ok() -> bool:
        return bool(
            _owner(
                owner_engine,
                "SELECT robo_canario_ok(tenant_id, 'mapfre') FROM seguradora_config"
                " WHERE seguradora = 'mapfre'",
            ).scalar_one()
        )

    assert robo.verificar_canario(owner_engine, TransporteDesligado(), foto) == (0, True)
    assert not ok()
    assert robo.verificar_canario(owner_engine, TransporteFalso(), foto) == (1, True)
    assert ok()
    assert robo.verificar_canario(owner_engine, TransporteFalso(modo="auth_revogado"), foto) == (
        1,
        False,
    )
    assert not ok()


def test_permissoes_e_isolamento(pronta: str, equipe: dict[str, Pessoa]) -> None:
    assert interno(equipe["comercial"]).post(f"/cadastros/pares/{pronta}/robo").status_code == 403
    assert interno(equipe["comercial"]).get(f"/cadastros/pares/{pronta}/previa").status_code == 403
    outro = interno(equipe["gestor_t2"])
    assert outro.get(f"/cadastros/pares/{pronta}/previa").status_code == 404
    assert outro.get(f"/cadastros/pares/{pronta}/finalizacao").status_code == 404
    assert outro.post(f"/cadastros/pares/{pronta}/robo").status_code == 404
    config_outro = outro.get("/cadastros/config").json()
    assert CPF_ACESSO not in json.dumps(config_outro)
    adm = interno(equipe["administrativo"]).get("/cadastros/config").json()
    assert CPF_ACESSO not in json.dumps(adm)


@pytest.mark.navegador
def test_prints_e_conversao_no_navegador(chromium: None) -> None:
    png = robo.fotografar_html("<p>e-mail ficticio</p>")
    assert png.startswith(b"\x89PNG")
    from PIL import Image

    imagem = BytesIO()
    Image.new("RGB", (40, 30), "white").save(imagem, "PNG")
    convertido = robo.imagem_para_pdf(imagem.getvalue(), "image/png")
    me.validar_pdf(convertido)


# --- revisão da #282 ---


@pytest.mark.parametrize(
    "valor", ['=HYPERLINK("http://exemplo.invalid","x")', "+5511", "-1+2", "@SOMA(A1)", "=1+1"]
)
def test_ficha_grava_tudo_como_texto(valor: str) -> None:
    linhas = [(c, r, valor) for c, r in me.COLUNAS]
    gerada = me.gerar_ficha(linhas)
    aba = load_workbook(BytesIO(gerada))[me.ABA_FICHA]
    for coluna in range(1, len(me.COLUNAS) + 1):
        celula = aba.cell(row=2, column=coluna)
        assert (celula.value, celula.data_type) == (valor, "s")
    with zipfile.ZipFile(BytesIO(gerada)) as xlsx:
        planilha = next(n for n in xlsx.namelist() if n.startswith("xl/worksheets/sheet"))
        assert b"<f>" not in xlsx.read(planilha)


def test_anexos_tem_teto_de_3_mb_mesmo_com_config_maior() -> None:
    snap = {**robo.FICTICIO, "config": {"valores_fixos": {**FIXOS, "anexos_max_mb": 50}}}
    grande = {n: b"x" * (1024 * 1024) for n in me.ANEXOS[1:]}
    with pytest.raises(me.Recusa, match="anexos_grandes"):
        me.montar_pacote(snap, grande, b"ficha")
    pequeno = {n: b"x" * 1024 for n in me.ANEXOS[1:]}
    assert me.montar_pacote(snap, pequeno, b"ficha").anexos
    with pytest.raises(me.Recusa, match="config_incompleta"):
        sem_numero = {"config": {"valores_fixos": {**FIXOS, "anexos_max_mb": "muito"}}}
        me.montar_pacote({**robo.FICTICIO, **sem_numero}, pequeno, b"ficha")


def test_falha_ao_gravar_o_envio_fica_com_o_recuperador(
    aprovada: str, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    def banco_fora(*_args: Any) -> None:
        raise RuntimeError("banco fora")

    monkeypatch.setattr(finalizar, "concluir", banco_fora)
    caixa = TransporteFalso()
    assert robo.enviar_um(owner_engine, caixa) == "lease_perdida"
    assert len(caixa.enviados) == 1
    preparo = execucao(owner_engine, "preparar")
    assert robo.pasta_anexos(preparo["id"]).exists()  # nada apagado sem o registro
    _owner(owner_engine, "UPDATE robo_execucoes SET trava_ate = now() - interval '1 second'")
    assert finalizar.reivindicar(owner_engine, uuid.uuid4(), seguradora="mapfre") is None
    assert execucao(owner_engine, "finalizar")["situacao"] == "envio_indeterminado"
    assert robo.enviar_um(owner_engine, caixa) is None and len(caixa.enviados) == 1


def test_lease_perdida_no_preparo_nao_apaga_os_anexos(
    disparado: str, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    config(owner_engine, assessoria_nome=None)
    exe = execucao(owner_engine, "preparar")
    pasta = robo.pasta_anexos(exe["id"])
    pasta.mkdir(parents=True)
    monkeypatch.setattr(excelsior, "concluir", lambda *_a, **_kw: False)
    assert robo.preparar_um(owner_engine, foto, converter=converter) == "lease_perdida"
    assert pasta.exists()


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT robo_reconciliar_automatico(gen_random_uuid(), '<m@exemplo.invalid>')",
        "SELECT seguradora_tem_robo('mapfre')",
    ],
)
def test_crm_app_nao_executa_funcoes_do_operador(app_engine: Engine, sql: str) -> None:
    with app_engine.connect() as conn, pytest.raises(DBAPIError) as erro:
        conn.execute(text(sql))
    assert getattr(erro.value.orig, "sqlstate", None) == "42501"


def test_descida_da_0052_com_dados(
    par: str, owner_engine: Engine, equipe: dict[str, Pessoa], monkeypatch: pytest.MonkeyPatch
) -> None:
    # A execução é o dado que esta migração precisa preservar ou cancelar.
    with owner_engine.begin() as db:
        entrar(db, equipe["gestor"])
        db.execute(text("SELECT cadastro_disparar_robo(:p)"), {"p": par})
    monkeypatch.delenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", raising=False)
    recusa = _alembic("downgrade", "0051")
    assert recusa.returncode != 0 and "CRM_PERMITIR_DOWNGRADE_COM_DADOS" in recusa.stderr
    assert execucao(owner_engine, "preparar")["situacao"] == "pendente"
    monkeypatch.setenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", "1")
    try:
        assert _alembic("downgrade", "0051").returncode == 0
        exe = execucao(owner_engine, "preparar")
        assert (exe["situacao"], exe["motivo"]) == ("cancelada", "migracao_descida")
    finally:
        sobe = _alembic("upgrade", "head")
        assert sobe.returncode == 0, sobe.stderr


def test_falha_so_do_email_preserva_fila_de_preparo(disparado: str, owner_engine: Engine) -> None:
    robo.verificar_canario(owner_engine, TransporteFalso(modo="auth_revogado"), foto)

    assert robo.preparar_um(owner_engine, foto, converter=converter) == "previa_pronta"
    assert not _owner(
        owner_engine,
        "SELECT robo_canario_ok(tenant_id, 'mapfre') FROM seguradora_config"
        " WHERE seguradora = 'mapfre'",
    ).scalar_one()


def test_falha_da_ficha_cancela_fila_de_preparo(disparado: str, owner_engine: Engine) -> None:
    def falhar(_: str) -> bytes:
        raise ValueError("fixture fictícia inválida")

    robo.verificar_canario(owner_engine, TransporteFalso(), falhar)
    assert robo.preparar_um(owner_engine, foto, converter=converter) is None
    assert (
        _owner(
            owner_engine,
            "SELECT situacao FROM robo_execucoes WHERE par_id = :p",
            p=disparado,
        ).scalar_one()
        == "cancelada"
    )
