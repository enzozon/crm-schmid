import csv
import os
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock
from uuid import UUID

import pytest
from playwright.sync_api import Page

from app import cli
from app.cadastros import listas

_TENANT = UUID(int=1)


@pytest.fixture
def pagina() -> MagicMock:
    pg = MagicMock(spec=Page)
    pg.url = "https://portal.exemplo.test/lista"
    pg.locator.return_value.count.return_value = 0
    return pg


def test_zurich_percorre_paginas(pagina: MagicMock) -> None:
    pagina.locator.return_value.inner_text.side_effect = ["1 de 2", "1 de 2", "2 de 2"]
    pagina.locator.return_value.evaluate_all.side_effect = [
        [[str(n), "Corretora Fictícia"] for n in range(50)],
        [["50", "Última Fictícia"]],
    ]
    linhas, total = listas.ler_zurich(pagina)
    assert len(linhas) == total == 51
    assert linhas[-1] == ("50", "Última Fictícia", "", "")
    pagina.locator.return_value.click.assert_called_once()


def test_zurich_rejeita_pagina_intermediaria_curta(pagina: MagicMock) -> None:
    pagina.locator.return_value.inner_text.return_value = "1 de 2"
    pagina.locator.return_value.evaluate_all.return_value = [["1", "Corretora Fictícia"]]
    with pytest.raises(listas.FalhaLista, match="paginacao_incompleta"):
        listas.ler_zurich(pagina)


def test_ezze_le_resposta_inteira(pagina: MagicMock) -> None:
    evento = pagina.expect_response.return_value.__enter__.return_value
    evento.value.status = 200
    evento.value.ok = True
    evento.value.json.return_value = {
        "objetoRetorno": {
            "ConsultaCorretoresAssessoria": [
                {
                    "CodigoPessoa": "A1",
                    "NomePessoa": "Corretora A",
                    "NumeroCpfCnpj": "",
                    "Ativo": True,
                },
                {
                    "CodigoPessoa": "A2",
                    "NomePessoa": "Corretora B",
                    "NumeroCpfCnpj": "",
                    "Ativo": False,
                },
            ]
        }
    }
    linhas, total = listas.ler_ezze(pagina)
    assert total == 2
    assert [linha[3] for linha in linhas] == ["Ativo", "Inativo"]


@pytest.mark.parametrize("tela", [1, 2])
def test_suhai_confere_total_e_projeta_campos(pagina: MagicMock, tela: int) -> None:
    """A tela pode contar só pessoa jurídica (filtro padrão) ou todas."""
    pagina.get_by_text.return_value.first.inner_text.return_value = f"Total de Registros: {tela}"
    pagina.evaluate.return_value = {
        "linhas": [["1", "Corretora A", "", 1], ["2", "Pessoa Exemplo", "", 1]],
        "juridicas": 1,
    }
    linhas, total = listas.ler_suhai(pagina)
    assert [linha[3] for linha in linhas] == ["Ativo", "Ativo"]
    assert total == 2
    js = pagina.evaluate.call_args.args[0]
    assert "cd_TipoPessoa" in js
    assert "ClientSecret" not in js and "Banco" not in js


def test_suhai_rejeita_total_diferente(pagina: MagicMock) -> None:
    pagina.get_by_text.return_value.first.inner_text.return_value = "Total de Registros: 3"
    pagina.evaluate.return_value = {"linhas": [["1", "Corretora A", "", 1]], "juridicas": 1}
    with pytest.raises(listas.FalhaLista, match="total_incompleto"):
        listas.ler_suhai(pagina)


@pytest.mark.parametrize("rotulo", ["Total de corretoras: 2", "2 corretoras", "1–1 de 2"])
def test_justos_le_colunas_projetadas_sem_exportar(pagina: MagicMock, rotulo: str) -> None:
    pagina.get_by_text.return_value.first.inner_text.return_value = rotulo
    pagina.evaluate.side_effect = [
        [["Corretora A", "", "1"]],
        [["Corretora B", "", "2"]],
    ]
    linhas, total = listas.ler_justos(pagina)
    assert linhas == [("1", "Corretora A", "", ""), ("2", "Corretora B", "", "")]
    assert total == 2
    pagina.get_by_role.return_value.click.assert_called_once()
    assert "Email" not in pagina.evaluate.call_args.args[0]
    assert "Telefone" not in pagina.evaluate.call_args.args[0]


@pytest.mark.parametrize("ler", listas.LEITORES.values())
@pytest.mark.parametrize(
    ("bloqueio", "mensagem"), [("login", "navegador_sem_login"), ("captcha", "captcha_no_portal")]
)
def test_leitores_param_antes_da_coleta(
    pagina: MagicMock, ler: Callable[[Page], listas.Coleta], bloqueio: str, mensagem: str
) -> None:
    if bloqueio == "login":
        pagina.url = "https://portal.exemplo.test/#/login"
    else:
        pagina.locator.return_value.count.return_value = 1
    with pytest.raises(listas.FalhaLista, match=mensagem):
        ler(pagina)
    pagina.evaluate.assert_not_called()
    pagina.expect_response.assert_not_called()


