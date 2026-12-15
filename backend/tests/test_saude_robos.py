"""Spec 019. Sessões e dados fictícios, canário sem acesso à rede."""

import ast
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

from app.cli import main as cli
from app.robos import canario, excelsior
from app.robos.batimento import bater
from app.robos.catalogo import CATALOGO
from app.robos.rotas import orientacao
from tests.test_cadastro_db import cnpj_ficticio
from tests.test_producao_db import Pessoa, entrar
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import interno
from tests.test_publico_pedido import pedido
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites
from tests.test_robo_excelsior import par as par

RAIZ = Path(__file__).resolve().parents[2]


def test_robo_bater_etapa_so_bradesco(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as saida:
        cli(["robo-bater", "backup", "ok", "--etapa", "sessao"])
    assert saida.value.code == 2
    assert "só vale para o bradesco" in capsys.readouterr().err


def test_catalogo_cobre_paradas_e_categorias() -> None:
    codigos = set()
    for nome in ("excelsior", "finalizar"):
        arvore = ast.parse((RAIZ / f"backend/app/robos/{nome}.py").read_text())
        for no in ast.walk(arvore):
            if isinstance(no, ast.Call) and isinstance(no.func, ast.Name):
                if no.func.id == "_avancar":  # repassa o motivo para Parada
                    codigos.add(no.args[-1].value)  # type: ignore[attr-defined]
                elif no.func.id in ("Parada", "Indeterminado"):
                    codigo = no.args[-1]
                    if isinstance(codigo, ast.Name) and codigo.id == "motivo":
                        continue  # só dentro de _avancar, coberto acima
                    assert isinstance(codigo, ast.Constant)
                    codigos.add(codigo.value)
    shell = (RAIZ / "deploy/local/bradesco.sh").read_text()
    codigos.update(re.findall(r"(?:\) echo |motivo=|abrir_issue )([a-z_]+)", shell))
    codigos.discard("ok")
    assert codigos - set(CATALOGO) == set()


def test_orientacoes_tecnicas_distinguem_robos() -> None:
    arvore = ast.parse((RAIZ / "backend/app/robos/excelsior.py").read_text())
    classificador = next(
        no
        for no in ast.walk(arvore)
        if isinstance(no, ast.FunctionDef) and no.name == "_motivo_pagina"
    )
    devolvidos = {
        str(no.value.value)
        for no in ast.walk(classificador)
        if isinstance(no, ast.Return) and isinstance(no.value, ast.Constant)
    }
    assert devolvidos == {"seletor", "timeout", "site_fora", "tela"}
    for codigo in devolvidos:
        guia = orientacao(codigo, "excelsior")
        assert (guia.robo, guia.tipo) == ("excelsior", "tecnico")
        assert guia.como_corrigir != "Sem orientação cadastrada."
    for codigo in ("seletor", "timeout"):
        assert orientacao(codigo, "bradesco").robo == "bradesco"


def test_estado_e_limites(
    owner_engine: Engine, equipe: dict[str, Pessoa], monkeypatch: pytest.MonkeyPatch
) -> None:
    gestor = interno(equipe["gestor"])
    assert all(c["estado"] == "sem_dados" for c in gestor.get("/robos").json())
    monkeypatch.setenv("EXCELSIOR_URL", "http://127.0.0.1:8001/index.html")
    assert excelsior.main(["--uma-vez"]) == 0
    proxima = datetime.now(UTC) + timedelta(hours=1)
    bater(owner_engine, "bradesco", "ok", proxima)
    bater(owner_engine, "canario", "ok", proxima - timedelta(hours=1, minutes=11))
    bater(owner_engine, "backup", "erro", proxima)
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE robo_batimentos SET ultimo_em=now()-interval '27h' WHERE robo='bradesco'")
        )
    # keep-alive (spec 022) bate a etapa 'sessao': não esconde a coleta parada
    bater(owner_engine, "bradesco", "ok", proxima, "sessao")
    with pytest.raises(IntegrityError), owner_engine.begin() as conn:
        conn.execute(text("SELECT robo_bater('backup','ok',NULL,'sessao')"))
    cards = {c["robo"]: c for c in gestor.get("/robos").json()}
    assert cards["excelsior"]["estado"] == "no_ar"
    assert datetime.now(UTC) - datetime.fromisoformat(cards["excelsior"]["ultimo_batimento"]) < (
        timedelta(minutes=1)
    )
    assert cards["excelsior"]["proxima_execucao"] is None
    # spec 031: ciclo vazio (fila sem nada) bate, mas não vira rodada no histórico
    assert cards["excelsior"]["ultima_rodada"] is None
    assert cards["excelsior"]["dias_sem_falha"] is None
    assert cards["canario"]["estado"] == cards["bradesco"]["estado"] == "parado"
    assert cards["backup"]["estado"] == "com_erro"
    assert cards["backup"]["taxa_7d"] is None
    assert datetime.fromisoformat(cards["backup"]["proxima_execucao"]) == proxima


