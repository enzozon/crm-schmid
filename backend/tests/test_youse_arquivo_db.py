# ruff: noqa: F811, E402
"""Meses históricos da Youse vindos de arquivo (spec 055, #586): só dados fictícios."""

import json
import os
import subprocess
import sys
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from app import cli
from app.cadastros import listas
from app.producao import youse_arquivo
from app.producao import youse_coleta as gravador
from app.robos import avisos
from tests.conftest import criar_sessao
from tests.test_carteira_db import contexto
from tests.test_metas_c1 import Time, time_a, time_b  # noqa: F401
from tests.test_youse_coleta_db import Coletor, outro_dia
from tests.youse_ficticio import NOV, OUT, mes, pacote

TABELA = "producao_youse_arquivo"
JAN = date(2026, 1, 1)
FEV = date(2026, 2, 1)
JUL = date(2026, 7, 1)


def _mes_json(
    competencia: date = JAN,
    *,
    vendas_qtd: int = 10,
    vendas_parcela: str = "1000.00",
    vendas_total: str = "10000.00",
    vendas_liquido: str = "9000.00",
    renovacoes: int = 2,
    cancelamentos_qtd: int = 1,
    cancelamento_total: str = "500.00",
    cancelamento_liquido: str = "450.00",
) -> dict[str, Any]:
    return {
        "competencia": competencia.isoformat(),
        "vendas_qtd": vendas_qtd,
        "vendas_parcela": vendas_parcela,
        "vendas_total": vendas_total,
        "vendas_liquido": vendas_liquido,
        "renovacoes": renovacoes,
        "cancelamentos_qtd": cancelamentos_qtd,
        "cancelamento_total": cancelamento_total,
        "cancelamento_liquido": cancelamento_liquido,
    }


def _rodar_cli(
    tmp_path: Path,
    tenant: Any,
    payload: Any,
    capsys: pytest.CaptureFixture[str],
    *extra: str,
    nome: str = "totais.json",
) -> tuple[int, dict[str, Any]]:
    arquivo = tmp_path / nome
    arquivo.write_text(
        payload if isinstance(payload, str) else json.dumps(payload),
        encoding="utf-8",
    )
    capsys.readouterr()
    codigo = cli.main(["youse-arquivo-gravar", str(arquivo), "--tenant", str(tenant), *extra])
    out = capsys.readouterr().out
    return codigo, json.loads(out) if out else {}


def _contar(engine: Engine, tabela: str = TABELA) -> int:
    with engine.begin() as conn:
        n: int = conn.execute(text(f"SELECT count(*) FROM {tabela}")).scalar_one()
    return n


@pytest.fixture
def hoje_fixo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(youse_arquivo, "hoje_sp", lambda: date(2026, 12, 28))


# --- CLI e contrato ---


def test_grava_dry_run_e_repetir_nao_duplica(
    time_a: Time,
    owner_engine: Engine,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    hoje_fixo: None,
) -> None:
    payload = {
        "meses": [
            _mes_json(JAN),
            _mes_json(FEV, vendas_liquido="4500.00", cancelamento_liquido="250.00"),
        ]
    }
    codigo, saida = _rodar_cli(tmp_path, time_a.tenant, payload, capsys, "--dry-run")
    assert codigo == 0
    assert saida == {
        "dry_run": True,
        "meses": [
            {
                "competencia": "2026-01-01",
                "vendas_liquido": "9000.00",
                "cancelamento_liquido": "450.00",
                "saldo_liquido": "8550.00",
                "situacao": "ensaio",
            },
            {
                "competencia": "2026-02-01",
                "vendas_liquido": "4500.00",
                "cancelamento_liquido": "250.00",
                "saldo_liquido": "4250.00",
                "situacao": "ensaio",
            },
        ],
    }
    assert _contar(owner_engine) == 0

    codigo, saida = _rodar_cli(tmp_path, time_a.tenant, payload, capsys)
    assert codigo == 0
    assert [m["situacao"] for m in saida["meses"]] == ["gravado", "gravado"]
    assert _contar(owner_engine) == 2

    # Repetir (inclusive somando um mês novo) não duplica os já gravados e diz "repetido".
    payload_2 = {"meses": [*payload["meses"], _mes_json(date(2026, 3, 1))]}
    codigo, saida = _rodar_cli(tmp_path, time_a.tenant, payload_2, capsys, nome="totais2.json")
    assert codigo == 0
    assert [(m["competencia"], m["situacao"]) for m in saida["meses"]] == [
        ("2026-01-01", "repetido"),
        ("2026-02-01", "repetido"),
        ("2026-03-01", "gravado"),
    ]
    assert _contar(owner_engine) == 3


