"""#109: GET /cadastros/robo/envios — cadastros feitos pelo robô (só dados fictícios)."""

from datetime import timedelta

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app.cadastros.dashboard import hoje
from tests.test_producao_db import Pessoa, entrar
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import interno
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites
from tests.test_robo_excelsior import disparado as disparado
from tests.test_robo_excelsior import par as par
from tests.test_robo_excelsior import pronta as pronta
from tests.test_robo_finalizar import confirmada as confirmada
from tests.test_robo_finalizar import indeterminado as indeterminado

URL = "/cadastros/robo/envios"
ZERADOS = {"na_fila": 0, "enviando": 0, "concluidos": 0, "indeterminados": 0, "em_revisao": 0}


def test_lista_envio_indeterminado(indeterminado: str, equipe: dict[str, Pessoa]) -> None:
    for papel in ("gestor", "administrativo"):
        r = interno(equipe[papel]).get(URL)
        assert r.status_code == 200, r.text
        corpo = r.json()
        assert corpo["contadores"] == ZERADOS | {"indeterminados": 1}
        assert corpo["proximo"] is None
        [item] = corpo["itens"]
        assert item["par_id"] == indeterminado
        assert item["situacao"] == "envio_indeterminado"
        assert item["motivo"] == "sem_protocolo"
        assert item["seguradora"] == "excelsior"
        assert item["razao_social"] and len(item["cnpj"]) == 14
        assert item["aprovada_por_nome"] and item["intencao_clique_em"]
        assert item["reconciliada_em"] is None and item["pedido_id"]
        assert "previa" not in item and "aprovada_hash" not in item


def test_comercial_recebe_403(confirmada: str, equipe: dict[str, Pessoa]) -> None:
    assert interno(equipe["comercial"]).get(URL).status_code == 403


def test_filtros_cursor_e_fila(confirmada: str, equipe: dict[str, Pessoa]) -> None:
    gestor = interno(equipe["gestor"])
    corpo = gestor.get(URL).json()
    assert corpo["contadores"] == ZERADOS | {"na_fila": 1}
    [item] = corpo["itens"]
    assert item["situacao"] == "pendente" and item["intencao_clique_em"] is None

    assert gestor.get(URL, params={"situacao": "pendente"}).json()["itens"] == [item]
    vazio = gestor.get(URL, params={"situacao": "enviado"}).json()
    assert vazio["itens"] == [] and vazio["contadores"]["na_fila"] == 1

    amanha = (hoje() + timedelta(days=1)).isoformat()
    futuro = gestor.get(URL, params={"de": amanha}).json()
    assert futuro == {"itens": [], "proximo": None, "contadores": ZERADOS}
    assert gestor.get(URL, params={"ate": hoje().isoformat()}).json()["itens"] == [item]

    assert (
        gestor.get(URL, params={"cursor": f"{item['criado_em']}|{item['id']}"}).json()["itens"]
        == []
    )
    for ruim in ("x", "2026-01-01T00:00:00|x", f"2026-01-01T00:00:00|{item['id']}"):
        assert gestor.get(URL, params={"cursor": ruim}).status_code == 422
    assert gestor.get(URL, params={"situacao": "rodando_x"}).status_code == 422


def test_isolamento_por_tenant(
    indeterminado: str, equipe: dict[str, Pessoa], app_engine: Engine
) -> None:
    r = interno(equipe["gestor_t2"]).get(URL)
    assert r.json() == {"itens": [], "proximo": None, "contadores": ZERADOS}
    with app_engine.begin() as conn:
        entrar(conn, equipe["gestor_t2"])
        assert conn.execute(text("SELECT count(*) FROM cadastro_envios_robo()")).scalar() == 0
    with app_engine.begin() as conn, pytest.raises(DBAPIError) as erro:
        conn.execute(text("SELECT * FROM cadastro_envios_robo()"))
    assert getattr(erro.value.orig, "sqlstate", None) == "42501"