def test_taxas_detalhe_e_isolamento(
    par: str, equipe: dict[str, Pessoa], owner_engine: Engine
) -> None:
    gestor = interno(equipe["gestor"])
    outro = interno(equipe["gestor_t2"])
    with owner_engine.begin() as conn:
        params = {"t": equipe["gestor"].tenant, "par": par}
        conn.execute(
            text("""
            INSERT INTO robo_execucoes(tenant_id,par_id,situacao,previa,dados_sha256,previa_sha256,
                                       config_versao,expira_em)
            SELECT :t,:par,'previa_pronta','[]',sha256('a'),sha256('b'),1,now()
            FROM generate_series(1,3)
        """),
            params,
        )
        for codigo in ["tela", "telefone_ausente", "telefone_ausente", "banco_nao_encontrado"]:
            conn.execute(
                text(
                    "INSERT INTO robo_execucoes(tenant_id,par_id,situacao,motivo) "
                    "VALUES (:t,:par,'revisao_manual',:codigo)"
                ),
                {**params, "codigo": codigo},
            )
    cartao = next(c for c in gestor.get("/robos").json() if c["robo"] == "excelsior")
    assert cartao["taxa_7d"] == cartao["taxa_30d"] == 75
    erros = gestor.get("/robos/erros?tipo=dado").json()["itens"]
    banco = next(e for e in erros if e["codigo"] == "banco_nao_encontrado")
    caminho = "/robos/erros/execucao/" + banco["id"]
    detalhe = gestor.get(caminho).json()
    assert detalhe["como_corrigir"] == CATALOGO["banco_nao_encontrado"].como_corrigir
    assert detalhe["o_que_aconteceu"] == CATALOGO["banco_nao_encontrado"].o_que_aconteceu
    assert detalhe["par_id"] == par
    assert len(gestor.get("/robos/erros").json()["itens"]) == 1
    assert outro.get("/robos/erros?tipo=dado").json()["itens"] == []
    assert outro.get(caminho).status_code == 404


def test_erros_de_pagina_contam_como_falha_tecnica(
    par: str, equipe: dict[str, Pessoa], owner_engine: Engine
) -> None:
    with owner_engine.begin() as conn:
        params = {"t": equipe["gestor"].tenant, "par": par}
        conn.execute(
            text("""
            INSERT INTO robo_execucoes(tenant_id,par_id,situacao,previa,dados_sha256,previa_sha256,
                                       config_versao,expira_em)
            VALUES (:t,:par,'previa_pronta','[]',sha256('a'),sha256('b'),1,now())
        """),
            params,
        )
        for codigo in ["seletor", "timeout", "site_fora"]:
            conn.execute(
                text(
                    "INSERT INTO robo_execucoes(tenant_id,par_id,situacao,motivo) "
                    "VALUES (:t,:par,'revisao_manual',:codigo)"
                ),
                {**params, "codigo": codigo},
            )
    cartao = next(
        c for c in interno(equipe["gestor"]).get("/robos").json() if c["robo"] == "excelsior"
    )
    assert cartao["taxa_7d"] == cartao["taxa_30d"] == 25


