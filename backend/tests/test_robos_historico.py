"""Spec 031: histórico dos robôs. Dados e imagens fictícios."""

import os
import time
import uuid
from collections import Counter
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

from app.cadastros.expurgo import expurgar_tudo
from app.cli import main as cli
from app.robos import canario
from app.robos.historico import (
    fotografar_final,
    pasta_rodada,
    registrar_execucao,
    registrar_rodada,
    resultado_de,
)
from app.robos.previa import limpar_prints
from tests.test_producao_db import Pessoa, entrar
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import interno
from tests.test_publico_pedido import tenant as tenant

PNG = b"\x89PNG\r\n\x1a\nficticio"


@pytest.fixture(autouse=True)
def limpa_rodadas(owner_engine: Engine) -> Iterator[None]:
    with owner_engine.begin() as conn:
        conn.execute(text("DELETE FROM robo_rodadas"))
        conn.execute(text("DELETE FROM robo_rodadas_resumo"))
    yield
    with owner_engine.begin() as conn:
        conn.execute(text("DELETE FROM robo_rodadas"))
        conn.execute(text("DELETE FROM robo_rodadas_resumo"))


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


def test_poda_tres_por_robo_e_trinta_dias(
    owner_engine: Engine, tenant: uuid.UUID, png: Path
) -> None:
    agora = datetime.now(UTC)
    velha = registrar_rodada(
        owner_engine, "mapfre", agora, "ok", "prévia: 1 par", prints=[png], tenant=tenant
    )
    assert velha and (pasta_rodada("mapfre", velha) / "1.png").read_bytes() == PNG
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE robo_rodadas SET iniciada_em=now()-interval '31 days',"
                 " terminada_em=now()-interval '31 days' WHERE id=:id"),
            {"id": velha},
        )  # fmt: skip
    ids = [
        registrar_rodada(
            owner_engine, "suhai", agora, "ok", f"rodada {n}", prints=[png] * 6, tenant=tenant
        )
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


def test_nunca_levanta_e_resultado(owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path) -> None:
    assert (
        registrar_rodada(owner_engine, "youse", datetime.now(UTC), "ok", "x", tenant=None) is None
    )
    sumido = tmp_path / "nao-existe.png"
    rodada = registrar_rodada(
        owner_engine, "backup", datetime.now(UTC), "erro", "x", prints=[sumido], tenant=tenant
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
        tenant=None,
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
        owner_engine,
        "excelsior",
        inicio,
        "erro",
        "prévia: 1 par",
        "motivo_inventado",
        None,
        [png],
        tenant=equipe["gestor"].tenant,
    )
    ok = registrar_rodada(
        owner_engine,
        "excelsior",
        inicio,
        "ok",
        "prévia: 1 par",
        None,
        {"pares": 1},
        [png, png],
        tenant=equipe["gestor"].tenant,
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
                "SELECT has_function_privilege('robo_registrar_rodada(uuid,uuid,text,"
                "timestamptz,text,text,text,jsonb,text[])','EXECUTE') OR has_table_privilege("
                "'robo_rodadas','INSERT')"
            )
        ).scalar_one()


def test_dias_sem_falha(owner_engine: Engine, equipe: dict[str, Pessoa]) -> None:
    agora = datetime.now(UTC)

    def dias() -> int:
        cartoes = interno(equipe["gestor"]).get("/robos").json()
        return int(next(c for c in cartoes if c["robo"] == "backup")["dias_sem_falha"])

    registrar_rodada(owner_engine, "backup", agora - timedelta(days=9), "ok", "x", tenant=None)
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE robo_rodadas_resumo SET primeira_em=now()-interval '9 days 1 hour'")
        )
    assert dias() == 9  # sem falha nenhuma: desde a primeira rodada
    registrar_rodada(owner_engine, "backup", agora, "erro", "x", tenant=None)
    assert dias() == 0
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE robo_rodadas_resumo SET ultima_falha_em=now()-interval '5 days 1 hour'")
        )
    for resultado in ("parcial", "ok", "ok", "ok"):  # a falha é podada; parcial não conta
        registrar_rodada(owner_engine, "backup", agora, resultado, "x", tenant=None)
    assert len(_rodadas(owner_engine, "backup")) == 3 and dias() == 5


