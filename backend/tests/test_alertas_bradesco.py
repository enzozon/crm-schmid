from datetime import date
from typing import Any, cast
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, Engine, text

from app.cli import main as cli
from tests.conftest import novo_cliente
from tests.producao.test_importadores import xls
from tests.test_carteira_db import Pessoa, contexto, inserir_corretor
from tests.test_producao_api import carregar, confirmar, entrar
from tests.test_producao_db import DOC_X, MARCADOR, erro_sql
from tests.test_producao_db import equipe as equipe

BASE = "/alertas"
OUT = date(2026, 10, 1)
NOV = date(2026, 11, 1)
MAR_26 = date(2026, 3, 1)
MAR_27 = date(2027, 3, 1)


@pytest.fixture
def carteira(owner_engine: Engine, equipe: dict[str, Pessoa]) -> dict[str, UUID]:
    with owner_engine.begin() as conn:
        return {
            chave: inserir_corretor(
                conn, equipe[dono].tenant, equipe[dono].id, base, etapa="ativo", susep=f"100{idx}"
            )
            for idx, (chave, dono, base) in enumerate(
                [
                    ("a", "comercial", "100000001"),
                    ("b", "comercial_b", "200000002"),
                ]
            )
        }


def lote(
    conn: Connection,
    gestor: Pessoa,
    mes: date,
    premios: list[tuple[UUID | None, int]],
    fonte: str = "premio_aceito_xls",
) -> UUID:
    """Carrega um snapshot fictício ativo para testar o cálculo separadamente da importação."""
    importacao: UUID = conn.execute(
        text("""
            INSERT INTO importacoes_producao
                (tenant_id, fonte, referencia, situacao, confirmado_em, importado_por)
            VALUES (:t, CAST(:f AS fonte_producao), :mes, 'ativo', now(), :gestor)
            RETURNING id
        """),
        {"t": gestor.tenant, "f": fonte, "mes": mes, "gestor": gestor.id},
    ).scalar_one()
    for linha, (corretor, premio) in enumerate(premios):
        params = {
            "t": gestor.tenant,
            "lote": importacao,
            "c": corretor,
            "mes": mes,
            "p": premio,
            "linha": linha,
        }
        if fonte == "bi_xlsx":
            conn.execute(
                text("""
                INSERT INTO producao_corretor (tenant_id, importacao_id, corretor_id,
                    linha_origem, nome_origem, produto, periodo, realizado)
                VALUES (:t, :lote, :c, :linha, 'Fictícia', 'total', 'ano', :p)
            """),
                params,
            )
        else:
            conn.execute(
                text("""
                INSERT INTO premio_aceito_corretor (tenant_id, importacao_id, corretor_id,
                    competencia, produto, premio, parcelas, apolices)
                VALUES (:t, :lote, :c, :mes, 'total', :p, 1, 1)
            """),
                params,
            )
    return importacao


def calcular(
    conn: Connection, gestor: Pessoa, mes: date | None = None, hoje: date = date(2026, 12, 10)
) -> tuple[int, ...]:
    row = conn.execute(
        text("SELECT * FROM alertas_calcular(:tenant, :mes, true, :hoje)"),
        {"tenant": gestor.tenant, "mes": mes, "hoje": hoje},
    ).one()
    return tuple(row)


def lista(cliente: TestClient, pessoa: Pessoa, **filtros: str) -> list[dict[str, Any]]:
    entrar(cliente, pessoa)
    resposta = cliente.get(BASE, params=filtros)
    assert resposta.status_code == 200, resposta.text
    return cast(list[dict[str, Any]], resposta.json()["itens"])


def test_publicacao_dispara_parada_e_protege_carteira(
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    carteira: dict[str, UUID],
    caplog: pytest.LogCaptureFixture,
) -> None:
    with owner_engine.begin() as conn:
        lote(conn, equipe["gestor"], date(2026, 8, 1), [(carteira["a"], 9000)])
    with novo_cliente() as cliente:
        entrar(cliente, equipe["administrativo"])
        arquivo = xls(documento=DOC_X, premio="-50,00", segurado=MARCADOR)
        previa = carregar(cliente, "PremioAceito_2026-10.xls", arquivo)
        assert confirmar(cliente, previa) == 200
        alertas = lista(cliente, equipe["comercial"])
        assert len(alertas) == 1
        assert alertas[0]["tipo"] == "parada"
        assert alertas[0]["valor_atual"] == -200
        assert alertas[0]["corretor"]["id"] == str(carteira["a"])
        assert all(dado not in str(alertas) + caplog.text for dado in (DOC_X, MARCADOR))
        assert lista(cliente, equipe["comercial_b"]) == []
        assert lista(cliente, equipe["gestor_t2"]) == []


