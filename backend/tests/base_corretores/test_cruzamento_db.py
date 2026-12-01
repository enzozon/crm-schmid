"""Cruzamento com seguradora no banco (spec 010, regras 10–12). Só dados fictícios."""

import uuid
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from openpyxl import load_workbook
from sqlalchemy import Engine

from app import cli
from app.base_corretores.cruzamento import cruzar
from app.base_corretores.matcher import RegistroFonte
from tests.base_corretores.test_adapter_mapfre import FIXTURE as MAPFRE
from tests.base_corretores.test_importador_db import carregar, consultar
from tests.fixtures.base_corretores.gerar_planilha import ALFA, GAMA, ZETA

# ALFA: Mapfre cadastrado; ZETA: Mapfre nao_aprovado; GAMA: Mapfre nao_verificado
POR_CNPJ_ZETA = RegistroFonte("200", "ZETA NA SEGURADORA", ZETA, None, None)
POR_NOME_GAMA = RegistroFonte("300", "GAMA CORRETORA", None, None, None)
INEXISTENTE = RegistroFonte("400", "OMEGA FICTICIA XYZ", None, None, None)


def rodar(
    owner_engine: Engine, tenant: uuid.UUID, registros: list[RegistroFonte], parcial: bool
) -> Counter[str]:
    carregar(owner_engine, tenant)
    with owner_engine.begin() as conn:
        return cruzar(conn, tenant, "mapfre", registros, parcial, fonte="csv")


def vinculo(owner_engine: Engine, doc: str) -> Any:
    return consultar(
        owner_engine,
        "SELECT v.* FROM vinculos_seguradora v JOIN corretores c ON c.id = v.corretor_id"
        " JOIN seguradoras s ON s.id = v.seguradora_id"
        " WHERE c.documento = :d AND s.nome = 'Mapfre'",
        d=doc,
    )[0]


def itens(owner_engine: Engine, tipo: str) -> list[Any]:
    return [
        r.payload
        for r in consultar(
            owner_engine,
            # só itens do cruzamento (os do importador não têm codigo nem motivo)
            "SELECT payload FROM fila_revisao WHERE tipo = CAST(:t AS tipo_revisao)"
            " AND (payload ? 'codigo' OR payload ? 'motivo') ORDER BY id",
            t=tipo,
        )
    ]


def test_auto_grava_verificado_e_nome_nunca_cria_vinculo(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    alfa = RegistroFonte("100", "ALFA NA SEGURADORA", ALFA, None, None)
    c = rodar(owner_engine, tenant, [alfa, POR_NOME_GAMA, INEXISTENTE], parcial=True)
    assert (c["auto"], c["pendente"], c["nao_encontrada"], c["registros"]) == (1, 1, 1, 3)
    v = vinculo(owner_engine, ALFA)
    assert (v.status_verificado, v.fonte, v.codigo_na_seguradora) == ("cadastrado", "csv", "100")
    assert v.verificado_em is not None and v.verificado_por is not None
    g = vinculo(owner_engine, GAMA)
    assert (g.status_verificado, g.codigo_na_seguradora, g.fonte) == (None, None, "planilha")
    aliases = {
        a.codigo: a
        for a in consultar(owner_engine, "SELECT * FROM aliases_seguradora ORDER BY codigo")
    }
    assert aliases["100"].status_revisao == "auto" and aliases["100"].corretor_id is not None
    for codigo in ("300", "400"):
        assert aliases[codigo].status_revisao == "pendente"
        assert aliases[codigo].corretor_id is None
    assert aliases["300"].confianca == 100
    match = itens(owner_engine, "match_nome")
    assert len(match) == 1 and match[0]["codigo"] == "300" and match[0]["pre_aprovar"]
    assert match[0]["candidatos"][0]["score"] == 100
    # reexecução: sem item novo nem alias duplicado
    with owner_engine.begin() as conn:
        cruzar(conn, tenant, "Mapfre", [alfa, POR_NOME_GAMA, INEXISTENTE], True, fonte="csv")
    assert len(itens(owner_engine, "match_nome")) == 1
    assert len(consultar(owner_engine, "SELECT 1 FROM aliases_seguradora")) == 3


def test_parcial_ausente_vai_para_conferir_sem_revisao(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    c = rodar(owner_engine, tenant, [POR_CNPJ_ZETA], parcial=True)
    assert c["conferir_no_portal"] == 1
    payloads = itens(owner_engine, "divergencia_status")
    assert [p["motivo"] for p in payloads] == ["cadastrado_na_fonte"]  # ZETA nao_aprovado
    assert payloads[0]["status_planilha"] == "nao_aprovado"


def test_completa_ausente_gera_divergencia(owner_engine: Engine, tenant: uuid.UUID) -> None:
    c = rodar(owner_engine, tenant, [POR_CNPJ_ZETA], parcial=False)
    assert c["divergencia_status"] == 2 and c["conferir_no_portal"] == 0
    motivos = sorted(p["motivo"] for p in itens(owner_engine, "divergencia_status"))
    assert motivos == ["ausente_na_fonte", "cadastrado_na_fonte"]


def test_seguradora_desconhecida(owner_engine: Engine, tenant: uuid.UUID) -> None:
    carregar(owner_engine, tenant)
    with pytest.raises(ValueError), owner_engine.begin() as conn:
        cruzar(conn, tenant, "Inexistente", [], True)


def test_cli_recusa_seguradora_sem_adapter(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        cli.main(["base-corretores", "cruzar", "zurich", "x.csv", "--tenant", str(uuid.uuid4())])
    assert "invalid choice" in capsys.readouterr().err


def test_cli_mapfre_sempre_parcial_imprime_so_counter(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    carregar(owner_engine, tenant)
    saida = tmp_path / "cruz.xlsx"
    argv = ["base-corretores", "cruzar", "mapfre", str(MAPFRE), "--tenant", str(tenant)]
    assert cli.main([*argv, "--saida", str(saida)]) == 0  # sem --parcial: Mapfre é parcial (Q19)
    impresso = capsys.readouterr().out
    assert "'registros': 3" in impresso and "'conferir_no_portal': 1" in impresso
    assert "ZETA" not in impresso and "32185" not in impresso
    assert "Conferir no portal" in load_workbook(saida).sheetnames
    rel = tmp_path / "conf.xlsx"
    argv = ["base-corretores", "relatorio", "conferencia", "--tenant", str(tenant)]
    assert cli.main([*argv, "--saida", str(rel)]) == 0 and rel.exists()
