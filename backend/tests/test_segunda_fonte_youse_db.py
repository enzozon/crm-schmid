# ruff: noqa: F811, E402
"""Youse: conferência dia a dia contra os CSVs guardados (spec 066, parte 5)."""

import json
import os
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from bot_youse_renda.contrato_crm import MesYouse
from bot_youse_renda.csvs import CABECALHO_CANCELAMENTOS, CABECALHO_VENDAS

from app.producao import segunda_fonte_youse as sfy
from app.producao import youse_conferencia as yc
from tests.test_metas_c1 import Time, time_a  # noqa: F401
from tests.youse_ficticio import NOV, _br, _csv

FIM_NOV = date(2026, 11, 30)


def _zero_dia() -> dict[str, str]:
    return {
        "vendas_novas": "0.00",
        "premio_emitido": "0.00",
        "premio_liquido": "0.00",
        "apolices_ativas": "12",
        "vendas_realizadas": "0",
        "cotacoes_realizadas": "5",
        "renovacoes": "0",
        "cancelamento_valor": "0.00",
        "cancelamentos_qtd": "0",
    }


def _pacote_com_canc(m: MesYouse, vendas_csv: bytes, canc_csv: bytes, *, idade: int = 60) -> bytes:
    import tempfile
    from pathlib import Path

    from bot_youse_renda.contrato_crm import LoteYouse
    from bot_youse_renda.pacote import empacotar, nomes_do_mes

    from tests.youse_ficticio import AGORA

    with tempfile.TemporaryDirectory() as tmp:
        nv, nc = nomes_do_mes(m)
        (Path(tmp) / nv).write_bytes(vendas_csv)
        (Path(tmp) / nc).write_bytes(canc_csv)
        lote = LoteYouse(
            coletado_em=AGORA - timedelta(minutes=idade),
            assessoria="ASSESSORIA FICTICIA",
            meses=[m],
        )
        return empacotar(lote, Path(tmp))


def _postar_mes(
    time: Time,
    vendas_linhas: tuple[tuple[str, ...], ...],
    canc_linhas: tuple[tuple[str, ...], ...] = (),
    *,
    idade: int = 60,
    **sobrescrever: Any,
) -> None:
    vendas_csv = _csv(CABECALHO_VENDAS, *vendas_linhas)
    canc_csv = _csv(CABECALHO_CANCELAMENTOS, *canc_linhas)
    dados: dict[str, Any] = {
        "competencia": NOV,
        "periodo_fim": FIM_NOV,
        "fechado": True,
        "vendas_novas": Decimal("100.00"),
        "premio_emitido": Decimal("1000.00"),
        "premio_liquido": Decimal("900.00"),
        "apolices_ativas": 15,
        "vendas_realizadas": 1,
        "cotacoes_realizadas": 30,
        "renovacoes": 0,
        "cancelamento_valor": Decimal("0.00"),
        "cancelamentos_qtd": 0,
        "conferencia": "ok",
        "regras_falhas": [],
        "avisos": [],
        "csv_vendas_sha256": sha256(vendas_csv).hexdigest(),
        "csv_cancelamentos_sha256": sha256(canc_csv).hexdigest(),
    } | sobrescrever
    m = MesYouse.model_validate(dados)
    zip_bytes = _pacote_com_canc(m, vendas_csv, canc_csv, idade=idade)
    resp = time.cliente("gestor").post(
        "/producao/youse/coletas", files={"arquivo": ("youse.zip", zip_bytes)}
    )
    assert resp.status_code == 200, resp.text


def _venda(
    apolice: str, dia: str, tipo: str = "Venda nova", total: Decimal = Decimal("1000.00")
) -> tuple[str, ...]:
    parcela = total / 10
    liquido = total * Decimal("0.9")
    imposto = total - liquido
    return (
        "auto",
        apolice,
        tipo,
        "12",
        "10x",
        dia,
        dia,
        _br(parcela),
        _br(total),
        _br(imposto),
        _br(liquido),
        "0,00",
    )


def _canc(
    apolice: str, dia_canc: str, dia_emissao: str, total: Decimal = Decimal("500.00")
) -> tuple[str, ...]:
    liquido = total * Decimal("0.9")
    imposto = total - liquido
    return (
        apolice,
        "Pedido",
        dia_canc,
        dia_emissao,
        "0",
        _br(total),
        _br(imposto),
        _br(liquido),
    )


