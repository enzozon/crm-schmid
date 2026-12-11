"""Importador do Metas legado (spec 021d) com dump 100% fictício em texto COPY."""

import uuid

import pytest
from sqlalchemy import Engine, text

from app.metas.legado import ErroLegado, Relatorio, importar, ler_copy
from tests.conftest import criar_inquilino, criar_usuario

G, E1, E2, E3, S, F = (str(uuid.uuid4()) for _ in range(6))


def copia(owner: str = "ana", insurer: str = "AXA") -> str:
    t = "\t"
    return "\n".join(
        [
            "SET x = 1;",
            "COPY public.profiles (id, user_id, name, role) FROM stdin;",
            f"{owner}{t}\\N{t}Ana Fictícia{t}commercial",
            "\\.",
            "COPY public.activity_goals (id, owner, title, kind, target, starts_on, ends_on)"
            " FROM stdin;",
            f"{G}{t}{owner}{t}Desafio{t}contact{t}10.00{t}2026-11-01{t}2026-11-30",
            "\\.",
            "COPY public.financial_targets (id, owner, insurer, month, amount, daily_divisor,"
            " week4, is_active) FROM stdin;",
            f"{F}{t}{owner}{t}{insurer}{t}2026-11-01{t}1000.50{t}20{t}300.00{t}t",
            "\\.",
            "COPY public.entries (id, owner, kind, occurred_on, label, insurer, amount, goal_id,"
            " created_at, external_sale_id, observation, product) FROM stdin;",
            f"{E1}{t}{owner}{t}sale{t}2026-11-05{t}\\N{t}{insurer}{t}180.00{t}\\N{t}2026-11-05"
            f"{t}\\N{t}\\N{t}Auto",
            f"{E2}{t}{owner}{t}contact{t}2026-11-06{t}Corretora Ágil{t}\\N{t}\\N{t}{G}{t}2026-11-06"
            f"{t}\\N{t}\\N{t}\\N",
            f"{E3}{t}{owner}{t}weekly_visit{t}2026-11-07{t}Corretora  Ágil{t}\\N{t}\\N{t}\\N"
            f"{t}2026-11-07{t}\\N{t}Obs\\nlinha{t}\\N",
            "\\.",
            "COPY public.production_snapshots (id, owner, insurer, occurred_on, products)"
            " FROM stdin;",
            f'{S}{t}{owner}{t}{insurer}{t}2026-11-10{t}[{{"product": "Auto", "amount": 12.5}}]',
            "\\.",
        ]
    )


@pytest.fixture
def base(owner_engine: Engine, limpa_auth: None) -> uuid.UUID:
    tenant = criar_inquilino(owner_engine, "Legado")
    criar_usuario(owner_engine, tenant, "ana@exemplo.test", codigo_comercial="ana")
    return tenant


def rodar(engine: Engine, tenant: uuid.UUID, sql: str, gravar: bool) -> Relatorio:
    with engine.connect() as conn:
        tx = conn.begin()
        rel = importar(conn, tenant, sql, gravar)
        if gravar and not rel.bloqueado:
            tx.commit()
        else:
            tx.rollback()
    return rel


def contar(engine: Engine, tabela: str) -> int:
    with engine.connect() as conn:
        return int(conn.execute(text(f"SELECT count(*) FROM {tabela}")).scalar_one())


def test_ler_copy_desescapa() -> None:
    dados = ler_copy(copia())
    assert dados["entries"][2]["observation"] == "Obs\nlinha"
    assert dados["entries"][0]["external_sale_id"] is None
    with pytest.raises(ErroLegado):
        ler_copy("COPY public.profiles (id, name) FROM stdin;\na\tb\tc\n\\.")


def test_ensaio_nao_grava_e_aplicar_e_idempotente(owner_engine: Engine, base: uuid.UUID) -> None:
    rel = rodar(owner_engine, base, copia(), False)
    assert not rel.pendencias and rel.novos["vendas"] == 1
    assert contar(owner_engine, "metas_vendas") == 0

    rel = rodar(owner_engine, base, copia(), True)
    assert rel.novos["atividades"] == 2 and rel.avisos
    with owner_engine.connect() as conn:
        v = conn.execute(text("SELECT id,id_venda,valor,produto_key FROM metas_vendas")).one()
        fin = conn.execute(text("SELECT mensal,week4,divisor FROM metas_financeiras")).one()
        acum = conn.execute(text("SELECT produtos FROM metas_acumulados")).scalar_one()
        ativ = conn.execute(
            text("SELECT tipo,broker_key,desafio_id FROM metas_atividades ORDER BY data")
        ).all()
    assert str(v.id) == E1 and v.id_venda == f"legado:{E1}" and v.valor == 18000
    assert tuple(fin) == (100050, 30000, 20) and acum == {"auto": 1250}
    assert [(a.tipo, a.broker_key) for a in ativ] == [
        ("contact", "corretora agil"),
        ("visit", "corretora agil"),
    ]
    assert str(ativ[0].desafio_id) == G

    rel = rodar(owner_engine, base, copia(), True)
    assert not rel.novos and rel.iguais["vendas"] == 1
    assert contar(owner_engine, "metas_vendas") == 1


