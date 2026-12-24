"""Spec 035. Dados fictícios do portal e dos dois tenants."""

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, Row, text
from sqlalchemy.exc import DBAPIError

from app.robos import batimento, excelsior
from tests.test_cadastro_db import _alembic
from tests.test_producao_db import Pessoa, entrar
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import interno
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites
from tests.test_robo_aceite_legado import IMPORTADO, LEGADO
from tests.test_robo_excelsior import _owner, falso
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
        ("em_analise", "falta_dado"),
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
        esperado = status if status == "envio_indeterminado" else None
        assert all(r.motivo == esperado for r in rows)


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
        assert (
            db.scalar(text("SELECT count(*) FROM auditoria_cadastro WHERE acao='robo_retomar'"))
            == 1
        )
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
        inicio = datetime.now(UTC)
        resposta = interno(equipe[papel]).post(url)
        assert resposta.status_code == 201
        expira = datetime.fromisoformat(resposta.json()["expira_em"])
        assert inicio <= expira - timedelta(days=7) <= datetime.now(UTC)
        with owner_engine.begin() as db:
            assert (
                db.scalar(
                    text("SELECT token_expira_em FROM pedidos_cadastro WHERE id=:id"),
                    {"id": pedido},
                )
                == expira
            )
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
    # mesmo commit com a pasta do release datada de outro dia: não é outra versão
    monkeypatch.setattr(batimento, "VERSAO", "2026-12-16 abcdef0")
    assert cartao()["versao"]["atual"] is True
    # a API não sabe a própria versão (fora de release): sem aviso
    monkeypatch.setattr(batimento, "VERSAO", None)
    assert cartao()["versao"] == {"data": "2026-12-15", "codigo": "abcdef0", "atual": True}
    with owner_engine.begin() as db:
        db.execute(text("SELECT robo_bater('mapfre','ok',NULL,'ciclo')"))
    assert cartao()["versao"] is None


def test_forms_legado_da_fila_ate_a_previa(
    par: str, equipe: dict[str, Pessoa], owner_engine: Engine
) -> None:
    _owner(owner_engine, IMPORTADO)
    _owner(owner_engine, LEGADO + ", itens='{termo}'")
    gestor = interno(equipe["gestor"])
    fila = "/robos/excelsior/fila"
    assert gestor.get(fila).json()[0]["etapa"] == "pronto"
    disparo = gestor.post("/robos/excelsior/disparar", json={"par_ids": [par]})
    assert disparo.status_code == 202 and disparo.json() == {"disparados": 1, "ignorados": []}
    assert excelsior.processar_um(owner_engine, falso) == "previa_pronta"
    assert gestor.get(fila).json()[0]["etapa"] == "previa"