def test_todos_os_dias_conferem_inclusive_zerados(time_a: Time, owner_engine: Engine) -> None:
    _postar_mes(
        time_a,
        (
            _venda("900001", "03/11/2026", "Venda nova", Decimal("1000.00")),
            _venda("900002", "15/11/2026", "Renovação", Decimal("700.00")),
        ),
        (_canc("800001", "20/11/2026", "20/08/2026", Decimal("300.00")),),
        renovacoes=1,
        cancelamento_valor=Decimal("300.00"),
        cancelamentos_qtd=1,
    )
    dias = {NOV.replace(day=d): _zero_dia() for d in range(1, 31)}
    dias[date(2026, 11, 3)] |= {
        "vendas_novas": "100.00",
        "premio_emitido": "1000.00",
        "premio_liquido": "900.00",
        "vendas_realizadas": "1",
    }
    dias[date(2026, 11, 15)] |= {"renovacoes": "1"}
    dias[date(2026, 11, 20)] |= {"cancelamento_valor": "300.00", "cancelamentos_qtd": "1"}

    with Session(owner_engine) as db, db.begin():
        sfy.gravar_dias(db, time_a.tenant, dias)

    detalhe = time_a.cliente("gestor").get(f"/producao/conferencia/youse?mes={NOV}").json()
    assert (detalhe["estado"], detalhe["motivo"]) == ("bate", None)
    assert detalhe["segunda_fonte"]["situacao"] == "confere"
    assert detalhe["segunda_fonte"]["itens"] == 7 + 30 * 7
    assert detalhe["diferencas"] == []


def test_diferenca_em_um_dia_aparece_so_nele(time_a: Time, owner_engine: Engine) -> None:
    _postar_mes(time_a, (_venda("900001", "10/11/2026"),))
    dias = {NOV.replace(day=d): _zero_dia() for d in range(1, 31)}
    dias[date(2026, 11, 10)] |= {
        "vendas_novas": "100.00",
        "premio_emitido": "1001.00",  # 1 real a mais que o CSV
        "premio_liquido": "900.00",
        "vendas_realizadas": "1",
    }
    with Session(owner_engine) as db, db.begin():
        sfy.gravar_dias(db, time_a.tenant, dias)

    detalhe = time_a.cliente("gestor").get(f"/producao/conferencia/youse?mes={NOV}").json()
    assert (detalhe["estado"], detalhe["motivo"]) == ("nao_bate", "itens_se_compensam")
    assert len(detalhe["diferencas"]) == 1
    dif = detalhe["diferencas"][0]
    assert dif["tipo"] == "dia" and dif["dia"] == "2026-11-10"
    assert dif["medida"] == "premio_emitido"
    assert (dif["crm"], dif["segunda_fonte"], dif["diferenca"]) == (100100, 100000, -100)


def test_soma_dos_dias_diferente_do_mes_nao_e_erro(time_a: Time, owner_engine: Engine) -> None:
    # Venda em 05/11 e cancelada em 12/11: o indicador do mês deixa de fora, mas o dia 05/11 conta.
    _postar_mes(
        time_a,
        (
            _venda("900001", "03/11/2026", "Venda nova", Decimal("1000.00")),
            _venda("900002", "05/11/2026", "Venda nova", Decimal("500.00")),
        ),
        (_canc("900002", "12/11/2026", "05/11/2026", Decimal("500.00")),),
        vendas_novas=Decimal("100.00"),
        premio_emitido=Decimal("1000.00"),
        premio_liquido=Decimal("900.00"),
        vendas_realizadas=1,
        cancelamento_valor=Decimal("500.00"),
        cancelamentos_qtd=1,
        avisos=["linhas_fora_do_card:vendas:1"],
    )
    dias = {NOV.replace(day=d): _zero_dia() for d in range(1, 31)}
    dias[date(2026, 11, 3)] |= {
        "vendas_novas": "100.00",
        "premio_emitido": "1000.00",
        "premio_liquido": "900.00",
        "vendas_realizadas": "1",
    }
    dias[date(2026, 11, 5)] |= {
        "vendas_novas": "50.00",
        "premio_emitido": "500.00",
        "premio_liquido": "450.00",
        "vendas_realizadas": "1",
    }
    dias[date(2026, 11, 12)] |= {"cancelamento_valor": "500.00", "cancelamentos_qtd": "1"}

    with Session(owner_engine) as db, db.begin():
        sfy.gravar_dias(db, time_a.tenant, dias)

    detalhe = time_a.cliente("gestor").get(f"/producao/conferencia/youse?mes={NOV}").json()
    assert detalhe["segunda_fonte"]["situacao"] == "explicada"
    assert detalhe["segunda_fonte"]["motivo"] == "linhas_fora_do_indicador"
    assert detalhe["diferencas"] == [
        {
            "tipo": "mes",
            "dia": None,
            "corretora": None,
            "medida": m,
            "crm": crm,
            "segunda_fonte": fonte,
            "diferenca": fonte - crm,
            "motivo": "linhas_fora_do_indicador",
            "situacao": "explicada",
            "quantidade": None,
        }
        for m, crm, fonte in (
            ("premio_emitido", 100000, 150000),
            ("premio_liquido", 90000, 135000),
            ("vendas_novas", 10000, 15000),
            ("vendas_realizadas", 1, 2),
        )
    ]


