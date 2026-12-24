# ruff: noqa: F811, E402
"""Produção Youse (spec 055): só valores fictícios, PostgreSQL com RLS."""

import io
import json
import os
import re
import subprocess
import zipfile
from collections.abc import Callable
from datetime import date
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from app import cli
from tests.conftest import criar_sessao
from tests.test_carteira_db import contexto
from tests.test_metas_c1 import Time, time_a, time_b  # noqa: F401
from tests.youse_ficticio import NOV, OUT, mes, pacote

TABELAS = ("producao_youse_coletas", "producao_youse_mensal", "producao_youse_relatorios")


def importar(cliente: Any, dados: bytes) -> Any:
    return cliente.post("/producao/youse/coletas", files={"arquivo": ("youse.zip", dados)})


def importado(cliente: Any, dados: bytes) -> dict[str, Any]:
    r = importar(cliente, dados)
    assert r.status_code == 200, r.text
    corpo: dict[str, Any] = r.json()
    return corpo


def painel(cliente: Any) -> dict[str, Any]:
    r = cliente.get("/producao/youse")
    assert r.status_code == 200, r.text
    corpo: dict[str, Any] = r.json()
    return corpo


def contar(engine: Engine, tabela: str) -> int:
    with engine.begin() as conn:
        n: int = conn.execute(text(f"SELECT count(*) FROM {tabela}")).scalar_one()
    return n


def test_importa_mostra_meses_e_acumulado(time_a: Time) -> None:
    gestor = time_a.cliente("gestor")
    r = importado(gestor, pacote(mes(OUT, 1000), mes(NOV, 2000)))
    assert r["repetida"] is False
    assert [m["situacao"] for m in r["meses"]] == ["ativo", "ativo"]

    p = painel(gestor)
    assert [m["competencia"] for m in p["meses"]] == ["2026-10-01", "2026-11-01"]
    assert p["meses"][1]["premio_emitido"] == 2000
    ano = p["anos"][0]
    assert (ano["ano"], ano["premio_emitido"], ano["premio_liquido"]) == (2026, 3000, 2700)
    assert ano["vendas_realizadas"] == 2
    assert ano["apolices_ativas"] == 11  # estoque: vale o último mês, não a soma


def test_repetir_o_lote_nao_grava(time_a: Time, owner_engine: Engine) -> None:
    gestor = time_a.cliente("gestor")
    dados = pacote(mes(NOV))
    importado(gestor, dados)
    assert importado(gestor, dados)["repetida"] is True
    assert [contar(owner_engine, t) for t in TABELAS] == [1, 1, 2]


def test_coleta_nova_substitui_e_guarda_a_anterior(time_a: Time, owner_engine: Engine) -> None:
    gestor = time_a.cliente("gestor")
    importado(gestor, pacote(mes(NOV, 1000), idade=60))
    importado(gestor, pacote(mes(NOV, 1500), idade=30))
    assert [m["premio_emitido"] for m in painel(gestor)["meses"]] == [1500]
    assert contar(owner_engine, "producao_youse_mensal") == 2
    catalogo = gestor.get("/producao/youse/coletas").json()
    assert [c["meses"][0]["situacao"] for c in catalogo] == ["ativo", "substituido"]


def test_coleta_antiga_entra_no_catalogo_sem_substituir(time_a: Time) -> None:
    gestor = time_a.cliente("gestor")
    importado(gestor, pacote(mes(NOV, 1500), idade=30))
    r = importado(gestor, pacote(mes(NOV, 1000), mes(OUT, 700), idade=600))
    assert {m["competencia"]: m["situacao"] for m in r["meses"]} == {
        "2026-11-01": "substituido",
        "2026-10-01": "ativo",
    }
    assert [m["premio_emitido"] for m in painel(gestor)["meses"]] == [700, 1500]


@pytest.mark.parametrize("fim", [date(2026, 11, 20), date(2026, 11, 30)])
def test_parcial_posterior_nao_substitui_o_mes_fechado(time_a: Time, fim: date) -> None:
    gestor = time_a.cliente("gestor")
    fechado, vendas = mes(NOV, 1000)
    parcial = fechado.model_copy(update={"periodo_fim": fim, "fechado": False})
    importado(gestor, pacote((fechado, vendas), idade=60))
    r = importado(gestor, pacote((parcial, vendas), idade=30))
    assert r["meses"][0]["situacao"] == "substituido"
    assert [(m["periodo_fim"], m["fechado"]) for m in painel(gestor)["meses"]] == [
        ("2026-11-30", True)
    ]


