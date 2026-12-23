"""Localização, posições e contador do mapa (spec 049), só com dados fictícios."""

import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from uuid import UUID

from sqlalchemy import Connection, Engine, text

from app.db import make_app_engine
from app.producao.regioes.municipios import normalizar_cidade
from tests import test_producao_db as d
from tests.conftest import db_url
from tests.producao.test_regioes_calculo import dados as dados
from tests.test_carteira_db import gerar_cnpj
from tests.test_producao_db import corretores as corretores
from tests.test_producao_db import equipe as equipe

INSERIR = """INSERT INTO corretor_localizacao
 (corretor_id, tenant_id, latitude, longitude, precisao, endereco_hash)
 SELECT id, tenant_id, -20.3, -40.3, :p, repeat('a', 64) FROM corretores WHERE id = :c"""


def localizar(conn: Connection, corretor: UUID, precisao: int = 4) -> None:
    conn.execute(text(INSERIR), {"c": corretor, "p": precisao})


def total(engine: Engine) -> int:
    with engine.connect() as c:
        return int(c.scalar(text("SELECT count(*) FROM corretor_localizacao")) or 0)


def test_banco_recusa_cpf_exato(owner_engine: Engine, corretores: dict[str, UUID]) -> None:
    with owner_engine.begin() as c:
        for precisao in (1, 2, 3):
            assert d.erro_sql(c, INSERIR, {"c": corretores["x"], "p": precisao}) == "23514"
        localizar(c, corretores["x"], 5)
        for precisao in (1, 2, 3):
            mudar = f"UPDATE corretor_localizacao SET precisao = {precisao}"
            assert d.erro_sql(c, mudar) == "23514"


MUDANCAS = (
    "logradouro = 'Rua Outra'",
    "numero = '9'",
    "cep = '29000001'",
    "bairro = 'Outro'",
    "cidade = 'Serra'",
    "uf = 'RJ'",
    "municipio_receita = 'Serra'",
    "tipo = 'pj', documento = :cnpj",
    "anonimizado_em = now()",
)


def test_mudanca_apaga_coordenada(owner_engine: Engine, corretores: dict[str, UUID]) -> None:
    cnpj = gerar_cnpj("440000000001")
    quantos = text("SELECT count(*) FROM corretor_localizacao")
    with owner_engine.begin() as c:
        for id in corretores.values():
            localizar(c, id)
        c.execute(text("UPDATE corretores SET telefone = '27999990000'"))
        assert c.scalar(quantos) == 2
        for mudanca in MUDANCAS:
            ponto = c.begin_nested()
            parametros = {"c": corretores["x"], **({"cnpj": cnpj} if ":cnpj" in mudanca else {})}
            c.execute(text(f"UPDATE corretores SET {mudanca} WHERE id = :c"), parametros)
            restantes = c.execute(text("SELECT corretor_id FROM corretor_localizacao")).scalars()
            assert list(restantes) == [corretores["y"]], mudanca
            ponto.rollback()
            assert c.scalar(quantos) == 2


def test_anonimizacao_apaga_e_impede_nova(
    owner_engine: Engine, corretores: dict[str, UUID]
) -> None:
    with owner_engine.begin() as c:
        localizar(c, corretores["x"])
        c.execute(
            text("UPDATE corretores SET etapa = 'encerrado' WHERE id = :c"), {"c": corretores["x"]}
        )
        c.execute(
            text("UPDATE corretores SET fim_parceria_em = current_date - 3000 WHERE id = :c"),
            {"c": corretores["x"]},
        )
        assert c.scalar(text("SELECT count(*) FROM corretor_localizacao")) == 1
        assert c.scalar(text("SELECT corretores_anonimizar_vencidos()")) == 1
        assert c.scalar(text("SELECT count(*) FROM corretor_localizacao")) == 0
        assert d.erro_sql(c, INSERIR, {"c": corretores["x"], "p": 5}) == "CR409"


def test_comercial_edita_e_a_coordenada_some(
    owner_engine: Engine,
    app_engine: Engine,
    equipe: dict[str, d.Pessoa],
    corretores: dict[str, UUID],
) -> None:
    with owner_engine.begin() as c:
        localizar(c, corretores["x"])
    with app_engine.begin() as c:
        d.entrar(c, equipe["comercial"])
        c.execute(
            text("UPDATE corretores SET bairro = 'Novo' WHERE id = :c"), {"c": corretores["x"]}
        )
    assert total(owner_engine) == 0