def test_preserva_dias_ja_lidos_e_reavalia_em_nova_coleta(
    time_a: Time, owner_engine: Engine
) -> None:
    _postar_mes(time_a, (_venda("900001", "03/11/2026"),), idade=60)
    parte1 = {NOV.replace(day=d): _zero_dia() for d in range(16, 31)}
    parte2 = {NOV.replace(day=d): _zero_dia() for d in range(1, 16)}
    parte2[date(2026, 11, 3)] |= {
        "vendas_novas": "100.00",
        "premio_emitido": "1000.00",
        "premio_liquido": "900.00",
        "vendas_realizadas": "1",
    }
    with Session(owner_engine) as db, db.begin():
        sfy.gravar_dias(db, time_a.tenant, parte1)
    with Session(owner_engine) as db, db.begin():
        sfy.gravar_dias(db, time_a.tenant, parte2)

    detalhe = time_a.cliente("gestor").get(f"/producao/conferencia/youse?mes={NOV}").json()
    assert detalhe["estado"] == "bate"

    # A coleta muda apenas a apólice do dia 3. Os totais ainda batem.
    _postar_mes(
        time_a,
        (_venda("900002", "03/11/2026", "Venda nova", Decimal("1000.00")),),
        idade=30,
    )
    dia = NOV.replace(day=3)
    limite = {NOV: NOV.replace(day=30)}
    with Session(owner_engine) as db, db.begin():
        assert sfy.dias_faltantes(db, time_a.tenant, limite) == [dia]
        for _ in range(2):
            sfy.gravar_dias(db, time_a.tenant, {}, meses_sem_dias=[NOV])
            assert sfy.dias_faltantes(db, time_a.tenant, limite) == [dia]
        diferentes = db.execute(
            text(
                "SELECT DISTINCT item, situacao, motivo FROM conferencia_segunda_fonte"
                " WHERE tenant_id = :t AND seguradora = 'youse' AND situacao <> 'confere'"
            ),
            {"t": time_a.tenant},
        ).all()
        assert diferentes == [(dia.isoformat(), "sem_prova", "csv_dia_alterado")]
        sfy.gravar_dias(db, time_a.tenant, {dia: parte2[dia]})
        assert sfy.dias_faltantes(db, time_a.tenant, limite) == []


def test_csv_alterado_tem_vez_antes_de_dias_nao_lidos_e_divergentes(
    time_a: Time, owner_engine: Engine
) -> None:
    dia_alterado, divergente = NOV.replace(day=3), NOV.replace(day=30)
    _postar_mes(time_a, (_venda("900001", "03/11/2026"),), idade=60)
    with Session(owner_engine) as db, db.begin():
        sfy.gravar_dias(
            db,
            time_a.tenant,
            {dia_alterado: _zero_dia(), divergente: _zero_dia() | {"renovacoes": "1"}},
        )
    _postar_mes(time_a, (_venda("900002", "03/11/2026"),), idade=30)
    with Session(owner_engine) as db, db.begin():
        ordem = sfy.dias_faltantes(db, time_a.tenant, {NOV: divergente})
    assert ordem[:10] == [dia_alterado, *(NOV.replace(day=d) for d in range(29, 20, -1))]
    assert ordem[-1] == divergente


