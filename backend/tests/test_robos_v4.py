"""Spec 035. Dados fictícios do portal e dos dois tenants."""

from typing import Any

import pytest
from sqlalchemy import Engine, Row, text
from sqlalchemy.exc import DBAPIError

from tests.test_producao_db import Pessoa, entrar
from tests.test_producao_db import equipe as equipe
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites
from tests.test_robo_excelsior import par as par


def test_etapas_e_isolamento(
    par: str, equipe: dict[str, Pessoa], app_engine: Engine, owner_engine: Engine
) -> None:
    def fila(papel: str) -> list[Row[Any]]:
        with app_engine.begin() as db:
            entrar(db, equipe[papel])
            return list(db.execute(text("SELECT * FROM robos_pedidos(NULL)")))

    assert not fila("gestor_t2") and not fila("comercial")
    assert [r.etapa for r in fila("administrativo")] == ["pronto"]
    for status, etapa in (
        ("solicitado", "falta_dado"),
        ("pendente", "falta_dado"),
        ("documentacao_incompleta", "falta_dado"),
        ("em_analise", "esperando"),
        ("enviado", "esperando"),
        ("envio_indeterminado", "esperando"),
        ("concluido", None),
        ("recusado", None),
        ("cancelado", None),
    ):
        with owner_engine.begin() as db:
            db.execute(
                text("UPDATE pedido_seguradoras SET status=:s WHERE id=:id"),
                {"s": status, "id": par},
            )
        rows = fila("gestor")
        assert [r.etapa for r in rows] == ([etapa] if etapa else [])
        assert all(r.situacao is None for r in rows)


def test_funcoes_recusam_comercial(par: str, equipe: dict[str, Pessoa], app_engine: Engine) -> None:
    for sql in (
        "SELECT robo_pausar('excelsior','teste')",
        "SELECT cadastro_pedido_gerar_link(:p,sha256('teste'))",
    ):
        with pytest.raises(DBAPIError) as erro, app_engine.begin() as db:
            entrar(db, equipe["comercial"])
            db.execute(text(sql), {"p": par})
        assert getattr(erro.value.orig, "sqlstate", None) == "42501"


def test_faltas_documentos(par: str, equipe: dict[str, Pessoa], owner_engine: Engine) -> None:
    with owner_engine.begin() as db:
        entrar(db, equipe["gestor"])

        def faltas() -> list[str]:
            return list(
                db.execute(text("SELECT faltas FROM robos_pedidos('excelsior')")).scalar_one()
            )

        db.execute(
            text("UPDATE pedido_seguradoras SET status='solicitado' WHERE id=:p"), {"p": par}
        )
        db.execute(
            text("""UPDATE seguradora_config SET requisitos=
          '{"documentos":["contrato",{"tipo":"comprovante_bancario"}]}'
          WHERE seguradora='excelsior'""")
        )
        assert faltas() == [
            "documento:contrato",
            "documento:socio_cpf",
            "documento:socio_rg",
            "documento:socio_susep",
        ]
        db.execute(text("DELETE FROM pedido_socios"))
        assert faltas() == ["socios", "documento:contrato"]
        db.execute(text("UPDATE pedidos_cadastro SET socios_expurgados_em=now()"))
        db.execute(
            text("""INSERT INTO pedido_documentos(tenant_id,pedido_id,tipo,storage_chave,
          mime,tamanho,sha256) SELECT tenant_id,id,'contrato','ficcao','application/pdf',1,
          sha256('teste') FROM pedidos_cadastro""")
        )
        for situacao in ("quarentena", "recusado", "ok"):
            db.execute(text("UPDATE pedido_documentos SET situacao=:s"), {"s": situacao})
            assert faltas() == (["conferencia"] if situacao == "ok" else ["documento:contrato"])
        db.execute(text("DELETE FROM pedido_aceites"))
        assert faltas() == ["aceite"]
