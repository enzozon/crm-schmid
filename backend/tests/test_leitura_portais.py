"""Comando leitura-portais (spec 043, entrega 1). Sem portal: o coletor é falso. Só dados
fictícios."""

import csv
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.cadastros import leitura_portais as lt
from app.cadastros.listas import FalhaLista
from app.robos.avisos import montar
from tests.base_corretores.test_leitura_portal import NOVA, Falsas


def test_chave_desligada_por_padrao(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(lt.CHAVE, raising=False)
    assert lt.ligadas() == set()
    monkeypatch.setenv(lt.CHAVE, "ezze, suhai,bradesco,xyz")
    assert lt.ligadas() == {"ezze", "suhai"}  # Bradesco fica para a entrega 2


def test_recusa_seguradora_desligada_sem_dry_run(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv(lt.CHAVE, raising=False)
    assert lt.leitura_portais_cli("postgresql://x", "t", ["ezze"], dry_run=False) == 2
    assert "desligada" in capsys.readouterr().err


def test_pular() -> None:
    assert lt.pular([]) is None
    assert lt.pular([("falha", "erro_portal")]) is None
    assert lt.pular([("falha", "erro_portal"), ("falha", "timeout")]) == "tentativas_esgotadas"
    assert lt.pular([("concluida", None)]) == "ja_lida_hoje"
    assert lt.pular([("precisa_login", "login_captcha")]) == "login_bloqueado"
    assert lt.pular([("precisa_login", "navegador_sem_login")]) is None


def test_aviso_so_com_contagens() -> None:
    texto = montar("leitura_portais", "leitura_cadastros", "Ezze 2, Suhai 1")
    assert "Leitura dos portais" in texto and "Ezze 2, Suhai 1" in texto


def _processar_falso(
    linhas: list[tuple[str, str, str, str]] | None = None, falha: str | None = None
) -> Callable[..., int]:
    def processar(
        seguradora: str,
        tenant: uuid.UUID,
        dry_run: bool,
        cruzar_arquivo: Callable[[str, Path, uuid.UUID], int],
        *,
        coletor: Any,
        ensaio: Callable[[list[Any]], None],
        pasta: Path | None = None,
    ) -> int:
        if falha:
            raise FalhaLista(falha)
        assert linhas is not None
        if dry_run:
            ensaio(linhas)
            return 0
        arquivo = Path(pasta or ".") / f"{seguradora}_x.csv"
        with arquivo.open("w", encoding="utf-8", newline="") as saida:
            escritor = csv.writer(saida, delimiter=";")
            escritor.writerow(("codigo", "nome", "cnpj", "status_no_portal"))
            escritor.writerows(linhas)
        try:
            return cruzar_arquivo(seguradora, arquivo, tenant)
        finally:
            arquivo.unlink()

    return processar


def test_captcha_vira_precisa_login(owner_engine: Engine, tenant: uuid.UUID) -> None:
    sit, motivo, total, contagem = lt.ler_uma(
        owner_engine,
        tenant,
        "ezze",
        Falsas(),
        False,
        processar=_processar_falso(falha="login_captcha"),
    )
    assert (sit, motivo, total) == ("precisa_login", "login_captcha", None)
    assert lt.pular([(sit, motivo)]) == "login_bloqueado"


def test_ensaio_conta_sem_gravar(owner_engine: Engine, tenant: uuid.UUID) -> None:
    linhas = [("E1", "Omicron Ficticia", NOVA, "Ativo")]
    sit, _, total, contagem = lt.ler_uma(
        owner_engine, tenant, "ezze", Falsas(), True, processar=_processar_falso(linhas)
    )
    assert (sit, total, contagem["novos"]) == ("concluida", 1, 1)
    with owner_engine.begin() as conn:
        assert conn.execute(text("SELECT count(*) FROM corretores")).scalar_one() == 0


def test_leitura_registrada_e_uma_rodando_por_vez(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    leitura = lt._iniciar(owner_engine, tenant, "ezze")
    assert leitura is not None
    assert lt._iniciar(owner_engine, tenant, "ezze") is None  # outra rodando
    linhas = [("E1", "Omicron Ficticia", NOVA, "Ativo")]
    sit, motivo, total, contagem = lt.ler_uma(
        owner_engine, tenant, "ezze", Falsas(), False, processar=_processar_falso(linhas)
    )
    lt._concluir(owner_engine, tenant, leitura, sit, motivo, total, contagem)
    with owner_engine.begin() as conn:
        linha = conn.execute(
            text("SELECT situacao, total_portal, novos, revisao FROM leituras_portal")
        ).one()
    assert tuple(linha) == ("concluida", 1, 1, 0)
    assert lt.pular(lt._historico(owner_engine, tenant, "ezze")) == "ja_lida_hoje"
