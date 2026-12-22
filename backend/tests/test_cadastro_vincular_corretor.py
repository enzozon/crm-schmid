# ruff: noqa: F811  (fixture de integração importada de test_cadastro_db)
"""CLI cadastros-vincular-corretor (D8): preenche corretor_id nulo em pedidos importados."""

import json
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import Engine, text

from app.cadastros.vincular_corretor import vincular_corretores
from app.cli import main
from tests.test_cadastro_db import CNPJ_A, CNPJ_B, Cad, cnpj_ficticio, criar, dados, portal_para
from tests.test_cadastro_db import cad as fixture_cad  # noqa: F401

CNPJ_C = cnpj_ficticio("111222330001")
CNPJ_D = cnpj_ficticio("444555660001")


def _pedido(
    owner: Engine,
    publico: Engine,
    cnpj: str,
    seguradoras: tuple[str, ...],
    *,
    origem: str = "importado",
    status: str = "solicitado",
    corretor_id: UUID | None = None,
) -> UUID:
    protocolo = criar(publico, dados(cnpj=cnpj, seguradoras=seguradoras))
    with owner.begin() as conn:
        pedido: UUID = conn.execute(
            text("""
                UPDATE pedidos_cadastro
                   SET origem = :o, corretor_id = :c
                 WHERE protocolo = :p
             RETURNING id
            """),
            {"o": origem, "c": corretor_id, "p": protocolo},
        ).scalar_one()
        conn.execute(
            text("""
                UPDATE pedido_seguradoras
                   SET status = CAST(:s AS status_pedido_seguradora)
                 WHERE pedido_id = :p
            """),
            {"s": status, "p": pedido},
        )
    return pedido


def _corretor(
    owner: Engine,
    tenant: UUID,
    responsavel: UUID,
    cnpj: str,
    *,
    nome: str = "Corretora Ficticia",
    anonimizado: bool = False,
) -> UUID:
    with owner.begin() as conn:
        corretor_id: UUID = conn.execute(
            text("""
                INSERT INTO corretores (
                    tenant_id, tipo, documento, nome, responsavel_id, anonimizado_em
                ) VALUES (
                    :t, 'pj', :d, :n, :r, CASE WHEN :anon THEN now() ELSE NULL END
                ) RETURNING id
            """),
            {"t": tenant, "d": cnpj, "n": nome, "r": responsavel, "anon": anonimizado},
        ).scalar_one()
        return corretor_id


def _rodar(tenant: UUID | str, capsys: pytest.CaptureFixture[str], *extra: str) -> Any:
    assert main(["cadastros-vincular-corretor", "--tenant", str(tenant), *extra]) == 0
    captura = capsys.readouterr()
    for segredo in (CNPJ_A, CNPJ_B, CNPJ_C, CNPJ_D, "Ficticia"):
        assert segredo not in captura.out + captura.err
    return json.loads(captura.out)


