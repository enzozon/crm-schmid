"""P8 (#390): GET /cadastros/pedidos/{id}/robos e preservação da auditoria ler_previa."""

from typing import Any
from uuid import uuid4

from sqlalchemy import Engine, text

from tests.conftest import logar, novo_cliente
from tests.test_carteira_db import inserir_corretor
from tests.test_portal_db import Mundo
from tests.test_portal_db import mundo as mundo
from tests.test_producao_db import Pessoa
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import interno
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites
from tests.test_robo_excelsior import falso
from tests.test_robo_excelsior import par as par
from tests.test_robo_finalizar import ligar, previa_de


def _pedido_do_par(owner_engine: Engine, par_id: str) -> str:
    with owner_engine.connect() as conn:
        return str(
            conn.execute(
                text("SELECT pedido_id FROM pedido_seguradoras WHERE id = :id"),
                {"id": par_id},
            ).scalar_one()
        )


def _auditorias_ler_previa(owner_engine: Engine, pedido_id: str) -> int:
    with owner_engine.connect() as conn:
        return int(
            conn.execute(
                text(
                    "SELECT count(*) FROM auditoria_cadastro"
                    " WHERE pedido_id = :p AND acao = 'ler_previa'"
                ),
                {"p": pedido_id},
            ).scalar_one()
        )


def test_resumo_robos_pedido_permissoes(
    par: str, equipe: dict[str, Pessoa], owner_engine: Engine
) -> None:
    pedido_id = _pedido_do_par(owner_engine, par)
    with novo_cliente() as anonimo:
        assert anonimo.get(f"/cadastros/pedidos/{pedido_id}/robos").status_code == 401
    assert (
        interno(equipe["comercial"]).get(f"/cadastros/pedidos/{pedido_id}/robos").status_code == 403
    )
    assert (
        interno(equipe["gestor_t2"]).get(f"/cadastros/pedidos/{pedido_id}/robos").status_code == 404
    )
    assert (
        interno(equipe["gestor"])
        .get("/cadastros/pedidos/00000000-0000-4000-8000-000000000000/robos")
        .status_code
        == 404
    )


def test_resumo_robos_pedido_recusa_corretor(
    mundo: Mundo, auth_engine: Engine, owner_engine: Engine
) -> None:
    with owner_engine.begin() as conn:
        pedido_id = str(
            conn.execute(
                text(
                    "INSERT INTO pedidos_cadastro"
                    " (tenant_id, protocolo, cnpj, razao_social, origem)"
                    " VALUES (:t, 'ABCDEF1234', '11444777000161',"
                    " 'Corretora Ficticia', 'importado') RETURNING id"
                ),
                {"t": mundo.tenant},
            ).scalar_one()
        )
    with novo_cliente() as c:
        corretor = logar(c, "corretor.a@exemplo.test")
        assert corretor.get(f"/cadastros/pedidos/{pedido_id}/robos").status_code == 403