def test_isolamento_por_tenant(
    owner_engine: Engine, app_engine: Engine, equipe: dict[str, Pessoa], png: Path
) -> None:
    agora = datetime.now(UTC)
    a, b = equipe["gestor"], equipe["gestor_t2"]
    de_a = registrar_rodada(
        owner_engine, "suhai", agora, "erro", "de A", prints=[png], tenant=a.tenant
    )
    de_b = registrar_rodada(
        owner_engine, "suhai", agora, "ok", "de B", prints=[png], tenant=b.tenant
    )
    so_a = registrar_rodada(
        owner_engine, "mapfre", agora, "ok", "de A", prints=[png], tenant=a.tenant
    )
    geral = registrar_rodada(owner_engine, "backup", agora, "ok", "x", prints=[png], tenant=None)
    assert geral and not pasta_rodada("backup", geral).exists()

    for pessoa, propria, alheia in ((a, de_a, de_b), (b, de_b, de_a)):
        gestor = interno(pessoa)
        assert [r["id"] for r in gestor.get("/robos/suhai/rodadas").json()] == [str(propria)]
        assert gestor.get(f"/robos/suhai/rodadas/{propria}/prints/1").status_code == 200
        assert gestor.get(f"/robos/suhai/rodadas/{alheia}/prints/1").status_code == 404
        # a global aparece para os dois, sem print
        rodadas = gestor.get("/robos/backup/rodadas").json()
        assert [(r["id"], r["prints"]) for r in rodadas] == [(str(geral), 0)]
        assert gestor.get(f"/robos/backup/rodadas/{geral}/prints/1").status_code == 404
        # a RLS isola sozinha, sem o filtro da rota
        with app_engine.begin() as conn:
            entrar(conn, pessoa)
            vistas = set(conn.execute(text("SELECT id FROM robo_rodadas")).scalars())
            resumos = set(conn.execute(text("SELECT tenant_id FROM robo_rodadas_resumo")).scalars())
        assert vistas == ({de_a, so_a, geral} if pessoa is a else {de_b, geral})
        assert resumos == {pessoa.tenant, None}
    cartoes = {c["robo"]: c for c in interno(b).get("/robos").json()}
    assert cartoes["suhai"]["ultima_rodada"]["resultado"] == "ok"
    assert cartoes["mapfre"]["ultima_rodada"] is None
    assert cartoes["mapfre"]["dias_sem_falha"] is None
    with pytest.raises(IntegrityError), owner_engine.begin() as conn:  # global nunca tem print
        conn.execute(
            text("UPDATE robo_rodadas SET prints = '{1.png}' WHERE id = :id"), {"id": geral}
        )


def test_poda_e_dias_sem_falha_por_tenant(owner_engine: Engine, equipe: dict[str, Pessoa]) -> None:
    agora = datetime.now(UTC)
    a, b = equipe["gestor"], equipe["gestor_t2"]
    for resultado, pessoa in (("ok", a), ("erro", b)):
        registrar_rodada(owner_engine, "suhai", agora, resultado, "x", tenant=pessoa.tenant)  # type: ignore[arg-type]
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE robo_rodadas_resumo SET primeira_em = now() - interval '9 days 1 hour',"
                " ultima_falha_em = ultima_falha_em - interval '2 days 1 hour'"
            )
        )
    for dono in [a.tenant] * 3 + [None] * 4:
        registrar_rodada(owner_engine, "suhai", agora, "ok", "x", tenant=dono)
    with owner_engine.connect() as conn:
        donos = conn.execute(text("SELECT tenant_id FROM robo_rodadas")).scalars().all()
    assert Counter(donos) == {a.tenant: 3, b.tenant: 1, None: 3}  # a poda de um não leva a do outro
    for pessoa, dias in ((a, 9), (b, 2)):
        cartoes = interno(pessoa).get("/robos").json()
        assert next(c for c in cartoes if c["robo"] == "suhai")["dias_sem_falha"] == dias


def test_desempate_por_id(owner_engine: Engine, equipe: dict[str, Pessoa]) -> None:
    agora = datetime.now(UTC)
    ids = [
        registrar_rodada(owner_engine, "suhai", agora, "ok", "x", tenant=equipe["gestor"].tenant)
        for _ in range(3)
    ]
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE robo_rodadas SET terminada_em=date_trunc('minute', now())"
                          " + interval '1 minute'"))  # fmt: skip
    rodadas = interno(equipe["gestor"]).get("/robos/suhai/rodadas").json()
    assert [r["id"] for r in rodadas] == sorted((str(i) for i in ids), reverse=True)


