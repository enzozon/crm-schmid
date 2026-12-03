"""Q38: fechar-ausentes marca Sem cadastro a planilha 'Cadastrado' ausente da lista completa."""

import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app import cli
from app.base_corretores.importador import inserir_revisao
from app.base_corretores.regras import fechar_ausentes
from tests.base_corretores.test_importador_db import carregar, consultar, corretor
from tests.conftest import criar_inquilino
from tests.fixtures.base_corretores.gerar_planilha import ALFA, BETA, GAMA

ZEROS = {"vinculo_sem_cadastro": 0, "fechado": 0, "pulado_manual": 0, "pulado_mudou": 0}
LISTA = ["bradesco", "excelsior"]


def nome(owner_engine: Engine, codigo: str) -> str:
    return str(
        consultar(owner_engine, "SELECT nome FROM seguradoras WHERE codigo = :c", c=codigo)[0].nome
    )


def ausente(
    owner_engine: Engine, tenant: uuid.UUID, doc: str, seg: str, status: str = "cadastrado",
    motivo: str = "ausente_na_fonte", fonte: str = "planilha",
) -> None:  # fmt: skip
    c = corretor(owner_engine, doc).id
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO vinculos_seguradora (tenant_id, corretor_id, seguradora,"
                " status_planilha, fonte) VALUES (:t, :c, :s, CAST(:p AS status_vinculo),"
                " CAST(:f AS fonte_vinculo)) ON CONFLICT (tenant_id, corretor_id, seguradora)"
                " DO UPDATE SET status_planilha = EXCLUDED.status_planilha,"
                " fonte = EXCLUDED.fonte"
            ),
            {"t": tenant, "c": c, "s": seg, "p": status, "f": fonte},
        )
        payload: dict[str, Any] = {
            "motivo": motivo, "seguradora": nome(owner_engine, seg), "status_planilha": status,
        }  # fmt: skip
        assert inserir_revisao(conn, tenant, "divergencia_status", c, payload)


def fechar(owner_engine: Engine, tenant: uuid.UUID, lista: list[str] = LISTA) -> dict[str, int]:
    with owner_engine.begin() as conn:
        return dict(fechar_ausentes(conn, tenant, lista))


def item(owner_engine: Engine, doc: str, seg: str) -> Any:
    return consultar(
        owner_engine,
        "SELECT f.* FROM fila_revisao f WHERE f.corretor_id = :c AND f.payload->>'seguradora' = :n",
        c=corretor(owner_engine, doc).id, n=nome(owner_engine, seg),
    )[0]  # fmt: skip


def vinculo(owner_engine: Engine, doc: str, seg: str) -> Any:
    return consultar(
        owner_engine,
        "SELECT * FROM vinculos_seguradora WHERE corretor_id = :c AND seguradora = :s",
        c=corretor(owner_engine, doc).id, s=seg,
    )[0]  # fmt: skip


def test_fecha_so_cadastrado_ausente_das_listadas(owner_engine: Engine, tenant: uuid.UUID) -> None:
    carregar(owner_engine, tenant)
    ausente(owner_engine, tenant, ALFA, "bradesco")
    ausente(owner_engine, tenant, BETA, "excelsior")
    ausente(owner_engine, tenant, GAMA, "bradesco", status="filial")
    ausente(owner_engine, tenant, ALFA, "suhai")
    ausente(owner_engine, tenant, BETA, "bradesco", motivo="cadastrado_na_fonte")
    assert fechar(owner_engine, tenant) == {**ZEROS, "vinculo_sem_cadastro": 2, "fechado": 2}
    for doc, seg in ((ALFA, "bradesco"), (BETA, "excelsior")):
        v, i = vinculo(owner_engine, doc, seg), item(owner_engine, doc, seg)
        assert (v.status_verificado, v.fonte) == ("sem_cadastro", "portal")
        assert v.verificado_em is not None and v.verificado_por is not None
        assert (i.decisao, i.resolvido_por, i.payload["decisao_lote"]) == (
            "aprovar", v.verificado_por, "Q38",
        )  # fmt: skip
        assert i.resolvido_em is not None
    for doc, seg in ((GAMA, "bradesco"), (ALFA, "suhai"), (BETA, "bradesco")):
        assert item(owner_engine, doc, seg).decisao is None  # filial, suhai, outro motivo
        assert vinculo(owner_engine, doc, seg).status_verificado is None