def test_resumo_robos_pedido_sem_auditoria_e_leitura_previa_audita(
    par: str, equipe: dict[str, Pessoa], owner_engine: Engine
) -> None:
    pedido_id = _pedido_do_par(owner_engine, par)
    with owner_engine.begin() as conn:
        outros = conn.execute(
            text(
                """
                INSERT INTO pedido_seguradoras (tenant_id, pedido_id, cnpj, seguradora, status)
                SELECT tenant_id, pedido_id, cnpj, v.seg, 'pronto_para_envio'
                FROM pedido_seguradoras
                CROSS JOIN (VALUES ('mapfre'), ('axa')) v(seg)
                WHERE id = :par
                RETURNING id, seguradora
                """
            ),
            {"par": par},
        ).all()
        mapfre_par = str(next(r.id for r in outros if r.seguradora == "mapfre"))
        conn.execute(
            text(
                "INSERT INTO robo_execucoes"
                " (tenant_id, par_id, etapa, situacao, trava_dono, trava_ate)"
                " SELECT tenant_id, id, 'preparar', 'rodando', :dono, now() + interval '5 minutes'"
                " FROM pedido_seguradoras WHERE id = :m"
            ),
            {"m": mapfre_par, "dono": str(uuid4())},
        )

    gestor = interno(equipe["gestor"])
    adm = interno(equipe["administrativo"])

    # Sem execução na excelsior e com execução 'rodando' na mapfre: 0 auditorias ler_previa
    for pessoa in (gestor, adm):
        resp = pessoa.get(f"/cadastros/pedidos/{pedido_id}/robos")
        assert resp.status_code == 200
        dados: dict[str, Any] = resp.json()
        assert [p["seguradora"] for p in dados["pares"]] == ["excelsior", "mapfre"]
        por_seg = {p["seguradora"]: p for p in dados["pares"]}
        assert por_seg["excelsior"]["previa"] is None
        assert por_seg["excelsior"]["finalizacao"] is None
        assert por_seg["mapfre"]["previa"]["situacao"] == "rodando"
        assert por_seg["mapfre"]["previa"]["execucao_id"] is None
        assert set(dados["canarios"].keys()) == {"excelsior", "mapfre"}
        assert (
            dados["canarios"]["excelsior"]
            == pessoa.get("/cadastros/robo/canario?seguradora=excelsior").json()
        )
        assert (
            dados["canarios"]["mapfre"]
            == pessoa.get("/cadastros/robo/canario?seguradora=mapfre").json()
        )
    assert _auditorias_ler_previa(owner_engine, pedido_id) == 0

    # Dispara e prepara excelsior -> previa_pronta
    assert gestor.post(f"/cadastros/pares/{par}/robo").status_code == 201
    from app.robos import excelsior

    assert excelsior.processar_um(owner_engine, falso) == "previa_pronta"

    # Polling do resumo continua sem gravar ler_previa
    resumo = gestor.get(f"/cadastros/pedidos/{pedido_id}/robos").json()
    exc = next(p for p in resumo["pares"] if p["seguradora"] == "excelsior")
    assert exc["previa"]["situacao"] == "previa_pronta"
    assert exc["previa"]["execucao_id"] is not None
    assert exc["previa"]["valida"] is True
    assert _auditorias_ler_previa(owner_engine, pedido_id) == 0

    # Mudança nos dados invalida a prévia no resumo também, sem gravar ler_previa
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE pedidos_cadastro SET razao_social = 'Nova Razao Ficticia' WHERE id = :p"),
            {"p": pedido_id},
        )
    resumo_inv = gestor.get(f"/cadastros/pedidos/{pedido_id}/robos").json()
    exc_inv = next(p for p in resumo_inv["pares"] if p["seguradora"] == "excelsior")
    assert exc_inv["previa"]["situacao"] == "previa_pronta"
    assert exc_inv["previa"]["valida"] is False
    assert _auditorias_ler_previa(owner_engine, pedido_id) == 0

    # A leitura real da prévia continua gravando ler_previa antes de entregar
    previa_lida = previa_de(equipe["gestor"], par)
    assert previa_lida["id"] == exc["previa"]["execucao_id"]
    assert _auditorias_ler_previa(owner_engine, pedido_id) == 1

    # Confirma envio com a prévia válida em um novo par ou restaurando a razão social
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE pedidos_cadastro SET razao_social = 'Corretora Ficticia Ltda' WHERE id = :p"
            ),
            {"p": pedido_id},
        )
    ligar(owner_engine)
    previa_valida = previa_de(equipe["gestor"], par)
    assert _auditorias_ler_previa(owner_engine, pedido_id) == 2
    conf = gestor.post(
        f"/cadastros/pares/{par}/robo/confirmar",
        json={
            "execucao_previa_id": previa_valida["id"],
            "previa_hash": previa_valida["previa_sha256"],
        },
    )
    assert conf.status_code == 202

    resumo_fin = adm.get(f"/cadastros/pedidos/{pedido_id}/robos").json()
    exc_fin = next(p for p in resumo_fin["pares"] if p["seguradora"] == "excelsior")
    assert exc_fin["finalizacao"] == adm.get(f"/cadastros/pares/{par}/finalizacao").json()
    assert exc_fin["finalizacao"]["situacao"] == "pendente"
    assert _auditorias_ler_previa(owner_engine, pedido_id) == 2


def test_resumo_robos_pedido_preserva_travas_equipe(
    equipe: dict[str, Pessoa], owner_engine: Engine
) -> None:
    gestor = interno(equipe["gestor"])
    with owner_engine.begin() as conn:
        for seg in ("excelsior", "mapfre"):
            conn.execute(
                text(
                    "INSERT INTO seguradora_config (tenant_id, seguradora)"
                    " VALUES (:t, :s) ON CONFLICT DO NOTHING"
                ),
                {"t": equipe["gestor"].tenant, "s": seg},
            )
        corretor_id = inserir_corretor(
            conn,
            equipe["gestor"].tenant,
            equipe["comercial"].id,
            "x",
            tipo="pj",
            documento="11444777000161",
            nome="Corretora Trava Ficticia",
            situacao_receita="ATIVA",
        )
    criado = gestor.post(
        "/cadastros/pedidos",
        json={
            "corretor_id": str(corretor_id),
            "seguradoras": ["excelsior"],
            "enviadas": [
                {"seguradora": "mapfre", "protocolo": "PROT-FORA-1", "data": "2026-01-02"}
            ],
        },
    )
    assert criado.status_code == 201, criado.text
    pedido_id = criado.json()["id"]

    resumo = gestor.get(f"/cadastros/pedidos/{pedido_id}/robos")
    assert resumo.status_code == 200, resumo.text
    dados = resumo.json()
    # Par enviado por fora fica de fora do resumo de robôs; sem aceite não tem prévia válida.
    assert [p["seguradora"] for p in dados["pares"]] == ["excelsior"]
    assert dados["pares"][0]["previa"] is None
    assert set(dados["canarios"].keys()) == {"excelsior"}