def test_pedidos_consumo_expiracao_rls(
    owner_engine: Engine, app_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    gestor = interno(equipe["gestor"])
    outro = interno(equipe["gestor_t2"])
    url = "/robos/canario/disparar"
    assert outro.post(url).status_code == 423
    assert gestor.post("/robos/excelsior/pedidos").status_code == 404
    with ThreadPoolExecutor(2) as pool:
        respostas = list(pool.map(lambda _: interno(equipe["gestor"]).post(url), range(2)))
    assert sorted(r.status_code for r in respostas) == [202, 409]
    assert next(r.json() for r in respostas if r.status_code == 202) == {
        "disparados": 1,
        "ignorados": [],
    }
    with app_engine.begin() as conn:
        entrar(conn, equipe["gestor_t2"])
        assert conn.execute(text("SELECT id FROM robo_pedidos")).first() is None
    with owner_engine.begin() as conn:
        a = conn.execute(
            text(
                "SELECT tenant_id,usuario_id,seguradora FROM auditoria_cadastro "
                "WHERE acao='robo_pedir'"
            )
        ).one()
        assert tuple(a) == (equipe["gestor"].tenant, equipe["gestor"].id, "canario")
    assert canario.consumir_pedido(owner_engine, lambda: ["#documento"])
    assert not canario.consumir_pedido(owner_engine, lambda: [])
    cartao = next(c for c in gestor.get("/robos").json() if c["robo"] == "canario")
    assert cartao["estado"] == "com_erro" and not cartao["pedido_pendente"]
    assert gestor.post(url).status_code == 202
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE robo_pedidos SET criado_em=now()-interval '16min' WHERE situacao='pendente'"
            )
        )
    erros = gestor.get("/robos/erros").json()["itens"]
    assert {e["codigo"] for e in erros} == {"pedido_expirado", "canario_etapa1"}
    assert outro.get("/robos/erros").json()["itens"] == []
    assert gestor.post(url).status_code == 202


