"""#462: coleta da Justos e leitura das corretoras em GET /robos/visao."""

from typing import Any

from sqlalchemy import Engine, text

from tests.test_producao_db import Pessoa
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import interno
from tests.test_publico_pedido import tenant as tenant


def _visao(pessoa: Pessoa) -> dict[str, Any]:
    resposta = interno(pessoa).get("/robos/visao")
    assert resposta.status_code == 200
    corpo: dict[str, Any] = resposta.json()
    return corpo


def test_fontes_so_o_registrado_e_por_tenant(
    equipe: dict[str, Pessoa], owner_engine: Engine
) -> None:
    tenant = equipe["gestor"].tenant
    with owner_engine.begin() as conn:
        for situacao, motivo, horas in (
            ("precisa_login", "login_captcha", 5),
            ("concluida", None, 1),
        ):
            conn.execute(
                text(
                    "INSERT INTO leituras_portal (tenant_id, seguradora, situacao, motivo,"
                    " iniciada_em, concluida_em, total_portal, novos)"
                    " VALUES (:t, 'youse', :s, :m, now() - make_interval(hours => :h),"
                    " now() - make_interval(hours => :h), 7, 2)"
                ),
                {"t": tenant, "s": situacao, "m": motivo, "h": horas},
            )
        conn.execute(
            text(
                "INSERT INTO leituras_portal (tenant_id, seguradora, situacao, motivo,"
                " concluida_em) VALUES (:t, 'ezze', 'falha', 'timeout', now())"
            ),
            {"t": tenant},
        )
        conn.execute(
            text(
                "INSERT INTO leituras_portal (tenant_id, seguradora, situacao)"
                " VALUES (:t, 'suhai', 'rodando')"
            ),
            {"t": tenant},
        )

    fontes = {f["id"]: f for f in _visao(equipe["gestor"])["fontes"]}
    assert set(fontes) == {
        "coleta_justos",
        "leitura_zurich",
        "leitura_mapfre",
        "leitura_ezze",
        "leitura_suhai",
        "leitura_justos",
        "leitura_youse",
    }
    # falha antiga já resolvida não volta como atual
    assert fontes["leitura_youse"]["situacao"] == "ok"
    assert fontes["leitura_youse"]["motivo"] is None
    assert "No portal: 7 · criados: 2" in fontes["leitura_youse"]["resultado"]
    assert fontes["leitura_ezze"]["situacao"] == "falha"
    assert fontes["leitura_ezze"]["orientacao"]
    assert fontes["leitura_suhai"]["situacao"] == "rodando"
    assert fontes["leitura_zurich"]["situacao"] == "sem_registro"
    assert fontes["leitura_zurich"]["ultima_em"] is None

    outro = {f["id"]: f for f in _visao(equipe["gestor_t2"])["fontes"]}
    assert outro["leitura_youse"]["situacao"] == "sem_registro"


def test_coleta_justos_restrita_a_quem_edita_metas(
    equipe: dict[str, Pessoa], owner_engine: Engine
) -> None:
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO metas_usuarios (tenant_id, usuario_id, editor_metas_ponto)"
                " VALUES (:t, :u, true)"
            ),
            {"t": equipe["gestor"].tenant, "u": equipe["gestor"].id},
        )
    gestor = {f["id"]: f for f in _visao(equipe["gestor"])["fontes"]}
    adm = {f["id"]: f for f in _visao(equipe["administrativo"])["fontes"]}
    assert gestor["coleta_justos"]["situacao"] == "desligado"
    assert adm["coleta_justos"]["situacao"] == "restrito"
    assert _visao(equipe["comercial"])["fontes"] is None