def test_parcial_que_vai_mais_longe_substitui_o_anterior(time_a: Time) -> None:
    gestor = time_a.cliente("gestor")
    for dia, idade, premio in ((10, 60, 1000), (20, 30, 1500)):
        linha, vendas = mes(NOV, premio)
        parcial = linha.model_copy(update={"periodo_fim": date(2026, 11, dia), "fechado": False})
        r = importado(gestor, pacote((parcial, vendas), idade=idade))
        assert r["meses"][0]["situacao"] == "ativo"
    assert [(m["periodo_fim"], m["premio_emitido"]) for m in painel(gestor)["meses"]] == [
        ("2026-11-20", 1500)
    ]


def test_mes_que_nao_confere_fica_em_previa(time_a: Time) -> None:
    gestor = time_a.cliente("gestor")
    importado(gestor, pacote(mes(NOV, 1000), idade=60))
    r = importado(gestor, pacote(mes(NOV, 5000, confere=False), idade=30))
    assert r["meses"][0]["situacao"] == "previa"
    p = painel(gestor)
    assert [m["premio_emitido"] for m in p["meses"]] == [1000]
    assert p["previas"][0]["regras_falhas"] == ["renovacoes_x_csv"]

    importado(gestor, pacote(mes(NOV, 1100), idade=10))
    assert painel(gestor)["previas"] == []  # coleta boa mais nova resolve a pendência


@pytest.mark.parametrize("adulterar", ["relatorio", "nao_zip", "futuro", "sem_assessoria"])
def test_recusa_pacote_invalido_sem_gravar(
    time_a: Time, owner_engine: Engine, adulterar: str
) -> None:
    if adulterar == "nao_zip":
        dados = b"nada"
    elif adulterar == "futuro":
        dados = pacote(mes(NOV), idade=-60)
    elif adulterar == "sem_assessoria":
        dados = pacote(mes(NOV), assessoria=" ")
    else:
        saida = io.BytesIO()
        with (
            zipfile.ZipFile(io.BytesIO(pacote(mes(NOV)))) as z,
            zipfile.ZipFile(saida, "w") as novo,
        ):
            for nome in z.namelist():
                extra = b"9000000000777" if nome.endswith("vendas.csv") else b""
                novo.writestr(nome, z.read(nome) + extra)
        dados = saida.getvalue()
    r = importar(time_a.cliente("gestor"), dados)
    assert r.status_code == 422
    assert "9000000000777" not in r.text
    assert [contar(owner_engine, t) for t in TABELAS] == [0, 0, 0]


def _reescrito(mudar: Callable[[dict[str, Any], dict[str, bytes]], None]) -> bytes:
    """Pacote com `lote.json` e relatórios alterados, sem passar pela validação do bot."""
    with zipfile.ZipFile(io.BytesIO(pacote(mes(NOV)))) as z:
        arquivos = {n: z.read(n) for n in z.namelist()}
    lote = json.loads(arquivos["lote.json"])
    mudar(lote, arquivos)
    arquivos["lote.json"] = json.dumps(lote).encode()
    saida = io.BytesIO()
    with zipfile.ZipFile(saida, "w", zipfile.ZIP_DEFLATED) as novo:
        for nome, conteudo in arquivos.items():
            novo.writestr(nome, conteudo)
    return saida.getvalue()


def _colunas_desconhecidas(lote: dict[str, Any], arquivos: dict[str, bytes]) -> None:
    """Hash e conferência coerentes: só o formato denuncia o relatório com dado pessoal."""
    conteudo = b"Nome,CPF\nPESSOA FICTICIA,00000000000\n"
    arquivos["2026-11-vendas.csv"] = conteudo
    lote["meses"][0] |= {
        "csv_vendas_sha256": sha256(conteudo).hexdigest(),
        "conferencia": "nao_confere",
        "regras_falhas": ["csv:cabecalho"],
    }


