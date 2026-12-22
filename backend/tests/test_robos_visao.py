"""P3 (#390): GET /robos/visao por papel, comparada às rotas antigas e isolada por tenant."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.robos import batimento, rotas
from app.robos.historico import registrar_rodada
from tests.conftest import logar, novo_cliente
from tests.test_portal_db import Mundo
from tests.test_portal_db import mundo as mundo
from tests.test_producao_db import Pessoa
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import interno
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites
from tests.test_robo_excelsior import par as par

PNG = b"\x89PNG\r\n\x1a\nficticio"


@pytest.fixture
def png(tmp_path: Path) -> Path:
    arquivo = tmp_path / "visao-ficticia.png"
    arquivo.write_bytes(PNG)
    return arquivo


def test_visao_por_papel_comparada_com_rotas_antigas(
    par: str,
    equipe: dict[str, Pessoa],
    owner_engine: Engine,
    png: Path,
) -> None:
    agora = datetime.now(UTC)
    tenant_a = equipe["gestor"].tenant
    tenant_b = equipe["gestor_t2"].tenant
    batimento.bater(owner_engine, "excelsior", "ok")
    batimento.bater(owner_engine, "canario", "ok")
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE seguradora_config SET robo_pausado_motivo = 'pausa teste'"
                " WHERE seguradora = 'excelsior' AND tenant_id = :t"
            ),
            {"t": tenant_a},
        )
        conn.execute(
            text(
                """
                INSERT INTO pedido_seguradoras (tenant_id, pedido_id, cnpj, seguradora, status)
                SELECT tenant_id, pedido_id, cnpj, 'mapfre', 'solicitado'
                FROM pedido_seguradoras WHERE id = :par
                """
            ),
            {"par": par},
        )
        conn.execute(
            text(
                """
                INSERT INTO robo_execucoes
                    (tenant_id, par_id, etapa, situacao, motivo, diagnostico, concluido_em)
                VALUES (:t, :par, 'preparar', 'revisao_manual', 'seletor',
                        '{"causa":"layout","explicacao_pt":"Botão mudou",'
                        '"campos":[{"campo":"cep","rotulo":"CEP",'
                        '"problema":"inválido","como_corrigir":"Corrija"}]}'::jsonb,
                        now() - interval '5 minutes')
                """
            ),
            {"t": tenant_a, "par": par},
        )

    registrar_rodada(
        owner_engine,
        "excelsior",
        agora - timedelta(minutes=2),
        "erro",
        "falha fictícia",
        "seletor",
        {"pares": 1},
        [png],
        tenant=tenant_a,
    )
    registrar_rodada(
        owner_engine,
        "suhai",
        agora - timedelta(minutes=1),
        "ok",
        "suhai t2",
        None,
        {"pares": 2},
        [png],
        tenant=tenant_b,
    )
    registrar_rodada(
        owner_engine,
        "backup",
        agora - timedelta(minutes=3),
        "ok",
        "backup global",
        None,
        None,
        [],
        tenant=None,
    )

    for papel in ("gestor", "administrativo"):
        cliente = interno(equipe[papel])
        visao_resp = cliente.get("/robos/visao")
        assert visao_resp.status_code == 200
        visao: dict[str, Any] = visao_resp.json()

        assert visao["cartoes"] == cliente.get("/robos").json()
        assert set(visao["filas"].keys()) == set(rotas.LIMITES.keys())
        assert set(visao["rodadas"].keys()) == set(rotas.LIMITES.keys())
        for robo in rotas.LIMITES:
            assert visao["filas"][robo] == cliente.get(f"/robos/{robo}/fila").json()
            assert visao["rodadas"][robo] == cliente.get(f"/robos/{robo}/rodadas").json()

    comercial = interno(equipe["comercial"])
    visao_com_resp = comercial.get("/robos/visao")
    assert visao_com_resp.status_code == 200
    visao_com = visao_com_resp.json()
    assert visao_com["cartoes"] is None
    assert visao_com["filas"] is None
    assert set(visao_com["rodadas"].keys()) == set(rotas.LIMITES.keys())
    for robo in rotas.LIMITES:
        assert visao_com["rodadas"][robo] == comercial.get(f"/robos/{robo}/rodadas").json()

    # Isolamento de tenant para gestor_t2
    t2 = interno(equipe["gestor_t2"])
    visao_t2 = t2.get("/robos/visao").json()
    assert visao_t2["filas"]["excelsior"] == []
    assert visao_t2["rodadas"]["excelsior"] == []
    assert len(visao_t2["rodadas"]["suhai"]) == 1
    assert len(visao_t2["rodadas"]["backup"]) == 1


def test_visao_recusa_corretor_e_anonimo(mundo: Mundo, auth_engine: Engine, portal: Any) -> None:
    with novo_cliente() as sem_sessao:
        assert sem_sessao.get("/robos/visao").status_code == 401
    assert portal.get("/robos/visao").status_code == 401
    with novo_cliente() as c:
        corretor = logar(c, "corretor.a@exemplo.test")
        assert corretor.get("/robos/visao").status_code == 403