def test_competencia_e_comparacoes_com_historico(
    owner_engine: Engine, equipe: dict[str, Pessoa], carteira: dict[str, UUID]
) -> None:
    gestor = equipe["gestor"]
    a, b = carteira["a"], carteira["b"]
    with owner_engine.begin() as conn:
        lote(conn, gestor, MAR_26, [(a, 10000), (b, 400)])
        lote(conn, gestor, date(2027, 2, 1), [(a, 7000), (b, 1200)])
        lote(conn, gestor, MAR_27, [(a, 8000), (b, 0), (None, 10000)])
        lote(conn, gestor, date(2026, 12, 1), [(a, 50000)], "bi_xlsx")
        lote(conn, gestor, MAR_27, [(a, 8000)], "bi_xlsx")
        assert calcular(conn, gestor, MAR_26) == (0, 0, 0)
        assert calcular(conn, gestor, hoje=date(2027, 4, 9)) == (0, 0, 0)
        assert calcular(conn, gestor, hoje=date(2027, 4, 10)) == (1, 0, 0)
        assert calcular(conn, gestor, hoje=date(2027, 4, 10)) == (0, 0, 0)
        lote(conn, gestor, MAR_26, [(a, 10000)], "bi_xlsx")
        assert calcular(conn, gestor, hoje=date(2027, 4, 10)) == (1, 0, 0)
    with novo_cliente() as cliente:
        alertas = lista(cliente, gestor, competencia="2027-03-01")
        assert {a["tipo"] for a in alertas} == {"queda_mes_ano_anterior", "queda_acumulado_ano"}
        for alerta in alertas:
            assert alerta["corretor"]["id"] == str(a)
            assert alerta["variacao"] == -0.20
            assert alerta["urgencia"] == "normal"


def test_virada_resolucao_e_descarte(
    owner_engine: Engine, equipe: dict[str, Pessoa], carteira: dict[str, UUID]
) -> None:
    gestor, comercial = equipe["gestor"], equipe["comercial"]
    a, b = carteira["a"], carteira["b"]
    with owner_engine.begin() as conn:
        lote(conn, gestor, date(2026, 8, 1), [(a, 12000), (b, 14000)])
        lote(conn, gestor, OUT, [])
        assert calcular(conn, gestor, OUT) == (2, 0, 0)
        assert calcular(conn, gestor, NOV) == (0, 0, 0)
    with novo_cliente() as cliente:
        [alerta_a] = lista(cliente, comercial)
        [alerta_b] = lista(cliente, equipe["comercial_b"])
        rota_a, rota_b = f"{BASE}/{alerta_a['id']}", f"{BASE}/{alerta_b['id']}"
        assert cliente.patch(rota_a, json={"situacao": "visto"}).status_code == 404
        assert cliente.patch(rota_b, json={"situacao": "visto"}).status_code == 200
        assert (
            cliente.patch(
                rota_b, json={"situacao": "descartado", "motivo": "fora_do_catalogo"}
            ).status_code
            == 422
        )
        assert (
            cliente.patch(rota_b, json={"situacao": "descartado", "motivo": "sazonal"}).status_code
            == 200
        )
        entrar(cliente, comercial)
        assert cliente.patch(rota_a, json={"situacao": "visto"}).status_code == 200
        with owner_engine.begin() as conn:
            assert calcular(conn, gestor, OUT) == (0, 0, 0)
            lote(conn, gestor, NOV, [])
            assert calcular(conn, gestor, NOV) == (1, 1, 0)
        [a_nov] = lista(cliente, comercial)
        assert (a_nov["id"], a_nov["competencia"], a_nov["situacao"]) == (
            alerta_a["id"],
            str(NOV),
            "visto",
        )
        [b_nov] = lista(cliente, equipe["comercial_b"], competencia=str(NOV))
        assert b_nov["id"] != alerta_b["id"]
        with owner_engine.begin() as conn:
            conn.execute(
                text("""
                UPDATE importacoes_producao SET situacao = 'substituido'
                WHERE tenant_id = :tenant AND referencia = :mes
            """),
                {"tenant": gestor.tenant, "mes": NOV},
            )
            lote(conn, gestor, NOV, [(a, 5000)])
            assert calcular(conn, gestor, NOV) == (0, 1, 1)
        [resolvido] = lista(cliente, comercial)
        assert resolvido["situacao"] == "resolvido"
        assert cliente.patch(rota_a, json={"situacao": "visto"}).status_code == 409