def test_valor_diferente_recusa_tudo_sem_gravar(
    time_a: Time,
    owner_engine: Engine,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    hoje_fixo: None,
) -> None:
    assert _rodar_cli(tmp_path, time_a.tenant, {"meses": [_mes_json(JAN)]}, capsys)[0] == 0
    # Fevereiro é novo, janeiro tem valor diferente -> nada é gravado (tudo ou nada).
    codigo, saida = _rodar_cli(
        tmp_path,
        time_a.tenant,
        {"meses": [_mes_json(FEV), _mes_json(JAN, vendas_liquido="9000.01")]},
        capsys,
        nome="dif.json",
    )
    assert codigo == 1
    assert saida["resultado"] == "recusado"
    assert saida["motivo"] == "mes_valor_diferente:2026-01"
    assert _contar(owner_engine) == 1


def test_mes_com_ativo_do_portal_recusa_tudo_sem_gravar(
    time_a: Time,
    owner_engine: Engine,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    hoje_fixo: None,
) -> None:
    gestor = time_a.cliente("gestor")
    r = gestor.post("/producao/youse/coletas", files={"arquivo": ("youse.zip", pacote(mes(NOV)))})
    assert r.status_code == 200, r.text

    codigo, saida = _rodar_cli(
        tmp_path,
        time_a.tenant,
        {"meses": [_mes_json(JAN), _mes_json(NOV)]},
        capsys,
    )
    assert codigo == 1
    assert saida == {"resultado": "recusado", "motivo": "mes_ativo_portal:2026-11"}
    assert _contar(owner_engine) == 0


@pytest.mark.parametrize(
    "payload",
    [
        {"meses": [_mes_json(JAN)], "campo_extra": 1},
        {"meses": [{**_mes_json(JAN), "extra": 2}]},
        {"meses": [_mes_json(date(2026, 12, 1))]},  # mês corrente (não encerrado)
        {"meses": [_mes_json(date(2027, 1, 1))]},  # mês futuro
        {"meses": [_mes_json(date(2026, 1, 2))]},  # fora do dia 1
        {"meses": [_mes_json(JAN, cancelamento_liquido="-0.01")]},
        {"meses": [_mes_json(JAN), _mes_json(JAN)]},
        {"meses": []},
        '{"meses": [{"competencia": "2026-01-01", "competencia": "2026-02-01"}]}',
    ],
    ids=[
        "extra_topo",
        "extra_mes",
        "mes_aberto",
        "mes_futuro",
        "dia_2",
        "negativo",
        "mes_duplicado",
        "vazio",
        "chave_json_duplicada",
    ],
)
def test_contrato_pydantic_recusa_entrada_invalida(
    time_a: Time,
    owner_engine: Engine,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    hoje_fixo: None,
    payload: Any,
) -> None:
    codigo, saida = _rodar_cli(tmp_path, time_a.tenant, payload, capsys)
    assert codigo == 1
    assert saida["resultado"] == "recusado"
    assert _contar(owner_engine) == 0


# --- interação com portal e coleta automática ---


def test_coleta_posterior_do_mesmo_mes_vira_previa_e_nao_troca_arquivo(
    time_a: Time,
    owner_engine: Engine,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    hoje_fixo: None,
) -> None:
    assert (
        _rodar_cli(
            tmp_path,
            time_a.tenant,
            {"meses": [_mes_json(OUT, vendas_total="1000.00", vendas_liquido="900.00")]},
            capsys,
        )[0]
        == 0
    )

    gestor = time_a.cliente("gestor")
    r = gestor.post(
        "/producao/youse/coletas",
        files={"arquivo": ("youse.zip", pacote(mes(OUT, 5000), mes(NOV, 2000)))},
    )
    assert r.status_code == 200, r.text
    importacao = r.json()
    assert {m["competencia"]: m["situacao"] for m in importacao["meses"]} == {
        "2026-10-01": "previa",
        "2026-11-01": "ativo",
    }
    assert {m["competencia"]: m["regras_falhas"] for m in importacao["meses"]} == {
        "2026-10-01": ["mes_ja_veio_do_arquivo"],
        "2026-11-01": [],
    }

    p = gestor.get("/producao/youse").json()
    assert [m["premio_emitido"] for m in p["meses"]] == [1000.0, 2000.0]
    assert [m["origem"] for m in p["meses"]] == ["arquivo", "portal"]
    assert p["previas"][0]["competencia"] == "2026-10-01"
    assert p["previas"][0]["regras_falhas"] == ["mes_ja_veio_do_arquivo"]


