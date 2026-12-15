"""Spec 031: histórico dos robôs. Dados e imagens fictícios."""

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import Engine, text

from app.cli import main as cli
from app.robos.historico import pasta_rodada, registrar_rodada, resultado_de
from tests.test_producao_db import Pessoa, entrar
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import interno
from tests.test_publico_pedido import tenant as tenant

PNG = b"\x89PNG\r\n\x1a\nficticio"


@pytest.fixture(autouse=True)
def limpa_rodadas(owner_engine: Engine) -> Iterator[None]:
    with owner_engine.begin() as conn:
        conn.execute(text("DELETE FROM robo_rodadas"))
    yield
    with owner_engine.begin() as conn:
        conn.execute(text("DELETE FROM robo_rodadas"))


@pytest.fixture
def png(tmp_path: Path) -> Path:
    arquivo = tmp_path / "tela-ficticia.png"
    arquivo.write_bytes(PNG)
    return arquivo


def _rodadas(owner_engine: Engine, robo: str) -> list[uuid.UUID]:
    with owner_engine.connect() as conn:
        return list(
            conn.execute(
                text("SELECT id FROM robo_rodadas WHERE robo=:r ORDER BY terminada_em, id"),
                {"r": robo},
            ).scalars()
        )


def test_poda_tres_por_robo_e_trinta_dias(owner_engine: Engine, png: Path) -> None:
    agora = datetime.now(UTC)
    velha = registrar_rodada(owner_engine, "mapfre", agora, "ok", "prévia: 1 par", prints=[png])
    assert velha and (pasta_rodada("mapfre", velha) / "1.png").read_bytes() == PNG
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE robo_rodadas SET iniciada_em=now()-interval '31 days',"
                 " terminada_em=now()-interval '31 days' WHERE id=:id"),
            {"id": velha},
        )  # fmt: skip
    ids = [
        registrar_rodada(owner_engine, "suhai", agora, "ok", f"rodada {n}", prints=[png] * 6)
        for n in range(4)
    ]
    assert all(ids)
    restantes = _rodadas(owner_engine, "suhai")
    assert len(restantes) == 3 and ids[0] not in restantes
    assert not pasta_rodada("suhai", ids[0]).exists()  # type: ignore[arg-type]
    assert sorted(p.name for p in pasta_rodada("suhai", ids[3]).iterdir()) == [  # type: ignore[arg-type]
        f"{n}.png" for n in range(1, 6)
    ]
    # a rodada de outro robô com mais de 30 dias saiu na mesma poda
    assert _rodadas(owner_engine, "mapfre") == []
    assert not pasta_rodada("mapfre", velha).exists()


def test_nunca_levanta_e_resultado(owner_engine: Engine, tmp_path: Path) -> None:
    assert registrar_rodada(owner_engine, "youse", datetime.now(UTC), "ok", "x") is None
    sumido = tmp_path / "nao-existe.png"
    rodada = registrar_rodada(
        owner_engine, "backup", datetime.now(UTC), "erro", "x", prints=[sumido]
    )
    assert rodada and not pasta_rodada("backup", rodada).exists()
    assert resultado_de("excelsior", None) == "ok"
    assert resultado_de("excelsior", "ja_cadastrado") == "parcial"
    assert resultado_de("excelsior", "timeout") == "erro"
    assert resultado_de("suhai", "codigo_novo") == "erro"


def test_resumo_sem_dado_pessoal(owner_engine: Engine) -> None:
    registrar_rodada(
        owner_engine,
        "bradesco",
        datetime.now(UTC),
        "erro",
        "falhou para fulano@exemplo.test doc 123.456.789-09 " + "x" * 400,
    )
    with owner_engine.connect() as conn:
        resumo = conn.execute(text("SELECT resumo FROM robo_rodadas")).scalar_one()
    assert "@" not in resumo and "123" not in resumo and len(resumo) == 300
    assert "<e-mail>" in resumo and "<número>" in resumo


