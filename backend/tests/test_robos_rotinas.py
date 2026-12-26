"""GET /robos/rotinas (#575): última execução boa de cada rotina. Só dados fictícios."""

import uuid
from datetime import datetime
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from app.robos.rotinas import FUSO, _youse, atrasada
from tests.test_producao_db import Pessoa
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import interno


def _sql(engine: Engine, consulta: str, **params: Any) -> None:
    with engine.begin() as conn:
        conn.execute(text(consulta), params)


def _linhas(pessoa: Pessoa) -> dict[str, dict[str, Any]]:
    r = interno(pessoa).get("/robos/rotinas")
    assert r.status_code == 200, r.text
    return {x["id"]: x for x in r.json()}


def _coleta(engine: Engine, tenant: uuid.UUID, situacao: str, horas: float) -> None:
    _sql(
        engine,
        "INSERT INTO coletas_bradesco (tenant_id, situacao, concluido_em)"
        " VALUES (:t, :s, now() - make_interval(secs => :seg))",
        t=tenant,
        s=situacao,
        seg=horas * 3600,
    )


def _rodada(engine: Engine, resultado: str, horas: float) -> None:
    _sql(
        engine,
        "INSERT INTO robo_rodadas (robo, iniciada_em, terminada_em, resultado, resumo)"
        " VALUES ('backup', now() - make_interval(secs => :seg),"
        " now() - make_interval(secs => :seg), :r, 'ficticio')",
        r=resultado,
        seg=horas * 3600,
    )


def test_fim_de_semana_nao_atrasa_rotina_de_dia_util() -> None:
    sexta = datetime(2026, 12, 18, 14, tzinfo=FUSO)
    assert not atrasada(sexta, datetime(2026, 12, 19, 23, tzinfo=FUSO), True)
    assert not atrasada(sexta, datetime(2026, 12, 21, 9, tzinfo=FUSO), True)
    assert atrasada(sexta, datetime(2026, 12, 21, 17, tzinfo=FUSO), True)
    assert atrasada(sexta, datetime(2026, 12, 19, 23, tzinfo=FUSO), False)