def test_pendencias_bloqueiam_sem_gravar(owner_engine: Engine, base: uuid.UUID) -> None:
    rel = rodar(owner_engine, base, copia(owner="fulano"), True)
    assert "perfil sem usuário com esse código comercial" in rel.pendencias
    rel = rodar(owner_engine, base, copia(insurer="Seguradora Inexistente"), True)
    assert "seguradora fora do catálogo/aliases" in rel.pendencias
    assert contar(owner_engine, "metas_financeiras") == 0


def test_outro_tenant_nao_recebe(owner_engine: Engine, base: uuid.UUID) -> None:
    outro = criar_inquilino(owner_engine, "Outra")
    rel = rodar(owner_engine, outro, copia(), True)
    assert rel.pendencias
    assert contar(owner_engine, "metas_vendas") == 0


t = "\t"


def troca(sql: str, de: str, para: str) -> str:
    assert sql.count(de) == 1, de
    return sql.replace(de, para)


def test_ler_copy_barra_u2028_e_blocos_ignorados() -> None:
    sql = "\n".join(
        [
            "COPY app_private.ponto (id, txt) FROM stdin;",
            "COPY public.profiles (id, name) FROM stdin;\tparece cabeçalho",
            "\\.",
            "COPY public.profiles (id, user_id, name, role) FROM stdin;",
            "p1\t\\N\tA\\\\B\u2028C\x0bD\tcommercial",
            "\\.",
        ]
    )
    dados = ler_copy(sql)
    assert dados["profiles"] == [
        {"id": "p1", "user_id": None, "name": "A\\B\u2028C\x0bD", "role": "commercial"}
    ]
    assert "ponto" not in dados
    with pytest.raises(ErroLegado):
        ler_copy("COPY public.profiles (id) FROM stdin;\np1")


@pytest.mark.parametrize(
    ("de", "para", "pendencia"),
    [
        ("1000.50", "\\N", "campo obrigatório nulo em financeiras"),
        (f"{t}20{t}300.00{t}t", f"{t}20{t}300.00{t}\\N", "campo obrigatório nulo em financeiras"),
        ("180.00", "180.005", "valor com mais de 2 casas decimais em vendas"),
        ("10.00", "10.50", "alvo de desafio não inteiro em desafios"),
        ("\tcontact\t10.00", "\tvisit\t10.00", "kind desconhecido em desafios"),
        ("\tcontact\t2026-11-06", "\tfoo\t2026-11-06", "kind desconhecido em entries"),
        (
            '[{"product": "Auto", "amount": 12.5}]',
            '[{"product": "Auto", "amount": 1}, {"product": "auto ", "amount": 2}]',
            "produto repetido no mesmo acumulado em acumulados",
        ),
        ('"amount": 12.5', '"amount": null', "campo obrigatório nulo em acumulados"),
    ],
)
def test_dado_ambiguo_vira_pendencia(
    owner_engine: Engine, base: uuid.UUID, de: str, para: str, pendencia: str
) -> None:
    rel = rodar(owner_engine, base, troca(copia(), de, para), True)
    assert pendencia in rel.pendencias
    assert contar(owner_engine, "metas_vendas") == 0


def test_id_colidido_entre_tenants(owner_engine: Engine, base: uuid.UUID) -> None:
    assert not rodar(owner_engine, base, copia(), True).pendencias
    outro = criar_inquilino(owner_engine, "Outra")
    criar_usuario(owner_engine, outro, "ana2@exemplo.test", codigo_comercial="ana")
    rel = rodar(owner_engine, outro, copia(), True)
    assert "id de vendas já existe em outro tenant" in rel.pendencias
    assert not rel.iguais


def test_colunas_divergentes_viram_pendencia(owner_engine: Engine, base: uuid.UUID) -> None:
    rodar(owner_engine, base, copia(), True)
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE metas_vendas SET valor=1"))
    rel = rodar(owner_engine, base, copia(), True)
    assert "id de vendas já existe com dados diferentes do dump" in rel.pendencias
    assert rel.iguais["financeiras"] == 1


def test_conflito_cita_a_restricao(owner_engine: Engine, base: uuid.UUID) -> None:
    rodar(owner_engine, base, copia(), True)
    rel = rodar(owner_engine, base, troca(copia(), F, str(uuid.uuid4())), True)
    assert any("conflito em financeiras (restrição metas_financeiras_" in p for p in rel.pendencias)


def test_cli_recusa_erro_legado_no_importar(
    base: uuid.UUID, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from app import cli
    from app.metas import legado

    monkeypatch.setattr(legado, "extrair", lambda _: "COPY public.profiles (id) FROM stdin;\na\tb")
    assert cli.main(["metas-importar-legado", "x.dump", "--tenant", str(base)]) == 1
    assert "Recusado: linha do dump com número de colunas inesperado" in capsys.readouterr().err
