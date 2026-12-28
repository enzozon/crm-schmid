"""Localização, posições e contador do mapa (spec 049), só com dados fictícios."""

import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from threading import Barrier
from uuid import UUID

from sqlalchemy import Connection, Engine, text

from app.db import make_app_engine
from app.producao.regioes.municipios import normalizar_cidade
from tests import test_producao_db as d
from tests.conftest import db_url
from tests.producao.test_regioes_calculo import dados as dados
from tests.test_carteira_db import gerar_cnpj, inserir_corretor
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
    "bairro_receita = 'Outro'",
    "municipio_receita = 'Serra'",
    "uf_receita = 'RJ'",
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


RECEITA = ("Rua Ficticia", "9", "29000001")
LER_RECEITA = "SELECT logradouro_receita, numero_receita, cep_receita FROM corretores WHERE id = :c"


def com_receita(conn: Connection, equipe: dict[str, d.Pessoa]) -> UUID:
    return inserir_corretor(
        conn,
        equipe["gestor"].tenant,
        equipe["comercial"].id,
        "",
        tipo="pj",
        documento=gerar_cnpj("440000000001"),
        etapa="encerrado",
        **dict(zip(("logradouro_receita", "numero_receita", "cep_receita"), RECEITA, strict=True)),
    )


def test_endereco_da_receita_so_para_o_mesmo_cnpj(
    owner_engine: Engine, equipe: dict[str, d.Pessoa]
) -> None:
    cnpj = {"cnpj": gerar_cnpj("450000000001")}
    quantos = text("SELECT count(*) FROM corretor_localizacao")
    with owner_engine.begin() as c:
        id = com_receita(c, equipe)
        localizar(c, id, 1)
        # regravar o mesmo, como a conferência semanal faz, não apaga a posição
        c.execute(text("UPDATE corretores SET cep_receita = cep_receita, documento = documento"))
        assert tuple(c.execute(text(LER_RECEITA), {"c": id}).one()) == RECEITA
        assert c.scalar(quantos) == 1
        for mudanca, sobra in (
            ("logradouro_receita = 'Rua Outra'", ("Rua Outra", *RECEITA[1:])),
            ("numero_receita = '10'", (RECEITA[0], "10", RECEITA[2])),
            ("cep_receita = '29000002'", (*RECEITA[:2], "29000002")),
            ("documento = :cnpj", (None, None, None)),
            (f"tipo = 'pf', documento = '{d.DOC_X}'", (None, None, None)),
            ("anonimizado_em = now()", (None, None, None)),
        ):
            ponto = c.begin_nested()
            c.execute(
                text(f"UPDATE corretores SET {mudanca} WHERE id = :c"),
                {"c": id, **(cnpj if ":cnpj" in mudanca else {})},
            )
            assert tuple(c.execute(text(LER_RECEITA), {"c": id}).one()) == sobra, mudanca
            assert c.scalar(quantos) == 0, mudanca
            ponto.rollback()
        c.execute(text("UPDATE corretores SET fim_parceria_em = current_date - 3000"))
        assert c.scalar(text("SELECT corretores_anonimizar_vencidos()")) == 1
        assert tuple(c.execute(text(LER_RECEITA), {"c": id}).one()) == (None, None, None)
        assert c.scalar(quantos) == 0


def test_app_nao_grava_endereco_da_receita(
    app_engine: Engine, equipe: dict[str, d.Pessoa], corretores: dict[str, UUID]
) -> None:
    with app_engine.begin() as c:
        d.entrar(c, equipe["gestor"])
        for coluna in ("logradouro_receita", "numero_receita", "cep_receita"):
            assert d.erro_sql(c, f"UPDATE corretores SET {coluna} = NULL") == "42501"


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


