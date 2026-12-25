"""GET /robos/rotinas (#575): última execução boa de cada rotina. Só dados fictícios."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Engine, text

from app.robos.rotinas import FUSO, atrasada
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
