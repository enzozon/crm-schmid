# ruff: noqa: F811
"""Spec 010 na API: /portal/*, termo, allowlist exata do corretor, CSRF/origem, no-store,
cota 429 e convite de corretor. Usa o cenário de test_portal_db. Só dados fictícios."""

import logging
import re
import time
import uuid
from datetime import UTC, date, datetime
from typing import Any
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.auth.deps import nome_cookie
from app.main import ROTAS_CORRETOR, app
from app.portal.rotas import base_do_comparativo
from app.robos.historico import registrar_rodada
from tests.conftest import criar_sessao, logar, novo_cliente
from tests.test_portal_db import (  # noqa: F401 (fixtures)
    COMPETENCIA,
    REF,
    SEGURADO_A,
    TERMO,
    Mundo,
    _restaura_termo,
    como,
    erro_sql,
    mundo,
    termo_original,
)

MARCADOR = "SEGURADO-MARCADOR-XYZ"
PARCELAS = {"seguradora": "bradesco", "competencia": COMPETENCIA.isoformat()}


@pytest.fixture
def corretor_a(mundo: Mundo, auth_engine: Engine) -> Any:
    with novo_cliente() as c:
        yield logar(c, "corretor.a@exemplo.test")


def test_fluxo_do_termo(corretor_a: TestClient, owner_engine: Engine, mundo: Mundo) -> None:
    with owner_engine.begin() as conn:
        conn.execute(
            text("DELETE FROM aceites_termo WHERE usuario_id = :u"), {"u": mundo.usuarios["a"]}
        )
    me = corretor_a.get("/auth/me")
    assert me.json()["termo_pendente"] is True and me.json()["papel"] == "corretor"
    assert me.headers["cache-control"] == "no-store"
    bloqueado = corretor_a.get("/portal/referencias")
    assert (bloqueado.status_code, bloqueado.json()) == (403, {"detail": "termo_pendente"})
    assert bloqueado.headers["cache-control"] == "no-store"
    assert corretor_a.get("/portal/termo").json()["aceito"] is False
    assert corretor_a.post("/portal/termo/aceite", json={"versao": "antiga"}).status_code == 409
    assert corretor_a.post("/portal/termo/aceite", json={"versao": TERMO}).status_code == 204
    assert corretor_a.get("/auth/me").json()["termo_pendente"] is False
    refs = corretor_a.get("/portal/referencias")
    assert refs.status_code == 200 and refs.headers["cache-control"] == "no-store"
    assert {s["codigo"] for s in refs.json()["seguradoras"]} == {"bradesco", "outra"}


PROIBIDOS = ("pct_obj_grupo_bi", "corretor_id", "ramo", "importacao_id", "linha_origem", "grupo")


def test_respostas_so_do_proprio_sem_campos_internos(corretor_a: TestClient) -> None:
    respostas = [
        corretor_a.get("/portal/producao", params={"seguradora": "bradesco"}),
        corretor_a.get("/portal/evolucao", params={"seguradora": "bradesco", "produto": "auto"}),
        corretor_a.get(
            "/portal/comparativo",
            params={"seguradora": "bradesco", "referencia": REF.isoformat(), "modo": "ano_cheio"},
        ),
        corretor_a.post("/portal/parcelas/consulta", json=PARCELAS),
    ]
    for r in respostas:
        assert r.status_code == 200, r.text
        assert all(p not in r.text for p in PROIBIDOS), r.text
        assert r.headers["cache-control"] == "no-store"
    producao = respostas[0].json()
    assert {k["produto"]: float(k["realizado"]) for k in producao["kpis"]} == {
        "auto": 100,
        "total": 100,
    }
    itens = respostas[3].json()["itens"]
    assert [(i["apolice"], i["segurado"]) for i in itens] == [("AP-0001", None)]
    assert SEGURADO_A not in respostas[3].text


