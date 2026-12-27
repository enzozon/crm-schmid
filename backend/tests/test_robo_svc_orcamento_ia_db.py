"""Spec 057, migração 0115, chamada de fato como crm_robo: teto mensal da IA (robo_svc_ia_*) e
histórico das rodadas (robo_svc_registrar_rodada).

Só dados fictícios. A referência é o caminho atual (app.ia.orcamento, como crm_owner).
"""

import json
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.ia import extracao, orcamento
from app.robos import gasto_ia, historico
from tests.test_cadastro_db import _alembic
from tests.test_producao_db import Pessoa
from tests.test_producao_db import equipe as equipe
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites
from tests.test_robo_excelsior import _owner, execucao
from tests.test_robo_excelsior import disparado as disparado
from tests.test_robo_excelsior import par as par
from tests.test_robo_finalizar import vencer_lease
from tests.test_robo_svc_preparo_db import _antigas, chamar, recusa, reivindicar
from tests.test_robo_svc_preparo_db import do_t2 as do_t2

RESERVAR = "SELECT robo_svc_ia_reservar(:x, :d, :u, :v)"
ACERTAR = "SELECT robo_svc_ia_acertar(:x, :d, :r, :real)"
UM = Decimal(1)


def reservar(
    engine: Engine, execucao_id: Any, dono: Any, valor: Any = UM, uso: str | None = "extracao"
) -> uuid.UUID | None:
    linhas = chamar(engine, RESERVAR, x=execucao_id, d=dono, u=uso, v=valor)
    reserva: uuid.UUID | None = linhas[0][0]
    return reserva


def saldos(owner_engine: Engine) -> list[tuple[Any, ...]]:
    sql = (
        "SELECT tenant_id, uso, mes, teto, reservado, liquidado FROM orcamento_ia"
        " ORDER BY tenant_id, uso"
    )
    return [tuple(r) for r in _owner(owner_engine, sql)]


def gasto(owner_engine: Engine) -> tuple[Any, ...]:
    ((*_, reservado, liquidado),) = saldos(owner_engine)
    return reservado, liquidado


def ocupar(owner_engine: Engine, tenant_id: uuid.UUID, reservado: str, teto: str = "20") -> None:
    _owner(
        owner_engine,
        "INSERT INTO orcamento_ia (tenant_id, mes, uso, teto, reservado)"
        " VALUES (:t, date_trunc('month', now())::date, 'extracao', :teto, :r)",
        t=tenant_id,
        teto=teto,
        r=reservado,
    )


@pytest.mark.parametrize("uso", ["extracao", "diagnostico"])
@pytest.mark.parametrize("real", ["0.25", "0", "1", "2.5", None], ids=str)
def test_mesmo_resultado_nos_dois_caminhos(
    uso: orcamento.Uso,
    real: str | None,
    disparado: str,
    robo_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
) -> None:
    tenant_id = equipe["gestor"].tenant
    gasto_real = None if real is None else Decimal(real)
    with Session(owner_engine) as s, s.begin():
        mes = orcamento.reservar(s, tenant_id, UM, Decimal(20), uso)
        assert mes is not None
    aberto = saldos(owner_engine)
    with Session(owner_engine) as s, s.begin():  # sem o uso, quem chama conta a reserva toda
        orcamento.acertar(s, tenant_id, mes, UM, UM if gasto_real is None else gasto_real, uso)
    acertado = saldos(owner_engine)
    _owner(owner_engine, "DELETE FROM orcamento_ia")

    dono = uuid.uuid4()
    pega = reivindicar(robo_engine, dono)
    reserva = reservar(robo_engine, pega.id, dono, uso=uso)
    assert reserva is not None
    assert saldos(owner_engine) == aberto
    chamar(robo_engine, ACERTAR, x=pega.id, d=dono, r=reserva, real=gasto_real)
    assert saldos(owner_engine) == acertado


def test_teto_do_banco_e_o_do_codigo() -> None:
    assert gasto_ia.TETO == extracao.TETO_PADRAO == 20


