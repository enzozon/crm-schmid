"""Contrato e recortes da matriz de acompanhamento."""

import re
from datetime import UTC, datetime
from pathlib import Path
from typing import get_args
from uuid import UUID

import pytest
from sqlalchemy import Engine, text

from app.cadastros import schemas as s
from tests.conftest import novo_cliente
from tests.test_cadastro_api import cadastro as cadastro
from tests.test_cadastro_dashboard_api import painel as painel
from tests.test_cadastro_db import CNPJ_A, cnpj_ficticio
from tests.test_carteira_db import contexto
from tests.test_producao_api import entrar
from tests.test_producao_db import Pessoa
from tests.test_producao_db import equipe as equipe

URL = "/cadastros/acompanhamento"


def test_matriz_agrupa_pares_filtra_e_isola(
    painel: UUID, cadastro: tuple[UUID, UUID], equipe: dict[str, Pessoa]
) -> None:
    data = datetime.now(UTC).date().isoformat()
    with novo_cliente() as cliente:
        assert cliente.get(URL).status_code == 401
        entrar(cliente, equipe["gestor"])
        resposta = cliente.get(URL)
        assert resposta.status_code == 200, resposta.text
        dados = resposta.json()
        assert len(dados["seguradoras"]) == 13
        assert "bradesco" in dados["seguradoras"]
        assert dados["total"] == 2
        assert CNPJ_A in {linha["cnpj"] for linha in dados["itens"]}  # completo (pedido do usuário)
        linha = next(x for x in dados["itens"] if x["pedido_id"] == str(cadastro[0]))
        assert linha["sem_producao"] is False
        assert linha["pares"]["excelsior"] == {
            "par_id": str(cadastro[1]),
            "status": "documentacao_incompleta",
            "dias_no_status": 0,
            "robo": None,
        }
        assert {"seguradora": "axa", "status": "concluido", "total": 1} in dados[
            "totais_por_seguradora"
        ]

        for filtro in (
            {"q": "duplicada"},
            {"status": "concluido", "seguradora": "axa"},
            {"dias_parado": 30},
            {"comercial": str(equipe["comercial"].id)},
        ):
            itens = cliente.get(URL, params=filtro).json()["itens"]
            assert len(itens) == 1
            assert set(itens[0]["pares"]) == {"axa", "excelsior", "pottencial"}
            assert itens[0]["pares"]["pottencial"]["dias_no_status"] == 31
            assert itens[0]["comercial"]

        assert cliente.get(URL, params={"q": CNPJ_A}).json()["total"] == 2
        assert cliente.get(URL, params={"desde": data, "ate": data}).json()["total"] == 2
        assert cliente.get(URL, params={"ate": "2000-01-01"}).json()["total"] == 0
        assert cliente.get(URL, params={"dias_parado": 32}).json()["total"] == 0
        assert cliente.get(URL, params={"dias_parado": 0}).status_code == 422

        entrar(cliente, equipe["administrativo"])
        assert cliente.get(URL).json()["total"] == 2

        entrar(cliente, equipe["comercial"])
        comercial = cliente.get(URL).json()
        assert comercial["total"] == 1
        assert comercial["itens"][0]["razao_social"] == "Duplicada fictícia"
        assert comercial["itens"][0]["sem_producao"] is True
        assert {x["id"] for x in comercial["comerciais"]} == {str(equipe["comercial"].id)}

        entrar(cliente, equipe["comercial_b"])
        assert cliente.get(URL).json()["itens"] == []

        entrar(cliente, equipe["gestor_t2"])
        outro = cliente.get(URL).json()
        assert [x["razao_social"] for x in outro["itens"]] == ["Outro tenant fictício"]
        assert outro["itens"][0]["sem_producao"] is True
        assert outro["totais_por_seguradora"] == [
            {"seguradora": "axa", "status": "concluido", "total": 1}
        ]