def test_bradesco_paginacao_sem_texto_livre(
    owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    gestor = interno(equipe["gestor"])
    assert gestor.post("/robos/bradesco/disparar").status_code == 202
    assert gestor.post("/producao/coletas").status_code == 409
    assert gestor.post("/robos/bradesco/disparar").status_code == 409
    with owner_engine.begin() as conn:
        conn.execute(
            text("""
            INSERT INTO coletas_bradesco (tenant_id,situacao,resumo,tentativas)
            SELECT :t,'erro','{"erro":"MARCADOR PRIVADO","codigo":"MARCADOR PRIVADO"}',3
            FROM generate_series(1,51)
        """),
            {"t": equipe["gestor"].tenant},
        )
        conn.execute(
            text("""
            INSERT INTO robo_canario_execucoes
            (tenant_id,seguradora,situacao,etapa1_ok,fixtures_ok,seletores_falhos,erro_resumo)
            VALUES (:t,'excelsior','falha',false,true,ARRAY['#documento','MARCADOR PRIVADO'],
                    'MARCADOR PRIVADO')
        """),
            {"t": equipe["gestor"].tenant},
        )
    pagina = gestor.get("/robos/erros", params={"robo": "bradesco"}).json()
    assert len(pagina["itens"]) == 50
    prox = gestor.get(
        "/robos/erros", params={"robo": "bradesco", "cursor": pagina["proximo"]}
    ).json()
    assert len(prox["itens"]) == 1 and prox["proximo"] is None
    assert prox["itens"][0]["id"] not in {e["id"] for e in pagina["itens"]}
    for robo in ("canario", "bradesco"):
        lista = gestor.get("/robos/erros", params={"robo": robo})
        item = lista.json()["itens"][0]
        detalhe = gestor.get(f"/robos/erros/{item['origem']}/{item['id']}")
        assert detalhe.status_code == 200 and "MARCADOR" not in lista.text + detalhe.text
        assert detalhe.json()["tentativas"] == (3 if robo == "bradesco" else None)
    assert interno(equipe["gestor_t2"]).get("/robos/erros").json()["itens"] == []
    assert gestor.get("/robos/erros?dias=31").status_code == 422
    assert gestor.get("/robos/erros?cursor=ruim").status_code == 422


def test_permissoes(equipe: dict[str, Pessoa], app_engine: Engine) -> None:
    for papel in ("administrativo", "comercial"):
        client = interno(equipe[papel])
        for caminho in ("/robos", "/robos/erros"):
            assert client.get(caminho).status_code == (200 if papel == "administrativo" else 403)
        assert client.get("/robos/catalogo").status_code == 200
        for robo in ("bradesco", "canario"):
            assert client.post(f"/robos/{robo}/disparar").status_code == 403
    with app_engine.begin() as conn:
        entrar(conn, equipe["comercial"])
        assert conn.execute(text("SELECT * FROM robos_saude()")).first() is None
        assert not conn.execute(
            text(
                "SELECT has_table_privilege('robo_batimentos','SELECT') "
                "OR has_function_privilege('robo_bater(text,text,timestamptz,text)',"
                "'EXECUTE')"
            )
        ).scalar_one()


def test_lote_com_recusa_e_clique_duplo(
    equipe: dict[str, Pessoa], portal: TestClient, owner_engine: Engine
) -> None:
    adm = interno(equipe["administrativo"])
    outro = interno(equipe["gestor_t2"])
    for i in range(3):
        dados = pedido(cnpj=cnpj_ficticio(f"1234567800{i:02d}"), seguradoras=("bradesco",))
        resposta = portal.post("/publico/pedidos", json=dados)
        assert resposta.status_code == 201, resposta.text
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE pedido_seguradoras SET status='pronto_para_envio'"))
        conn.execute(
            text("""
            DELETE FROM pedido_aceites WHERE pedido_id =
            (SELECT pedido_id FROM pedido_seguradoras ORDER BY atualizado_em,id OFFSET 1 LIMIT 1)
        """)
        )
    url = "/robos/bradesco_cadastro"
    fila = adm.get(url + "/fila").json()
    assert [p["situacao"] for p in fila] == ["esperando", "bloqueado", "esperando"]
    assert fila[1]["motivo"] == "sem_aceite"
    assert all(p["corretora"] == "Corretora Ficticia Ltda" and p["protocolo"] for p in fila)
    assert adm.get("/robos/bradesco/fila").json() == []
    assert outro.get(url + "/fila").json() == []
    assert outro.post(url + "/disparar").json() == {"disparados": 0, "ignorados": []}
    assert adm.get("/robos/semana").json()["esperando"] == 2
    cartas = {c["robo"]: c for c in adm.get("/robos").json()}
    assert (
        cartas["bradesco_cadastro"]["esperando"] == 2 and cartas["bradesco_cadastro"]["acionavel"]
    )
    assert cartas["bradesco"]["esperando"] == 0 and cartas["bradesco"]["bloqueio"]
    with ThreadPoolExecutor(2) as pool:
        respostas = list(
            pool.map(lambda _: interno(equipe["administrativo"]).post(url + "/disparar"), range(2))
        )
    assert [r.status_code for r in respostas] == [202, 202]
    segundo, primeiro = sorted([r.json() for r in respostas], key=lambda r: r["disparados"])
    assert primeiro == {
        "disparados": 2,
        "ignorados": [{"par_id": fila[1]["par_id"], "motivo": "sem_aceite"}],
    }
    assert segundo["disparados"] == 0
    assert sorted(i["motivo"] for i in segundo["ignorados"]) == [
        "ja_na_fila",
        "ja_na_fila",
        "sem_aceite",
    ]
    with owner_engine.begin() as conn:
        assert (
            conn.execute(text("SELECT etapa FROM robo_execucoes")).scalars().all()
            == ["preparar"] * 2
        )
        conn.execute(
            text(
                "UPDATE robo_execucoes SET situacao='rodando', trava_dono=gen_random_uuid(),"
                " trava_ate=now() WHERE par_id=:p"
            ),
            {"p": fila[0]["par_id"]},
        )
    assert [p["situacao"] for p in adm.get(url + "/fila").json()] == [
        "rodando",
        "bloqueado",
        "na_fila",
    ]


def test_previa_hash_expiracao_e_semana(
    par: str, equipe: dict[str, Pessoa], owner_engine: Engine, app_engine: Engine
) -> None:
    gestor = interno(equipe["gestor"])
    fila = "/robos/excelsior/fila"
    with owner_engine.begin() as conn:
        inicio = conn.execute(
            text("SELECT date_trunc('week', now() AT TIME ZONE 'America/Sao_Paulo')::date")
        ).scalar_one()
    # Segunda 02h UTC ainda é domingo local. Sábado 02h UTC ainda é sexta.
    for horas, esperado in ((2, []), (123, []), (122, [4]), (27, [1]), (3, [0])):
        with owner_engine.begin() as conn:
            conn.execute(
                text("""
                INSERT INTO robo_execucoes (tenant_id,par_id,situacao,previa,dados_sha256,
                    previa_sha256,config_versao,expira_em,concluido_em)
                SELECT tenant_id,id,'previa_pronta','[]',robo_dados_sha256(tenant_id,id),
                    sha256('previa'),1,now()+interval '1 hour',
                    (cast(:inicio as date) + :horas * interval '1 hour') AT TIME ZONE 'UTC'
                FROM pedido_seguradoras WHERE id=:par
            """),
                {"par": par, "inicio": inicio, "horas": horas},
            )
        dias = gestor.get("/robos/semana").json()["dias"]
        assert [i for i, d in enumerate(dias) if d["preparados"]] == esperado
    with app_engine.begin() as conn:
        entrar(conn, equipe["comercial"])
        assert not conn.scalar(text("SELECT has_table_privilege('robo_execucoes','SELECT')"))
        assert conn.execute(text("SELECT * FROM robos_fila(NULL)")).first() is None
        assert (
            conn.execute(text("SELECT * FROM robos_preparados_semana(:i)"), {"i": inicio}).first()
            is None
        )
    assert gestor.get(fila).json()[0]["situacao"] == "previa_pronta"
    assert gestor.post("/robos/excelsior/disparar").json()["disparados"] == 0
    semana = gestor.get("/robos/semana").json()
    assert semana["inicio"] == inicio.isoformat() and semana["preparados"] == 1
    assert [d["preparados"] for d in semana["dias"]] == [1, 0, 0, 0, 0]
    assert interno(equipe["gestor_t2"]).get("/robos/semana").json()["preparados"] == 0
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE pedidos_cadastro SET contato_nome='Outro Ficticio'"))
    assert gestor.get(fila).json()[0]["situacao"] == "esperando"
    assert gestor.get("/robos/semana").json()["esperando"] == 0  # já contado entre os preparados
    with owner_engine.begin() as conn:
        conn.execute(
            text("""
            INSERT INTO robo_execucoes (tenant_id,par_id,situacao,previa,dados_sha256,previa_sha256,
                config_versao,expira_em) SELECT tenant_id,id,'previa_pronta','[]',
                robo_dados_sha256(tenant_id,id),sha256('previa'),1,now() FROM pedido_seguradoras
        """)
        )
    assert gestor.get(fila).json()[0]["situacao"] == "esperando"
    assert gestor.post("/robos/excelsior/disparar").json()["disparados"] == 1


def test_permissoes_v3(equipe: dict[str, Pessoa]) -> None:
    gestor = interno(equipe["gestor"])
    assert gestor.post("/robos/backup/disparar").status_code == 409
    assert gestor.post("/robos/desconhecido/disparar").status_code == 404
    assert gestor.get("/robos/desconhecido/fila").status_code == 404
    comercial = interno(equipe["comercial"])
    assert comercial.post("/robos/mapfre/disparar").status_code == 403
    assert comercial.get("/robos/mapfre/fila").status_code == 403
    assert comercial.get("/robos/semana").status_code == 403
