"""Importador do Metas legado (spec 021d) com dump 100% fictício em texto COPY."""

import json
import uuid
from datetime import date, timedelta
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app import cli
from app.metas.legado import (
    REFERENCIA_PADRAO,
    ErroLegado,
    Relatorio,
    formatar,
    horarios_referencia,
    importar,
    ler_copy,
)
from tests.conftest import SENHA, criar_inquilino, criar_usuario, logar, novo_cliente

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


def rodar(
    engine: Engine,
    tenant: uuid.UUID,
    sql: str,
    gravar: bool,
    referencia: Any = REFERENCIA_PADRAO,
) -> Relatorio:
    with engine.connect() as conn:
        tx = conn.begin()
        rel = importar(conn, tenant, sql, gravar, referencia=referencia)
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


# --- ponto (app_private.presence_*), dump 100% fictício ---

A_AUTH, C_AUTH = str(uuid.uuid4()), str(uuid.uuid4())
R1, R2, Q1, Q2, Q3 = (str(uuid.uuid4()) for _ in range(5))
REF = ("08:00", "12:00", "13:00", "17:00")


def copia_ponto(mes: date, recibo: str | None = None, requested_by: str = C_AUTH) -> str:
    """ana (membro) e chefe (editor); R1 batida ajustada pelo chefe, R2 carga administrativa
    (sem ator). Referência: só datas, uma dentro e outra antes da vigência da ana."""
    dia = next(mes + timedelta(days=k) for k in range(7) if (mes + timedelta(days=k)).weekday() < 4)
    d1, d2 = dia.isoformat(), (dia + timedelta(days=1)).isoformat()
    linhas = [
        "COPY public.profiles (id, user_id, name, role) FROM stdin;",
        f"ana{t}{A_AUTH}{t}Ana Fictícia{t}commercial",
        f"chefe{t}{C_AUTH}{t}Chefe Fictício{t}admin",
        "\\.",
        "COPY app_private.presence_settings (singleton, enabled) FROM stdin;",
        f"t{t}t",
        "\\.",
        "COPY app_private.presence_members (profile_id, active_from, active) FROM stdin;",
        f"ana{t}{mes.isoformat()}{t}t",
        "\\.",
        "COPY app_private.presence_records (id, profile_id, business_date, check_in_at,"
        " check_out_at, version, lunch_out_at, lunch_in_at, lunch_required, source) FROM stdin;",
        f"{R1}{t}ana{t}{d1}{t}{d1} 08:00:00-03{t}{d1} 17:00:00-03{t}2{t}\\N{t}\\N{t}f{t}point",
        f"{R2}{t}ana{t}{d2}{t}{d2} 09:00:00-03{t}{d2} 13:00:00-03{t}1{t}{d2} 10:00:00-03"
        f"{t}{d2} 10:30:00-03{t}t"
        f"{t}administrative_import",
        "\\.",
        "COPY app_private.presence_events (id, record_id, actor_profile, actor_user, request_id,"
        " operation, occurred_at, reason, before_record, after_record, request_payload)"
        " FROM stdin;",
        f"1001{t}{R1}{t}ana{t}{A_AUTH}{t}{Q1}{t}check_in{t}{d1} 08:00:00-03{t}\\N"
        f'{t}\\N{t}{{"version": 1}}{t}{{}}',
        f"1002{t}{R1}{t}\\N{t}{C_AUTH}{t}{Q2}{t}adjust{t}{d1} 18:00:00-03"
        f'{t}Ajuste fictício{t}{{"version": 1}}{t}{{"version": 2}}{t}{{}}',
        f"1003{t}{R2}{t}\\N{t}\\N{t}{Q3}{t}administrative_import{t}{d2} 20:00:00-03"
        f'{t}Carga fictícia{t}\\N{t}{{"version": 1}}{t}{{}}',
        "\\.",
        "COPY app_private.presence_reference_days (business_date) FROM stdin;",
        (dia + timedelta(days=7)).isoformat(),
        (mes - timedelta(days=3)).isoformat(),
        "\\.",
    ]
    if recibo is not None:
        linhas += [
            "COPY app_private.presence_month_receipts (profile_id, month_start, revision,"
            " snapshot, requested_at, requested_by, signed_at, signed_by) FROM stdin;",
            f"ana{t}{mes.isoformat()}{t}1{t}{recibo}{t}2026-01-02 10:00:00-03{t}{requested_by}"
            f"{t}2026-01-03 10:00:00-03{t}{A_AUTH}",
            "\\.",
        ]
    return "\n".join(linhas)