def test_sem_registro_nunca_verde_e_batimento_nao_conta(
    owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    _sql(
        owner_engine,
        "INSERT INTO robo_batimentos (robo, resultado) VALUES"
        " ('backup','ok'), ('bradesco','ok'), ('canario','ok'), ('leitura_portais','ok')",
    )
    linhas = _linhas(equipe["gestor"])
    assert {x["situacao"] for x in linhas.values()} == {"sem_registro"}
    assert {x["ultima_boa"] for x in linhas.values()} == {None}
    assert {"coleta_bradesco", "coleta_youse", "leitura_ezze", "backup", "teste_excelsior"} <= set(
        linhas
    )


def test_falha_depois_de_sucesso_atraso_e_em_dia(
    owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    a = equipe["gestor"]
    _coleta(owner_engine, a.tenant, "concluida", 2)
    _coleta(owner_engine, a.tenant, "erro", 1)
    _rodada(owner_engine, "ok", 30)  # backup roda todo dia: 30 h já é atraso
    for sit, motivo, horas in (("concluida", None, 3), ("freio", None, 2)):
        _sql(
            owner_engine,
            "INSERT INTO leituras_portal (tenant_id, seguradora, situacao, motivo,"
            " iniciada_em, concluida_em) VALUES (:t, 'ezze', :s, :m,"
            " now() - make_interval(hours => :h), now() - make_interval(hours => :h))",
            t=a.tenant,
            s=sit,
            m=motivo,
            h=horas,
        )
    for situacao, ok, horas in (("ok", True, 2), ("falha", False, 1)):
        _sql(
            owner_engine,
            "INSERT INTO robo_canario_execucoes (tenant_id, seguradora, situacao, etapa1_ok,"
            " fixtures_ok, executado_em) VALUES (:t, 'suhai', :s, :ok, :ok,"
            " now() - make_interval(hours => :h))",
            t=a.tenant,
            s=situacao,
            ok=ok,
            h=horas,
        )
    linhas = _linhas(a)
    for chave in ("coleta_bradesco", "leitura_ezze", "teste_suhai"):
        x = linhas[chave]
        assert x["situacao"] == "com_erro", chave
        assert x["ultima_boa"] < x["ultima_tentativa"], chave
    assert linhas["backup"]["situacao"] == "atrasada"
    _rodada(owner_engine, "ok", 1)
    assert _linhas(a)["backup"]["situacao"] == "em_dia"


def test_papeis_e_isolamento_entre_tenants(owner_engine: Engine, equipe: dict[str, Pessoa]) -> None:
    a, b = equipe["gestor"], equipe["gestor_t2"]
    _coleta(owner_engine, b.tenant, "concluida", 1)
    _sql(
        owner_engine,
        "INSERT INTO producao_youse_coletas (tenant_id, lote_sha256, coletado_em, assessoria,"
        " importado_por) VALUES (:t, repeat('a', 64), now(), 'Assessoria Ficticia', :u)",
        t=b.tenant,
        u=b.id,
    )
    assert _linhas(a)["coleta_bradesco"]["situacao"] == "sem_registro"
    assert _linhas(a)["coleta_youse"]["situacao"] == "sem_registro"
    assert _linhas(b)["coleta_bradesco"]["situacao"] == "em_dia"
    assert _linhas(b)["coleta_youse"]["situacao"] == "sem_prazo"

    adm = _linhas(equipe["administrativo"])
    assert "coleta_youse" not in adm  # só o gestor lê a Youse
    assert "coleta_justos" not in adm  # só o editor de Metas lê a Justos
    assert "coleta_justos" not in _linhas(a)
    _sql(
        owner_engine,
        "INSERT INTO metas_usuarios (tenant_id, usuario_id, codigo_comercial, comercial_ativo,"
        " editor_metas_ponto) VALUES (:t, :u, 'ficticio', true, true)",
        t=a.tenant,
        u=a.id,
    )
    assert _linhas(a)["coleta_justos"]["situacao"] == "sem_registro"
    assert interno(equipe["comercial"]).get("/robos/rotinas").status_code == 403


def test_coleta_parcial_e_erro_e_nao_conta_como_boa(
    owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    a = equipe["gestor"]
    _coleta(owner_engine, a.tenant, "concluida", 3)
    _coleta(owner_engine, a.tenant, "parcial", 1)
    x = _linhas(a)["coleta_bradesco"]
    assert x["situacao"] == "com_erro"
    assert x["ultima_boa"] < x["ultima_tentativa"]


def test_tentativa_em_curso_nunca_e_em_dia(owner_engine: Engine, equipe: dict[str, Pessoa]) -> None:
    a = equipe["gestor"]
    _sql(
        owner_engine,
        "INSERT INTO metas_usuarios (tenant_id, usuario_id, codigo_comercial, comercial_ativo,"
        " editor_metas_ponto) VALUES (:t, :u, 'ficticio', true, true)",
        t=a.tenant,
        u=a.id,
    )
    _sql(
        owner_engine,
        "INSERT INTO justos_coleta_config (tenant_id, titular_id, falha, ultima_coleta_em,"
        " ultima_tentativa_em, atualizado_por) VALUES (:t, :u, 'interrompida',"
        " now() - interval '20 hours', now(), :u)",
        t=a.tenant,
        u=a.id,
    )
    _coleta(owner_engine, a.tenant, "concluida", 20)
    _sql(
        owner_engine,
        "INSERT INTO coletas_bradesco (tenant_id, situacao) VALUES (:t, 'pendente')",
        t=a.tenant,
    )
    for situacao, horas in (("concluida", 20), ("rodando", 0)):
        _sql(
            owner_engine,
            "INSERT INTO leituras_portal (tenant_id, seguradora, situacao, iniciada_em,"
            " concluida_em) VALUES (:t, 'ezze', :s, now() - make_interval(hours => :h),"
            " CASE WHEN :s = 'concluida' THEN now() - make_interval(hours => :h) END)",
            t=a.tenant,
            s=situacao,
            h=horas,
        )
    linhas = _linhas(a)
    for chave in ("coleta_justos", "coleta_bradesco", "leitura_ezze"):
        assert linhas[chave]["situacao"] == "em_andamento", chave

    # A última boa já passou do limite (10 dias cobre qualquer feriado): segue atrasada.
    _sql(
        owner_engine,
        "UPDATE coletas_bradesco SET concluido_em = now() - interval '10 days'"
        " WHERE situacao = 'concluida'",
    )
    assert _linhas(a)["coleta_bradesco"]["situacao"] == "atrasada"


def test_sucesso_em_dia_nao_util_conta_a_partir_do_util_seguinte() -> None:
    sabado = datetime(2026, 12, 19, 10, tzinfo=FUSO)
    assert not atrasada(sabado, datetime(2026, 12, 21, 13, tzinfo=FUSO), True)
    assert not atrasada(sabado, datetime(2026, 12, 22, 1, tzinfo=FUSO), True)
    assert atrasada(sabado, datetime(2026, 12, 22, 3, tzinfo=FUSO), True)
    assert atrasada(sabado, datetime(2026, 12, 21, 13, tzinfo=FUSO), False)


def test_manutencao_nao_e_erro_nem_pede_login_e_some_quando_o_portal_volta(
    owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    a = equipe["gestor"]
    _coleta(owner_engine, a.tenant, "concluida", 60)
    _coleta(owner_engine, a.tenant, "precisa_login", 2)
    _sql(
        owner_engine,
        "INSERT INTO coletas_bradesco (tenant_id, situacao, concluido_em, resumo) VALUES"
        " (:t, 'manutencao', now() - interval '1 hour', '{\"manutencao_ate\":\"2026-12-27\"}')",
        t=a.tenant,
    )
    _sql(
        owner_engine,
        "INSERT INTO robo_batimentos (robo, resultado) VALUES ('bradesco', 'ok')",
    )
    texto = "Bradesco em manutenção até 27/12"

    def cartao() -> dict[str, Any]:
        cartoes: dict[str, dict[str, Any]] = {c["robo"]: c for c in interno(a).get("/robos").json()}
        return cartoes["bradesco"]

    linha = _linhas(a)["coleta_bradesco"]
    assert (linha["situacao"], linha["aviso"]) == ("manutencao", texto)
    card = cartao()
    assert (card["manutencao"], card["estado"], card["ultimo_erro"]) == (texto, "no_ar", None)
    ultima = interno(a).get("/producao/coletas/ultima").json()
    assert ultima["situacao"] == "manutencao"
    assert ultima["resumo"] == {"manutencao_ate": "2026-12-27"}

    # o keep-alive voltou a ver o portal: a tela deixa de falar em manutenção
    _sql(
        owner_engine,
        "INSERT INTO robo_batimentos (robo, etapa, resultado) VALUES ('bradesco','sessao','ok')",
    )
    assert cartao()["manutencao"] is None
    assert _linhas(a)["coleta_bradesco"]["situacao"] != "manutencao"


def _estado_youse(
    engine: Engine,
    tenant: uuid.UUID,
    boa: float | None,
    tentativa: float | None,
    falha: str | None = None,
) -> None:
    """Horas atrás da última coleta boa e da última tentativa automática."""
    _sql(
        engine,
        "INSERT INTO producao_youse_coleta_estado"
        " (tenant_id, ultima_coleta_em, ultima_tentativa_em, falha)"
        " VALUES (:t, now() - make_interval(secs => CAST(:b AS double precision)),"
        " now() - make_interval(secs => CAST(:v AS double precision)), :f)",
        t=tenant,
        b=None if boa is None else boa * 3600,
        v=None if tentativa is None else tentativa * 3600,
        f=falha,
    )


def _pacote_youse(engine: Engine, pessoa: Pessoa, horas: float) -> None:
    _sql(
        engine,
        "INSERT INTO producao_youse_coletas (tenant_id, lote_sha256, coletado_em, assessoria,"
        " importado_por) VALUES (:t, repeat('b', 64),"
        " now() - make_interval(secs => :seg), 'Assessoria Ficticia', :u)",
        t=pessoa.tenant,
        u=pessoa.id,
        seg=horas * 3600,
    )


@pytest.mark.parametrize(
    ("boa", "tentativa", "falha", "pacote", "situacao"),
    [
        (1, 1, None, None, "em_dia"),
        (240, 240, None, None, "atrasada"),
        (240, 240, None, 1, "em_dia"),  # importação manual conta como boa
        (30, 1, "site_fora", None, "com_erro"),
        (None, 1, "login_captcha", None, "com_erro"),
        (None, None, "chrome_ocupado", None, "com_erro"),
        (None, 3, "site_fora", 1, "em_dia"),  # pacote à mão depois da falha
        (None, 1, "site_fora", 3, "com_erro"),
        (3, 3, "mes_antigo_perdido", 1, "com_erro"),  # o pacote à mão não prova o mês antigo
        (3, 30, "chrome_ocupado", 4, "com_erro"),  # pacote da própria coleta não apaga a falha
        (None, 0.1, "interrompida", None, "em_andamento"),
        (None, 2, "interrompida", None, "com_erro"),
    ],
)
def test_coleta_youse_automatica(
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    boa: float | None,
    tentativa: float | None,
    falha: str | None,
    pacote: float | None,
    situacao: str,
) -> None:
    a = equipe["gestor"]
    _estado_youse(owner_engine, a.tenant, boa, tentativa, falha)
    if pacote is not None:
        _pacote_youse(owner_engine, a, pacote)
    x = _linhas(a)["coleta_youse"]
    assert x["situacao"] == situacao
    horas = [h for h in (boa, pacote) if h is not None]
    assert (x["ultima_boa"] is None) == (not horas)
    if horas:
        ha = datetime.now(FUSO) - datetime.fromisoformat(x["ultima_boa"])
        assert abs(ha.total_seconds() / 3600 - min(horas)) < 0.1
    assert (x["ultima_tentativa"] is None) == (not horas and tentativa is None)


def test_coleta_youse_nao_conta_fim_de_semana_nem_feriado(
    owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    a = equipe["gestor"]
    sexta = datetime(2026, 12, 24, 14, tzinfo=FUSO)  # 25/12 é feriado; 26 e 27, fim de semana
    _sql(
        owner_engine,
        "INSERT INTO producao_youse_coleta_estado (tenant_id, ultima_coleta_em,"
        " ultima_tentativa_em) VALUES (:t, :d, :d)",
        t=a.tenant,
        d=sexta,
    )
    with Session(owner_engine) as db:
        assert _youse(db, datetime(2026, 12, 28, 9, tzinfo=FUSO)).situacao == "em_dia"
        assert _youse(db, datetime(2026, 12, 28, 17, tzinfo=FUSO)).situacao == "atrasada"


def _coleta_ezze(
    engine: Engine, tenant: uuid.UUID, horas: float, falha: str | None = None, agendada: bool = True
) -> None:
    _sql(
        engine,
        "INSERT INTO ezze_coletas (tenant_id, sha256, coletada_em, periodo_ini, periodo_fim,"
        " situacao, falha, contagens) VALUES (:t, :s, now() - make_interval(secs => :seg),"
        " current_date, current_date, :sit, :f, CAST(:c AS jsonb))",
        t=tenant,
        s=uuid.uuid4().hex * 2,
        seg=horas * 3600,
        sit="falha" if falha else "ok",
        f=falha,
        c='{"automatica": 1}' if agendada else "{}",
    )


@pytest.mark.parametrize(
    ("coletas", "situacao"),
    [
        ([], "sem_registro"),
        ([(240, None, False)], "sem_prazo"),  # só à mão: a agenda está desligada
        ([(1, None, True)], "em_dia"),
        ([(240, None, True)], "atrasada"),
        ([(30, None, True), (1, "erro_portal", True)], "com_erro"),
        ([(30, "erro_portal", True), (1, None, True)], "em_dia"),
    ],
)
def test_coleta_ezze(
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    coletas: list[tuple[float, str | None, bool]],
    situacao: str,
) -> None:
    a = equipe["gestor"]
    for horas, falha, agendada in coletas:
        _coleta_ezze(owner_engine, a.tenant, horas, falha, agendada)
    x = _linhas(a)["coleta_ezze"]
    assert (x["nome"], x["situacao"]) == ("Coleta de produção · Ezze", situacao)
    assert (x["ultima_boa"] is None) == all(falha for _, falha, _ in coletas)