@pytest.fixture
def coletar(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    fake = MagicMock()
    monkeypatch.setattr(listas, "coletar", fake)
    return fake


def _linhas(n: int) -> list[listas.Linha]:
    return [(str(i), f"Exemplo {i}", "", "") for i in range(n)]


def test_grava_csv_privado_e_cruza(tmp_path: Path, coletar: MagicMock) -> None:
    pasta = tmp_path / "listas"
    coletar.return_value = (_linhas(2), 2)
    cruzar = MagicMock(return_value=0)
    assert listas.processar("justos", _TENANT, False, cruzar, pasta=pasta) == 0
    (arquivo,) = pasta.glob("*.csv")
    assert pasta.stat().st_mode & 0o777 == 0o700
    assert arquivo.stat().st_mode & 0o777 == 0o600
    assert arquivo.read_text().splitlines()[0] == "codigo;nome;cnpj;status_no_portal"
    cruzar.assert_called_once_with("justos", arquivo, _TENANT)


@pytest.mark.parametrize(
    ("atual", "total", "mensagem"),
    [(10, 11, "total_incompleto"), (79, 79, "total_abaixo_de_80_por_cento")],
)
def test_rejeita_antes_de_gravar(
    tmp_path: Path, coletar: MagicMock, atual: int, total: int, mensagem: str
) -> None:
    anterior = tmp_path / f"suhai_{_TENANT}_antes.csv"
    with anterior.open("w", newline="") as f:
        writer = csv.writer(f, delimiter=";")
        writer.writerow(listas._CAB)
        writer.writerows(_linhas(100))
    coletar.return_value = (_linhas(atual), total)
    cruzar = MagicMock()
    with pytest.raises(listas.FalhaLista, match=mensagem):
        listas.processar("suhai", _TENANT, False, cruzar, pasta=tmp_path)
    assert list(tmp_path.iterdir()) == [anterior]
    cruzar.assert_not_called()
    coletar.return_value = (_linhas(80), 80)
    assert listas.processar("suhai", _TENANT, True, cruzar, pasta=tmp_path) == 0
    assert list(tmp_path.iterdir()) == [anterior]
    cruzar.assert_not_called()


def test_expira_so_csvs_antigos(tmp_path: Path, coletar: MagicMock) -> None:
    vencido = tmp_path / "justos_2026-01-01.csv"
    recente = tmp_path / "suhai_2026-01-01.csv"
    outro = tmp_path / "outro.csv"
    for arq, dias in [(vencido, 31), (recente, 29), (outro, 31)]:
        arq.touch()
        mtime = (datetime.now(UTC) - timedelta(days=dias)).timestamp()
        os.utime(arq, (mtime, mtime))
    coletar.return_value = (_linhas(1), 1)
    assert listas.processar("ezze", _TENANT, False, MagicMock(return_value=0), pasta=tmp_path) == 0
    assert not vencido.exists()
    assert recente.exists() and outro.exists()


def test_cli_listas_encaminha_csv_ao_cruzamento(monkeypatch: pytest.MonkeyPatch) -> None:
    arq = Path("/ficticio.csv")

    def executar(
        url: str | None,
        seguradora: str,
        tenant: str,
        dry_run: bool,
        cruzar: Callable[[str, Path, UUID], int],
    ) -> int:
        assert (seguradora, tenant, dry_run) == ("justos", "Fictício", True)
        return cruzar(seguradora, arq, _TENANT)

    cruzar = MagicMock(return_value=0)
    monkeypatch.setattr(cli, "cruzar_cli", cruzar)
    monkeypatch.setattr(listas, "listas_cli", executar)
    assert cli.main(["listas", "justos", "--tenant", "Fictício", "--dry-run"]) == 0
    cruzar.assert_called_once_with(
        "justos", arq, _TENANT, parcial=False, saida=None, coleta_portal=True
    )


def test_compara_total_mesmo_depois_do_expurgo(tmp_path: Path, coletar: MagicMock) -> None:
    cruzar = MagicMock(return_value=0)
    coletar.return_value = (_linhas(100), 100)
    assert listas.processar("ezze", _TENANT, False, cruzar, pasta=tmp_path) == 0
    (arquivo,) = tmp_path.glob("*.csv")
    mtime = (datetime.now(UTC) - timedelta(days=31)).timestamp()
    os.utime(arquivo, (mtime, mtime))
    cruzar.reset_mock()
    coletar.return_value = (_linhas(79), 79)
    with pytest.raises(listas.FalhaLista, match="total_abaixo_de_80_por_cento"):
        listas.processar("ezze", _TENANT, False, cruzar, pasta=tmp_path)
    assert not list(tmp_path.glob("*.csv"))
    cruzar.assert_not_called()


@pytest.mark.parametrize("dry_run", [True, False])
def test_rejeita_lista_vazia_na_primeira_coleta(
    tmp_path: Path, coletar: MagicMock, dry_run: bool
) -> None:
    pasta = tmp_path / "listas"
    coletar.return_value = ([], 0)
    cruzar = MagicMock()
    with pytest.raises(listas.FalhaLista, match="lista_vazia"):
        listas.processar("ezze", _TENANT, dry_run, cruzar, pasta=pasta)
    cruzar.assert_not_called()
    assert pasta.exists() is not dry_run
    assert not list(tmp_path.rglob("*.csv")) and not list(tmp_path.rglob("*total"))


@pytest.mark.parametrize("falha", [{"return_value": 1}, {"side_effect": RuntimeError}])
def test_lista_nao_cruzada_nao_vira_base_da_proxima(
    tmp_path: Path, coletar: MagicMock, falha: dict[str, object]
) -> None:
    marcador = tmp_path / f"ezze_{_TENANT}_total"
    marcador.write_text("100\n")
    coletar.return_value = (_linhas(85), 85)
    cruzar = MagicMock(**falha)
    try:
        assert listas.processar("ezze", _TENANT, False, cruzar, pasta=tmp_path) == 1
    except RuntimeError:
        pass
    cruzar.assert_called_once()
    assert list(tmp_path.iterdir()) == [marcador]
    assert marcador.read_text() == "100\n"