def test_ano_cheio_aceita_a_maior_referencia_entre_30_e_31_12() -> None:
    def linha(dia: date, valor: float) -> dict[str, Any]:
        return {"produto": "total", "referencia": dia, "realizado": valor, "pct_cresc_real": None}

    ref = date(2026, 11, 20)
    atual, bi, mapa = (
        linha(ref, 100),
        linha(date(2025, 12, 30), 70),
        linha(date(2025, 12, 31), 80),
    )
    antiga = linha(date(2025, 12, 29), 60)
    for rows, base in (
        ([atual, antiga, bi, mapa], 80),
        ([atual, antiga, bi], 70),
        ([atual, antiga], None),
    ):
        assert base_do_comparativo(rows, ref, "ano_cheio", "total") == (100, base, False)


def test_parcelas_pagina_alem_da_ultima_preserva_total(corretor_a: TestClient) -> None:
    corpo = {**PARCELAS, "busca": "AP-0001"}
    primeira = corretor_a.post("/portal/parcelas/consulta", json=corpo)
    assert primeira.status_code == 200 and primeira.json()["total"] == 1
    vazia = corretor_a.post("/portal/parcelas/consulta", json={**corpo, "pagina": 2})
    assert vazia.status_code == 200
    assert vazia.json() == {"itens": [], "total": 1, "pagina": 2, "por_pagina": 50}
    sem_resultados = corretor_a.post(
        "/portal/parcelas/consulta", json={**corpo, "busca": "SEM-RESULTADOS", "pagina": 2}
    )
    assert sem_resultados.status_code == 200 and sem_resultados.json()["total"] == 0