@pytest.mark.parametrize(
    "payload",
    [
        {"situacao": "tratado"},
        {"situacao": "tratado", "acao": "inventada"},
        {"situacao": "tratado", "acao": "ligou", "motivo": "sazonal"},
        {"situacao": "descartado"},
        {"situacao": "descartado", "motivo": "outro", "acao": None},
        {"situacao": "visto", "motivo": "sazonal"},
        {"situacao": "visto", "acao": "ligou"},
    ],
)
def test_campos_por_situacao(equipe: dict[str, Pessoa], payload: dict[str, str | None]) -> None:
    with novo_cliente() as cliente:
        entrar(cliente, equipe["comercial"])
        assert cliente.patch(f"{BASE}/{equipe['comercial'].id}", json=payload).status_code == 422


def test_gestao_externo_urgencia_e_privilegios(
    owner_engine: Engine, app_engine: Engine, equipe: dict[str, Pessoa], carteira: dict[str, UUID]
) -> None:
    tenant = equipe["gestor"].tenant
    a = carteira["a"]
    corretor = Pessoa(owner_engine, tenant, "externo@exemplo.test", "corretor", corretor_id=a)
    with owner_engine.begin() as conn:
        conn.execute(
            text("""
            INSERT INTO alertas_comerciais (tenant_id, corretor_id, tipo, competencia,
                                           limiar_aplicado)
            VALUES (:t, :a, 'parada', :mes, '{}'), (:t, :b, 'parada', :mes, '{}')
        """),
            {"t": tenant, "a": a, "b": carteira["b"], "mes": OUT},
        )
        conn.execute(
            text("""
            INSERT INTO alertas_comerciais (tenant_id, corretor_id, tipo, competencia,
                        urgencia, vencimento, referencia_renovacao, marco_dias, limiar_aplicado)
            VALUES (:t, :a, 'renovacao_valor_alto', :mes,
                    'alta', :vencimento, 'hash-ficticio', 90, '{}')
        """),
            {"t": tenant, "a": a, "mes": NOV, "vencimento": date(2026, 11, 20)},
        )
        # Os alertas reais sempre contêm a configuração usada, inclusive nos tipos futuros.
        conn.execute(
            text("""
            UPDATE alertas_comerciais a SET limiar_aplicado = to_jsonb(l)
            FROM alertas_limiares l WHERE (l.tenant_id, l.tipo) = (a.tenant_id, a.tipo)
        """)
        )
    with app_engine.begin() as conn:
        contexto(conn, tenant, corretor.token)
        assert conn.execute(text("SELECT count(*) FROM alertas_comerciais")).scalar_one() == 0
        assert conn.execute(text("SELECT count(*) FROM alertas_limiares")).scalar_one() == 0
        contexto(conn, tenant, equipe["comercial"].token)
        assert conn.execute(text("SELECT count(*) FROM alertas_comerciais")).scalar_one() == 2
        assert erro_sql(conn, "UPDATE alertas_comerciais SET situacao = 'visto'") == "42501"
        assert erro_sql(
            conn, "SELECT * FROM alertas_calcular(app_current_tenant(), NULL, true)"
        ) == ("42501")
    with novo_cliente() as cliente:
        entrar(cliente, corretor)
        assert cliente.get(BASE).status_code == 403
        itens = lista(cliente, equipe["administrativo"])
        assert [a["urgencia"] for a in itens] == ["alta", "normal", "normal"]
        assert cliente.get(BASE + "/resumo").json() == {
            "por_tipo": {"parada": 2, "renovacao_valor_alto": 1},
            "urgencia_alta": 1,
        }
        rota = f"{BASE}/{itens[0]['id']}"
        assert cliente.patch(rota, json={"situacao": "visto"}).status_code == 403
        entrar(cliente, equipe["comercial"])
        assert cliente.patch(rota, json={"situacao": "tratado", "acao": "ligou"}).status_code == 409
        assert cliente.patch(rota, json={"situacao": "visto"}).status_code == 200
        resposta = cliente.patch(rota, json={"situacao": "tratado", "acao": "ligou"})
        assert resposta.status_code == 200 and resposta.json()["acao"] == "ligou"