def test_rls_e_permissoes(
    owner_engine: Engine,
    app_engine: Engine,
    equipe: dict[str, d.Pessoa],
    corretores: dict[str, UUID],
) -> None:
    x, y = corretores["x"], corretores["y"]
    with owner_engine.begin() as c:
        localizar(c, x)
        localizar(c, y)
    for papel, esperado in {
        "gestor": {x, y},
        "administrativo": {x, y},
        "comercial": {x},
        "comercial_b": {y},
        "gestor_t2": set(),
    }.items():
        with app_engine.begin() as c:
            d.entrar(c, equipe[papel])
            vistos = c.execute(text("SELECT corretor_id FROM corretor_localizacao")).scalars()
            assert set(vistos) == esperado, papel
            for sql in (
                "SELECT endereco_hash FROM corretor_localizacao",
                "DELETE FROM corretor_localizacao",
                "UPDATE corretor_localizacao SET precisao = 5",
                "SELECT * FROM mapa_aberturas",
                "UPDATE mapa_aberturas SET total = 1",
                "SELECT cidade_chave('x')",
            ):
                assert d.erro_sql(c, sql) == "42501", sql
    with app_engine.begin() as c:
        assert c.scalar(text("SELECT count(*) FROM corretor_localizacao")) == 0
        assert d.erro_sql(c, "SELECT mapa_abrir()") == "42501"


def test_paridade_da_cidade(owner_engine: Engine) -> None:
    with owner_engine.connect() as c:
        nomes = list(c.execute(text("SELECT nome FROM municipios_es")).scalars())
        for nome in [
            *nomes,
            *(f"{n} - es " for n in nomes[:3]),
            "Vitória/ES",
            " VILA  VELHA ",
            "Atílio-Vivácqua",
            "São Mateus/RJ",
            "",
            "Itaguaçu\t- ES",
        ]:
            assert c.scalar(text("SELECT cidade_chave(:n)"), {"n": nome}) == normalizar_cidade(nome)


def test_posicoes_so_da_carteira(app_engine: Engine, dados: dict[str, d.Pessoa]) -> None:
    def posicoes(papel: str) -> list[tuple[int | None, ...]]:
        with app_engine.begin() as c:
            d.entrar(c, dados[papel])
            linhas = c.execute(
                text(
                    "SELECT geral, micro, intermediaria"
                    " FROM producao_posicoes(:r, 'mes', 'auto') ORDER BY geral"
                ),
                {"r": d.REF},
            )
            return [tuple(r) for r in linhas]

    # Beta 200, Alfa 110, Gama 50, Omega 20 (sem município) e Delta 10 (fora do ES)
    assert posicoes("gestor") == [(1, 1, 1), (2, 2, 2), (3, 3, 3), (4, None, None), (5, 1, 1)]
    assert posicoes("comercial") == [(2, 2, 2)]
    assert posicoes("gestor_t2") == []


def abrir(engine: Engine, pessoa: d.Pessoa, barreira: Barrier | None = None) -> bool:
    with engine.begin() as c:
        d.entrar(c, pessoa)
        if barreira:
            barreira.wait(10)
        return bool(c.scalar(text("SELECT mapa_abrir()")))


def test_limite_com_aberturas_simultaneas(
    owner_engine: Engine, app_engine: Engine, equipe: dict[str, d.Pessoa]
) -> None:
    assert abrir(app_engine, equipe["comercial"])
    with owner_engine.begin() as c:
        c.execute(text("UPDATE mapa_aberturas SET total = 299"))
    barreira = Barrier(2)
    # um engine por tarefa: o pool de teste não garante duas conexões ao mesmo tempo
    engines = [make_app_engine(db_url("DATABASE_URL")) for _ in range(2)]
    with ThreadPoolExecutor(2) as grupo:
        tarefas = [
            grupo.submit(abrir, e, equipe[p], barreira)
            for e, p in zip(engines, ("gestor", "comercial"), strict=True)
        ]
        assert sorted(t.result(20) for t in tarefas) == [False, True]
    for e in engines:
        e.dispose()
    with owner_engine.connect() as c:
        assert c.scalar(text("SELECT total FROM mapa_aberturas")) == 300
    assert not abrir(app_engine, equipe["gestor"])
    assert abrir(app_engine, equipe["gestor_t2"])  # contador por inquilino


def test_desce_e_sobe_com_dados(
    owner_engine: Engine, corretores: dict[str, UUID], volta_ao_head: None
) -> None:
    def alembic(*args: str) -> None:
        raiz = Path(__file__).resolve().parents[2]
        r = subprocess.run(["alembic", *args], cwd=raiz, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr

    with owner_engine.begin() as c:
        localizar(c, corretores["x"])
    owner_engine.dispose()
    alembic("downgrade", "0092")
    with owner_engine.begin() as c:
        assert c.scalar(text("SELECT to_regclass('corretor_localizacao')")) is None
        assert c.scalar(text("SELECT to_regprocedure('mapa_abrir()')")) is None
        c.execute(text("UPDATE corretores SET bairro = 'Livre'"))
    alembic("upgrade", "head")
    assert total(owner_engine) == 0
