"""Contrato e recortes da matriz de acompanhamento."""

import re
from datetime import UTC, datetime
from pathlib import Path
from typing import get_args
from uuid import UUID

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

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
        assert {"seguradora": "bradesco", "status": "concluido", "total": 1} in dados[
            "totais_por_seguradora"
        ]

        for filtro in (
            {"q": "duplicada"},
            {"status": "concluido", "seguradora": "bradesco"},
            {"dias_parado": 30},
            {"comercial": str(equipe["comercial"].id)},
        ):
            itens = cliente.get(URL, params=filtro).json()["itens"]
            assert len(itens) == 1
            assert set(itens[0]["pares"]) == {"bradesco", "excelsior", "pottencial"}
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
            {"seguradora": "bradesco", "status": "concluido", "total": 1}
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
                CROSS JOIN (VALUES ('bradesco'), ('excelsior')) s(seg)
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
            {"seguradora": "bradesco", "status": "pendente", "total": 50},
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


def test_ja_cadastrados_no_acompanhamento_e_isolamento(
    cadastro: tuple[UUID, UUID],
    app_engine: Engine,
    owner_engine: Engine,
    publico_engine: Engine,
    equipe: dict[str, Pessoa],
) -> None:
    pedido, par_excelsior = cadastro
    t = equipe["gestor"].tenant
    t2 = equipe["gestor_t2"].tenant
    with owner_engine.begin() as conn:
        # 1. Excelsior aberto em pronto_para_envio com robo_execucoes situacao='ja_cadastrado'
        conn.execute(
            text("UPDATE pedido_seguradoras SET status = 'pronto_para_envio' WHERE id = :p"),
            {"p": par_excelsior},
        )
        conn.execute(
            text("""
                INSERT INTO robo_execucoes (tenant_id, par_id, situacao, motivo, concluido_em)
                VALUES (:t, :p, 'ja_cadastrado', 'ja_cadastrado', now() - interval '1 hour')
            """),
            {"t": t, "p": par_excelsior},
        )
        # 2. Bradesco aberto com sondagem_resultado='ja_cadastrado' (sem robo_execucoes)
        # 3. Youse aberto com revisao_manual + motivo='ja_cadastrado'
        # 4. Suhai com execucao antiga ja_cadastrado substituida por erro/timeout (nao entra)
        # 5. Mapfre ja concluido com ja_cadastrado (nao entra)
        novos = conn.execute(
            text("""
                INSERT INTO pedido_seguradoras (
                    tenant_id, pedido_id, seguradora, cnpj, status, sondagem_resultado, sondagem_em
                )
                SELECT p.tenant_id, p.id, v.seg, p.cnpj,
                       CAST(v.st AS status_pedido_seguradora), v.sondagem,
                       CASE WHEN v.sondagem IS NOT NULL THEN now() END
                  FROM pedidos_cadastro p
                  CROSS JOIN (VALUES
                      ('bradesco', 'pronto_para_envio', 'ja_cadastrado'),
                      ('youse', 'pronto_para_envio', NULL),
                      ('suhai', 'pronto_para_envio', NULL),
                      ('mapfre', 'concluido', NULL)
                  ) v(seg, st, sondagem)
                 WHERE p.id = :p
                RETURNING id, seguradora
            """),
            {"p": pedido},
        ).all()
        por_seg = {r.seguradora: r.id for r in novos}
        conn.execute(
            text("""
                INSERT INTO robo_batimentos (robo, etapa, ultimo_em, resultado)
                VALUES ('youse', 'ciclo', now(), 'ok')
                ON CONFLICT (robo, etapa) DO UPDATE SET ultimo_em = now(), resultado = 'ok'
            """)
        )
        conn.execute(
            text("""
                INSERT INTO robo_execucoes (tenant_id, par_id, situacao, motivo, criado_em)
                VALUES
                  (:t, :youse, 'revisao_manual', 'ja_cadastrado', now()),
                  (:t, :suhai, 'ja_cadastrado', 'ja_cadastrado', now() - interval '2 hours'),
                  (:t, :suhai, 'erro', 'timeout', now() - interval '10 minutes'),
                  (:t, :mapfre, 'ja_cadastrado', 'ja_cadastrado', now())
            """),
            {
                "t": t,
                "youse": por_seg["youse"],
                "suhai": por_seg["suhai"],
                "mapfre": por_seg["mapfre"],
            },
        )
        # Pedido extra sem ja_cadastrado para testar filtro ?ja_cadastrado=true
        p2 = conn.execute(
            text("""
                INSERT INTO pedidos_cadastro (
                    tenant_id, protocolo, cnpj, razao_social, origem, responsavel_id
                ) VALUES (
                    :t, 'ABCDEF0011', :cnpj, 'Outro Pedido Ficticio', 'portal', :com
                ) RETURNING id
            """),
            {"t": t, "cnpj": cnpj_ficticio("555666770001"), "com": equipe["comercial"].id},
        ).scalar_one()
        conn.execute(
            text("""
                INSERT INTO pedido_seguradoras (tenant_id, pedido_id, seguradora, cnpj, status)
                VALUES (:t, :p2, 'bradesco', :cnpj, 'pendente')
            """),
            {"t": t, "p2": p2, "cnpj": cnpj_ficticio("555666770001")},
        )
        # Pedido de outro tenant com ja_cadastrado nao vaza
        p_t2 = conn.execute(
            text("""
                INSERT INTO pedidos_cadastro (
                    tenant_id, protocolo, cnpj, razao_social, origem
                ) VALUES (:t2, 'ABCDEF0012', :cnpj, 'Tenant Dois Ficticio', 'portal')
                RETURNING id
            """),
            {"t2": t2, "cnpj": CNPJ_A},
        ).scalar_one()
        conn.execute(
            text("""
                INSERT INTO pedido_seguradoras (
                    tenant_id, pedido_id, seguradora, cnpj, status, sondagem_resultado, sondagem_em
                ) VALUES (:t2, :p, 'bradesco', :cnpj, 'pronto_para_envio', 'ja_cadastrado', now())
            """),
            {"t2": t2, "p": p_t2, "cnpj": CNPJ_A},
        )

    with novo_cliente() as cliente:
        entrar(cliente, equipe["gestor"])
        dados = cliente.get(URL).json()
        assert dados["total"] == 2
        lista = dados["ja_cadastrados"]
        assert {(x["seguradora"], x["origem_sinal"], x["status"]) for x in lista} == {
            ("excelsior", "robo", "pronto_para_envio"),
            ("bradesco", "sondagem", "pronto_para_envio"),
            ("youse", "robo", "pronto_para_envio"),
        }
        # Não muda status sozinho
        filtrado = cliente.get(URL, params={"ja_cadastrado": "true"}).json()
        assert filtrado["total"] == 1
        assert [i["pedido_id"] for i in filtrado["itens"]] == [str(pedido)]

        # Só quem decide recebe a lista, mesmo que o pedido seja da carteira do comercial
        entrar(cliente, equipe["comercial"])
        assert cliente.get(URL).json()["ja_cadastrados"] == []
        with owner_engine.begin() as conn:
            conn.execute(
                text("UPDATE pedidos_cadastro SET responsavel_id = :u WHERE id = :p"),
                {"u": equipe["comercial"].id, "p": pedido},
            )
        assert cliente.get(URL).json()["ja_cadastrados"] == []

        entrar(cliente, equipe["comercial_b"])
        assert cliente.get(URL).json()["ja_cadastrados"] == []

        entrar(cliente, equipe["gestor_t2"])
        outro = cliente.get(URL).json()["ja_cadastrados"]
        assert [(x["protocolo"], x["seguradora"]) for x in outro] == [("ABCDEF0012", "bradesco")]

    # crm_publico não tem EXECUTE na função
    with pytest.raises(DBAPIError), publico_engine.begin() as conn:
        conn.execute(text("SELECT * FROM cadastro_pares_ja_cadastrado()"))
    # Sanity check com app_engine respeitando RLS
    with app_engine.begin() as conn:
        contexto(conn, equipe["comercial_b"].tenant, equipe["comercial_b"].token)
        assert conn.execute(text("SELECT * FROM cadastro_pares_ja_cadastrado()")).all() == []