def test_limiar_auditado_validacao_e_trava(
    owner_engine: Engine, equipe: dict[str, Pessoa], carteira: dict[str, UUID]
) -> None:
    gestor = equipe["gestor"]
    tipo = "queda_mes_ano_anterior"
    a = carteira["a"]
    with owner_engine.begin() as conn:
        lote(conn, gestor, date(2026, 10, 1), [(a, 8000)])
        lote(conn, gestor, date(2025, 10, 1), [(a, 10000)])
        assert calcular(conn, gestor, OUT) == (1, 0, 0)
    with novo_cliente() as cliente:
        entrar(cliente, equipe["comercial"])
        rota = f"{BASE}/limiares/{tipo}"
        dados = {"ativo": True, "limiar": "0.30"}
        assert len(cliente.get(BASE + "/limiares").json()) == 7
        assert cliente.put(rota, json=dados).status_code == 403
        assert cliente.post(BASE + "/recalcular").status_code == 403
        entrar(cliente, gestor)
        assert (
            cliente.put(BASE + "/limiares/sinistralidade_alta", json={"ativo": True}).status_code
            == 409
        )
        assert cliente.put(rota, json={**dados, "limiar": 2}).status_code == 422
        assert cliente.put(rota, json=dados).status_code == 200
        [alerta] = lista(cliente, gestor, tipo=tipo)
        assert alerta["limiar_aplicado"]["limiar"] == 0.20
        assert cliente.get(BASE, params={"competencia": "2026-10-02"}).status_code == 422
        with owner_engine.begin() as conn:
            assert conn.execute(
                text("""
                SELECT antes->>'limiar', depois->>'limiar'
                FROM auditoria_alertas WHERE evento = 'limiar'
            """)
            ).one() == ("0.2000", "0.3000")
            conn.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:chave, 0))"),
                {"chave": f"alertas:{gestor.tenant}"},
            )
            assert cliente.post(
                BASE + "/recalcular", json={"competencia": str(OUT)}
            ).status_code == (409)
        resposta = cliente.post(BASE + "/recalcular", json={"competencia": str(OUT)})
        assert resposta.status_code == 200, resposta.text
        assert resposta.json() == {"gerados": 0, "atualizados": 0, "resolvidos": 1}
    assert cli(["alertas-gerar", "--tenant", str(gestor.tenant), "--competencia", "2026-10"]) == 0


def test_tenants_atribuicao_e_retencao(
    owner_engine: Engine, equipe: dict[str, Pessoa], carteira: dict[str, UUID]
) -> None:
    gestor, outro = equipe["gestor"], equipe["gestor_t2"]
    a = carteira["a"]
    with owner_engine.begin() as conn:
        a_distribuir: UUID = conn.execute(
            text("""
                INSERT INTO usuarios (tenant_id, email, nome, papel, senha_hash, ativo, sistema)
                VALUES (:t, 'a-distribuir@sistema.invalid',
                        'A distribuir', 'comercial', '!sem-login', true, true)
                RETURNING id
            """),
            {"t": outro.tenant},
        ).scalar_one()
        b = inserir_corretor(
            conn, outro.tenant, a_distribuir, "300000003", etapa="ativo", susep="9001"
        )
        for pessoa, corretor in ((gestor, a), (outro, b)):
            lote(conn, pessoa, date(2026, 8, 1), [(corretor, 9000)])
            lote(conn, pessoa, OUT, [])
            assert calcular(conn, pessoa, OUT) == (1, 0, 0)
    with novo_cliente() as cliente:
        [alerta_a] = lista(cliente, gestor)
        [alerta_b] = lista(cliente, outro)
        assert alerta_a["corretor"]["id"] == str(a)
        assert alerta_b["corretor"]["id"] == str(b)
        assert alerta_b["responsavel"]["nome"] == "A distribuir"
        with owner_engine.begin() as conn:
            contexto(conn, gestor.tenant, gestor.token)
            conn.execute(
                text("UPDATE corretores SET responsavel_id = :u WHERE id = :id"),
                {"u": equipe["comercial_b"].id, "id": a},
            )
        assert lista(cliente, equipe["comercial"]) == []
        assert lista(cliente, equipe["comercial_b"])[0]["id"] == alerta_a["id"]
        with owner_engine.begin() as conn:
            conn.execute(text("UPDATE corretores SET etapa = 'inativo' WHERE id = :id"), {"id": a})
            assert calcular(conn, gestor, OUT) == (0, 0, 1)
            conn.execute(
                text("""
                UPDATE alertas_comerciais SET atualizado_em = now() - interval '25 months'
                WHERE id = :id
            """),
                {"id": alerta_a["id"]},
            )
            assert calcular(conn, gestor, OUT) == (0, 0, 0)
        assert lista(cliente, gestor) == []
        assert lista(cliente, outro)[0]["id"] == alerta_b["id"]