def test_erro_na_copia_registra_sem_print(
    owner_engine: Engine, tenant: uuid.UUID, png: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def falha(*_a: object) -> None:
        raise OSError("disco cheio")

    monkeypatch.setattr("app.robos.historico.shutil.copyfile", falha)
    rodada = registrar_rodada(
        owner_engine, "backup", datetime.now(UTC), "ok", "x", prints=[png], tenant=tenant
    )
    assert rodada and not pasta_rodada("backup", rodada).exists()
    with owner_engine.connect() as conn:
        assert conn.execute(text("SELECT prints FROM robo_rodadas")).scalar_one() == []


def test_expurgo_de_pastas(owner_engine: Engine, tenant: uuid.UUID, png: Path) -> None:
    viva = registrar_rodada(
        owner_engine, "suhai", datetime.now(UTC), "ok", "x", prints=[png], tenant=tenant
    )
    assert viva
    orfa, nova, velha = (pasta_rodada("suhai", uuid.uuid4()) for _ in range(3))
    for pasta in (orfa, nova, velha):
        pasta.mkdir(parents=True)
    agora = time.time()
    os.utime(orfa, (agora - 2 * 3600,) * 2)
    os.utime(pasta_rodada("suhai", viva), (agora - 2 * 3600,) * 2)
    os.utime(velha, (agora - 31 * 86400,) * 2)
    limpar_prints()  # só idade: os workers chamam a cada minuto
    assert not velha.exists() and orfa.exists()
    expurgar_tudo(owner_engine)
    assert not orfa.exists() and nova.exists()  # recém-criada pode estar sendo gravada
    assert (pasta_rodada("suhai", viva) / "1.png").is_file()


def test_expurgo_apaga_rodada_de_robo_parado(owner_engine: Engine) -> None:
    antiga = datetime.now(UTC) - timedelta(days=31)
    assert registrar_rodada(owner_engine, "backup", antiga, "ok", "x", tenant=None)
    with owner_engine.begin() as conn:  # robô parado: nenhuma rodada nova dispara a poda
        conn.execute(text("UPDATE robo_rodadas SET terminada_em = :t"), {"t": antiga})
    expurgar_tudo(owner_engine)
    with owner_engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM robo_rodadas")).scalar_one() == 0


class PaginaFalsa:
    mascara: object = None

    def locator(self, seletor: str) -> str:
        return seletor

    def screenshot(self, mask: list[str]) -> bytes:
        self.mascara = mask
        return PNG + b"-mascarado"


def test_print_final(owner_engine: Engine, tenant: uuid.UUID) -> None:
    pagina = PaginaFalsa()
    inicio = datetime.now(UTC)
    fotografar_final(pagina)  # type: ignore[arg-type]
    registrar_execucao(owner_engine, tenant, "suhai", inicio, "prévia", "previa_pronta")
    assert pagina.mascara == ["input, textarea, select, img"]
    fotografar_final(pagina)  # type: ignore[arg-type]
    # sobra de uma execução anterior (tirado antes de iniciada_em) não entra
    registrar_execucao(owner_engine, tenant, "mapfre", datetime.now(UTC), "envio", "enviado")
    with owner_engine.connect() as conn:
        linhas = {
            r.robo: r.prints for r in conn.execute(text("SELECT robo, prints FROM robo_rodadas"))
        }
    assert linhas == {"suhai": ["1.png"], "mapfre": []}


@pytest.mark.parametrize(("faltando", "resultado"), [([], "ok"), (["#documento"], "erro")])
def test_canario_registra_rodada(
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    faltando: list[str],
    resultado: str,
) -> None:
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO robo_pedidos (tenant_id, robo, pedido_por)"
                " SELECT tenant_id, 'canario', id FROM usuarios WHERE tenant_id = :t LIMIT 1"
            ),
            {"t": equipe["gestor"].tenant},
        )
    assert canario.consumir_pedido(owner_engine, lambda: faltando)
    with owner_engine.connect() as conn:
        r = conn.execute(text("SELECT * FROM robo_rodadas")).one()
    a, b = equipe["gestor"], equipe["gestor_t2"]
    assert (r.tenant_id, r.robo, r.resultado, r.prints) == (a.tenant, "canario", resultado, [])
    assert [x["id"] for x in interno(a).get("/robos/canario/rodadas").json()] == [str(r.id)]
    assert interno(b).get("/robos/canario/rodadas").json() == []


def test_cli_robo_rodada(owner_engine: Engine, tenant: uuid.UUID, png: Path) -> None:
    inicio = int(datetime.now(UTC).timestamp()) - 60
    assert cli(["robo-rodada", "bradesco", "parcial", "--iniciada", str(inicio), "--resumo",
                "coleta concluida: 1 arquivo(s)", "--motivo", "seletor", "--detalhe",
                "arquivos=1", "--print", str(png), "--tenant", str(tenant)]) == 0  # fmt: skip
    with owner_engine.connect() as conn:
        r = conn.execute(text("SELECT * FROM robo_rodadas")).one()
    assert (r.tenant_id, r.robo, r.resultado, r.motivo, r.detalhe, r.prints) == (
        tenant, "bradesco", "parcial", "seletor", {"arquivos": 1}, ["1.png"]
    )  # fmt: skip
    assert r.iniciada_em.timestamp() == inicio
    with pytest.raises(SystemExit):
        cli(
            ["robo-rodada", "bradesco", "ok", "--iniciada", "1", "--resumo", "x", "--motivo", "A B"]
        )
    assert cli(["robo-rodada", "canario", "erro", "--iniciada", str(inicio), "--resumo", "x",
                "--motivo", "erro_500", "--print", str(png)]) == 0  # fmt: skip
    with owner_engine.connect() as conn:  # sem --tenant: global, sem print
        r = conn.execute(text("SELECT * FROM robo_rodadas WHERE robo = 'canario'")).one()
    assert (r.tenant_id, r.prints) == (None, [])
