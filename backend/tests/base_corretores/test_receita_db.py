"""Enriquecimento pela Receita no banco (spec 011, regra 8). Só dados fictícios."""

import io
import logging
import re
import uuid
from collections import Counter
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import Engine, text

from app import cli
from app.base_corretores.importador import importar
from app.base_corretores.planilha import ler_planilha
from app.base_corretores.receita import enriquecer
from app.logs import configurar_logs
from app.settings import get_settings
from tests.base_corretores.test_importador_db import CARGA, FIXTURE
from tests.fixtures.base_corretores.gerar_planilha import ALFA, BETA, GAMA


def brasil(doc: str, nome: str, situacao: str, cidade: str = "VITORIA") -> dict[str, str]:
    return {
        "razao_social": nome, "nome_fantasia": "F", "municipio": cidade, "bairro": "CENTRO",
        "uf": "ES", "descricao_situacao_cadastral": situacao,
    }  # fmt: skip


def rodar(
    owner_engine: Engine, tenant: uuid.UUID, tmp: Path, respostas: dict[str, dict[str, str]]
) -> Any:
    def handler(req: httpx.Request) -> httpx.Response:
        doc = req.url.path.rstrip("/").split("/")[-1]
        return httpx.Response(200, json=respostas[doc]) if doc in respostas else httpx.Response(404)

    lidas, contatos = ler_planilha(FIXTURE)
    with owner_engine.begin() as conn:
        importar(conn, tenant, lidas, contatos, CARGA)
    return enriquecer(
        owner_engine, tenant, tmp, httpx.Client(transport=httpx.MockTransport(handler)),
        lambda s: None,
    )  # fmt: skip


def consulta(owner_engine: Engine, sql: str, **p: Any) -> list[Any]:
    with owner_engine.begin() as conn:
        return list(conn.execute(text(sql), p).all())


def test_baixada_gera_inativar_sem_mudar_etapa(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    contagem = rodar(
        owner_engine, tenant, tmp_path,
        {ALFA: brasil(ALFA, "ALFA CORRETORA DE SEGUROS LTDA", "Baixada")},
    )  # fmt: skip
    assert contagem["inativar"] == 1 and contagem["nao_consultado"] >= 1
    alfa = consulta(owner_engine, "SELECT * FROM corretores WHERE documento = :d", d=ALFA)[0]
    assert alfa.situacao_receita == "BAIXADA" and alfa.receita_consultada_em is not None
    assert alfa.etapa == "ativo"
    itens = consulta(
        owner_engine, "SELECT tipo FROM fila_revisao WHERE corretor_id = :c", c=alfa.id
    )
    assert [i.tipo for i in itens].count("inativar_receita") == 1


def test_nao_sobrescreve_nome(owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path) -> None:
    respostas = {
        GAMA: brasil(GAMA, "GAMA SEGUROS EIRELI", "Ativa", "VILA VELHA"),
        BETA: brasil(BETA, "BETA CORRETORA", "Ativa", "SERRA"),
    }
    contagem = rodar(owner_engine, tenant, tmp_path, respostas)
    assert contagem["ativa"] == 2 and contagem["divergente"] == 1
    gama = consulta(owner_engine, "SELECT * FROM corretores WHERE documento = :d", d=GAMA)[0]
    assert gama.nome == "GAMA CORRETORA" and gama.razao_social_receita == "GAMA SEGUROS EIRELI"
    itens = consulta(
        owner_engine,
        "SELECT payload FROM fila_revisao WHERE tipo = 'divergencia_receita'",
    )
    assert len(itens) == 1 and list(itens[0].payload["campos"]) == ["nome"]
    # reexecução não duplica o item
    enriquecer(
        owner_engine,
        tenant,
        tmp_path,
        httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500))),
        lambda s: None,
    )
    assert (
        len(consulta(owner_engine, "SELECT 1 FROM fila_revisao WHERE tipo = 'divergencia_receita'"))
        == 1
    )