MASSA = (
    """INSERT INTO importacoes_producao
 (tenant_id, fonte, referencia, situacao, seguradora, importado_por, confirmado_em)
 SELECT :t, f.fonte, r::date, f.situacao::situacao_importacao, f.seguradora, :u, now()
 FROM generate_series(CAST(:ini AS date), CAST(:fim AS date), '1 day') r,
 (VALUES ('mapa_pdf'::fonte_producao, 'ativo', 'bradesco'), ('bi_xlsx', 'ativo', 'bradesco'),
 ('bi_xlsx', 'ativo', 'suhai'), ('bi_xlsx', 'substituido', 'bradesco'))
 AS f(fonte, situacao, seguradora)""",
    # valores e falhas (nulo, sem vínculo, repetida, ausente) variam pelo hash, sempre iguais
    """INSERT INTO producao_corretor
 (tenant_id, importacao_id, linha_origem, corretor_id, nome_origem, produto, periodo, realizado)
 SELECT i.tenant_id, i.id, c.n * 2 + copia, CASE WHEN h % 11 <> 0 THEN c.id END, 'Ficticia ' || c.n,
 p.produto, m.periodo, CASE WHEN h % 7 <> 0 THEN h % 40 * 10 - 50 END
 FROM importacoes_producao i
 JOIN (SELECT id, tenant_id, row_number() OVER (PARTITION BY tenant_id ORDER BY documento)::int AS n
 FROM corretores) c USING (tenant_id)
 CROSS JOIN unnest(enum_range(NULL::produto_producao)) AS p(produto)
 CROSS JOIN unnest(enum_range(NULL::periodo_producao)) AS m(periodo)
 CROSS JOIN generate_series(0, 1) AS copia
 CROSS JOIN LATERAL (SELECT abs(hashtext(concat_ws('/', i.referencia, i.fonte, i.situacao,
 i.seguradora, c.n, p.produto, m.periodo, copia))) AS h) x
 WHERE i.tenant_id = :t AND (copia = 0 OR h % 9 = 0) AND h % 13 <> 0
 AND (p.produto <> 'total' OR c.n % 3 = 0)""",
)


def massa(
    c: Connection, equipe: dict[str, d.Pessoa], corretoras: int, ini: date, fim: date
) -> None:
    """Mapa e BI fictícios por dia, em duas seguradoras e dois inquilinos."""
    cidades = [
        ("Vitória", "ES"),
        ("Colatina", "ES"),
        ("Serra/ES", "ES"),
        ("Rio", "RJ"),
        ("?", "ES"),
    ]
    for gestor, donos in (
        ("gestor", ("comercial", "comercial_b")),
        ("gestor_t2", ("comercial_t2",)),
    ):
        g = equipe[gestor]
        for n in range(corretoras):
            cidade, uf = cidades[n % 5]
            dono = equipe[donos[n % len(donos)]].id
            inserir_corretor(c, g.tenant, dono, f"{n + 500_000_000}", cidade=cidade, uf=uf)
        for sql in MASSA:
            valores = {"t": g.tenant, "u": g.id, "ini": ini, "fim": fim}
            c.execute(text(sql), {k: v for k, v in valores.items() if f":{k}" in sql})


# o primeiro passo anterior, sobre a view, que calcula todas as referências antes de filtrar
PELA_VIEW = """WITH linhas AS (
        SELECT v.corretor_id, v.realizado, v.produto::text AS produto,
               bool_or(v.produto::text = 'total') OVER (PARTITION BY v.corretor_id) AS tem_total
          FROM producao_vigente v
         WHERE v.tenant_id = (SELECT app_current_tenant()) AND v.referencia = p_ref
           AND v.periodo::text = p_periodo AND v.corretor_id IS NOT NULL
    ), valores AS ("""


def test_posicoes_iguais_as_da_view(
    owner_engine: Engine, app_engine: Engine, equipe: dict[str, d.Pessoa]
) -> None:
    ini, fim = date(2026, 11, 1), date(2026, 11, 3)
    outro = equipe["gestor_t2"].tenant
    equipe["comercial_t2"] = d.Pessoa(owner_engine, outro, "comercial2@exemplo.test", "comercial")
    with owner_engine.begin() as c:
        massa(c, equipe, 40, ini, fim)
        # sem estatística, a consulta pela view leva quase um minuto
        c.execute(text("ANALYZE producao_corretor, importacoes_producao, corretores"))
        atual = str(c.scalar(text("SELECT pg_get_functiondef('producao_posicoes'::regproc)")))
        assert "producao_vigente" not in atual
        pela_view = re.sub(r"WITH .*?\), valores AS \(", PELA_VIEW, atual, count=1, flags=re.S)
        assert pela_view != atual
        c.exec_driver_sql(pela_view.replace("producao_posicoes", "posicoes_pela_view"))
        c.execute(text("GRANT EXECUTE ON FUNCTION posicoes_pela_view TO crm_app"))
    vistos: dict[str, set[UUID]] = {}
    try:
        for papel in ("gestor", "administrativo", "comercial", "comercial_b", "gestor_t2"):
            with app_engine.begin() as c:
                d.entrar(c, equipe[papel])
                for ref in (ini, fim, date(2026, 11, 4), None):
                    for periodo in ("mes", "ano"):
                        for produto in ("auto", "residencial", "demais_re", "total", None):
                            nova, antiga = (
                                c.execute(
                                    text(f"SELECT * FROM {f}(:r, :pe, :pr) ORDER BY 2, 1"),
                                    {"r": ref, "pe": periodo, "pr": produto},
                                ).all()
                                for f in ("producao_posicoes", "posicoes_pela_view")
                            )
                            assert nova == antiga, (papel, ref, periodo, produto)
                            assert bool(nova) is (ref in (ini, fim))
                            vistos.setdefault(papel, set()).update(r.corretor_id for r in nova)
    finally:
        with owner_engine.begin() as c:
            c.execute(text("DROP FUNCTION posicoes_pela_view"))
    assert not vistos["comercial"] & vistos["comercial_b"]
    assert vistos["comercial"] | vistos["comercial_b"] == vistos["gestor"]
    assert not vistos["gestor"] & vistos["gestor_t2"]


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