def test_rotas_e_permissoes(
    owner_engine: Engine, app_engine: Engine, equipe: dict[str, Pessoa], png: Path
) -> None:
    inicio = datetime.now(UTC) - timedelta(seconds=40)
    falha = registrar_rodada(
        owner_engine, "excelsior", inicio, "erro", "prévia: 1 par", "motivo_inventado", None, [png]
    )
    ok = registrar_rodada(
        owner_engine, "excelsior", inicio, "ok", "prévia: 1 par", None, {"pares": 1}, [png, png]
    )
    gestor = interno(equipe["gestor"])
    rodadas = gestor.get("/robos/excelsior/rodadas").json()
    assert [r["id"] for r in rodadas] == [str(ok), str(falha)]
    assert rodadas[0]["prints"] == 2 and rodadas[0]["detalhe"] == {"pares": 1}
    assert rodadas[0]["duracao_s"] >= 40 and rodadas[0]["motivo_info"] is None
    assert rodadas[1]["motivo_info"] == {
        "titulo": "motivo_inventado",
        "explicacao": "Sem explicação cadastrada.",
        "acao": "Sem explicação cadastrada.",
    }
    resposta = gestor.get(f"/robos/excelsior/rodadas/{ok}/prints/2")
    assert resposta.status_code == 200 and resposta.content == PNG
    assert resposta.headers["cache-control"] == "no-store"
    assert gestor.get(f"/robos/excelsior/rodadas/{ok}/prints/3").status_code == 404
    assert gestor.get(f"/robos/mapfre/rodadas/{ok}/prints/1").status_code == 404
    (pasta_rodada("excelsior", falha) / "1.png").unlink()  # type: ignore[arg-type]
    assert gestor.get(f"/robos/excelsior/rodadas/{falha}/prints/1").status_code == 404
    assert gestor.get("/robos/youse/rodadas").status_code == 404
    assert gestor.get("/robos/canario/rodadas").json() == []
    motivos = gestor.get("/robos/motivos").json()
    assert motivos["captcha"]["acao"] and motivos["ja_cadastrado"]["titulo"]
    cartoes = {c["robo"]: c for c in gestor.get("/robos").json()}
    assert cartoes["excelsior"]["ultima_rodada"]["resultado"] == "ok"
    assert cartoes["excelsior"]["dias_sem_falha"] == 0
    assert cartoes["canario"]["ultima_rodada"] is None
    assert cartoes["canario"]["dias_sem_falha"] is None

    adm = interno(equipe["administrativo"])
    assert [r["prints"] for r in adm.get("/robos/excelsior/rodadas").json()] == [0, 0]
    assert adm.get(f"/robos/excelsior/rodadas/{ok}/prints/1").status_code == 403
    assert adm.get("/robos/motivos").status_code == 200

    comercial = interno(equipe["comercial"])
    for caminho in (
        "/robos/excelsior/rodadas",
        "/robos/motivos",
        f"/robos/excelsior/rodadas/{ok}/prints/1",
    ):
        assert comercial.get(caminho).status_code == 403
    with app_engine.begin() as conn:
        entrar(conn, equipe["comercial"])
        assert conn.execute(text("SELECT count(*) FROM robo_rodadas")).scalar_one() == 0
        assert not conn.execute(
            text(
                "SELECT has_function_privilege('robo_registrar_rodada(uuid,text,timestamptz,"
                "text,text,text,jsonb,text[])','EXECUTE') OR has_table_privilege("
                "'robo_rodadas','INSERT')"
            )
        ).scalar_one()


def test_dias_sem_falha(owner_engine: Engine, equipe: dict[str, Pessoa]) -> None:
    agora = datetime.now(UTC)
    registrar_rodada(owner_engine, "backup", agora, "erro", "backup diário: erro")
    registrar_rodada(owner_engine, "backup", agora, "ok", "backup diário: ok")
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE robo_rodadas SET terminada_em=now()-interval '5 days',"
                 " iniciada_em=now()-interval '5 days' WHERE resultado='erro'")
        )  # fmt: skip
    cartao = next(
        c for c in interno(equipe["gestor"]).get("/robos").json() if c["robo"] == "backup"
    )
    assert cartao["dias_sem_falha"] == 5 and cartao["ultima_rodada"]["resultado"] == "ok"


def test_cli_robo_rodada(owner_engine: Engine, png: Path) -> None:
    inicio = int(datetime.now(UTC).timestamp()) - 60
    assert cli(["robo-rodada", "bradesco", "parcial", "--iniciada", str(inicio), "--resumo",
                "coleta concluida: 1 arquivo(s)", "--motivo", "seletor", "--detalhe",
                "arquivos=1", "--print", str(png)]) == 0  # fmt: skip
    with owner_engine.connect() as conn:
        r = conn.execute(text("SELECT * FROM robo_rodadas")).one()
    assert (r.robo, r.resultado, r.motivo, r.detalhe, r.prints) == (
        "bradesco", "parcial", "seletor", {"arquivos": 1}, ["1.png"]
    )  # fmt: skip
    assert r.iniciada_em.timestamp() == inicio
    with pytest.raises(SystemExit):
        cli(
            ["robo-rodada", "bradesco", "ok", "--iniciada", "1", "--resumo", "x", "--motivo", "A B"]
        )