@pytest.mark.parametrize(
    "mudar",
    [
        _colunas_desconhecidas,
        lambda lote, _: lote.update(coletado_em="2026-12-01T12:00:00"),
        lambda lote, _: lote.update(assessoria="a\x00"),
        lambda lote, _: lote["meses"][0].update(premio_emitido="1e400"),
        lambda lote, _: lote["meses"][0].update(cotacoes_realizadas=2**31),
        lambda lote, _: lote["meses"][0].update(competencia="2026-11-02"),
        lambda lote, _: lote["meses"][0].update(periodo_fim="2026-11-20"),
        lambda lote, _: lote["meses"][0].update(competencia="9999-12-01", periodo_fim="9999-12-31"),
        lambda lote, _: lote.update(coletado_em="2026-11-20T12:00:00-03:00"),
        lambda _, arquivos: arquivos.update({f"{i}.csv": b" " * 7_000_000 for i in range(5)}),
    ],
    ids=[
        "colunas_desconhecidas",
        "sem_fuso",
        "caractere_nulo",
        "expoente_enorme",
        "inteiro_enorme",
        "fora_do_dia_1",
        "parcial_como_fechado",
        "fim_do_calendario",
        "periodo_depois_da_coleta",
        "zip_enorme",
    ],
)
def test_pacote_malformado_e_422_sem_gravar(
    time_a: Time,
    owner_engine: Engine,
    mudar: Callable[[dict[str, Any], dict[str, bytes]], None],
) -> None:
    r = importar(time_a.cliente("gestor"), _reescrito(mudar))
    assert r.status_code == 422, r.text
    assert "PESSOA" not in r.text
    assert [contar(owner_engine, t) for t in TABELAS] == [0, 0, 0]


def test_recusa_outra_assessoria(time_a: Time) -> None:
    gestor = time_a.cliente("gestor")
    importado(gestor, pacote(mes(OUT)))
    assert importar(gestor, pacote(mes(NOV), assessoria="OUTRA FICTICIA")).status_code == 409


def test_relatorio_original_so_para_gestor_e_com_auditoria(
    time_a: Time, time_b: Time, owner_engine: Engine
) -> None:
    gestor = time_a.cliente("gestor")
    novembro = mes(NOV)
    importado(gestor, pacote(novembro))
    ident = painel(gestor)["meses"][0]["id"]
    rota = f"/producao/youse/meses/{ident}/vendas.csv"
    r = gestor.get(rota)
    assert (r.status_code, r.content) == (200, novembro[1])
    assert "youse-2026-11-vendas.csv" in r.headers["content-disposition"]
    with owner_engine.begin() as conn:
        detalhe = conn.execute(
            text("SELECT detalhe FROM auditoria_producao WHERE acao = 'exportar'")
        ).scalar_one()
    assert detalhe["alvo"] == "youse"
    assert time_a.cliente("davi").get(rota).status_code == 403
    assert time_b.cliente("gestor").get(rota).status_code == 404


@pytest.mark.parametrize("quem", ["davi", "adm"])
def test_so_gestor_acessa(
    time_a: Time, owner_engine: Engine, app_engine: Engine, quem: str
) -> None:
    """O total é da assessoria inteira, sem divisão por carteira."""
    importado(time_a.cliente("gestor"), pacote(mes(NOV)))
    if quem == "adm":
        with owner_engine.begin() as conn:
            conn.execute(
                text("UPDATE usuarios SET papel = 'administrativo' WHERE id = :u"),
                {"u": time_a.ids["davi"]},
            )
    outro = time_a.cliente("davi")
    assert outro.get("/producao/youse").status_code == 403
    assert outro.get("/producao/youse/coletas").status_code == 403
    assert importar(outro, pacote(mes(OUT))).status_code == 403
    assert _vistos(time_a, "davi", owner_engine, app_engine) == [0, 0, 0]


def test_isolamento_entre_tenants(
    time_a: Time, time_b: Time, app_engine: Engine, owner_engine: Engine
) -> None:
    importado(time_a.cliente("gestor"), pacote(mes(NOV)))
    outro = time_b.cliente("gestor")
    assert painel(outro) == {"meses": [], "anos": [], "previas": [], "coletado_em": None}
    assert outro.get("/producao/youse/coletas").json() == []
    assert _vistos(time_a, "gestor", owner_engine, app_engine) == [1, 1, 2]
    assert _vistos(time_b, "gestor", owner_engine, app_engine) == [0, 0, 0]
    importado(outro, pacote(mes(NOV)))  # o mesmo pacote em outro tenant é outra coleta