def test_marcador_nao_ecoa_em_resposta_nem_log(
    corretor_a: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    for corpo in (
        {**PARCELAS, "busca": MARCADOR},
        {**PARCELAS, "busca": MARCADOR * 5},  # 422 de tamanho
        {**PARCELAS, "busca": MARCADOR, "extra": MARCADOR},  # extra proibido
    ):
        r = corretor_a.post("/portal/parcelas/consulta", json=corpo)
        assert MARCADOR not in r.text
    assert MARCADOR not in caplog.text


def test_allowlist_exata_do_corretor(corretor_a: TestClient) -> None:
    fora = [
        (metodo.upper(), caminho)
        for caminho, metodos in app.openapi()["paths"].items()
        for metodo in metodos
        if (metodo.upper(), caminho) not in ROTAS_CORRETOR
        # /publico é anônimo e não lê o cookie do CRM (spec 017e; test_publico_api)
        and not caminho.startswith("/publico/")
    ]
    assert len(fora) > 20
    for metodo, caminho in fora:
        concreto = re.sub(r"\{[^}]+\}", str(uuid.uuid4()), caminho)
        r = corretor_a.request(metodo, concreto, json={})
        assert r.status_code == 403, (metodo, caminho, r.status_code)


def test_corretor_nao_ve_prints_dos_robos(
    corretor_a: TestClient, owner_engine: Engine, app_engine: Engine, mundo: Mundo
) -> None:
    """#370: os prints vão sem máscara; o papel corretor não passa na API nem no banco."""
    png = b"\x89PNG\r\n\x1a\nficticio"
    rodada = registrar_rodada(
        owner_engine, "suhai", datetime.now(UTC), "ok", "x", prints=[png], tenant=mundo.tenant
    )
    assert rodada
    for caminho in (
        "/robos/suhai/rodadas",
        f"/robos/suhai/rodadas/{rodada}/prints/1",
        f"/robos/execucoes/{rodada}/prints/1",
    ):
        assert corretor_a.get(caminho).status_code == 403
    with app_engine.begin() as conn:
        como(conn, mundo, "a")
        assert conn.execute(text("SELECT count(*) FROM robo_rodadas")).scalar_one() == 0
        for sql in (
            f"SELECT robo_ver_print_rodada('suhai', '{rodada}', 1)",
            f"SELECT cadastro_ler_prints('{rodada}')",
        ):
            assert erro_sql(conn, sql) == "42501"
    with owner_engine.connect() as conn:
        lidos = "SELECT count(*) FROM auditoria_cadastro WHERE acao LIKE 'ver_print%'"
        assert conn.execute(text(lidos)).scalar_one() == 0


def test_csrf_origem_vizinha_ou_ausente(corretor_a: TestClient) -> None:
    for cabecalhos in (
        {"Origin": "https://crm.exemplo.test.evil.test"},
        {"Origin": "null"},
        {"Origin": "", "Referer": ""},
    ):
        r = corretor_a.post("/portal/parcelas/consulta", json=PARCELAS, headers=cabecalhos)
        assert r.status_code == 403, cabecalhos


def test_csrf_rejeita_erro_de_parsing_do_referer(corretor_a: TestClient) -> None:
    del corretor_a.headers["Origin"]
    referer = "https://crm.exemplo.test/"
    with patch("app.main.urlsplit", side_effect=ValueError) as parser:
        resposta = corretor_a.post(
            "/portal/parcelas/consulta", json=PARCELAS, headers={"Referer": referer}
        )
    parser.assert_called_once_with(referer)
    assert resposta.status_code == 403


def test_cota_429_somando_sessoes(
    corretor_a: TestClient,
    owner_engine: Engine,
    mundo: Mundo,
    auth_engine: Engine,
) -> None:
    token = criar_sessao(owner_engine, mundo.tenant, mundo.usuarios["a"])
    # a cota conta por minuto do relógio do banco: as 31 chamadas não podem cruzar a virada
    with owner_engine.connect() as conn:
        segundo = conn.execute(text("SELECT extract(second FROM clock_timestamp())")).scalar_one()
    if segundo > 40:
        time.sleep(60.5 - float(segundo))
    with novo_cliente() as segunda:
        segunda.cookies.set(nome_cookie(), token)
        codigos = [
            (corretor_a if i % 2 else segunda)
            .post("/portal/parcelas/consulta", json=PARCELAS)
            .status_code
            for i in range(31)
        ]
        ultima = segunda.post("/portal/parcelas/consulta", json=PARCELAS)
    assert codigos[:30] == [200] * 30 and codigos[30] == 429
    assert ultima.status_code == 429 and ultima.headers["retry-after"] == "60"


def test_convite_de_corretor_pela_api(mundo: Mundo, auth_engine: Engine) -> None:
    with novo_cliente() as gestor:
        gestor.cookies.set(nome_cookie(), mundo.gestor.token)
        rota = "/usuarios/convites-corretor"
        corpo = {"email": "novo@exemplo.test", "nome": "Novo Ficticio"}
        ok = gestor.post(rota, json={**corpo, "corretor_id": str(mundo.corretores["a"])})
        assert ok.status_code == 201 and "#t=" in ok.json()["link"]
        lista = {u["email"]: u for u in gestor.get("/usuarios").json()}
        assert lista["novo@exemplo.test"]["corretor_id"] == str(mundo.corretores["a"])
        inexistente = gestor.post(rota, json={**corpo, "corretor_id": str(uuid.uuid4())})
        outro_tenant = gestor.post(rota, json={**corpo, "corretor_id": str(mundo.corretores["z"])})
        assert inexistente.status_code == outro_tenant.status_code == 404
        assert inexistente.json() == outro_tenant.json()
        repetido = gestor.post(
            rota,
            json={
                **corpo,
                "email": "gestor2@exemplo.test",
                "corretor_id": str(mundo.corretores["a"]),
            },
        )
        assert repetido.status_code == 409 and "gestor2" not in repetido.text
    with novo_cliente() as adm:
        adm.cookies.set(nome_cookie(), mundo.administrativo.token)
        r = adm.post(rota, json={**corpo, "corretor_id": str(mundo.corretores["a"])})
        assert r.status_code == 403