def test_grava_endereco_sem_tocar_no_cadastro(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    resp = brasil(GAMA, "GAMA CORRETORA", "Ativa", "VILA VELHA") | {
        "descricao_tipo_de_logradouro": "RUA", "logradouro": "FICTICIA", "numero": "12",
        "cep": "29100001",
    }  # fmt: skip
    cadastro = "SELECT cep, logradouro, numero FROM corretores WHERE documento = :d"
    receita = cadastro.replace("cep, logradouro, numero", "cep_receita, logradouro_receita,"
                               " numero_receita")  # fmt: skip
    rodar(owner_engine, tenant, tmp_path, {})
    antes = consulta(owner_engine, cadastro, d=GAMA)
    (tmp_path / f"{GAMA}.json").unlink(missing_ok=True)
    rodar(owner_engine, tenant, tmp_path, {GAMA: resp})
    assert consulta(owner_engine, cadastro, d=GAMA) == antes
    assert tuple(consulta(owner_engine, receita, d=GAMA)[0]) == ("29100001", "RUA FICTICIA", "12")
    assert "FICTICIA" not in caplog.text


ENDERECO = {
    "descricao_tipo_de_logradouro": "AVENIDA", "logradouro": "FICTICIA", "numero": "12",
    "cep": "29100001",
}  # fmt: skip
ANTIGO = ("AVENIDA FICTICIA", "12", "29100001")


@pytest.mark.parametrize(
    ("troca", "esperado", "mantido"),
    [
        # a resposta veio sem rua: os três antigos ficam juntos, e a posição também
        ({"logradouro": "", "numero": "99", "cep": "29100009"}, ANTIGO, 1),
        ({"logradouro": None, "municipio": "Vit\u00f3ria"}, ANTIGO, 1),
        # sem rua em outra cidade ou outra UF: não mistura rua velha com cidade nova
        ({"logradouro": "", "municipio": "SERRA"}, (None, "12", "29100001"), 0),
        ({"logradouro": "", "uf": "RJ"}, (None, "12", "29100001"), 0),
        # outra fonte, mesmo endereço: não regrava
        ({"descricao_tipo_de_logradouro": "", "logradouro": "AV FICTICIA", "numero": "012"},
         ANTIGO, 0),
        # mudou mesmo: grava os três
        ({"numero": "13"}, ("AVENIDA FICTICIA", "13", "29100001"), 0),
        ({"logradouro": "OUTRA"}, ("AVENIDA OUTRA", "12", "29100001"), 0),
    ],
)  # fmt: skip
def test_renovar_nao_perde_endereco_exato(
    owner_engine: Engine,
    tenant: uuid.UUID,
    tmp_path: Path,
    troca: dict[str, Any],
    esperado: tuple[str | None, ...],
    mantido: int,
) -> None:
    resposta = brasil(GAMA, "GAMA CORRETORA", "Ativa") | ENDERECO
    rodar(owner_engine, tenant, tmp_path, {GAMA: resposta})
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO corretor_localizacao (corretor_id, tenant_id, latitude, longitude,"
                " precisao, endereco_hash) SELECT id, tenant_id, -20.3, -40.3, 1, repeat('a', 64)"
                " FROM corretores WHERE documento = :d"
            ),
            {"d": GAMA},
        )

    def handler(req: httpx.Request) -> httpx.Response:
        if not req.url.path.endswith(GAMA):
            return httpx.Response(404)
        return httpx.Response(200, json=resposta | troca)

    cliente = httpx.Client(transport=httpx.MockTransport(handler))
    contagem = enriquecer(owner_engine, tenant, tmp_path, cliente, lambda s: None, renovar=True)
    lido = consulta(
        owner_engine,
        "SELECT logradouro_receita, numero_receita, cep_receita FROM corretores"
        " WHERE documento = :d",
        d=GAMA,
    )
    assert tuple(lido[0]) == esperado
    assert contagem["sem_rua_mantido"] == mantido
    posicoes = consulta(owner_engine, "SELECT 1 FROM corretor_localizacao")
    # cidade, UF ou endereço novo apagam a posição; o resto a mantém
    mudou_cidade = troca.get("municipio") or troca.get("uf")
    assert len(posicoes) == int(esperado == ANTIGO and not mudou_cidade)


