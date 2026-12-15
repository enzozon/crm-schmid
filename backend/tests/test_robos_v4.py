"""Spec 035. Dados fictícios do portal e dos dois tenants."""

import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, Row, text
from sqlalchemy.exc import DBAPIError

from app.robos import batimento
from tests.test_producao_db import Pessoa, entrar
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import interno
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
        db.execute(
            text("""INSERT INTO pedido_seguradoras(tenant_id,pedido_id,seguradora,cnpj)
            SELECT tenant_id,pedido_id,'bradesco',cnpj FROM pedido_seguradoras WHERE id=:id"""),
            {"id": par},
        )
        db.execute(
            text("""UPDATE seguradora_config SET requisitos='{"documentos":["outro"]}'
            WHERE seguradora='bradesco'""")
        )
        for ordem in (1, 2):
            db.execute(
                text("""INSERT INTO pedido_documentos(tenant_id,pedido_id,tipo,storage_chave,
                mime,tamanho,sha256,socio_id,situacao) SELECT tenant_id,pedido_id,'socio_rg',
                id::text,'application/pdf',1,sha256('teste'),id,'ok' FROM pedido_socios
                WHERE ordem=:ordem"""),
                {"ordem": ordem},
            )
            assert ("documento:socio_rg" in faltas()) == (ordem == 1)
            assert "documento:outro" not in faltas()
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


def test_selecao_e_pausa(par: str, equipe: dict[str, Pessoa], owner_engine: Engine) -> None:
    gestor, adm, comercial, outro = (
        interno(equipe[k]) for k in ("gestor", "administrativo", "comercial", "gestor_t2")
    )
    pausa = "/robos/excelsior/pausa"
    disparo = "/robos/excelsior/disparar"
    selecionado = {"par_ids": [par]}
    invalidos: list[dict[str, list[str]] | None] = [
        None,
        {},
        {"par_ids": []},
        {"par_ids": [par] * 101},
    ]
    for corpo in invalidos:
        assert adm.post(disparo, json=corpo).status_code == 422
    for client in (adm, comercial):
        assert client.put(pausa, json={"motivo": "teste"}).status_code == 403
    assert gestor.put(pausa, json={"motivo": "  "}).status_code == 422
    assert gestor.put(pausa, json={"motivo": "manutenção"}).status_code == 204
    pausado = adm.post(disparo, json=selecionado)
    assert pausado.status_code == 409 and pausado.json() == {"detail": "robo_pausado"}
    cartas = {c["robo"]: c for c in adm.get("/robos").json()}
    assert cartas["excelsior"]["pausado_motivo"] == "manutenção"
    assert cartas["excelsior"]["envio_real"] is False
    assert cartas["canario"]["pausado_motivo"] is None
    with owner_engine.begin() as db:
        assert (
            db.scalar(text("SELECT count(*) FROM auditoria_cadastro WHERE acao='robo_pausar'")) == 1
        )
    recusa = adm.post(f"/cadastros/pares/{par}/robo")
    assert recusa.status_code == 409 and recusa.json()["detail"] == "robo_pausado"
    assert (
        outro.post(disparo, json=selecionado).json()["ignorados"][0]["motivo"]
        == "par_nao_encontrado"
    )
    assert gestor.put(pausa, json={"motivo": None}).status_code == 204
    with owner_engine.begin() as db:
        db.execute(text("UPDATE pedido_seguradoras SET status='pendente'"))
    assert adm.post(disparo, json=selecionado).json()["ignorados"][0]["motivo"] == "status_invalido"
    with owner_engine.begin() as db:
        assert not db.scalar(text("SELECT count(*) FROM robo_execucoes"))
        db.execute(text("UPDATE pedido_seguradoras SET status='pronto_para_envio'"))
    assert adm.post(disparo, json=selecionado).json() == {"disparados": 1, "ignorados": []}


def test_link_rotacao(
    par: str,
    equipe: dict[str, Pessoa],
    portal: TestClient,
    owner_engine: Engine,
    caplog: pytest.LogCaptureFixture,
) -> None:
    with owner_engine.begin() as db:
        pedido = db.scalar(text("SELECT pedido_id FROM pedido_seguradoras WHERE id=:p"), {"p": par})
    url = f"/cadastros/pedidos/{pedido}/link"
    assert interno(equipe["comercial"]).post(url).status_code == 403
    assert interno(equipe["gestor_t2"]).post(url).status_code == 404
    tokens = []
    for papel in ("gestor", "administrativo"):
        resposta = interno(equipe[papel]).post(url)
        assert resposta.status_code == 201
        token = resposta.json()["link"].split("/cadastro/completar#")[1]
        assert portal.post("/publico/completar/ler", json={"token": token}).status_code == 200
        tokens.append(token)
    assert portal.post("/publico/completar/ler", json={"token": tokens[0]}).status_code == 422
    with owner_engine.begin() as db:
        audit = (
            db.execute(
                text(
                    "SELECT to_jsonb(a)::text FROM auditoria_cadastro a "
                    "WHERE acao='pedido_gerar_link'"
                )
            )
            .scalars()
            .all()
        )
        assert len(audit) == 2
        assert all(t not in str(audit) and t not in caplog.text for t in tokens)
        db.execute(text("UPDATE pedido_seguradoras SET status='cancelado'"))
    assert interno(equipe["gestor"]).post(url).status_code == 422


def test_versao_do_release(tmp_path: Path) -> None:
    sha = "abcdef0123456789" * 2 + "abcdef01"
    release = tmp_path / "releases" / sha
    arquivo = release / "backend" / "app" / "robos" / "batimento.py"
    arquivo.parent.mkdir(parents=True)
    arquivo.touch()
    horario = datetime(2026, 12, 16, 1, tzinfo=UTC).timestamp()
    os.utime(release, (horario, horario))
    atual = tmp_path / "current"
    atual.symlink_to(release, target_is_directory=True)
    assert batimento.versao_do_release(atual / arquivo.relative_to(release)) == "2026-12-15 abcdef0"
    assert batimento.versao_do_release(tmp_path / "backend" / "app.py") is None


def test_versao_da_api_e_worker_antigo(
    owner_engine: Engine, equipe: dict[str, Pessoa], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(batimento, "VERSAO", "2026-12-15 abcdef0")
    batimento.bater(owner_engine, "mapfre", "ok")
    gestor = interno(equipe["gestor"])

    def cartao() -> dict[str, Any]:
        return next(c for c in gestor.get("/robos").json() if c["robo"] == "mapfre")

    assert cartao()["versao"] == {"data": "2026-12-15", "codigo": "abcdef0", "atual": True}
    monkeypatch.setattr(batimento, "VERSAO", "2026-12-15 0123456")
    assert cartao()["versao"]["atual"] is False
    with owner_engine.begin() as db:
        db.execute(text("SELECT robo_bater('mapfre','ok',NULL,'ciclo')"))
    assert cartao()["versao"] is None
