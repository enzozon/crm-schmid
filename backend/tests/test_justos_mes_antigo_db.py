# ruff: noqa: F811, E402
"""Defeito do portal em mês já fechado (spec 046, regra 15, #490): portal falso, só dados fictícios,
PostgreSQL com RLS."""

import os
from datetime import date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import Engine

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from app.justos import coleta
from app.justos.apolices import SEGREDO
from app.justos.coletor import FUSO, extrato, meses_ate
from app.robos import avisos
from tests.test_justos_apolices_db import cancelamentos
from tests.test_justos_automatica_db import publicar, realizado
from tests.test_justos_coleta_db import configurar, outro_dia, portal, posicoes  # noqa: F401
from tests.test_justos_coletor import bruto, linha, pagas
from tests.test_justos_db import ABERTA, ANTERIOR, FECHADA, oficializar, sql
from tests.test_metas_c1 import Time, time_a, time_b  # noqa: F401

ANTIGA = (FECHADA - timedelta(1)).replace(day=1)
VELHA = linha("velha", "100.00", str(FECHADA), (1, 10), "7.00")
MENSAL = linha("mensal", "30.00", str(FECHADA), None, "3.00")
DE_AGORA = [
    linha("anual", "20.00", str(ABERTA), (1, 2), None),
    linha("mensal", "30.00", str(ABERTA), None, None),
    linha("mensal-de-agora", "40.00", str(ABERTA), None, None),
]
BOA = {FECHADA: [VELHA, MENSAL], ABERTA: DE_AGORA}
# a linha repetida tomou o lugar da "velha", e entrou uma anual nova no mês aberto
RUIM = {
    FECHADA: [MENSAL, MENSAL],
    ABERTA: [*DE_AGORA, linha("outra", "50", str(ABERTA), (1, 3), None)],
}


def coletar(
    engine: Engine, time: Time, portal: Any, por_mes: dict[date, list[dict[str, Any]]],
    lista: Any = "vigentes",
) -> bool:  # fmt: skip
    outro_dia(engine)
    # o relógio do WSL recua ~1 s: envelhece junto o que é comparado com a coleta nova
    sql(engine, "UPDATE justos_renda_importacoes SET gerado_em=gerado_em-interval '2 days'")
    sql(engine, "UPDATE justos_apolices SET vista_em=vista_em-interval '2 days'")
    portal(
        [
            extrato(m, bruto(f"{m:%Y-%m}", por_mes.get(m, []), provisorio=m == ABERTA))
            for m in meses_ate(datetime.now(FUSO).date())
        ],
        lista,
    )
    return coleta.rodar(engine, time.tenant)


def vigente(engine: Engine, time: Time) -> Any:
    return next(p for p in posicoes(engine, time.tenant) if p.ativa)


def fechados(posicao: Any) -> Any:
    return [
        [x for x in posicao.payload[lista] if x[campo] < str(ANTERIOR)]
        for lista, campo in (("months", "month"), ("days", "date"))
    ]


def preparar(engine: Engine, time: Time, portal: Any) -> Any:
    configurar(time)
    assert coletar(engine, time, portal, BOA) is True
    p = vigente(engine, time)
    publicar(time, p)
    oficializar(engine, time, p.id, FECHADA)
    assert (realizado(time, mes=FECHADA), realizado(time)) == (103000, 8000)
    return p