def test_vincular_corretor_dry_run_idempotente_isolamento_e_gatilhos(
    fixture_cad: Cad,
    owner_engine: Engine,
    publico_engine: Engine,
    capsys: pytest.CaptureFixture[str],
) -> None:
    t = fixture_cad.tenant
    r = fixture_cad.com.id

    corretor_a = _corretor(owner_engine, t, r, CNPJ_A, nome="Ficticia A")
    corretor_b = _corretor(owner_engine, t, r, CNPJ_B, nome="Ficticia B")
    _corretor(owner_engine, t, r, CNPJ_C, nome="Ficticia C", anonimizado=True)

    with owner_engine.begin() as conn:
        conn.execute(
            text("""
                INSERT INTO seguradora_config (tenant_id, seguradora, valores_fixos, requisitos)
                VALUES (:t, 'metlife', '{}'::jsonb, '{"campos": [], "documentos": []}'::jsonb)
            """),
            {"t": t},
        )

    # 1. Importado sem vínculo com corretor válido -> deve vincular
    ped_a = _pedido(owner_engine, publico_engine, CNPJ_A, ("excelsior", "metlife"))
    # 2. Importado sem vínculo com corretor anonimizado -> não vincula
    ped_c = _pedido(owner_engine, publico_engine, CNPJ_C, ("excelsior",))
    # 3. Importado que JÁ tem vínculo (apontando para corretor_b) -> nunca troca
    ped_b_ja_vinculado = _pedido(
        owner_engine, publico_engine, CNPJ_D, ("excelsior",), corretor_id=corretor_b
    )
    # 4. Pedido do portal sem vínculo -> fora do escopo (só importados)
    ped_portal = _pedido(
        owner_engine, publico_engine, CNPJ_B, ("bradesco",), origem="portal", status="pendente"
    )

    # Outro tenant com o mesmo CNPJ_A não interfere nem é alterado
    portal_para(owner_engine, fixture_cad.tenant2)
    ped_t2 = _pedido(owner_engine, publico_engine, CNPJ_A, ("excelsior",))

    # Registra ação pendente da MetLife e histórico prévio para provar que gatilhos
    # em UPDATE de pedidos_cadastro não bloqueiam nem alteram status ou histórico.
    with owner_engine.begin() as conn:
        conn.execute(
            text("""
                INSERT INTO metlife_acoes (
                    tenant_id, par_id, usuario_id, acao, fonte, parametros, situacao
                )
                SELECT tenant_id, id, :u, 'validar_documentos', repeat('a', 64), '{}'::jsonb,
                       'pendente'
                  FROM pedido_seguradoras
                 WHERE pedido_id = :p AND seguradora = 'metlife'
            """),
            {"p": ped_a, "u": fixture_cad.gestor.id},
        )
        pares_antes = conn.execute(
            text("""
                SELECT id, seguradora, status::text, atualizado_em
                  FROM pedido_seguradoras
                 WHERE pedido_id = :p
                 ORDER BY seguradora
            """),
            {"p": ped_a},
        ).all()
        hist_antes = conn.execute(
            text("""
                SELECT h.id, h.par_id, h.de::text, h.para::text, h.origem, h.observacao
                  FROM pedido_historico h
                  JOIN pedido_seguradoras s ON s.id = h.par_id
                 WHERE s.pedido_id = :p
                 ORDER BY h.id
            """),
            {"p": ped_a},
        ).all()

    simulado = _rodar(t, capsys, "--dry-run")
    assert simulado == {
        "dry_run": True,
        "sem_vinculo": 2,
        "vinculados": 1,
        "sem_corretor": 1,
        "ambiguos": 0,
        "pedidos": [str(ped_a)],
    }
    with owner_engine.connect() as conn:
        assert (
            conn.scalar(
                text("SELECT corretor_id FROM pedidos_cadastro WHERE id = :p"), {"p": ped_a}
            )
            is None
        )
        assert (
            conn.scalar(
                text("SELECT count(*) FROM auditoria_cadastro WHERE acao = 'vincular_corretor'")
            )
            == 0
        )

    real = _rodar("Schmid", capsys)
    assert real == {
        "dry_run": False,
        "sem_vinculo": 2,
        "vinculados": 1,
        "sem_corretor": 1,
        "ambiguos": 0,
        "pedidos": [str(ped_a)],
    }

    with owner_engine.connect() as conn:
        assert (
            conn.scalar(
                text("SELECT corretor_id FROM pedidos_cadastro WHERE id = :p"), {"p": ped_a}
            )
            == corretor_a
        )
        assert (
            conn.scalar(
                text("SELECT corretor_id FROM pedidos_cadastro WHERE id = :p"), {"p": ped_c}
            )
            is None
        )
        assert (
            conn.scalar(
                text("SELECT corretor_id FROM pedidos_cadastro WHERE id = :p"),
                {"p": ped_b_ja_vinculado},
            )
            == corretor_b
        )
        assert (
            conn.scalar(
                text("SELECT corretor_id FROM pedidos_cadastro WHERE id = :p"), {"p": ped_portal}
            )
            is None
        )
        assert (
            conn.scalar(
                text("SELECT corretor_id FROM pedidos_cadastro WHERE id = :p"), {"p": ped_t2}
            )
            is None
        )

        # Prova: status e histórico não mudam após UPDATE em pedidos_cadastro.
        pares_depois = conn.execute(
            text("""
                SELECT id, seguradora, status::text, atualizado_em
                  FROM pedido_seguradoras
                 WHERE pedido_id = :p
                 ORDER BY seguradora
            """),
            {"p": ped_a},
        ).all()
        hist_depois = conn.execute(
            text("""
                SELECT h.id, h.par_id, h.de::text, h.para::text, h.origem, h.observacao
                  FROM pedido_historico h
                  JOIN pedido_seguradoras s ON s.id = h.par_id
                 WHERE s.pedido_id = :p
                 ORDER BY h.id
            """),
            {"p": ped_a},
        ).all()
        assert pares_depois == pares_antes
        assert hist_depois == hist_antes

        auditorias = conn.execute(
            text("""
                SELECT tenant_id, acao, pedido_id
                  FROM auditoria_cadastro
                 WHERE acao = 'vincular_corretor'
            """)
        ).all()
        assert [tuple(a) for a in auditorias] == [(t, "vincular_corretor", ped_a)]

    # Idempotente: reexecutar não altera nada nem gera nova linha de auditoria.
    segundo = _rodar(t, capsys)
    assert segundo == {
        "dry_run": False,
        "sem_vinculo": 1,
        "vinculados": 0,
        "sem_corretor": 1,
        "ambiguos": 0,
        "pedidos": [],
    }
    with owner_engine.connect() as conn:
        assert (
            conn.scalar(
                text("SELECT count(*) FROM auditoria_cadastro WHERE acao = 'vincular_corretor'")
            )
            == 1
        )


def test_vincular_corretor_erros(
    fixture_cad: Cad,
    app_engine: Engine,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["cadastros-vincular-corretor", "--tenant", "Nao existe"]) == 3
    assert capsys.readouterr().err.strip() == "tenant_inexistente"

    with app_engine.begin() as conn:
        with pytest.raises(Exception, match="papel_invalido"):
            vincular_corretores(conn, str(fixture_cad.tenant), True)
