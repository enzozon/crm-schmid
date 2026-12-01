"""Enriquecimento pela Receita no banco (spec 010, regra 8). Só dados fictícios."""

import uuid
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import Engine, text

from app.base_corretores.importador import importar
from app.base_corretores.planilha import ler_planilha
from app.base_corretores.receita import enriquecer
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
    with owner_engine.begin() as conn:
        return enriquecer(
            conn, tenant, tmp, httpx.Client(transport=httpx.MockTransport(handler)), lambda s: None
        )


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
    with owner_engine.begin() as conn:
        enriquecer(
            conn,
            tenant,
            tmp_path,
            httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500))),
            lambda s: None,
        )
    assert (
        len(consulta(owner_engine, "SELECT 1 FROM fila_revisao WHERE tipo = 'divergencia_receita'"))
        == 1
    )
