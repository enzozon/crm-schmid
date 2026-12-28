import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app.base_corretores.leitura_portal import pf_codigo
from app.suhai_producao.coletor import Par, montar_pacote, pacote_falha
from app.suhai_producao.gravar import PacoteCanario, PacoteColeta, PacoteFalha, _abrir

MES = "2026-11"
DATA = datetime(2026, 12, 28, tzinfo=UTC)
APOLICE: Par = (MES, "apolice")
ENDOSSO: Par = (MES, "endosso")
FIXTURE = Path(__file__).parent / "fixtures" / "suhai_producao" / "respostas.json"


@pytest.fixture
def respostas() -> dict[str, Any]:
    dados = json.loads(FIXTURE.read_text(encoding="utf-8"), parse_float=Decimal)
    assert isinstance(dados, dict)
    return dados


def montar(respostas: dict[str, Any], *, canario: bool = False) -> dict[str, Any]:
    return montar_pacote(
        {APOLICE: respostas["corretor"], ENDOSSO: []},
        {APOLICE: respostas["status"], ENDOSSO: []},
        {tipo: respostas[tipo] for tipo in ("J", "F") if tipo in respostas},
        coletada_em=DATA,
        meses=[MES],
        canario=canario,
    )


def test_pacote_aceito_pelo_gravador(
    respostas: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.suhai_producao.gravar._agora", lambda: DATA)
    pacote = _abrir(json.dumps(montar(respostas)).encode()).pacote
    assert isinstance(pacote, PacoteColeta)
    assert [(t.codigo, t.valor_centavos) for t in pacote.totais] == [
        ("71", 9007199254740993),
        ("072", -3),
    ]
    assert [(s.documento, s.nome, s.valor_centavos) for s in pacote.status] == [
        ("apolice", "Emitida", 9007199254740990),
        ("endosso", None, 0),
    ]


def test_pf_pseudonimizada_e_campos_fechados(respostas: dict[str, Any]) -> None:
    pacote = montar(respostas)
    assert pacote["corretores"] == [
        {"codigo": "71", "cnpj": "11222333000181"},
        {"codigo": "072", "pf": pf_codigo("52998224725")},
        {"codigo": "73"},
    ]
    saida = json.dumps(pacote, ensure_ascii=False)
    for proibido in ("529.982.247-25", "52998224725", "00000000000", "Fictícia", "example.invalid"):
        assert proibido not in saida


def test_documento_ambiguo_nao_derruba(respostas: dict[str, Any]) -> None:
    respostas["F"][0][0]["cd_Cnpj"] = "11222333000181"
    assert montar(respostas)["corretores"][1] == {"codigo": "072"}


@pytest.mark.parametrize(
    ("grupo", "campo"), [("corretor", "id"), ("corretor", "vl_Total"), ("status", "ds_Descricao")]
)
def test_campo_ausente(respostas: dict[str, Any], grupo: str, campo: str) -> None:
    del respostas[grupo][0][campo]
    assert montar(respostas)["falha"] == "formato_novo"


def test_tipo_inesperado(respostas: dict[str, Any]) -> None:
    respostas["corretor"][0]["nr_Total"] = True
    assert montar(respostas)["falha"] == "formato_novo"


@pytest.mark.parametrize("valor", [Decimal("0.001"), Decimal("NaN"), Decimal("1e30"), "ilegivel"])
def test_valor_ilegivel(respostas: dict[str, Any], valor: object) -> None:
    respostas["corretor"][0]["vl_Total"] = valor
    assert montar(respostas) == pacote_falha("valor_ilegivel", coletada_em=DATA, meses=[MES])


def test_lista_vazia_com_producao(respostas: dict[str, Any]) -> None:
    respostas.update(J=[[]], F=[[]])
    assert montar(respostas)["falha"] == "lista_incompleta"


def test_count_conferido_por_tipo(respostas: dict[str, Any]) -> None:
    respostas["J"][0][0]["count"] = 2
    respostas["F"][0][0]["count"] = 1
    assert montar(respostas)["falha"] == "lista_incompleta"


@pytest.mark.parametrize("grupo", ["corretor", "status"])
def test_codigo_repetido_no_painel(respostas: dict[str, Any], grupo: str) -> None:
    respostas[grupo].append(respostas[grupo][0])
    assert montar(respostas)["falha"] == "codigo_repetido"


def test_codigo_repetido_entre_j_e_f(respostas: dict[str, Any]) -> None:
    respostas["F"][0][0]["id_Corretor"] = "71"
    assert montar(respostas)["falha"] == "codigo_repetido"


def test_canario_conta_uma_pagina_sem_gravar_producao(respostas: dict[str, Any]) -> None:
    del respostas["J"]
    respostas["F"] = respostas["F"][:1]
    pacote = montar(respostas, canario=True)
    assert isinstance(PacoteCanario.model_validate_json(json.dumps(pacote)), PacoteCanario)
    assert pacote["contagens"] == {"totais": 2, "status": 1, "corretores": 1}


def test_falha_do_canario_tem_so_cabecalho(respostas: dict[str, Any]) -> None:
    respostas["status"][0]["ds_Descricao"] = ["texto fictício"]
    pacote = PacoteFalha.model_validate_json(json.dumps(montar(respostas, canario=True)))
    assert pacote.tipo == "canario"
    assert pacote.falha == "formato_novo"