@pytest.fixture
def ponto(owner_engine: Engine, base: uuid.UUID) -> tuple[uuid.UUID, date]:
    criar_usuario(owner_engine, base, "chefe@exemplo.test", "gestor", codigo_comercial="chefe")
    assert (
        cli.main(["metas-vincular-usuario", "--email", "chefe@exemplo.test", "--editor", "on"]) == 0
    )
    with owner_engine.connect() as conn:
        hoje: date = conn.execute(
            text("SELECT (now() AT TIME ZONE 'America/Sao_Paulo')::date")
        ).scalar_one()
    return base, (hoje.replace(day=1) - timedelta(days=1)).replace(day=1)


def recibo_de(engine: Engine, tenant: uuid.UUID, mes: date) -> str:
    """Snapshot no formato presumido do legado, coerente com o que a C3 calcula para o mês."""
    fim = (mes + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    with engine.connect() as conn:
        ana = conn.execute(
            text("SELECT usuario_id FROM metas_usuarios WHERE codigo_comercial='ana'")
        ).scalar_one()
        semanas = (
            conn.execute(
                text("SELECT * FROM ponto_semanas(:t, :u, :f)"), {"t": tenant, "u": ana, "f": fim}
            )
            .mappings()
            .all()
        )
        jornadas = conn.execute(
            text(
                "SELECT data_trabalho, entrada_em, almoco_saida_em, almoco_volta_em, saida_em"
                " FROM ponto_jornadas"
            )
        ).all()
    semanas = [s for s in semanas if (s["semana"] + timedelta(days=6)).month == mes.month]
    return json.dumps(
        {
            "weekly_balance": sum(s["delta"] for s in semanas),
            "worked_seconds": 39600,
            "weeks": [
                {
                    "week_start": s["semana"].isoformat(),
                    "worked_seconds": s["trabalhado"],
                    "expected_seconds": s["esperado"],
                }
                for s in semanas
            ],
            "records": [
                {
                    "work_date": j.data_trabalho.isoformat(),
                    "entry_at": j.entrada_em.isoformat(),
                    "lunch_start_at": j.almoco_saida_em and j.almoco_saida_em.isoformat(),
                    "lunch_end_at": j.almoco_volta_em and j.almoco_volta_em.isoformat(),
                    "exit_at": j.saida_em.isoformat(),
                }
                for j in jornadas
            ],
        }
    )


PONTO = (
    "metas_vigencias",
    "ponto_jornadas",
    "ponto_eventos",
    "ponto_jornadas_referencia",
    "ponto_fechamentos",
)


def test_ponto_carga_completa_idempotente_e_vigente_na_c3(
    owner_engine: Engine, ponto: tuple[uuid.UUID, date]
) -> None:
    tenant, mes = ponto
    rel = rodar(owner_engine, tenant, copia_ponto(mes), True, REF)
    assert not rel.pendencias, rel.pendencias
    recibo = recibo_de(owner_engine, tenant, mes)

    rel = rodar(owner_engine, tenant, copia_ponto(mes, recibo), True, REF)
    assert not rel.pendencias, rel.pendencias
    assert rel.novos == {"ponto_fechamentos": 1}
    assert rel.iguais["ponto_jornadas"] == 2 and rel.iguais["ponto_eventos"] == 3
    assert rel.iguais["ponto_jornadas_referencia"] == 1
    relatorio = formatar(rel)
    assert "presence_records: lidas=2" in relatorio
    assert "ponto_fechamentos: novos=1 iguais=0" in relatorio
    assert "PENDÊNCIA DO CORTE" in relatorio and "active_from" in relatorio
    assert "demonstrativo: não se aplica" not in relatorio
    assert "colunas de presence_events sem destino no CRM: request_payload" in relatorio
    assert "Fictíci" not in relatorio and "@" not in relatorio

    with owner_engine.connect() as conn:
        ids: dict[str, uuid.UUID] = dict(
            conn.execute(text("SELECT codigo_comercial, usuario_id FROM metas_usuarios")).all()
        )
        jor = conn.execute(
            text("SELECT id::text, origem, criado_por, almoco_fallback FROM ponto_jornadas")
        ).all()
        ev = conn.execute(
            text("SELECT id, acao, ator_id, origem FROM ponto_eventos ORDER BY id")
        ).all()
        fe = conn.execute(text("SELECT * FROM ponto_fechamentos")).mappings().one()
        ref = conn.execute(
            text(
                "SELECT data, usuario_id, to_char(entrada, 'HH24:MI'),"
                " to_char(almoco_saida, 'HH24:MI'), to_char(almoco_volta, 'HH24:MI'),"
                " to_char(saida, 'HH24:MI') FROM ponto_jornadas_referencia"
            )
        ).one()
        proximo = conn.execute(
            text("SELECT nextval(pg_get_serial_sequence('ponto_eventos', 'id'))")
        ).scalar_one()
    dia_ref = next(
        mes + timedelta(days=k) for k in range(7) if (mes + timedelta(days=k)).weekday() < 4
    ) + timedelta(days=7)
    assert {tuple(j) for j in jor} == {
        (R1, "batida", ids["ana"], True),
        (R2, "legado_migrado", None, False),
    }
    assert [(e.id, e.acao, e.ator_id) for e in ev] == [
        (1001, "entrada", ids["ana"]),
        (1002, "correcao", ids["chefe"]),
        (1003, "manual", None),
    ]
    assert proximo > 1003
    assert ref == (dia_ref, ids["ana"], "08:00", "12:00", "13:00", "17:00")
    assert fe["documento"] == json.loads(recibo) and fe["origem"] == "legado_migrado"
    assert fe["solicitado_por"] == ids["chefe"] and fe["assinado_por"] == ids["ana"]

    rel = rodar(owner_engine, tenant, copia_ponto(mes, recibo), True, REF)
    assert not rel.pendencias and not rel.novos
    assert rel.iguais["ponto_fechamentos"] == 1 and rel.iguais["vigencias"] == 1
    assert [contar(owner_engine, p) for p in PONTO] == [1, 2, 3, 1, 1]

    lista = logar(novo_cliente(), "ana@exemplo.test").get("/ponto/fechamentos")
    assert lista.status_code == 200, lista.text
    [vigente] = lista.json()
    assert vigente["id"] == str(fe["id"]) and vigente["vigente"] is True
    r = logar(novo_cliente(), "chefe@exemplo.test").post(
        "/ponto/fechamentos",
        json={"membro_id": str(ids["ana"]), "competencia": mes.strftime("%Y-%m")},
    )
    assert r.status_code == 200, r.text
    assert r.json()["id"] == str(fe["id"]) and r.json()["vigente"] is True


def test_ponto_identidade_ausente_bloqueia(
    owner_engine: Engine, ponto: tuple[uuid.UUID, date]
) -> None:
    tenant, mes = ponto
    sql = copia_ponto(
        mes, json.dumps({"weekly_balance": 0, "worked_seconds": 0}), str(uuid.uuid4())
    )
    rel = rodar(owner_engine, tenant, sql, True, REF)
    assert "usuário do Supabase Auth sem perfil no dump" in rel.pendencias
    assert [contar(owner_engine, p) for p in PONTO] == [0] * 5


def test_ponto_ensaio_nao_grava(owner_engine: Engine, ponto: tuple[uuid.UUID, date]) -> None:
    tenant, mes = ponto
    rel = rodar(owner_engine, tenant, copia_ponto(mes), False, REF)
    assert not rel.pendencias and rel.novos["ponto_eventos"] == 3
    relatorio = formatar(rel)
    assert "ENSAIO (nada gravado)" in relatorio
    # sem recibo legado: não há saldo congelado nem delta de active_from a conciliar
    assert "demonstrativo: não se aplica (0 recibos legados)" in relatorio
    assert "PENDÊNCIA DO CORTE" not in relatorio and not rel.corte
    assert [contar(owner_engine, p) for p in PONTO] == [0] * 5


def test_ponto_referencia_usa_horarios_padrao(
    owner_engine: Engine, ponto: tuple[uuid.UUID, date]
) -> None:
    tenant, mes = ponto
    rel = rodar(owner_engine, tenant, copia_ponto(mes), True)
    assert not rel.pendencias, rel.pendencias
    with owner_engine.connect() as conn:
        horas = conn.execute(
            text(
                "SELECT to_char(entrada, 'HH24:MI'), to_char(almoco_saida, 'HH24:MI'),"
                " to_char(almoco_volta, 'HH24:MI'), to_char(saida, 'HH24:MI')"
                " FROM ponto_jornadas_referencia"
            )
        ).one()
    assert tuple(horas) == REFERENCIA_PADRAO == ("08:00", "12:00", "13:00", "18:00")


# --- conta histórica inativa (spec 021d, item 3) ---

HISTORICA = ["--codigo", "thiago", "--nome", "Suporte Metas (legado)"]


def test_conta_historica_idempotente_e_casada_pelo_importador(
    owner_engine: Engine, ponto: tuple[uuid.UUID, date], capsys: pytest.CaptureFixture[str]
) -> None:
    tenant, mes = ponto
    args = ["metas-conta-historica", "--tenant", str(tenant), *HISTORICA]
    assert cli.main(args) == 0 and cli.main(args) == 0
    assert "@" not in capsys.readouterr().out
    with owner_engine.connect() as conn:
        [conta] = conn.execute(
            text(
                "SELECT u.id, u.email, u.papel::text AS papel, u.ativo, u.senha_hash, u.sistema,"
                " m.codigo_comercial, m.comercial_ativo, m.editor_metas_ponto FROM usuarios u"
                " JOIN metas_usuarios m ON m.usuario_id = u.id"
                " WHERE u.email LIKE '%@legado.invalid'"
            )
        ).all()
    assert tuple(conta)[1:] == (
        "thiago@legado.invalid",
        "comercial",
        False,
        None,
        False,
        "thiago",
        False,
        False,
    )
    # o perfil legado thiago (ator do ajuste) casa pela conta histórica, nunca pelo operador
    rel = rodar(owner_engine, tenant, troca(copia_ponto(mes), f"chefe{t}", f"thiago{t}"), True)
    assert not rel.pendencias, rel.pendencias
    with owner_engine.connect() as conn:
        ator = conn.execute(text("SELECT ator_id FROM ponto_eventos WHERE id = 1002")).scalar()
    assert ator == conta.id

    outro = criar_inquilino(owner_engine, "Outra")
    assert cli.main(["metas-conta-historica", "--tenant", str(outro), *HISTORICA]) == 1
    assert (
        cli.main(
            ["metas-conta-historica", "--tenant", str(tenant), "--codigo", "ana", "--nome", "X"]
        )
        == 1
    )  # código já de outra pessoa
    assert (
        cli.main(
            ["metas-conta-historica", "--tenant", str(tenant), "--codigo", "Thiago!", "--nome", "X"]
        )
        == 1
    )


def test_conta_historica_nao_loga_nem_recebe_convite(owner_engine: Engine, base: uuid.UUID) -> None:
    assert cli.main(["metas-conta-historica", "--tenant", str(base), *HISTORICA]) == 0
    criar_usuario(owner_engine, base, "gestora@exemplo.test", "gestor")
    with owner_engine.connect() as conn:
        conta = conn.execute(
            text("SELECT id FROM usuarios WHERE email = 'thiago@legado.invalid'")
        ).scalar_one()
    anonimo = novo_cliente()
    r = anonimo.post("/auth/login", json={"email": "thiago@legado.invalid", "senha": SENHA})
    assert r.status_code == 401, r.text
    # sem DOMINIO_EMAIL_INTERNO (como no CI) e por gestor: o backend recusa com 422
    gestora = logar(novo_cliente(), "gestora@exemplo.test")
    tentativas = [
        gestora.patch(f"/usuarios/{conta}", json={"ativo": True}),
        gestora.patch(f"/usuarios/{conta}", json={"papel": "gestor"}),
        gestora.post(f"/usuarios/{conta}/convite"),
        gestora.post(f"/usuarios/{conta}/redefinir-acesso"),
        gestora.post(
            "/usuarios/convites",
            json={"email": "thiago@legado.invalid", "nome": "Suporte", "papel": "comercial"},
        ),
        gestora.post(
            "/usuarios/convites",
            json={"email": "outro@LEGADO.invalid", "nome": "Outro", "papel": "gestor"},
        ),
        gestora.post(
            "/usuarios/convites-corretor",
            json={"email": "c@legado.invalid", "nome": "C", "corretor_id": str(uuid.uuid4())},
        ),
        gestora.post(f"/usuarios/{conta}/2fa/resetar", json={"senha": SENHA, "codigo_totp": "1"}),
        *(
            gestora.post(
                "/usuarios/convites", json={"email": email, "nome": "V", "papel": "comercial"}
            )
            # ponto final, maiúsculas, espaços e largura total (NFKC) caem na mesma reserva
            for email in (
                "x@legado.invalid.",
                " X@Legado.Invalid ",
                "x@\uff4c\uff45\uff47\uff41\uff44\uff4f.invalid",
            )
        ),
    ]
    for r in tentativas:
        assert r.status_code == 422, r.text
        assert r.json()["detail"] == {"codigo": "conta_historica"}
    with owner_engine.connect() as conn:
        assert conn.execute(
            text("SELECT ativo, papel::text, senha_hash FROM usuarios WHERE id = :u"), {"u": conta}
        ).one() == (False, "comercial", None)
        assert (
            conn.execute(
                text("SELECT count(*) FROM usuarios WHERE email LIKE '%legado.invalid'")
            ).scalar_one()
            == 1
        )
        assert (
            conn.execute(
                text("SELECT count(*) FROM sessoes WHERE usuario_id = :u"), {"u": conta}
            ).scalar_one()
            == 0
        )


def test_horarios_referencia() -> None:
    assert horarios_referencia("08:00,12:00,13:00,17:00") == REF
    assert horarios_referencia("08:00,,,17:00") == ("08:00", None, None, "17:00")
    for ruim in ("08:00,12:00,,17:00", "17:00,,,08:00", "08:00,17:00", "8h,,,17:00"):
        with pytest.raises(ValueError):
            horarios_referencia(ruim)


SNAP = json.dumps({"weekly_balance": 0, "worked_seconds": 0})
SEM_TOTAL = "recibo sem total trabalhado/saldo semanal reconhecível em recibos"


@pytest.mark.parametrize(
    ("de", "para", "pendencia"),
    [
        (f"f{t}point", f"\\N{t}point", "campo obrigatório nulo em jornadas"),
        (f"f{t}point", f"x{t}point", "booleano inválido em jornadas"),
        (f"{t}2{t}\\N", f"{t}dois{t}\\N", "presence_records.version não é inteiro em jornadas"),
        ('{"version": 2}', '{"version": 2', "presence_events.after_record não é JSON em eventos"),
        ('{"version": 2}', '{"version": "2"}', "after_record sem version em eventos"),
        (
            f"{t}1{t}{SNAP}",
            f"{t}um{t}{SNAP}",
            "presence_month_receipts.revision não é inteiro em recibos",
        ),
        (SNAP, "{x", "presence_month_receipts.snapshot não é JSON em recibos"),
        ('"weekly_balance": 0, ', "", SEM_TOTAL),
        ('"worked_seconds": 0', '"worked_seconds": "0"', SEM_TOTAL),
        ('"weekly_balance": 0', '"weekly_balance": true', SEM_TOTAL),
        ('"weekly_balance": 0', '"weekly_balance": 1.5', SEM_TOTAL),
    ],
)
def test_ponto_valor_malformado_vira_pendencia(
    owner_engine: Engine, ponto: tuple[uuid.UUID, date], de: str, para: str, pendencia: str
) -> None:
    tenant, mes = ponto
    rel = rodar(owner_engine, tenant, troca(copia_ponto(mes, SNAP), de, para), True, REF)
    assert pendencia in rel.pendencias, rel.pendencias
    assert not para or para not in formatar(rel)  # o relatório não repete o valor do dump
    assert [contar(owner_engine, p) for p in PONTO] == [0] * 5


def test_conta_historica_fora_de_todo_acesso(
    owner_engine: Engine, base: uuid.UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mesmo com uma senha gravada por fora, a conta inativa não loga, não chega ao TOTP, não
    aceita convite e não tem a senha redefinida."""
    assert cli.main(["metas-conta-historica", "--tenant", str(base), *HISTORICA]) == 0
    from app.auth.seguranca import gerar_hash_senha, hash_token

    with owner_engine.begin() as conn:
        conta = conn.execute(
            text(
                "UPDATE usuarios SET senha_hash = :h WHERE email = 'thiago@legado.invalid'"
                " RETURNING id"
            ),
            {"h": gerar_hash_senha(SENHA)},
        ).scalar_one()
        conn.execute(
            text("INSERT INTO convites (token_hash, tenant_id, usuario_id) VALUES (:h, :t, :u)"),
            {"h": hash_token("token-ficticio-historico"), "t": base, "u": conta},
        )
    c = novo_cliente()
    r = c.post("/auth/login", json={"email": "thiago@legado.invalid", "senha": SENHA})
    assert r.status_code == 401, r.text
    r = c.post("/auth/2fa/verificar", json={"tipo": "totp", "codigo": "123456"})
    assert r.status_code == 401, r.text
    corpo = {"token": "token-ficticio-historico"}
    assert c.post("/auth/convites/preview", json=corpo).status_code == 404
    r = c.post("/auth/convites/aceitar", json={**corpo, "senha": "outra-senha-ficticia"})
    assert r.status_code == 404, r.text
    monkeypatch.setattr("getpass.getpass", lambda *_: "nova-senha-ficticia")
    assert cli.main(["redefinir-senha", "--email", "thiago@legado.invalid"]) == 1
    with owner_engine.connect() as conn:
        linha = conn.execute(
            text(
                "SELECT ativo, (SELECT count(*) FROM sessoes s WHERE s.usuario_id = u.id)"
                " FROM usuarios u WHERE u.id = :u"
            ),
            {"u": conta},
        ).one()
    assert tuple(linha) == (False, 0)


def test_conta_historica_repetida_concorrente_e_sem_acesso_comercial(
    owner_engine: Engine,
    base: uuid.UUID,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from sqlalchemy.exc import IntegrityError
    from sqlalchemy.orm import Session

    args = ["metas-conta-historica", "--tenant", str(base), *HISTORICA]
    assert cli.main(args) == 0
    outro_nome = ["metas-conta-historica", "--tenant", str(base), "--codigo", "thiago"]
    assert cli.main([*outro_nome, "--nome", "Outro nome"]) == 0
    assert "já existia, nome mantido" in capsys.readouterr().out

    class Unica(Exception):
        sqlstate = "23505"

    executar = Session.execute

    def corrida(self: Session, sql: Any, *a: Any, **k: Any) -> Any:
        if "metas_vincular_usuario" in str(sql):
            raise IntegrityError(str(sql), {}, Unica())
        return executar(self, sql, *a, **k)

    with monkeypatch.context() as m:
        m.setattr(Session, "execute", corrida)
        assert cli.main(args) == 1
    assert "conflito com outra execução simultânea" in capsys.readouterr().err

    for flag in (["--comercial", "on"], ["--editor", "on"]):
        email = ["--email", "thiago@legado.invalid"]
        assert cli.main(["metas-vincular-usuario", *email, *flag]) == 1
    assert "não recebe acesso comercial nem de editor" in capsys.readouterr().err
    with owner_engine.connect() as conn:
        linha = conn.execute(
            text(
                "SELECT u.nome, m.comercial_ativo, m.editor_metas_ponto FROM usuarios u"
                " JOIN metas_usuarios m ON m.usuario_id = u.id"
                " WHERE u.email = 'thiago@legado.invalid'"
            )
        ).one()
    assert tuple(linha) == ("Suporte Metas (legado)", False, False)