def test_gravar_arquivo_json_ignora_sem_segunda_fonte_e_repete_igual(
    time_a: Time, owner_engine: Engine, tmp_path: Path
) -> None:
    _postar_mes(time_a, (_venda("900001", "03/11/2026"),))
    payload = {NOV.replace(day=d).isoformat(): _zero_dia() for d in range(1, 31)}
    # Um dia sem os dois campos ignorados; outro com texto qualquer neles.
    del payload["2026-11-02"]["apolices_ativas"]
    del payload["2026-11-02"]["cotacoes_realizadas"]
    payload["2026-11-03"] |= {
        "vendas_novas": "100.00",
        "premio_emitido": "1000.00",
        "premio_liquido": "900.00",
        "vendas_realizadas": "1",
        "apolices_ativas": "999",
        "cotacoes_realizadas": "888",
    }
    arquivo = tmp_path / "dias.json"
    arquivo.write_text(json.dumps(payload), encoding="utf-8")

    assert sfy.gravar_arquivo(arquivo, tenant=time_a.tenant) == [NOV]

    consulta = text(
        "SELECT item_tipo, item, medida, valor_crm, valor_fonte, situacao, motivo,"
        " precisao_reais, corte, base FROM conferencia_segunda_fonte"
        " WHERE tenant_id = :t ORDER BY item_tipo, item, medida"
    )
    with owner_engine.connect() as conn:
        primeira = conn.execute(consulta, {"t": time_a.tenant}).all()

    detalhe = time_a.cliente("gestor").get(f"/producao/conferencia/youse?mes={NOV}").json()
    assert detalhe["estado"] == "bate"

    with Session(owner_engine) as db, db.begin():
        assert sfy.gravar_arquivo(arquivo, tenant=time_a.tenant, db=db) == [NOV]
    with owner_engine.connect() as conn:
        segunda = conn.execute(consulta, {"t": time_a.tenant}).all()
    assert segunda == primeira


@pytest.mark.parametrize(
    "conteudo",
    [
        "{}",
        '{"01/11/2026": {"vendas_realizadas": "0"}}',
        '{"2026-11-01": {"vendas_realizadas": 0, "premio_emitido": "0.00",'
        ' "premio_liquido": "0.00", "vendas_novas": "0.00", "renovacoes": "0",'
        ' "cancelamentos_qtd": "0", "cancelamento_valor": "0.00"}}',
        '{"2026-11-01": {"vendas_realizadas": "0", "premio_emitido": "0.00",'
        ' "premio_liquido": "0.00", "vendas_novas": "0.00", "renovacoes": "0",'
        ' "cancelamentos_qtd": "0", "cancelamento_valor": "0.00", "extra": "1"}}',
        '{"2026-11-01": {"vendas_realizadas": "0"}, "2026-11-01": {"vendas_realizadas": "0"}}',
    ],
)
def test_gravar_arquivo_recusa_json_invalido(
    time_a: Time, owner_engine: Engine, tmp_path: Path, conteudo: str
) -> None:
    arquivo = tmp_path / "invalido.json"
    arquivo.write_text(conteudo, encoding="utf-8")
    with Session(owner_engine) as db, pytest.raises(ValueError):
        sfy.gravar_arquivo(arquivo, tenant=time_a.tenant, db=db)


def test_arquivo_com_dia_invalido_recusa_todos(
    time_a: Time, owner_engine: Engine, tmp_path: Path
) -> None:
    _postar_mes(time_a, (_venda("900001", "03/11/2026"),))
    arquivo = tmp_path / "dias.json"
    arquivo.write_text(
        json.dumps(
            {
                "2026-11-02": _zero_dia(),
                "2026-11-03": _zero_dia() | {"premio_emitido": "99999999999999999999"},
            }
        )
    )
    with pytest.raises(ValueError), Session(owner_engine) as db, db.begin():
        sfy.gravar_arquivo(arquivo, tenant=time_a.tenant, db=db)
    with owner_engine.connect() as conn:
        assert (
            conn.scalar(
                text("SELECT count(*) FROM conferencia_segunda_fonte WHERE item_tipo = 'dia'")
            )
            == 0
        )


def test_dia_lido_sem_prova_nao_tira_a_vez_dos_nunca_lidos(
    time_a: Time, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _postar_mes(time_a, (_venda("900001", "03/11/2026"),))
    original = sfy._carregar_csvs
    monkeypatch.setattr(
        sfy, "_carregar_csvs", lambda m: (original(m)[0], yc.SemProva("relatorio_ilegivel"))
    )
    lidos: set[date] = set()
    for _ in range(3):
        with Session(owner_engine) as db, db.begin():
            escolha = sfy.dias_faltantes(db, time_a.tenant, {NOV: FIM_NOV})[:10]
            sfy.gravar_dias(db, time_a.tenant, {d: _zero_dia() for d in escolha})
        lidos.update(escolha)
    assert len(lidos) == 30