def test_mes_fechado_com_defeito_mantem_os_numeros_e_o_atual_avanca(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    antes = preparar(owner_engine, time_a, portal)
    emitidas = cancelamentos(time_a, ano=FECHADA.year)["meses"][0]
    detalhe = "SELECT * FROM justos_corretoras WHERE competencia=:m ORDER BY documento"
    corretoras = sql(owner_engine, detalhe, m=FECHADA)
    for _ in range(2):  # repetir não muda nada
        assert coletar(owner_engine, time_a, portal, RUIM) is True
        assert (realizado(time_a, mes=FECHADA), realizado(time_a)) == (103000, 23000)
        assert fechados(vigente(owner_engine, time_a)) == fechados(antes) != [[], []]
        assert cancelamentos(time_a, ano=FECHADA.year)["meses"][0] == emitidas
        assert sql(owner_engine, detalhe, m=FECHADA) == corretoras != []
    estado = time_a.cliente("editor").get("/justos/coleta").json()
    assert estado["falha"] is None and estado["pendencias"]["meses_com_defeito"] == 1
    motivo = f"O portal entregou uma linha repetida em {FECHADA:%Y-%m}."
    assert estado["meses_com_defeito"] == [{"competencia": str(FECHADA), "motivo": motivo}]
    assert portal.avisos[0] == ("justos_mes_antigo", f"{FECHADA:%m/%Y}: {motivo}")
    # o portal corrigiu: a pendência some e os números são os mesmos
    assert coletar(owner_engine, time_a, portal, RUIM | {FECHADA: BOA[FECHADA]}) is True
    estado = time_a.cliente("editor").get("/justos/coleta").json()
    assert (estado["meses_com_defeito"], estado["pendencias"]["meses_com_defeito"]) == ([], 0)
    assert fechados(vigente(owner_engine, time_a)) == fechados(antes)
    assert realizado(time_a) == 23000
    assert sql(owner_engine, "SELECT 1 FROM justos_apolices_movimentos") == []


def test_dois_meses_fechados_ficam_com_premio_e_corretora_de_antes(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    a, b = "11111111000191", "22222222000172"  # fictícios
    boa = {
        ANTIGA: [
            linha("p", "100.00", str(ANTIGA), (1, 10), "7.00", a),
            linha("q", "15.00", str(ANTIGA), (1, 2), "2.00", b),
        ],
        FECHADA: [
            linha("r", "40.00", str(FECHADA), (1, 5), "4.00", b),
            linha("s", "30.00", str(FECHADA), None, "3.00", a),
        ],
        ABERTA: DE_AGORA,
    }
    configurar(time_a)
    assert coletar(owner_engine, time_a, portal, boa) is True
    p = vigente(owner_engine, time_a)
    publicar(time_a, p)
    for mes in (ANTIGA, FECHADA):
        oficializar(owner_engine, time_a, p.id, mes)

    def conferir(aberto: int) -> None:
        assert [realizado(time_a, mes=m) for m in (ANTIGA, FECHADA, ABERTA)] == [
            103000,  # 100 x 10 e 15 x 2
            23000,  # 40 x 5 e 30
            aberto,
        ]
        posicao = vigente(owner_engine, time_a).payload
        assert [
            (m["premium_cents"], m["documents"], m["movement_cents"], m["commission_panel_cents"])
            for m in posicao["months"]
            if m["month"] in (str(ANTIGA), str(FECHADA))
        ] == [(103000, 2, 11500, 900), (23000, 2, 7000, 700)]
        assert [
            (d["date"], d["premium_cents"]) for d in posicao["days"] if d["date"] < str(ANTERIOR)
        ] == [(str(ANTIGA), 103000), (str(FECHADA), 23000)]
        assert [
            tuple(r)
            for r in sql(
                owner_engine,
                "SELECT competencia,documento,premio_centavos,quantidade,comissao_centavos"
                " FROM justos_corretoras WHERE competencia<:m ORDER BY 1,2",
                m=ANTERIOR,
            )
        ] == [
            (ANTIGA, a, 100000, 1, 700),
            (ANTIGA, b, 3000, 1, 200),
            (FECHADA, a, 3000, 1, 300),
            (FECHADA, b, 20000, 1, 400),
        ]

    conferir(11000)  # 20 x 2, 30 e 40
    ruim = {
        # lido inteiro, mas com outro prêmio e outra corretora
        ANTIGA: [
            linha("p", "250.00", str(ANTIGA), (1, 10), "9.00", b),
            linha("q", "15.00", str(ANTIGA), (1, 2), "2.00", b),
        ],
        FECHADA: [boa[FECHADA][1]] * 2,  # ilegível
        ABERTA: RUIM[ABERTA],
    }
    for _ in range(2):
        assert coletar(owner_engine, time_a, portal, ruim) is True
        conferir(26000)  # mais 50 x 3


def test_registros_do_mes_fechado_ficam_e_o_cancelamento_comprovado_desconta(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    preparar(owner_engine, time_a, portal)

    def guardados() -> Any:
        """O que sustenta o mês fechado, sem o relógio que o teste envelhece."""
        return sql(
            owner_engine,
            "SELECT to_jsonb(a)-'vista_em' AS a FROM justos_apolices a WHERE emissao<:m"
            " ORDER BY codigo",
            m=ABERTA,
        )

    def do_ano(mes: date) -> tuple[int, int]:
        [m] = [
            m for m in cancelamentos(time_a, ano=mes.year)["meses"] if m["competencia"] == str(mes)
        ]
        return m["emitida_centavos"], m["cancelada_centavos"]

    antes = guardados()
    assert len(antes) == 2 and do_ano(FECHADA) == (103000, 0)
    ilegivel = [linha("x", "10.00", str(ANTIGA), (3, 10))] * 2
    mudou = {
        ANTIGA: ilegivel,
        FECHADA: [
            linha("velha", "200.00", str(FECHADA), (1, 10)),
            linha("mensal", "40.00", str(FECHADA)),
            linha("tardia", "70.00", str(FECHADA), (1, 1)),
        ],
        ABERTA: DE_AGORA,
    }
    assert coletar(owner_engine, time_a, portal, mudou) is True
    assert (guardados(), do_ano(FECHADA)) == (antes, (103000, 0))
    assert (realizado(time_a, mes=FECHADA), realizado(time_a)) == (103000, 8000)
    # a velha foi cancelada depois de 3 das 10 parcelas, e a mensal, devolvida
    cancelou = mudou | {
        FECHADA: [
            *pagas("velha", "100.00", str(FECHADA), 3),
            linha("mensal", "40.00", str(FECHADA)),
        ],
        ABERTA: [
            DE_AGORA[0],
            linha("mensal", "-40.00", str(ABERTA), None, None),
            DE_AGORA[2],
        ],
    }
    lista = {"velha": "cancelada", "anual": "vigente"}
    for _ in range(2):  # repetir a coleta não desconta de novo
        assert coletar(owner_engine, time_a, portal, cancelou, lista) is True
        assert (guardados(), do_ano(FECHADA)) == (antes, (103000, 0))
        assert do_ano(ABERTA) == (8000, 73000)  # 7 x 100 e os 30 que a mensal contou
        assert (realizado(time_a, mes=FECHADA), realizado(time_a)) == (103000, 8000 - 73000)


def test_desconto_com_mes_ilegivel_ja_nasce_pela_regra_do_valor_pago(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    """Apólice guardada antes da 0101. Sem a `diferenca_regra`, a virada do mês tomaria o desconto
    por um da regra antiga, e um estorno posterior ficaria sem descontar."""
    preparar(owner_engine, time_a, portal)
    sql(owner_engine, "UPDATE justos_apolices SET diferenca_regra=NULL")
    cancelou = {
        ANTIGA: [linha("x", "10.00", str(ANTIGA), (3, 10))] * 2,  # ilegível
        FECHADA: [*pagas("velha", "100.00", str(FECHADA), 3), MENSAL],
        ABERTA: DE_AGORA,
    }
    lista = {"velha": "cancelada", "anual": "vigente"}
    assert coletar(owner_engine, time_a, portal, cancelou, lista) is True
    [movida] = sql(
        owner_engine,
        "SELECT a.diferenca_regra,m.centavos FROM justos_apolices a"
        " JOIN justos_apolices_movimentos m USING (tenant_id,codigo)",
    )
    assert tuple(movida) == (0, 70000)


def test_linha_da_apolice_em_mes_ilegivel_anterior_a_emissao_nao_comprova(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    """A parcela 2 está em ANTIGA, que é ilegível e anterior à emissão: o valor pode estar errado,
    e nada desconta até o portal corrigir."""
    preparar(owner_engine, time_a, portal)
    lista = {"velha": "cancelada", "anual": "vigente"}
    primeira, _, terceira = pagas("velha", "100.00", str(FECHADA), 3)
    segunda = linha("velha", "100.00", str(ANTIGA), (2, 3))
    outra = linha("x", "10.00", str(ANTIGA), (3, 10))
    por_mes = {FECHADA: [primeira, terceira, MENSAL], ABERTA: DE_AGORA}
    movimentos = "SELECT centavos FROM justos_apolices_movimentos"
    for _ in range(2):
        ruim = por_mes | {ANTIGA: [segunda, outra, outra]}
        assert coletar(owner_engine, time_a, portal, ruim, lista) is True
        assert sql(owner_engine, movimentos) == []
        assert realizado(time_a) == 8000
    corrigido = por_mes | {ANTIGA: [segunda, outra]}
    assert coletar(owner_engine, time_a, portal, corrigido, lista) is True
    assert [tuple(r) for r in sql(owner_engine, movimentos)] == [(70000,)]
    assert realizado(time_a) == 8000 - 70000


def test_total_fora_do_limite_no_mes_fechado_nao_impede_o_atual(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    preparar(owner_engine, time_a, portal)
    guardados = "SELECT codigo,emitido_centavos FROM justos_apolices WHERE emissao<:m ORDER BY 1"
    antes = sql(owner_engine, guardados, m=ABERTA)

    def absurda(mes: date) -> dict[str, Any]:
        return linha("velha", "99999999.00", str(mes), (1, 12), None if mes == ABERTA else "1.00")

    ruim = {FECHADA: [absurda(FECHADA), MENSAL], ABERTA: RUIM[ABERTA]}
    assert coletar(owner_engine, time_a, portal, ruim) is True
    assert (realizado(time_a, mes=FECHADA), realizado(time_a)) == (103000, 23000)
    assert sql(owner_engine, guardados, m=ABERTA) == antes
    estado = time_a.cliente("editor").get("/justos/coleta").json()
    assert estado["meses_com_defeito"] == [
        {"competencia": str(FECHADA), "motivo": "Um valor passou do limite aceito pelo CRM."}
    ]
    ruim = {FECHADA: [MENSAL], ABERTA: [*DE_AGORA, absurda(ABERTA)]}
    assert coletar(owner_engine, time_a, portal, ruim) is False
    assert realizado(time_a) == 23000


def test_defeito_antigo_avisa_uma_vez(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    preparar(owner_engine, time_a, portal)
    enviados: list[str] = []
    monkeypatch.setattr(coleta, "avisar", avisos.avisar)
    monkeypatch.setattr(avisos, "configuracao", lambda: ("token-ficticio", "1"))

    def enviar(texto: str, _cliente: Any = None) -> bool:
        enviados.append(texto)
        return True

    monkeypatch.setattr(avisos, "enviar", enviar)
    for _ in range(2):
        assert coletar(owner_engine, time_a, portal, RUIM) is True
        sql(owner_engine, "UPDATE robo_avisos SET enviado_em=enviado_em-interval '2 days'")
    [texto] = enviados
    assert f"{FECHADA:%m/%Y}" in texto and "linha repetida" in texto
    assert "mensal" not in texto and "velha" not in texto


def test_defeito_no_mes_aberto_ou_sem_numeros_guardados_recusa(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    configurar(time_a)
    assert coletar(owner_engine, time_a, portal, RUIM | {ABERTA: []}) is False  # nada a manter
    assert posicoes(owner_engine, time_a.tenant) == []
    antes = preparar(owner_engine, time_a, portal)
    assert coletar(owner_engine, time_a, portal, BOA | {ABERTA: [DE_AGORA[1]] * 2}) is False
    assert vigente(owner_engine, time_a).id == antes.id
    assert realizado(time_a) == 8000


def test_sem_o_segredo_nao_adivinha_a_mensal(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    antes = preparar(owner_engine, time_a, portal)
    monkeypatch.delenv(SEGREDO)
    assert coletar(owner_engine, time_a, portal, RUIM) is False
    assert vigente(owner_engine, time_a).id == antes.id


def test_segredo_sem_correspondencia_deixa_so_a_mensal_a_conferir(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    preparar(owner_engine, time_a, portal)
    monkeypatch.setenv(SEGREDO, "outro-segredo-ficticio-" * 2)
    assert coletar(owner_engine, time_a, portal, RUIM) is True
    # as anuais do mês aberto entram: 20 x 2 e 50 x 3
    assert (realizado(time_a, mes=FECHADA), realizado(time_a)) == (103000, 19000)
    estado = time_a.cliente("editor").get("/justos/coleta").json()
    assert estado["pendencias"]["mensais_a_conferir"] == 2
    assert "mudou" in estado["apolices_falha"]


def test_numeros_mantidos_sao_do_proprio_tenant(
    time_a: Time, time_b: Time, owner_engine: Engine, portal: Any
) -> None:
    preparar(owner_engine, time_a, portal)
    configurar(time_b)
    # B não tem números guardados: não pode pegar os de A
    assert coletar(owner_engine, time_b, portal, RUIM | {ABERTA: []}) is False
    assert posicoes(owner_engine, time_b.tenant) == []


def test_estorno_anual_grava_e_nao_muda_as_metas(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    preparar(owner_engine, time_a, portal)
    estorno = linha("velha", "-100.00", str(FECHADA), (1, 10), None)
    assert coletar(owner_engine, time_a, portal, BOA | {ABERTA: [*DE_AGORA, estorno]}) is True
    assert (realizado(time_a, mes=FECHADA), realizado(time_a)) == (103000, 8000)
    assert portal.avisos == []
    estado = time_a.cliente("editor").get("/justos/coleta").json()
    assert estado["pendencias"]["anuais_com_estorno"] == 1


def sem_linha(engine: Engine) -> Any:
    return sql(engine, "SELECT anuais_sem_linha FROM justos_coleta_config")[0][0]


@pytest.mark.parametrize("caso", ["linha_errada", "estorno_perdido", "so_a_comissao"])
def test_mes_ilegivel_desde_a_emissao_nao_comprova_o_pago(
    time_a: Time, owner_engine: Engine, portal: Any, caso: str
) -> None:
    """Emitida em ANTIGA e cancelada com 2 de 10 parcelas pagas. O defeito está em FECHADA: se o
    prêmio dela não é confiável, pode faltar ali um estorno que ninguém vê, e nada desconta até o
    portal corrigir. Defeito só na comissão não mexe no prêmio, e desconta."""

    def ler(situacao: str, de_fechada: list[dict[str, Any]], **resumo: str) -> tuple[Any, int]:
        por_mes = {ANTIGA: inteira if situacao == "ativa" else pagas("velha", "100.00", dia, 2)}
        por_mes[FECHADA] = de_fechada
        outro_dia(owner_engine)
        sql(
            owner_engine,
            "UPDATE justos_renda_importacoes SET gerado_em=gerado_em-interval '2 days'",
        )
        sql(owner_engine, "UPDATE justos_apolices SET vista_em=vista_em-interval '2 days'")
        lidos = []
        for m in meses_ate(datetime.now(FUSO).date()):
            muda = {"provisorio": m == ABERTA} | (resumo if m == FECHADA else {})
            lidos.append(extrato(m, bruto(f"{m:%Y-%m}", por_mes.get(m, []), **muda)))
        portal(lidos, {"velha": situacao, "fora": "ativa"})
        assert coleta.rodar(owner_engine, time_a.tenant) is True
        [(movido,)] = sql(
            owner_engine,
            "SELECT coalesce(sum(centavos),0)::bigint FROM justos_apolices_movimentos",
        )
        return sem_linha(owner_engine), movido

    dia = str(ANTIGA)
    inteira = [linha("velha", "100.00", dia, (1, 10))]
    outra = linha("outra", "50.00", str(FECHADA), (1, 1))
    fora = linha("fora", "10.00", str(FECHADA), (3, 10))
    estorno = linha("velha", "-40.00", str(FECHADA), (2, 2))
    configurar(time_a)
    assert ler("ativa", [outra, fora]) == (0, 0)
    if caso == "so_a_comissao":
        # a linha que falta na lista é contada: o extrato do mês foi lido
        assert ler("cancelada", [outra], comissao="999.00") == (1, 80000)
        assert ler("cancelada", [outra]) == (1, 80000)
        return
    ruim = [outra, estorno] if caso == "linha_errada" else [outra]
    for _ in range(2):  # nem desconta, nem conta como sem linha a que está no mês ilegível
        assert ler("cancelada", ruim, premio="999.00") == (0, 0)
    assert ler("cancelada", [outra, fora, estorno]) == (0, 84000)
