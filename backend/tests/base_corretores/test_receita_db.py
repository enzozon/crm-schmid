"""Enriquecimento pela Receita no banco (spec 011, regra 8). Só dados fictícios."""

import io
import logging
import re
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import Engine, text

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