def test_youse_coleta_nao_repete_aviso_nem_pede_mes_antigo_do_arquivo(
    time_a: Time,
    owner_engine: Engine,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    hoje_fixo: None,
) -> None:
    trava = tmp_path / "chrome.trava"
    monkeypatch.setattr(listas, "_TRAVA_CHROME", trava)
    monkeypatch.setattr(gravador, "PASTA", tmp_path / "pacotes")
    monkeypatch.setattr(gravador, "ESPERA_CHROME_S", 0)
    monkeypatch.setattr(gravador, "ultimo_dia", lambda: date(2026, 12, 20))

    enviados: list[str] = []

    def _enviar(texto: str, *_: Any) -> bool:
        enviados.append(texto)
        return True

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:token-ficticio")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")
    monkeypatch.setattr(avisos, "enviar", _enviar)

    coletor = Coletor(tmp_path)
    from tests.test_youse_coleta_db import FALSO, SEGREDO

    codigo_falso = FALSO.format(raiz=str(tmp_path), trava=str(trava), segredo=SEGREDO)
    monkeypatch.setattr(gravador, "COMANDO", [sys.executable, "-c", codigo_falso])

    # Grava julho (antigo) e novembro (principal na rodada de dezembro) pelo arquivo.
    assert (
        _rodar_cli(
            tmp_path,
            time_a.tenant,
            {"meses": [_mes_json(JUL), _mes_json(NOV)]},
            capsys,
        )[0]
        == 0
    )

    coletor.responde(pacote(mes(NOV), idade=60), pacote(mes(NOV), idade=30))
    capsys.readouterr()
    assert cli.main(["youse-coleta", "--tenant", str(time_a.tenant)]) == 0
    saida1 = json.loads(capsys.readouterr().out)
    assert saida1["resultado"] == "importada"
    assert saida1["meses"][0]["motivos"] == ["mes_ja_veio_do_arquivo"]
    # Julho veio do arquivo, então não deve ser pedido na lista de meses antigos.
    pediu_1 = coletor.chamadas[0]["args"][coletor.chamadas[0]["args"].index("--meses") + 1]
    assert "2026-07" not in pediu_1.split(",")

    outro_dia(owner_engine)
    assert cli.main(["youse-coleta", "--tenant", str(time_a.tenant)]) == 0
    saida2 = json.loads(capsys.readouterr().out)
    assert saida2["resultado"] == "sem_novidade"
    assert _contar(owner_engine, "producao_youse_coletas") == 1
    assert not any("mes_ja_veio_do_arquivo" in t for t in enviados)
    assert not any("2026-07" in t for t in enviados)


def test_previa_anterior_ao_arquivo_sai_de_previas_e_aviso_com_outra_regra(
    time_a: Time,
    owner_engine: Engine,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    hoje_fixo: None,
) -> None:
    gestor = time_a.cliente("gestor")
    # 1) Prévia coletada ANTES da gravação do arquivo aparece em previas.
    r1 = gestor.post(
        "/producao/youse/coletas",
        files={"arquivo": ("antes.zip", pacote(mes(OUT, confere=False), idade=120))},
    )
    assert r1.status_code == 200, r1.text
    assert [p["regras_falhas"] for p in gestor.get("/producao/youse").json()["previas"]] == [
        ["renovacoes_x_csv"]
    ]

    # 2) Ao gravar o arquivo para o mesmo mês, a prévia anterior ao arquivo não aparece mais.
    assert _rodar_cli(tmp_path, time_a.tenant, {"meses": [_mes_json(OUT)]}, capsys)[0] == 0
    assert gestor.get("/producao/youse").json()["previas"] == []

    # 3) Coleta posterior ao arquivo que também falha em outra regra mantém previas com ambas.
    r2 = gestor.post(
        "/producao/youse/coletas",
        files={"arquivo": ("depois_falha.zip", pacote(mes(OUT, confere=False), idade=60))},
    )
    assert r2.status_code == 200, r2.text
    assert gestor.get("/producao/youse").json()["previas"][0]["regras_falhas"] == [
        "renovacoes_x_csv",
        "mes_ja_veio_do_arquivo",
    ]

    # 4) Coleta posterior ao arquivo sem outras falhas mostra só mes_ja_veio_do_arquivo.
    r3 = gestor.post(
        "/producao/youse/coletas",
        files={"arquivo": ("depois_ok.zip", pacote(mes(OUT), idade=30))},
    )
    assert r3.status_code == 200, r3.text
    assert gestor.get("/producao/youse").json()["previas"][0]["regras_falhas"] == [
        "mes_ja_veio_do_arquivo"
    ]

    # 5) Aviso youse_coleta_nao_confere: ignora mes_ja_veio_do_arquivo, mas avisa outras regras.
    enviados: list[str] = []
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:token-ficticio")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")

    def enviar(texto: str, *_: object) -> bool:
        enviados.append(texto)
        return True

    monkeypatch.setattr(avisos, "enviar", enviar)

    gravador._avisar_rodada(
        owner_engine,
        time_a.tenant,
        {
            "resultado": "importada",
            "meses": [
                {
                    "mes": "2026-10",
                    "fechado": True,
                    "confere": False,
                    "motivos": ["mes_ja_veio_do_arquivo"],
                },
                {
                    "mes": "2026-11",
                    "fechado": True,
                    "confere": False,
                    "motivos": ["renovacoes_x_csv", "mes_ja_veio_do_arquivo"],
                },
            ],
            "perdidos": {},
        },
    )
    assert len(enviados) == 1
    assert "2026-11: renovacoes_x_csv" in enviados[0]
    assert "mes_ja_veio_do_arquivo" not in enviados[0]