def test_com_e_sem_saldo(
    disparado: str, robo_engine: Engine, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    ocupar(owner_engine, equipe["gestor"].tenant, "4", teto="5")  # o teto da linha é mantido
    dono = uuid.uuid4()
    id = reivindicar(robo_engine, dono).id
    assert reservar(robo_engine, id, dono, Decimal("1.000001")) is None
    assert gasto(owner_engine) == (4, 0)
    assert reservar(robo_engine, id, dono, UM) is not None  # até o teto, inclusive
    assert reservar(robo_engine, id, dono, Decimal("0.000001")) is None
    assert gasto(owner_engine) == (5, 0)
    # o outro uso tem o próprio teto
    assert reservar(robo_engine, id, dono, Decimal(20), "diagnostico") is not None
    assert reservar(robo_engine, id, dono, UM, "diagnostico") is None
    sem_saldo = _owner(owner_engine, "SELECT count(*) FROM robo_ia_reservas").scalar_one()
    assert sem_saldo == 2


def test_teto_da_linha_nova_vem_do_ultimo_mes(
    do_t2: str, robo_engine: Engine, owner_engine: Engine
) -> None:
    dono = uuid.uuid4()
    minha, de_t2 = reivindicar(robo_engine, dono), reivindicar(robo_engine, dono)
    for inquilino, uso, meses, teto in (
        (minha.tenant_id, "extracao", 3, 7),
        (minha.tenant_id, "extracao", 2, 50),  # mês pulado: vale o mais recente que houver
        (minha.tenant_id, "diagnostico", 1, 3),
        (de_t2.tenant_id, "diagnostico", 1, 9),
    ):
        _owner(
            owner_engine,
            "INSERT INTO orcamento_ia (tenant_id, mes, uso, teto, reservado) VALUES (:t,"
            " (date_trunc('month', now()) - make_interval(months => :m))::date, :u, :teto, :teto)",
            t=inquilino,
            m=meses,
            u=uso,
            teto=teto,
        )
    for pega in (minha, de_t2):
        for uso in ("extracao", "diagnostico"):
            assert reservar(robo_engine, pega.id, dono, uso=uso) is not None
    do_mes = _owner(
        owner_engine,
        "SELECT tenant_id, uso, teto, reservado FROM orcamento_ia"
        " WHERE mes = date_trunc('month', now())::date",
    ).all()
    assert {tuple(r) for r in do_mes} == {
        (minha.tenant_id, "extracao", 50, 1),
        (minha.tenant_id, "diagnostico", 3, 1),
        (de_t2.tenant_id, "extracao", 20, 1),  # sem linha anterior
        (de_t2.tenant_id, "diagnostico", 9, 1),
    }


def test_acerto_so_devolve_o_reservado_e_uma_vez(
    disparado: str, robo_engine: Engine, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    ocupar(owner_engine, equipe["gestor"].tenant, "10")  # reservas de outras chamadas
    dono = uuid.uuid4()
    id = reivindicar(robo_engine, dono).id
    reserva = reservar(robo_engine, id, dono, Decimal(2))
    for ruim in ("-0.01", "NaN", "Infinity", "-Infinity"):
        codigo = recusa(robo_engine, ACERTAR, x=id, d=dono, r=reserva, real=Decimal(ruim))
        assert codigo == "parametro_invalido", ruim
    assert gasto(owner_engine) == (12, 0)
    chamar(robo_engine, ACERTAR, x=id, d=dono, r=reserva, real=Decimal(0))
    assert gasto(owner_engine) == (10, 0)
    for outra in (reserva, uuid.uuid4(), None):
        assert recusa(robo_engine, ACERTAR, x=id, d=dono, r=outra, real=Decimal(0)) == "sem_reserva"
    assert gasto(owner_engine) == (10, 0)


@pytest.mark.parametrize(
    "troca",
    [{"u": "outro"}, {"u": None}, {"v": None}]
    + [{"v": Decimal(v)} for v in ("-1", "NaN", "Infinity", "-Infinity")],
    ids=str,
)
def test_reserva_invalida(
    troca: dict[str, Any], disparado: str, robo_engine: Engine, owner_engine: Engine
) -> None:
    dono = uuid.uuid4()
    valores = {"x": reivindicar(robo_engine, dono).id, "d": dono, "u": "extracao", "v": UM}
    assert recusa(robo_engine, RESERVAR, **{**valores, **troca}) == "parametro_invalido"
    assert saldos(owner_engine) == []


@pytest.mark.parametrize("uso", ["extracao", "diagnostico"])
def test_exige_a_trava(uso: str, disparado: str, robo_engine: Engine, owner_engine: Engine) -> None:
    dono = uuid.uuid4()

    def recusadas(execucao_id: Any, quem: Any, reserva: Any = None) -> None:
        valores = {"x": execucao_id, "d": quem}
        assert recusa(robo_engine, RESERVAR, **valores, u=uso, v=UM) == "lease_perdida"
        assert recusa(robo_engine, ACERTAR, **valores, r=reserva, real=UM) == "lease_perdida"

    recusadas(execucao(owner_engine)["id"], dono)  # pendente
    recusadas(uuid.uuid4(), dono)
    recusadas(None, dono)
    id = reivindicar(robo_engine, dono).id
    reserva = reservar(robo_engine, id, dono, uso=uso)
    antes = saldos(owner_engine)
    recusadas(id, uuid.uuid4(), reserva)  # outro dono
    recusadas(id, None, reserva)
    vencer_lease(owner_engine)
    recusadas(id, dono, reserva)

    encerrar = (
        "UPDATE robo_execucoes SET situacao = 'revisao_manual', motivo = 'tela',"
        " trava_dono = NULL, trava_ate = NULL, concluido_em = now() - CAST(:ha AS interval)"
    )
    _owner(owner_engine, encerrar, ha="15 minutes 1 second")
    recusadas(id, dono, reserva)
    _owner(owner_engine, encerrar, ha="14 minutes")
    if uso == "extracao":  # só o diagnóstico acontece depois do fim
        recusadas(id, dono, reserva)
        assert saldos(owner_engine) == antes
    else:
        assert reservar(robo_engine, id, None, uso=uso) is not None
        chamar(robo_engine, ACERTAR, x=id, d=None, r=reserva, real=Decimal(0))
        assert gasto(owner_engine) == (1, 0)


def test_inquilino_sai_da_execucao(
    do_t2: str, robo_engine: Engine, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    dono = uuid.uuid4()
    minha, de_t2 = reivindicar(robo_engine, dono), reivindicar(robo_engine, dono)
    assert minha.tenant_id != de_t2.tenant_id
    reserva = reservar(robo_engine, minha.id, dono)
    assert [linha[0] for linha in saldos(owner_engine)] == [minha.tenant_id]
    # a reserva de uma execução não é acertada por outra, nem do mesmo dono
    codigo = recusa(robo_engine, ACERTAR, x=de_t2.id, d=dono, r=reserva, real=Decimal(0))
    assert codigo == "sem_reserva"
    assert gasto(owner_engine) == (1, 0)


@pytest.mark.parametrize("primeiro", ["novo", "atual"])
def test_duas_reservas_ao_mesmo_tempo_com_saldo_para_uma(
    primeiro: str,
    do_t2: str,
    robo_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
) -> None:
    """A segunda espera a primeira terminar, também quando ela vem do caminho atual."""
    dono = uuid.uuid4()
    pega = reivindicar(robo_engine, dono)
    outra = _owner(  # segunda execução do mesmo inquilino, já encerrada
        owner_engine,
        "INSERT INTO robo_execucoes (tenant_id, par_id, situacao, motivo, concluido_em)"
        " SELECT tenant_id, par_id, 'revisao_manual', 'tela', now() FROM robo_execucoes"
        " WHERE id = :x RETURNING id",
        x=pega.id,
    ).scalar_one()
    ocupar(owner_engine, pega.tenant_id, "0")
    _owner(owner_engine, "UPDATE orcamento_ia SET uso = 'diagnostico', reservado = 18.5")
    engine = robo_engine if primeiro == "novo" else owner_engine
    with ThreadPoolExecutor(1) as pool, Session(engine) as s:
        if primeiro == "novo":
            valores = {"x": pega.id, "d": dono, "u": "diagnostico", "v": UM}
            assert s.execute(text(RESERVAR), valores).scalar_one() is not None
        else:
            assert orcamento.reservar(s, pega.tenant_id, UM, Decimal(20), "diagnostico")
        segunda = pool.submit(reservar, robo_engine, outra, None, UM, "diagnostico")
        for _ in range(100):
            esperando = "SELECT count(*) FROM pg_locks WHERE NOT granted"
            if _owner(owner_engine, esperando).scalar_one():
                break
            s.execute(text("SELECT pg_sleep(0.05)"))
        else:
            pytest.fail("a segunda reserva não esperou a primeira")
        s.commit()
        assert segunda.result(timeout=10) is None
    assert gasto(owner_engine) == (Decimal("19.5"), 0)


def test_dois_acertos_ao_mesmo_tempo_devolvem_uma_vez(
    disparado: str, robo_engine: Engine, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    ocupar(owner_engine, equipe["gestor"].tenant, "10")
    dono = uuid.uuid4()
    id = reivindicar(robo_engine, dono).id
    valores = {"x": id, "d": dono, "r": reservar(robo_engine, id, dono), "real": Decimal(0)}

    def acertar(_: int) -> str:
        try:
            chamar(robo_engine, ACERTAR, **valores)
        except DBAPIError as erro:
            orig: Any = erro.orig
            return str(orig.diag.message_primary)
        return "ok"

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(acertar, range(2))) == ["ok", "sem_reserva"]
    assert gasto(owner_engine) == (10, 0)


def test_reserva_some_com_a_execucao_e_ninguem_mais_le(
    disparado: str, robo_engine: Engine, app_engine: Engine, owner_engine: Engine
) -> None:
    dono = uuid.uuid4()
    id = reivindicar(robo_engine, dono).id
    assert reservar(robo_engine, id, dono) is not None
    for engine in (robo_engine, app_engine):
        with pytest.raises(DBAPIError) as erro:
            chamar(engine, "SELECT id FROM robo_ia_reservas")
        assert getattr(erro.value.orig, "sqlstate", None) == "42501"
    _owner(owner_engine, "DELETE FROM robo_execucoes WHERE id = :x", x=id)  # como o expurgo
    assert _owner(owner_engine, "SELECT count(*) FROM robo_ia_reservas").scalar_one() == 0
    assert gasto(owner_engine) == (1, 0)


# --- histórico das rodadas ---

RODADA = (
    "SELECT robo, id FROM robo_svc_registrar_rodada(:id, :x, :d, :t, :robo, :ini, 'ok', :resumo,"
    " NULL, CAST(:detalhe AS jsonb), CAST(:prints AS text[]))"
)


@pytest.fixture
def rodadas(owner_engine: Engine) -> Iterator[None]:
    def limpar() -> None:
        for tabela in ("robo_rodadas", "robo_rodadas_resumo"):
            _owner(owner_engine, f"DELETE FROM {tabela}")

    limpar()
    yield
    limpar()


def valores(**troca: Any) -> dict[str, Any]:
    padrao: dict[str, Any] = {
        "id": uuid.uuid4(), "x": None, "d": None, "t": None, "robo": "excelsior",
        "ini": datetime.now(UTC), "resumo": "x", "detalhe": "{}", "prints": [],
    }  # fmt: skip
    return padrao | troca


def do_dono(
    owner_engine: Engine, robo: str, tenant_id: uuid.UUID | None, dias: int = 0
) -> uuid.UUID:
    """Rodada verdadeira, gravada pelo dono do banco e envelhecida em `dias`."""
    id = uuid.uuid4()
    _owner(
        owner_engine,
        "INSERT INTO robo_rodadas (id, tenant_id, robo, iniciada_em, terminada_em, resultado,"
        " resumo) VALUES (:id, :t, :r, now() - make_interval(days => :n, hours => 1),"
        " now() - make_interval(days => :n, hours => 1), 'ok', 'verdadeira')",
        id=id, t=tenant_id, r=robo, n=dias,
    )  # fmt: skip
    return id


def ids(owner_engine: Engine) -> set[uuid.UUID]:
    return set(_owner(owner_engine, "SELECT id FROM robo_rodadas").scalars())


def test_rodada_so_apaga_e_devolve_as_do_mesmo_robo_e_inquilino(
    disparado: str,
    rodadas: None,
    robo_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
) -> None:
    t1, t2 = equipe["gestor"].tenant, equipe["gestor_t2"].tenant
    alheias = {
        do_dono(owner_engine, "excelsior", t2),
        do_dono(owner_engine, "excelsior", t2, dias=40),
        do_dono(owner_engine, "suhai", t1, dias=40),
        do_dono(owner_engine, "backup", None, dias=40),
    }
    propria = do_dono(owner_engine, "excelsior", t1)
    dono = uuid.uuid4()
    pega = reivindicar(robo_engine, dono)
    meu = {"x": pega.id, "d": dono}
    for falso in (
        {"t": t2},  # rodada falsa de outro inquilino
        {"t": None},
        {"t": t1, "robo": "suhai"},  # de outro robô
        {"t": t1, "robo": "backup"},
        {"t": t1, "robo": "bradesco"},
        {"t": t1, "robo": None},
    ):
        assert recusa(robo_engine, RODADA, **valores(**meu, **falso)) == "parametro_invalido"
    assert ids(owner_engine) == alheias | {propria}
    podadas = [
        tuple(r) for _ in range(3) for r in chamar(robo_engine, RODADA, **valores(**meu, t=t1))
    ]
    assert podadas == [("excelsior", propria)]
    assert alheias < ids(owner_engine) and len(ids(owner_engine)) == len(alheias) + 3


@pytest.mark.parametrize("robo", ["backup", "bradesco", "excelsior", "nenhum", None])
def test_sem_execucao_so_o_canario(
    robo: str | None, rodadas: None, robo_engine: Engine, owner_engine: Engine
) -> None:
    assert recusa(robo_engine, RODADA, **valores(robo=robo)) == "parametro_invalido"
    assert ids(owner_engine) == set()


def test_canario_global_ou_do_inquilino_com_pedido_recente(
    rodadas: None, robo_engine: Engine, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    t1, t2 = equipe["gestor"].tenant, equipe["gestor_t2"].tenant
    extra = {"detalhe": '{"pedido_id": "falso"}', "prints": ["1.png"]}
    chamar(robo_engine, RODADA, **valores(robo="canario", **extra))
    gravada = _owner(owner_engine, "SELECT tenant_id, detalhe, prints FROM robo_rodadas").one()
    assert tuple(gravada) == (None, {}, [])
    pedido = valores(robo="canario", t=t1)
    assert recusa(robo_engine, RODADA, **pedido) == "parametro_invalido"
    _owner(
        owner_engine,
        "INSERT INTO robo_pedidos (tenant_id, robo, pedido_por)"
        " SELECT tenant_id, 'canario', id FROM usuarios WHERE tenant_id = :t LIMIT 1",
        t=t1,
    )
    assert recusa(robo_engine, RODADA, **pedido) == "parametro_invalido"  # ainda não rodou
    pego = chamar(robo_engine, "SELECT id FROM robo_svc_pedido_canario_pegar()")[0].id
    chamar(robo_engine, "SELECT robo_svc_pedido_canario_concluir(:p, true)", p=pego)
    chamar(robo_engine, RODADA, **pedido)
    assert recusa(robo_engine, RODADA, **valores(robo="canario", t=t2)) == "parametro_invalido"
    _owner(
        owner_engine,
        "UPDATE robo_pedidos SET criado_em = now() - interval '20 minutes',"
        " iniciado_em = now() - interval '17 minutes',"
        " concluido_em = now() - interval '16 minutes'",
    )
    assert recusa(robo_engine, RODADA, **valores(robo="canario", t=t1)) == "parametro_invalido"


def test_rodada_exige_execucao_recente_e_o_dono(
    disparado: str,
    rodadas: None,
    robo_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
) -> None:
    t1 = equipe["gestor"].tenant
    dono = uuid.uuid4()
    id = execucao(owner_engine)["id"]
    meu = {"x": id, "d": dono, "t": t1}
    assert recusa(robo_engine, RODADA, **valores(**meu)) == "lease_perdida"  # ainda na fila
    reivindicar(robo_engine, dono)
    for outro in ({"d": uuid.uuid4()}, {"d": None}, {"x": uuid.uuid4()}):
        assert recusa(robo_engine, RODADA, **valores(**meu | outro)) == "lease_perdida"
    # na nova tentativa o início é o da primeira: ele não decide
    _owner(owner_engine, "UPDATE robo_execucoes SET iniciado_em = now() - interval '2 days'")
    vencer_lease(owner_engine)
    chamar(robo_engine, RODADA, **valores(**meu))  # trava vencida há pouco
    _owner(owner_engine, "UPDATE robo_execucoes SET trava_ate = now() - interval '61 minutes'")
    assert recusa(robo_engine, RODADA, **valores(**meu)) == "lease_perdida"
    _owner(
        owner_engine,
        "UPDATE robo_execucoes SET situacao = 'revisao_manual', motivo = 'tela',"
        " trava_dono = NULL, trava_ate = NULL, concluido_em = now()",
    )
    chamar(robo_engine, RODADA, **valores(**meu))  # já concluída, sem dono
    _owner(owner_engine, "UPDATE robo_execucoes SET concluido_em = now() - interval '61 minutes'")
    assert recusa(robo_engine, RODADA, **valores(**meu)) == "lease_perdida"


def test_rodada_pedido_do_banco_e_tamanhos(
    disparado: str,
    rodadas: None,
    robo_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
) -> None:
    dono = uuid.uuid4()
    pega = reivindicar(robo_engine, dono)
    meu = {"x": pega.id, "d": dono, "t": equipe["gestor"].tenant}
    detalhe = json.dumps({"pares": 1, "pedido_id": str(uuid.uuid4())})
    velha = datetime(2020, 1, 1, tzinfo=UTC)
    chamar(robo_engine, RODADA, **valores(**meu, detalhe=detalhe, resumo="y" * 500, ini=velha))
    r = _owner(owner_engine, "SELECT * FROM robo_rodadas").one()
    assert r.detalhe == {"pares": 1, "pedido_id": str(pega.pedido_id)}
    assert r.resumo == "y" * 300 and r.terminada_em - r.iniciada_em == timedelta(hours=3)
    for ruim in ('{"a": "%s"}' % ("z" * 65536), "[]", "1"):
        recusada = recusa(robo_engine, RODADA, **valores(**meu, detalhe=ruim))
        assert recusada == "parametro_invalido"


def test_historico_no_crm_robo_recusa_backup_e_segue_no_dono(
    rodadas: None,
    robo_engine: Engine,
    owner_engine: Engine,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def gravar(engine: Engine, robo: str) -> uuid.UUID | None:
        return historico.registrar_rodada(engine, robo, datetime.now(UTC), "ok", "x", tenant=None)

    for robo in ("backup", "bradesco"):
        assert gravar(robo_engine, robo) is None
        assert f"histórico {robo}: rodada não registrada (parametro_invalido)" in caplog.text
        assert gravar(owner_engine, robo) in ids(owner_engine)
    assert gravar(robo_engine, "canario") in ids(owner_engine)


def test_desce_so_o_que_criou_e_sobe_de_novo(
    disparado: str, robo_engine: Engine, owner_engine: Engine
) -> None:
    propria = _alembic("downgrade", "0115")  # sem as migrações de cima
    assert propria.returncode == 0, propria.stderr  # o volta_ao_head repõe a cabeça
    dono = uuid.uuid4()
    assert reservar(robo_engine, reivindicar(robo_engine, dono).id, dono) is not None
    nomes = "SELECT p.proname, p.prosrc, p.proacl::text FROM pg_proc p"
    nomes += " WHERE p.proname LIKE 'robo\\_svc\\_%' ORDER BY 1"
    tabelas = "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
    antigas, todas = _antigas(owner_engine), _owner(owner_engine, nomes).all()
    com = set(_owner(owner_engine, tabelas).scalars())
    gasto_antes = saldos(owner_engine)
    try:
        desce = _alembic("downgrade", "0114")
        assert desce.returncode == 0, desce.stderr
        ficaram = {f.proname for f in _owner(owner_engine, nomes)}
        assert {f.proname for f in todas} - ficaram == {
            "robo_svc_ia_reservar",
            "robo_svc_ia_acertar",
            "robo_svc_registrar_rodada",
        }
        assert com - set(_owner(owner_engine, tabelas).scalars()) == {"robo_ia_reservas"}
        assert _antigas(owner_engine) == antigas
        assert saldos(owner_engine) == gasto_antes
    finally:
        sobe = _alembic("upgrade", "0115")
        assert sobe.returncode == 0, sobe.stderr
    assert _owner(owner_engine, nomes).all() == todas
    assert set(_owner(owner_engine, tabelas).scalars()) == com
    assert _antigas(owner_engine) == antigas