def test_rotinas_sem_versao(
    equipe: dict[str, Pessoa], owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(batimento, "VERSAO", "2026-12-15 abcdef0")
    rotinas = ("backup", "canario", "bradesco")
    for rotina in rotinas:
        batimento.bater(owner_engine, rotina, "ok")
    cartoes = {c["robo"]: c for c in interno(equipe["gestor"]).get("/robos").json()}
    assert all(cartoes[r]["versao"] is None for r in rotinas)


def test_pausa_sem_config(
    equipe: dict[str, Pessoa], owner_engine: Engine, app_engine: Engine
) -> None:
    pessoa = equipe["gestor_t2"]
    with pytest.raises(DBAPIError) as erro, app_engine.begin() as db:
        entrar(db, pessoa)
        db.execute(text("SELECT robo_pausar('excelsior','teste')"))
    assert getattr(erro.value.orig, "sqlstate", None) == "P0002"
    assert (
        interno(pessoa).put("/robos/excelsior/pausa", json={"motivo": "teste"}).status_code == 404
    )
    with owner_engine.begin() as db:
        assert not db.scalar(
            text("SELECT count(*) FROM seguradora_config WHERE tenant_id=:t"), {"t": pessoa.tenant}
        )
        assert not db.scalar(
            text("SELECT count(*) FROM auditoria_cadastro WHERE acao='robo_pausar'")
        )


def test_etapas_simultaneas_e_selecao_de_outro_robo(
    par: str, equipe: dict[str, Pessoa], owner_engine: Engine
) -> None:
    gestor = interno(equipe["gestor"])
    with owner_engine.begin() as db:
        outros = db.execute(
            text("""INSERT INTO pedido_seguradoras(tenant_id,pedido_id,cnpj,seguradora,status)
          SELECT tenant_id,pedido_id,cnpj,v.seg,v.st::status_pedido_seguradora
          FROM pedido_seguradoras
          CROSS JOIN (VALUES ('bradesco','solicitado'), ('mapfre','enviado'),
            ('suhai','cancelado')) v(seg,st)
          WHERE id=:p RETURNING id,seguradora"""),
            {"p": par},
        ).all()
        abertos = db.scalar(
            text(
                "SELECT count(*) FROM pedido_seguradoras "
                "WHERE status NOT IN ('concluido','recusado','cancelado')"
            )
        )
    cartoes = gestor.get("/robos").json()
    etapas = [c["etapas"] for c in cartoes if c["etapas"] is not None]
    assert sum(sum(e.values()) for e in etapas) == abertos == 3
    assert [sum(e[k] for e in etapas) for k in ("pronto", "falta_dado", "esperando")] == [1, 1, 1]
    outro = str(next(r.id for r in outros if r.seguradora == "mapfre"))
    r = gestor.post("/robos/excelsior/disparar", json={"par_ids": [outro, par]})
    assert r.json() == {
        "disparados": 1,
        "ignorados": [{"par_id": outro, "motivo": "par_nao_encontrado"}],
    }
    assert str(_owner(owner_engine, "SELECT par_id FROM robo_execucoes").scalar_one()) == par


def test_em_analise_e_confirmar_planilha(
    par: str, equipe: dict[str, Pessoa], owner_engine: Engine, app_engine: Engine
) -> None:
    def hist(obs: str, origem: str) -> None:
        with owner_engine.begin() as db:
            db.execute(
                text("""INSERT INTO pedido_historico(tenant_id,par_id,de,para,origem,observacao)
                SELECT tenant_id,id,status,'em_analise',:o,:obs FROM pedido_seguradoras
                WHERE id=:id"""),
                {"o": origem, "obs": obs, "id": par},
            )
            db.execute(
                text("UPDATE pedido_seguradoras SET status='em_analise' WHERE id=:id"), {"id": par}
            )

    def linha() -> Row[Any]:
        with app_engine.begin() as db:
            entrar(db, equipe["gestor"])
            return db.execute(text("SELECT * FROM robos_pedidos('excelsior')")).one()

    def cartao() -> dict[str, int]:
        with app_engine.begin() as db:
            entrar(db, equipe["gestor"])
            rows = db.execute(
                text("SELECT etapa,count(*) n FROM robos_pedidos(NULL) GROUP BY etapa")
            )
            return {r.etapa: r.n for r in rows}

    with owner_engine.begin() as db:
        db.execute(text("DELETE FROM pedido_socios"))
        db.execute(text("UPDATE pedidos_cadastro SET socios_expurgados_em=now()"))
        db.execute(text("UPDATE seguradora_config SET requisitos='{}'"))
    hist("mudança manual", "interno")
    r = linha()
    assert (r.etapa, list(r.faltas)) == ("falta_dado", ["conferencia"])
    hist("conciliar_base:em_processo", "importacao")
    r = linha()
    assert (r.etapa, list(r.faltas)) == ("falta_dado", ["confirmar_planilha"])
    assert cartao() == {"falta_dado": 1}
    # a transição mais recente manda: volta a uma entrada comum
    hist("mudança manual", "interno")
    assert list(linha().faltas) == ["conferencia"]
    for status, esperado in (("enviado", "esperando"), ("envio_indeterminado", "esperando")):
        with owner_engine.begin() as db:
            db.execute(
                text("UPDATE pedido_seguradoras SET status=:s WHERE id=:id"),
                {"s": status, "id": par},
            )
        assert linha().etapa == esperado
        assert cartao() == {"esperando": 1}


def test_0061c_migracao_sobe_desce_sobe(owner_engine: Engine) -> None:
    for acao, revisao in (("downgrade", "0061b"), ("upgrade", "0061c")):
        resultado = _alembic(acao, revisao)
        assert resultado.returncode == 0, resultado.stderr
        corpo = str(
            _owner(
                owner_engine,
                "SELECT pg_get_functiondef('robos_pedidos(text)'::regprocedure)",
            ).scalar_one()
        )
        assert ("confirmar_planilha" in corpo) == (revisao == "0061c")


def test_0061_pausa_e_auditoria_no_downgrade(
    equipe: dict[str, Pessoa], owner_engine: Engine, app_engine: Engine
) -> None:
    def migrar(acao: str, revisao: str) -> None:
        resultado = _alembic(acao, revisao)
        assert resultado.returncode == 0, resultado.stderr

    def confirmacao() -> str:
        return str(
            _owner(
                owner_engine,
                "SELECT pg_get_functiondef('robo_confirmar_envio(uuid,uuid,bytea)'::regprocedure)",
            ).scalar_one()
        )

    migrar("downgrade", "0060")
    anterior = confirmacao()
    migrar("upgrade", "0061")
    with app_engine.begin() as db:
        entrar(db, equipe["gestor"])
        db.execute(text("SELECT * FROM robos_fila('excelsior')"))
        db.execute(text("SELECT par_id,dia FROM robos_preparados_semana(current_date)"))
        db.execute(
            text(
                "SELECT origem,id,robo,em,codigo,par_id,tentativas,seletores_falhos "
                "FROM robos_erros(30)"
            )
        )
        db.execute(text("SELECT robo_pausar('excelsior','manutenção')"))
    assert "robo_pausado" in confirmacao()
    for acao, revisao in (("downgrade", "0060"), ("upgrade", "0061")):
        migrar(acao, revisao)
        assert (
            _owner(
                owner_engine, "SELECT count(*) FROM auditoria_cadastro WHERE acao='robo_pausar'"
            ).scalar_one()
            == 1
        )
        if revisao == "0060":
            assert confirmacao() == anterior


def test_detalhe_do_canario_aceita_campos_de_outras_seguradoras(
    par: str, equipe: dict[str, Pessoa], owner_engine: Engine
) -> None:
    campos = [
        "#documento",
        "listaSucursais.json",
        "cadastro_completo",
        "continuar",
        "Inclua um Sócio",
    ]
    id_ = _owner(
        owner_engine,
        "SELECT robo_registrar_canario(:t, 'bradesco', 'falha', true, false, :c, NULL)",
        t=equipe["gestor"].tenant,
        c=[*campos, "ficticio@example.invalid", "<script>", "MARCADOR PRIVADO", "000.000.000-00"],
    ).scalar_one()
    resposta = interno(equipe["gestor"]).get(f"/robos/erros/canario/{id_}")

    assert resposta.status_code == 200
    assert resposta.json()["seletores_falhos"] == campos


def test_backup_informa_horario_do_timer(equipe: dict[str, Pessoa]) -> None:
    resposta = interno(equipe["gestor"]).post("/robos/backup/disparar")

    assert resposta.status_code == 409
    assert resposta.json() == {"detail": "Roda todos os dias às 12h30"}