# --- GET /producao/youse, conferências e isolamento ---


def test_julho_em_diante_identico_e_nulos_e_soma_do_ano(
    time_a: Time,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    hoje_fixo: None,
) -> None:
    gestor = time_a.cliente("gestor")
    r = gestor.post(
        "/producao/youse/coletas", files={"arquivo": ("youse.zip", pacote(mes(JUL, 2000)))}
    )
    assert r.status_code == 200
    antes = gestor.get("/producao/youse").json()
    assert antes["meses"][0]["origem"] == "portal"
    assert antes["meses"][0]["cancelamento_liquido"] is None
    assert antes["anos"][0]["cotacoes_realizadas"] == 20
    assert antes["anos"][0]["apolices_ativas"] == 7

    assert (
        _rodar_cli(
            tmp_path,
            time_a.tenant,
            {
                "meses": [
                    _mes_json(
                        JAN,
                        vendas_qtd=3,
                        vendas_parcela="100.00",
                        vendas_total="1000.00",
                        vendas_liquido="900.00",
                        renovacoes=1,
                        cancelamentos_qtd=1,
                        cancelamento_total="50.00",
                        cancelamento_liquido="45.00",
                    )
                ]
            },
            capsys,
        )[0]
        == 0
    )

    depois = gestor.get("/producao/youse").json()
    assert len(depois["meses"]) == 2
    # Mês de julho em diante permanece idêntico.
    assert depois["meses"][1] == antes["meses"][0]
    assert depois["coletado_em"] == antes["coletado_em"]

    arq = depois["meses"][0]
    assert arq["origem"] == "arquivo"
    assert arq["apolices_ativas"] is None
    assert arq["cotacoes_realizadas"] is None
    assert arq["coletado_em"] is None
    assert arq["fechado"] is True
    assert arq["periodo_fim"] == "2026-01-31"
    assert (arq["premio_emitido"], arq["premio_liquido"], arq["vendas_novas"]) == (
        1000.0,
        900.0,
        100.0,
    )
    assert (arq["cancelamento_valor"], arq["cancelamento_liquido"]) == (50.0, 45.0)

    ano = depois["anos"][0]
    assert ano["meses"] == 2
    assert ano["premio_emitido"] == 3000.0
    assert ano["premio_liquido"] == 2700.0
    assert ano["cotacoes_realizadas"] == 20  # soma só dos meses que têm (julho)
    assert ano["apolices_ativas"] == 7  # estoque: último mês (julho)

    # Mês do arquivo não entra em coletas nem tem CSV para baixar.
    assert len(gestor.get("/producao/youse/coletas").json()) == 1
    assert gestor.get(f"/producao/youse/meses/{arq['id']}/vendas.csv").status_code == 404


