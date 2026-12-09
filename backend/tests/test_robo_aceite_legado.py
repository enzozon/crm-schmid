"""Migração 0032 (017l, decisão de 09/12): o aceite do Forms legado ('forms-legado' com 'termo')
autoriza o robô e a IA nos pedidos importados, só para as seguradoras do próprio pedido.

Só dados fictícios.
"""

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from tests.test_ia_extracao import VALIDA, Falso, resposta, rodar
from tests.test_ia_extracao import documento as documento
from tests.test_ia_extracao import raiz as raiz
from tests.test_producao_db import Pessoa
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import interno
from tests.test_publico_pedido import pedido
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites
from tests.test_robo_excelsior import _auditoria, _owner
from tests.test_robo_excelsior import par as par

LEGADO = "UPDATE pedido_aceites SET termo_versao = 'forms-legado', seguradoras_ciencia = '{}'"
IMPORTADO = "UPDATE pedidos_cadastro SET origem = 'importado'"


def _disparar(par: str, equipe: dict[str, Pessoa]) -> Any:
    return interno(equipe["gestor"]).post(f"/cadastros/pares/{par}/robo")


def _snapshot(owner_engine: Engine, par: str) -> Any:
    return _owner(
        owner_engine,
        "SELECT robo_snapshot(tenant_id, id) FROM pedido_seguradoras WHERE id = :p",
        p=par,
    ).scalar_one()


def test_importado_com_forms_legado_dispara(
    par: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    _owner(owner_engine, IMPORTADO)
    _owner(owner_engine, LEGADO + ", itens = '{termo}'")
    resposta_ = _disparar(par, equipe)
    assert resposta_.status_code == 201, resposta_.text
    aceite = _snapshot(owner_engine, par)["aceite"]
    assert (aceite["ciencia"], aceite["ciencia_origem"]) == (True, "forms-legado")
    assert _auditoria(owner_engine, "disparar_robo") == 1


@pytest.mark.parametrize(
    "preparo",
    [
        pytest.param([IMPORTADO, "DELETE FROM pedido_aceites"], id="importado_sem_aceite"),
        pytest.param([IMPORTADO, LEGADO + ", itens = '{outro}'"], id="legado_sem_termo"),
        pytest.param([LEGADO + ", itens = '{termo}'"], id="portal_nao_vale_legado"),
        pytest.param(["UPDATE pedido_aceites SET seguradoras_ciencia = '{}'"], id="portal"),
    ],
)
def test_sem_autorizacao_fica_sem_aceite(
    par: str, owner_engine: Engine, equipe: dict[str, Pessoa], preparo: list[str]
) -> None:
    for sql in preparo:
        _owner(owner_engine, sql)
    resposta_ = _disparar(par, equipe)
    assert (resposta_.status_code, resposta_.json()) == (409, {"detail": "sem_aceite"})
    assert "ciencia_origem" not in (_snapshot(owner_engine, par)["aceite"] or {})
    assert _auditoria(owner_engine, "disparar_robo") == 0


def test_aceite_legado_de_outro_pedido_nao_vale(
    par: str, portal: TestClient, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    outro = portal.post(
        "/publico/pedidos", json=pedido(cnpj="11444777000161", seguradoras=("excelsior",))
    )
    assert outro.status_code == 201, outro.text
    _owner(owner_engine, IMPORTADO)
    _owner(
        owner_engine,
        "DELETE FROM pedido_aceites WHERE pedido_id = (SELECT pedido_id FROM pedido_seguradoras"
        " WHERE id = :p)",
        p=par,
    )
    _owner(owner_engine, LEGADO + ", itens = '{termo}'")
    assert _disparar(par, equipe).json() == {"detail": "sem_aceite"}


def test_ia_liberada_para_importado_com_forms_legado(documento: str, owner_engine: Engine) -> None:
    _owner(owner_engine, IMPORTADO)
    _owner(owner_engine, LEGADO + ", itens = '{termo}'")
    assert rodar(owner_engine, Falso(resposta(VALIDA))) == "concluida"


@pytest.mark.parametrize(
    "preparo",
    ["DELETE FROM pedido_aceites", LEGADO + ", itens = '{outro}'"],
    ids=["sem_aceite", "legado_sem_termo"],
)
def test_ia_bloqueada_para_importado_sem_aceite(
    documento: str, owner_engine: Engine, preparo: str
) -> None:
    _owner(owner_engine, IMPORTADO)
    _owner(owner_engine, preparo)
    cliente = Falso(resposta(VALIDA))
    assert rodar(owner_engine, cliente) is None
    assert cliente.chamadas == []