def test_nome_bate_com_fantasia_nao_diverge(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    resp = brasil(GAMA, "OUTRA RAZAO SA", "Ativa", "VILA VELHA")
    resp["nome_fantasia"] = "GAMA CORRETORA"
    contagem = rodar(owner_engine, tenant, tmp_path, {GAMA: resp})
    assert contagem["divergente"] == 0


def test_erro_no_segundo_mantem_o_primeiro(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    lidas, contatos = ler_planilha(FIXTURE)
    with owner_engine.begin() as conn:
        importar(conn, tenant, lidas, contatos, CARGA)
    docs = [
        r.documento
        for r in consulta(
            owner_engine, "SELECT documento FROM corretores WHERE tipo = 'pj' ORDER BY id"
        )
    ]

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.rstrip("/").split("/")[-1] == docs[1]:
            raise RuntimeError("falha no segundo")
        return httpx.Response(200, json=brasil("", "X LTDA", "Ativa"))

    with pytest.raises(RuntimeError):
        enriquecer(
            owner_engine, tenant, tmp_path,
            httpx.Client(transport=httpx.MockTransport(handler)), lambda s: None,
        )  # fmt: skip
    primeiro = consulta(
        owner_engine, "SELECT situacao_receita FROM corretores WHERE documento = :d", d=docs[0]
    )
    assert primeiro[0].situacao_receita == "ATIVA"


MUDANCAS = {
    "anonimizado": "UPDATE corretores SET anonimizado_em = now(), documento = NULL"
    " WHERE documento = :d",
    "documento_trocado": "UPDATE corretores SET documento = '11222333000181' WHERE documento = :d",
}


@pytest.mark.parametrize("mudanca", MUDANCAS)
def test_mudou_durante_consulta_nao_grava_nem_cria_revisao(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path, mudanca: str
) -> None:
    lidas, contatos = ler_planilha(FIXTURE)
    with owner_engine.begin() as conn:
        importar(conn, tenant, lidas, contatos, CARGA)

    def handler(req: httpx.Request) -> httpx.Response:
        doc = req.url.path.rstrip("/").split("/")[-1]
        if doc != ALFA:
            return httpx.Response(404)
        with owner_engine.begin() as conn:  # a mudança acontece entre a consulta e a gravação
            conn.execute(text(MUDANCAS[mudanca]), {"d": ALFA})
        return httpx.Response(200, json=brasil(ALFA, "OUTRA RAZAO SA", "Baixada"))

    contagem = enriquecer(
        owner_engine, tenant, tmp_path,
        httpx.Client(transport=httpx.MockTransport(handler)), lambda s: None,
    )  # fmt: skip
    assert contagem["mudou_durante_consulta"] == 1 and contagem["inativar"] == 0
    assert not consulta(owner_engine, "SELECT 1 FROM corretores WHERE situacao_receita IS NOT NULL")
    assert not consulta(owner_engine, "SELECT 1 FROM fila_revisao WHERE tipo::text LIKE '%receita'")


def test_logs_do_cli_sem_documento(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    saida = io.StringIO()
    configurar_logs("production", stream=saida)  # o que cli.executar faz antes de qualquer comando
    try:
        with caplog.at_level(logging.DEBUG):
            rodar(owner_engine, tenant, tmp_path, {ALFA: brasil(ALFA, "ALFA LTDA", "Ativa")})
    finally:
        configurar_logs(get_settings().app_env)
    textos = [saida.getvalue(), *(r.getMessage() for r in caplog.records)]
    assert not any(re.search(r"\d{11,14}", t) for t in textos)


def test_renovar_ativa_que_vira_baixada_gera_um_item_so(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    rodar(owner_engine, tenant, tmp_path, {ALFA: brasil(ALFA, "ALFA LTDA", "Ativa")})
    alfa = "SELECT id, etapa, situacao_receita FROM corretores WHERE documento = :d"
    antes = consulta(owner_engine, alfa, d=ALFA)[0]
    itens = "SELECT decisao FROM fila_revisao WHERE tipo = 'inativar_receita'"

    def renovar(resposta: httpx.Response) -> Any:
        def handler(req: httpx.Request) -> httpx.Response:  # só a ALFA existe na Receita
            return resposta if req.url.path.endswith(ALFA) else httpx.Response(404)

        cliente = httpx.Client(transport=httpx.MockTransport(handler))
        return enriquecer(owner_engine, tenant, tmp_path, cliente, lambda s: None, renovar=True)

    baixada = httpx.Response(200, json=brasil(ALFA, "ALFA LTDA", "Baixada"))
    renovar(baixada)
    renovar(baixada)
    assert len(consulta(owner_engine, itens)) == 1

    with owner_engine.begin() as conn:  # o gestor recusa o item
        conn.execute(
            text(
                "UPDATE fila_revisao SET decisao = 'ignorar', resolvido_em = now(),"
                " resolvido_por = (SELECT id FROM usuarios WHERE tenant_id = fila_revisao.tenant_id"
                " AND sistema LIMIT 1)"
                " WHERE tipo = 'inativar_receita'"
            )
        )
    renovar(baixada)
    assert [i.decisao for i in consulta(owner_engine, itens)] == ["ignorar"]

    fora = renovar(httpx.Response(500))  # Receita fora do ar: nada é apagado
    assert fora["nao_consultado"] >= 1 and fora["consultado"] == 0
    depois = consulta(owner_engine, alfa, d=ALFA)[0]
    assert depois.situacao_receita == "BAIXADA" and depois.etapa == antes.etapa


def test_renovar_comeca_por_quem_foi_consultado_ha_mais_tempo(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    rodar(owner_engine, tenant, tmp_path, {})
    pedidos: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        pedidos.append(req.url.path.rstrip("/").split("/")[-1])
        return httpx.Response(404)

    for antigo in (ALFA, GAMA):  # os dois lados: a ordem do id não basta para passar
        with owner_engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE corretores SET receita_consultada_em ="
                    " now() - CASE WHEN documento = :d THEN interval '9 days'"
                    " ELSE interval '1 day' END"
                ),
                {"d": antigo},
            )
        pedidos.clear()
        cliente = httpx.Client(transport=httpx.MockTransport(handler))
        enriquecer(owner_engine, tenant, tmp_path, cliente, lambda s: None, renovar=True)
        assert pedidos[0] == antigo


@pytest.mark.parametrize(
    ("contagem", "saida"),
    [({"nao_consultado": 2}, 1), ({"nao_consultado": 1, "consultado": 1}, 0), ({}, 0)],
)
def test_cli_sai_com_erro_se_nenhuma_consulta_der_certo(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, contagem: dict[str, int], saida: int
) -> None:
    monkeypatch.setattr(cli, "enriquecer", lambda *a, **k: Counter(contagem))
    assert cli.enriquecer_receita(uuid.uuid4(), tmp_path, renovar=True) == saida
