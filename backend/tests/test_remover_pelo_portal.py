"""Portal: remoção de documento com a Youse à espera de retomada (#522). Só dados fictícios."""

import uuid
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from tests.test_cadastro_db import _alembic
from tests.test_documento_repetido import ids
from tests.test_documento_repetido import pedido_id as pedido_id
from tests.test_pedido_equipe import adm as adm
from tests.test_pedido_equipe import anexar, cartao, link, sql
from tests.test_pedido_equipe import corretor as corretor
from tests.test_producao_db import Pessoa
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import arquivos, enviar, remover
from tests.test_publico_documentos import criar as criar_no_portal
from tests.test_publico_documentos import raiz as raiz
from tests.test_publico_pedido import CNPJ_B, pedido
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites

INDISPONIVEL = (422, {"detail": {"campo": "remocao_indisponivel"}})


def execucao(owner: Engine, documento: str, situacao: str, aprovada: str) -> None:
    """Execução do par do pedido do documento; `aprovada` é SQL relativo a d.criado_em."""
    sql(
        owner,
        "INSERT INTO robo_execucoes (tenant_id, par_id, pedido_por, situacao, aprovada_em)"
        " SELECT s.tenant_id, s.id, (SELECT id FROM usuarios LIMIT 1), :s,"
        f" {aprovada} FROM pedido_seguradoras s"
        " JOIN pedido_documentos d ON (d.tenant_id, d.pedido_id) = (s.tenant_id, s.pedido_id)"
        " WHERE d.id = :d LIMIT 1",
        s=situacao,
        d=documento,
    )


def resposta(r: Any) -> tuple[int, Any]:
    return r.status_code, r.json() if r.content else None


@pytest.fixture
def token(portal: TestClient, tenant: uuid.UUID, equipe: dict[str, Pessoa]) -> str:
    return criar_no_portal(portal)


@pytest.mark.parametrize(
    "situacao, aprovada, esperado",
    [
        ("faltam_documentos", "d.criado_em + interval '1 microsecond'", INDISPONIVEL),
        ("faltam_documentos", "d.criado_em", INDISPONIVEL),
        ("faltam_documentos", "NULL", INDISPONIVEL),
        # anexado depois da aprovação: fora da lista
        ("faltam_documentos", "d.criado_em - interval '1 microsecond'", (204, None)),
        ("revisao_manual", "NULL", (204, None)),
    ],
)
def test_portal_nao_remove_o_que_a_retomada_usa(
    portal: TestClient,
    token: str,
    owner_engine: Engine,
    raiz: Path,
    situacao: str,
    aprovada: str,
    esperado: tuple[int, Any],
) -> None:
    documento = enviar(portal, token, cartao()).json()["id"]
    execucao(owner_engine, documento, situacao, aprovada)
    assert resposta(remover(portal, token, documento)) == esperado
    sobra = 1 if esperado == INDISPONIVEL else 0
    assert len(ids(owner_engine)) == len(arquivos(raiz)) == sobra
    removidos = "SELECT count(*) > 0 FROM pedido_historico WHERE observacao LIKE 'documento rem%'"
    assert sql(owner_engine, removidos) == [(not sobra,)]


def test_portal_remove_depois_da_reconciliacao(
    portal: TestClient, token: str, owner_engine: Engine
) -> None:
    documento = enviar(portal, token, cartao()).json()["id"]
    execucao(owner_engine, documento, "faltam_documentos", "NULL")
    assert resposta(remover(portal, token, documento)) == INDISPONIVEL
    sql(
        owner_engine,
        "UPDATE robo_execucoes SET reconciliada_em = now(),"
        " reconciliada_por = (SELECT id FROM usuarios LIMIT 1)",
    )
    assert remover(portal, token, documento).status_code == 204


def test_espera_de_um_pedido_nao_vale_nem_aparece_em_outro(
    portal: TestClient, token: str, owner_engine: Engine, raiz: Path
) -> None:
    documento = enviar(portal, token, cartao()).json()["id"]
    execucao(owner_engine, documento, "faltam_documentos", "NULL")
    novo = portal.post("/publico/pedidos", json=pedido(cnpj=CNPJ_B))
    assert novo.status_code == 201, novo.text
    outro = novo.json()["token"]
    # o token alheio recebe a mesma resposta de um documento que não existe
    alheio = resposta(remover(portal, outro, documento))
    assert alheio == resposta(remover(portal, outro, str(uuid.uuid4())))
    assert alheio == (422, {"detail": {"campo": "documento"}})
    assert len(ids(owner_engine)) == len(arquivos(raiz)) == 1
    dele = enviar(portal, outro, cartao()).json()["id"]
    assert remover(portal, outro, dele).status_code == 204


def test_documento_da_equipe_continua_invisivel_para_o_link(
    adm: TestClient, portal: TestClient, pedido_id: str, owner_engine: Engine
) -> None:
    documento = anexar(adm, owner_engine, pedido_id, cartao())
    execucao(owner_engine, documento, "faltam_documentos", "NULL")
    r = remover(portal, link(adm, pedido_id), documento)
    assert resposta(r) == (422, {"detail": {"campo": "documento"}})


def test_migracao_sobe_desce_e_sobe(
    portal: TestClient, token: str, owner_engine: Engine, raiz: Path
) -> None:
    funcao = (
        "SELECT p.prosrc, p.prosecdef, p.proconfig, p.proowner::regrole::text, p.proacl::text"
        " FROM pg_proc p WHERE p.oid = 'publico_remover_documento(bytea, uuid)'::regprocedure"
    )
    documento = enviar(portal, token, cartao()).json()["id"]
    execucao(owner_engine, documento, "faltam_documentos", "NULL")
    [nova] = sql(owner_engine, funcao)
    try:
        desce = _alembic("downgrade", "0094")
        assert desce.returncode == 0, desce.stderr
        [antiga] = sql(owner_engine, funcao)
    finally:
        sobe = _alembic("upgrade", "head")
    assert sobe.returncode == 0, sobe.stderr
    assert "remocao_indisponivel" in nova[0] and "remocao_indisponivel" not in antiga[0]
    # só o corpo muda: dono, SECURITY DEFINER, search_path e permissões são os de antes
    assert antiga[1:] == nova[1:]
    assert sql(owner_engine, funcao) == [nova]
    assert resposta(remover(portal, token, documento)) == INDISPONIVEL