def test_contador_recomeca_no_dia_seguinte(
    owner_engine: Engine, app_engine: Engine, equipe: dict[str, d.Pessoa]
) -> None:
    assert abrir(app_engine, equipe["gestor"])
    with owner_engine.begin() as c:
        c.execute(text("UPDATE mapa_aberturas SET total = 300"))
    assert not abrir(app_engine, equipe["gestor"])
    with owner_engine.begin() as c:
        c.execute(text("UPDATE mapa_aberturas SET dia = dia - 1"))
    assert abrir(app_engine, equipe["gestor"])
    with owner_engine.connect() as c:
        totais = c.execute(text("SELECT total FROM mapa_aberturas ORDER BY dia")).scalars()
        assert list(totais) == [300, 1]


def alembic(*args: str) -> None:
    raiz = Path(__file__).resolve().parents[2]
    r = subprocess.run(["alembic", *args], cwd=raiz, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_endereco_da_receita_desce_e_sobe(
    owner_engine: Engine, equipe: dict[str, d.Pessoa], volta_ao_head: None
) -> None:
    with owner_engine.begin() as c:
        id = com_receita(c, equipe)
        localizar(c, id, 1)
    owner_engine.dispose()
    alembic("downgrade", "0121")
    with owner_engine.begin() as c:
        assert d.erro_sql(c, LER_RECEITA, {"c": id}) == "42703"
        assert total(owner_engine) == 1
        c.execute(text("UPDATE corretores SET bairro = 'Livre'"))  # o gatilho da 0097 voltou
        assert c.scalar(text("SELECT count(*) FROM corretor_localizacao")) == 0
    owner_engine.dispose()
    alembic("upgrade", "head")
    with owner_engine.begin() as c:
        assert tuple(c.execute(text(LER_RECEITA), {"c": id}).one()) == (None, None, None)


def test_desce_e_sobe_com_dados(
    owner_engine: Engine, corretores: dict[str, UUID], volta_ao_head: None
) -> None:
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


def test_marca_do_trecho_so_na_mesma_rua(
    owner_engine: Engine, app_engine: Engine, equipe: dict[str, d.Pessoa], volta_ao_head: None
) -> None:
    with owner_engine.begin() as c:
        id = com_receita(c, equipe)
        localizar(c, id, 3)
        ler = text("SELECT trecho FROM corretor_localizacao")
        assert c.scalar(ler) is False
        c.execute(text("UPDATE corretor_localizacao SET trecho = true"))
        for precisao in (2, 4):
            mudar = f"UPDATE corretor_localizacao SET precisao = {precisao}"
            assert d.erro_sql(c, mudar) == "23514"
    with app_engine.begin() as c:
        d.entrar(c, equipe["gestor"])
        assert c.scalar(ler) is True
        assert d.erro_sql(c, "UPDATE corretor_localizacao SET trecho = false") == "42501"
    owner_engine.dispose()
    app_engine.dispose()
    alembic("downgrade", "0122")
    with owner_engine.begin() as c:
        assert d.erro_sql(c, "SELECT trecho FROM corretor_localizacao") == "42703"
        assert total(owner_engine) == 1
    owner_engine.dispose()
    alembic("upgrade", "head")
    with owner_engine.begin() as c:
        assert c.scalar(ler) is False