def test_ano_so_com_arquivo_mantem_nulos_e_coletado_em_nulo_e_aparece_sem_segunda_fonte(
    time_a: Time,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    hoje_fixo: None,
) -> None:
    assert _rodar_cli(tmp_path, time_a.tenant, {"meses": [_mes_json(JAN)]}, capsys)[0] == 0
    gestor = time_a.cliente("gestor")
    p = gestor.get("/producao/youse").json()
    assert p["coletado_em"] is None
    assert p["anos"][0]["apolices_ativas"] is None
    assert p["anos"][0]["cotacoes_realizadas"] is None

    [conferencia] = gestor.get("/producao/youse/conferencia").json()
    assert conferencia["competencia"] == "2026-01-01"
    assert all(m["motivo"] == "sem_segunda_fonte" for m in conferencia["medidas"])
    fech = gestor.get("/producao/fechamento", params={"mes": "2026-01-01"}).json()
    youse_fech = next(s for s in fech["seguradoras"] if s["seguradora"] == "youse")
    liquido = next(m for m in youse_fech["medidas"] if m["medida"] == "premio_liquido")
    assert (liquido["crm"], liquido["situacao"], liquido["motivo"]) == (
        "9000.00",
        "sem_prova",
        "sem_segunda_fonte",
    )
    conf = gestor.get("/producao/conferencia", params={"mes": "2026-01-01"}).json()
    youse_conf = next(s for s in conf["seguradoras"] if s["seguradora"] == "youse")
    assert (youse_conf["valor"], youse_conf["estado"], youse_conf["motivo"]) == (
        "9000.00",
        "falta_conferir",
        "sem_segunda_fonte",
    )


# --- RLS, gatilhos e migração ---


def test_rls_isolamento_papeis_e_crm_app_nao_grava(
    time_a: Time,
    time_b: Time,
    owner_engine: Engine,
    app_engine: Engine,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    hoje_fixo: None,
) -> None:
    assert _rodar_cli(tmp_path, time_a.tenant, {"meses": [_mes_json(JAN)]}, capsys)[0] == 0

    def ler_como(time: Time, quem: str) -> int:
        token = criar_sessao(owner_engine, time.tenant, time.ids[quem])
        with app_engine.begin() as conn:
            contexto(conn, time.tenant, token)
            return int(conn.execute(text(f"SELECT count(*) FROM {TABELA}")).scalar_one())

    assert ler_como(time_a, "gestor") == 1
    assert ler_como(time_a, "davi") == 0  # comercial não lê
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE usuarios SET papel = 'administrativo' WHERE id = :u"),
            {"u": time_a.ids["davi"]},
        )
    assert ler_como(time_a, "davi") == 0  # administrativo não lê
    assert ler_como(time_b, "gestor") == 0  # outro tenant não lê

    token_gestor = criar_sessao(owner_engine, time_a.tenant, time_a.ids["gestor"])
    with pytest.raises(DBAPIError, match="permission denied"), app_engine.begin() as conn:
        contexto(conn, time_a.tenant, token_gestor)
        conn.execute(
            text(
                f"INSERT INTO {TABELA} (tenant_id, competencia, vendas_qtd, vendas_parcela,"
                " vendas_total, vendas_liquido, renovacoes, cancelamentos_qtd, cancelamento_total,"
                " cancelamento_liquido, arquivo_sha256)"
                " VALUES (:t, '2026-03-01', 1, 10, 100, 90, 0, 0, 0, 0, repeat('a', 64))"
            ),
            {"t": time_a.tenant},
        )


@pytest.mark.parametrize(
    "comando",
    [
        f"DELETE FROM {TABELA}",
        f"UPDATE {TABELA} SET vendas_liquido = 0",
        f"TRUNCATE {TABELA}",
    ],
)
def test_delete_update_e_truncate_recusados(
    time_a: Time,
    owner_engine: Engine,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    hoje_fixo: None,
    comando: str,
) -> None:
    assert _rodar_cli(tmp_path, time_a.tenant, {"meses": [_mes_json(JAN)]}, capsys)[0] == 0
    with pytest.raises(DBAPIError, match="não pode ser"), owner_engine.begin() as conn:
        conn.execute(text(comando))


def test_migracao_0125_sobe_desce_e_sobe_e_recusa_com_dados(
    time_a: Time,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    hoje_fixo: None,
) -> None:
    def alembic(*args: str) -> subprocess.CompletedProcess[str]:
        raiz = Path(__file__).resolve().parents[1]
        return subprocess.run(["alembic", *args], cwd=raiz, capture_output=True, text=True)

    assert _rodar_cli(tmp_path, time_a.tenant, {"meses": [_mes_json(JAN)]}, capsys)[0] == 0
    monkeypatch.delenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", raising=False)
    recusa = alembic("downgrade", "0124")
    assert recusa.returncode != 0 and "0125 recusado" in recusa.stderr

    monkeypatch.setenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", "1")
    desce = alembic("downgrade", "0124")
    assert desce.returncode == 0, desce.stderr
    sobe = alembic("upgrade", "head")
    assert sobe.returncode == 0, sobe.stderr