def _vistos(time: Time, quem: str, owner_engine: Engine, app_engine: Engine) -> list[int]:
    """Quantas linhas de cada tabela a RLS mostra à pessoa."""
    token = criar_sessao(owner_engine, time.tenant, time.ids[quem])
    with app_engine.begin() as conn:
        contexto(conn, time.tenant, token)
        return [conn.execute(text(f"SELECT count(*) FROM {t}")).scalar_one() for t in TABELAS]


@pytest.mark.parametrize("campo", ["importado_por", "importado_em"])
def test_app_nao_escolhe_quem_nem_quando_importou(
    time_a: Time, owner_engine: Engine, app_engine: Engine, campo: str
) -> None:
    valor = f"'{time_a.ids['davi']}'" if campo == "importado_por" else "'2020-01-01'"
    token = criar_sessao(owner_engine, time_a.tenant, time_a.ids["gestor"])
    with (
        pytest.raises(DBAPIError, match="row-level security|permission denied"),
        app_engine.begin() as conn,
    ):
        contexto(conn, time_a.tenant, token)
        conn.execute(
            text(
                "INSERT INTO producao_youse_coletas (lote_sha256, coletado_em, assessoria,"
                f" {campo}) VALUES (repeat('a', 64), now(), 'ASSESSORIA FICTICIA', {valor})"
            )
        )


ANOS = 365 * 24 * 60  # em minutos, a unidade de `idade`


def _excluir(engine: Engine) -> int:
    with engine.begin() as conn:
        n: int = conn.execute(
            text("UPDATE producao_youse_relatorios SET conteudo = NULL WHERE conteudo IS NOT NULL")
        ).rowcount
    return n


@pytest.mark.parametrize("tabela", TABELAS)
def test_linha_nunca_e_apagada(time_a: Time, owner_engine: Engine, tabela: str) -> None:
    antigo = mes(date(2020, 11, 1))
    importado(time_a.cliente("gestor"), pacote(antigo, idade=6 * ANOS))
    with pytest.raises(DBAPIError, match="não pode ser apagada"), owner_engine.begin() as conn:
        conn.execute(text(f"DELETE FROM {tabela}"))


@pytest.mark.parametrize("tabela", TABELAS)
def test_tabela_nunca_e_esvaziada(time_a: Time, owner_engine: Engine, tabela: str) -> None:
    importado(time_a.cliente("gestor"), pacote(mes(NOV)))
    with pytest.raises(DBAPIError, match="não pode ser esvaziada"), owner_engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {tabela} CASCADE"))


def test_relatorio_fica_guardado_por_5_anos(time_a: Time, owner_engine: Engine) -> None:
    importado(
        time_a.cliente("gestor"), pacote(mes(date(2020, 11, 1)), idade=5 * ANOS - 3 * 24 * 60)
    )
    with pytest.raises(DBAPIError, match="guardado por 5 anos"):
        _excluir(owner_engine)


def test_exclusao_depois_do_prazo_fica_registrada(time_a: Time, owner_engine: Engine) -> None:
    gestor = time_a.cliente("gestor")
    importado(gestor, pacote(mes(date(2020, 11, 1), 700), idade=6 * ANOS))
    assert _excluir(owner_engine) == 2
    with owner_engine.begin() as conn:
        linhas = conn.execute(
            text(
                "SELECT r.conteudo, r.excluido_por, r.excluido_rotina, c.lote_sha256,"
                " r.excluido_em > now() - interval '1 minute' AS agora"
                " FROM producao_youse_relatorios r JOIN producao_youse_coletas c"
                " ON (c.tenant_id, c.id) = (r.tenant_id, r.coleta_id)"
            )
        ).all()
    assert len(linhas) == 2
    assert all(x.conteudo is None and x.agora and x.lote_sha256 for x in linhas)
    assert {(x.excluido_por, x.excluido_rotina) for x in linhas} == {(None, "crm_owner")}

    p = painel(gestor)  # os números do painel continuam
    assert p["meses"][0]["premio_emitido"] == 700
    r = gestor.get(f"/producao/youse/meses/{p['meses'][0]['id']}/vendas.csv")
    assert (r.status_code, r.json()["detail"]) == (404, "Relatório excluído após o prazo de guarda")