def test_paginacao_conta_pedidos_e_preserva_totais(
    cadastro: tuple[UUID, UUID], owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    with owner_engine.begin() as conn:
        conn.execute(
            text("""
            WITH novos AS (
                INSERT INTO pedidos_cadastro (tenant_id, protocolo, cnpj, razao_social, origem)
                VALUES (:tenant, :protocolo, :cnpj, 'Corretora fictícia', 'importado')
                RETURNING tenant_id, id, cnpj
            )
            INSERT INTO pedido_seguradoras (tenant_id, pedido_id, seguradora, cnpj)
            SELECT tenant_id, id, seg, cnpj FROM novos
                CROSS JOIN (VALUES ('axa'), ('excelsior')) s(seg)
            """),
            [
                {
                    "tenant": equipe["gestor"].tenant,
                    "protocolo": f"{i:010X}",
                    "cnpj": cnpj_ficticio(f"111111{i:06d}"),
                }
                for i in range(50)
            ],
        )
    with novo_cliente() as cliente:
        entrar(cliente, equipe["gestor"])
        primeira, segunda, vazia = [
            cliente.get(URL, params={"pagina": i}).json() for i in (1, 2, 3)
        ]
    assert primeira["total"] == segunda["total"] == vazia["total"] == 51
    assert [len(pg["itens"]) for pg in (primeira, segunda, vazia)] == [50, 1, 0]
    assert {x["pedido_id"] for x in primeira["itens"]}.isdisjoint(
        x["pedido_id"] for x in segunda["itens"]
    )
    assert (
        primeira["totais_por_seguradora"]
        == vazia["totais_por_seguradora"]
        == [
            {"seguradora": "axa", "status": "pendente", "total": 50},
            {"seguradora": "excelsior", "status": "pendente", "total": 51},
        ]
    )


def test_ponto_robo_respeita_carteira_e_tenant(
    cadastro: tuple[UUID, UUID], app_engine: Engine, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    pedido, par = cadastro
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE pedidos_cadastro SET responsavel_id = :dono WHERE id = :pedido"),
            {"dono": equipe["comercial"].id, "pedido": pedido},
        )
        conn.execute(
            text("""INSERT INTO robo_execucoes (tenant_id, par_id, situacao, motivo, criado_em)
                VALUES (:t, :par, 'erro', 'tela', now() - interval '1 day'),
                       (:t, :par, 'revisao_manual', 'timeout', now())"""),
            {"t": equipe["comercial"].tenant, "par": par},
        )
    esperado = {"situacao": "revisao_manual", "motivo": "timeout"}
    with novo_cliente() as cliente:
        entrar(cliente, equipe["comercial"])
        assert cliente.get(URL).json()["itens"][0]["pares"]["excelsior"]["robo"] == esperado
    for papel in ("gestor", "administrativo", "comercial", "comercial_b", "gestor_t2"):
        with app_engine.begin() as conn:
            pessoa = equipe[papel]
            contexto(conn, pessoa.tenant, pessoa.token)
            ponto = conn.scalar(text("SELECT cadastro_ponto_robo(:par)"), {"par": par})
            assert ponto == (None if papel in ("comercial_b", "gestor_t2") else esperado)


@pytest.mark.parametrize(
    ("status", "grupo"),
    [
        ("solicitado", "pendente"),
        ("pronto_para_envio", "em_analise"),
        ("envio_indeterminado", "enviado"),
        ("recusado", "recusado"),
        ("cancelado", "cancelado"),
    ],
)
def test_filtro_por_grupo_usa_a_classificacao_da_legenda(
    status: str,
    grupo: str,
    cadastro: tuple[UUID, UUID],
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
) -> None:
    pedido, _ = cadastro
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE pedido_seguradoras SET status = CAST(:s AS status_pedido_seguradora) "
                "WHERE pedido_id = :p"
            ),
            {"s": status, "p": pedido},
        )
    with novo_cliente() as cliente:
        entrar(cliente, equipe["gestor"])

        def ids(filtro: dict[str, str]) -> set[str]:
            return {x["pedido_id"] for x in cliente.get(URL, params=filtro).json()["itens"]}

        assert str(pedido) in ids({"grupo": grupo})
        assert str(pedido) not in ids({"status": "pendente"})
        assert str(pedido) not in ids({"grupo": "concluido"})
        assert cliente.get(URL, params={"grupo": "vazio"}).status_code == 422


def test_grupos_do_backend_iguais_aos_da_legenda_do_frontend() -> None:
    pagina = (
        Path(__file__).resolve().parents[2]
        / "frontend/src/pages/cadastros/CadastrosAcompanhamentoPage.tsx"
    ).read_text(encoding="utf-8")
    literal = re.search(r"GRUPO_DO_STATUS: Record<StatusPar, Grupo> = \{(.*?)\};", pagina, re.S)
    assert literal, "GRUPO_DO_STATUS não encontrado na página do acompanhamento"
    frontend = dict(re.findall(r"(\w+): '(\w+)'", literal.group(1)))
    backend = {st: g for g, sts in s.STATUS_DO_GRUPO.items() for st in sts}
    assert frontend == backend
    assert set(backend) == set(get_args(s.StatusCadastro))