def test_mapfre_grava_fonte_csv(owner_engine: Engine, tenant: uuid.UUID) -> None:
    carregar(owner_engine, tenant)
    ausente(owner_engine, tenant, ALFA, "mapfre")
    assert fechar(owner_engine, tenant, ["mapfre"])["fechado"] == 1
    assert vinculo(owner_engine, ALFA, "mapfre").fonte == "csv"


def test_vinculo_manual_nao_e_sobrescrito(owner_engine: Engine, tenant: uuid.UUID) -> None:
    carregar(owner_engine, tenant)
    ausente(owner_engine, tenant, ALFA, "bradesco", fonte="manual")
    assert fechar(owner_engine, tenant) == {**ZEROS, "pulado_manual": 1}
    assert vinculo(owner_engine, ALFA, "bradesco").status_verificado is None
    assert item(owner_engine, ALFA, "bradesco").decisao is None
    assert fechar(owner_engine, tenant)["pulado_manual"] == 1  # segue aberto


def test_idempotente(owner_engine: Engine, tenant: uuid.UUID) -> None:
    carregar(owner_engine, tenant)
    ausente(owner_engine, tenant, ALFA, "bradesco")
    assert fechar(owner_engine, tenant)["fechado"] == 1
    assert fechar(owner_engine, tenant) == ZEROS


def test_outro_inquilino_intocado(owner_engine: Engine, tenant: uuid.UUID) -> None:
    carregar(owner_engine, tenant)
    ausente(owner_engine, tenant, ALFA, "bradesco")
    outro = criar_inquilino(owner_engine, "Outro")
    assert fechar(owner_engine, outro) == ZEROS
    assert item(owner_engine, ALFA, "bradesco").decisao is None


def test_cli(owner_engine: Engine, tenant: uuid.UUID, capsys: pytest.CaptureFixture[str]) -> None:
    carregar(owner_engine, tenant)
    ausente(owner_engine, tenant, ALFA, "bradesco")
    ok = ["base-corretores", "fechar-ausentes", "--tenant", str(tenant)]
    assert cli.main([*ok, "--seguradoras", "bradesco,excelsior"]) == 0
    assert "'fechado': 1" in capsys.readouterr().out
    assert cli.main([*ok, "--seguradoras", "bradesco,naoexiste"]) == 2  # código desconhecido


def test_vinculo_mudou_depois_do_item_nao_e_tocado(owner_engine: Engine, tenant: uuid.UUID) -> None:
    carregar(owner_engine, tenant)
    ausente(owner_engine, tenant, ALFA, "bradesco")
    ausente(owner_engine, tenant, BETA, "bradesco")
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE vinculos_seguradora SET status_verificado = 'cadastrado'"
                " WHERE seguradora = 'bradesco' AND corretor_id = :c"
            ),
            {"c": corretor(owner_engine, ALFA).id},
        )
        conn.execute(
            text(
                "UPDATE vinculos_seguradora SET status_planilha = 'filial'"
                " WHERE seguradora = 'bradesco' AND corretor_id = :c"
            ),
            {"c": corretor(owner_engine, BETA).id},
        )
    assert fechar(owner_engine, tenant) == {**ZEROS, "pulado_mudou": 2}
    assert vinculo(owner_engine, ALFA, "bradesco").status_verificado == "cadastrado"
    assert vinculo(owner_engine, BETA, "bradesco").status_verificado is None
    assert item(owner_engine, ALFA, "bradesco").decisao is None
    assert item(owner_engine, BETA, "bradesco").decisao is None