def test_prazo_conta_por_coleta(time_a: Time, owner_engine: Engine) -> None:
    """O mesmo relatório em duas coletas: a nova mantém a própria cópia."""
    gestor = time_a.cliente("gestor")
    antigo = mes(date(2020, 11, 1))
    importado(gestor, pacote(antigo, idade=6 * ANOS))
    assert _excluir(owner_engine) == 2
    importado(gestor, pacote(antigo, idade=60))
    ident = painel(gestor)["meses"][0]["id"]
    assert gestor.get(f"/producao/youse/meses/{ident}/vendas.csv").content == antigo[1]


@pytest.mark.parametrize(
    "comando",
    [
        "UPDATE producao_youse_relatorios SET excluido_rotina = 'x'",
        "UPDATE producao_youse_relatorios SET conteudo = NULL, sha256 = repeat('a', 64)",
        "UPDATE producao_youse_coletas SET coletado_em = now()",
    ],
)
def test_registro_nao_pode_ser_alterado(time_a: Time, owner_engine: Engine, comando: str) -> None:
    importado(time_a.cliente("gestor"), pacote(mes(date(2020, 11, 1)), idade=6 * ANOS))
    with pytest.raises(DBAPIError, match="CR409|não pode ser"), owner_engine.begin() as conn:
        conn.execute(text(comando))


def test_texto_da_guarda_de_5_anos() -> None:
    raiz = Path(__file__).resolve().parents[2]
    spec = (raiz / "docs/specs/055-producao-youse.md").read_text(encoding="utf-8")
    regras = spec.split("## Regras de negócio")[1].split("\n## ")[0]
    numeros = [int(n) for n in re.findall(r"^(\d+)\. ", regras, re.M)]
    assert numeros == list(range(1, len(numeros) + 1))
    for caminho in ("bots/youse/README.md", "bots/youse/src/bot_youse_renda/rodada.py"):
        texto = (raiz / caminho).read_text(encoding="utf-8")
        assert "5 anos" in texto, caminho
        assert not re.search("Guarda permanente|sem prazo", texto), caminho


def test_cli_do_operador(time_a: Time, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    def rodar(dados: bytes) -> tuple[int, dict[str, Any]]:
        arquivo = tmp_path / "p.zip"
        arquivo.write_bytes(dados)
        codigo = cli.main(["importar-youse", str(arquivo), "--tenant", str(time_a.tenant)])
        saida = capsys.readouterr().out
        return codigo, json.loads(saida) if saida else {}

    bom = pacote(mes(NOV), idade=60)
    codigo, saida = rodar(bom)
    assert (codigo, saida["publicados"], saida["previas"]) == (0, 1, 0)
    assert rodar(bom)[0] == 5
    assert rodar(pacote(mes(NOV, 9, confere=False), idade=5))[0] == 6
    assert rodar(b"nada") == (1, {})


def test_descida_recusa_com_dados(time_a: Time, monkeypatch: pytest.MonkeyPatch) -> None:
    def alembic(*args: str) -> subprocess.CompletedProcess[str]:
        raiz = Path(__file__).resolve().parents[1]
        return subprocess.run(["alembic", *args], cwd=raiz, capture_output=True, text=True)

    importado(time_a.cliente("gestor"), pacote(mes(NOV)))
    monkeypatch.delenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", raising=False)
    recusa = alembic("downgrade", "0091")
    assert recusa.returncode != 0 and "0092 recusado" in recusa.stderr
    monkeypatch.setenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", "1")
    desce = alembic("downgrade", "0091")
    assert desce.returncode == 0, desce.stderr
    sobe = alembic("upgrade", "head")
    assert sobe.returncode == 0, sobe.stderr


def test_copia_do_bot_corresponde_ao_manifesto() -> None:
    copia = Path(__file__).resolve().parents[2] / "bots/youse"
    manifesto = json.loads((copia / "origem.json").read_text(encoding="utf-8"))
    for arquivo, esperado in manifesto["sha256"].items():
        assert sha256((copia / arquivo).read_bytes()).hexdigest() == esperado, arquivo
