"""Spec 019. Sessões e dados fictícios, canário sem acesso à rede."""

import ast
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event, text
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
from tests.test_robo_bradesco_cadastro import completar as completar_bradesco
from tests.test_robo_excelsior import FIXOS as FIXOS_EXCELSIOR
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
                    # Parada(situacao, motivo, campos); Indeterminado(motivo)
                    codigo = no.args[1 if no.func.id == "Parada" else 0]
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
    assert "dias_sem_falha" not in cards["excelsior"]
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
    todos = gestor.get("/robos/erros?todos=true").json()["itens"]
    assert len(todos) == 4 and all(not e["resolvida"] for e in todos)
    assert banco["pedido_id"] and banco["protocolo"] and banco["corretora"]
    _preparo(owner_engine, par, "previa_pronta")
    assert all(e["resolvida"] for e in gestor.get("/robos/erros?todos=true").json()["itens"])
    assert next(c for c in gestor.get("/robos").json() if c["robo"] == "excelsior")["ultimo_erro"][
        "resolvida"
    ]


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
    assert canario.consumir_pedido(owner_engine, lambda: [])
    assert all(
        e["resolvida"] and e["pedido_id"] is None
        for e in gestor.get("/robos/erros?robo=canario").json()["itens"]
    )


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
                "OR has_function_privilege('robo_bater(text,text,timestamptz,text,text)',"
                "'EXECUTE')"
            )
        ).scalar_one()


def test_lote_com_recusa_e_clique_duplo(
    equipe: dict[str, Pessoa], portal: TestClient, owner_engine: Engine
) -> None:
    adm = interno(equipe["administrativo"])
    outro = interno(equipe["gestor_t2"])
    for i in range(3):
        # matriz (0001): o Bradesco não cadastra filial
        dados = pedido(cnpj=cnpj_ficticio(f"{i + 1:08d}0001"), seguradoras=("bradesco",))
        resposta = portal.post("/publico/pedidos", json=dados)
        assert resposta.status_code == 201, resposta.text
    completar_bradesco(owner_engine)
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
    selecao = {"par_ids": [p["par_id"] for p in fila]}
    assert outro.post(url + "/disparar", json=selecao).json() == {
        "disparados": 0,
        "ignorados": [
            {"par_id": p, "motivo": "par_nao_encontrado"} for p in sorted(selecao["par_ids"])
        ],
    }
    cartas = {c["robo"]: c for c in adm.get("/robos").json()}
    assert (
        cartas["bradesco_cadastro"]["etapas"]["pronto"] == 2
        and cartas["bradesco_cadastro"]["acionavel"]
    )
    assert cartas["bradesco"]["etapas"] is None and cartas["bradesco"]["bloqueio"]
    with ThreadPoolExecutor(2) as pool:
        respostas = list(
            pool.map(
                lambda _: interno(equipe["administrativo"]).post(url + "/disparar", json=selecao),
                range(2),
            )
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


def test_previa_hash_e_expiracao(
    par: str, equipe: dict[str, Pessoa], owner_engine: Engine, app_engine: Engine
) -> None:
    gestor = interno(equipe["gestor"])
    fila = "/robos/excelsior/fila"
    _preparo(owner_engine, par, "previa_pronta")
    with app_engine.begin() as conn:
        entrar(conn, equipe["comercial"])
        assert not conn.scalar(text("SELECT has_table_privilege('robo_execucoes','SELECT')"))
        assert conn.execute(text("SELECT * FROM robos_pedidos(NULL)")).first() is None
        assert conn.execute(text("SELECT * FROM robos_sete_dias()")).first() is None
    assert gestor.get(fila).json()[0]["situacao"] == "previa_pronta"
    assert (
        gestor.post("/robos/excelsior/disparar", json={"par_ids": [par]}).json()["disparados"] == 0
    )
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE pedidos_cadastro SET contato_nome='Outro Ficticio'"))
    assert gestor.get(fila).json()[0]["situacao"] == "esperando"
    with owner_engine.begin() as conn:
        conn.execute(
            text("""
            INSERT INTO robo_execucoes (tenant_id,par_id,situacao,previa,dados_sha256,previa_sha256,
                config_versao,expira_em) SELECT tenant_id,id,'previa_pronta','[]',
                robo_dados_sha256(tenant_id,id),sha256('previa'),1,now() FROM pedido_seguradoras
        """)
        )
    assert gestor.get(fila).json()[0]["situacao"] == "esperando"
    assert (
        gestor.post("/robos/excelsior/disparar", json={"par_ids": [par]}).json()["disparados"] == 1
    )


def _preparo(owner_engine: Engine, par: str, situacao: str, motivo: str | None = None) -> str:
    """Uma execução 'preparar' já terminada; a prévia pronta vale e tem os dados atuais."""
    with owner_engine.begin() as conn:
        return str(
            conn.execute(
                text("""
                INSERT INTO robo_execucoes (tenant_id,par_id,situacao,motivo,concluido_em,previa,
                    dados_sha256,previa_sha256,config_versao,expira_em)
                SELECT tenant_id,id,CAST(:s AS text),:m,now(),p.previa,
                    CASE WHEN p.previa IS NOT NULL THEN robo_dados_sha256(tenant_id,id) END,
                    CASE WHEN p.previa IS NOT NULL THEN sha256('previa') END,
                    CASE WHEN p.previa IS NOT NULL THEN 1 END,
                    CASE WHEN p.previa IS NOT NULL THEN now()+interval '1 hour' END
                FROM pedido_seguradoras,
                    (SELECT CASE WHEN :s='previa_pronta' THEN '[]'::jsonb END AS previa) p
                WHERE id=:par RETURNING id
            """),
                {"par": par, "s": situacao, "m": motivo},
            ).scalar_one()
        )


def test_ultima_previa_pronta_por_seguradora(
    par: str, equipe: dict[str, Pessoa], owner_engine: Engine
) -> None:
    def ultimas(papel: str) -> dict[str, str | None]:
        cartoes = interno(equipe[papel]).get("/robos").json()
        return {c["robo"]: c["ultima_previa_em"] for c in cartoes}

    def datar(execucao: str, quando: datetime) -> None:
        with owner_engine.begin() as conn:
            conn.execute(
                text("UPDATE robo_execucoes SET criado_em=:q, concluido_em=:q WHERE id=:id"),
                {"q": quando, "id": execucao},
            )

    assert set(ultimas("gestor").values()) == {None}
    agora = datetime.now(UTC)
    antiga, recente = agora - timedelta(days=60), agora - timedelta(days=40)
    datar(_preparo(owner_engine, par, "previa_pronta"), antiga)
    previa = _preparo(owner_engine, par, "previa_pronta")
    datar(previa, recente)
    # o que veio depois não é prévia pronta: uma falha e um envio
    _preparo(owner_engine, par, "revisao_manual", "tela")
    with owner_engine.begin() as conn:
        conn.execute(
            text("""
            INSERT INTO robo_execucoes (tenant_id,par_id,etapa,situacao,concluido_em,
                previa_execucao_id,aprovada_por,aprovada_em,aprovada_hash,intencao_clique_em,
                protocolo_seguradora)
            SELECT tenant_id,par_id,'finalizar','enviado',now(),id,
                (SELECT u.id FROM usuarios u WHERE u.tenant_id=e.tenant_id LIMIT 1),now(),
                previa_sha256,now(),'PROT-FICT'
            FROM robo_execucoes e WHERE id=:previa
        """),
            {"previa": previa},
        )
    consultas: list[str] = []

    def anotar(_c: Any, _cur: Any, sql: str, *_: Any) -> None:
        consultas.append(sql)

    event.listen(Engine, "before_cursor_execute", anotar)
    try:
        vistas = ultimas("administrativo")
    finally:
        event.remove(Engine, "before_cursor_execute", anotar)
    # uma leitura dos eventos, e nunca a lista de todos os envios
    assert sum("robos_eventos()" in sql for sql in consultas) == 1
    assert not any("cadastro_envios_robo" in sql for sql in consultas)
    assert datetime.fromisoformat(vistas.pop("excelsior") or "") == recente
    assert set(vistas.values()) == {None}
    assert set(ultimas("gestor_t2").values()) == {None}
    # conciliado pelo robô e seguido de outra finalização do par: continua não sendo prévia
    with owner_engine.begin() as conn:
        conn.execute(
            text("""
            UPDATE robo_execucoes SET motivo='reconciliado_auto', criado_em=now()-interval '1 hour'
             WHERE etapa='finalizar'
        """)
        )
        conn.execute(
            text("""
            INSERT INTO robo_execucoes (tenant_id,par_id,etapa,situacao,motivo,concluido_em,
                previa_execucao_id,aprovada_por,aprovada_em,aprovada_hash)
            SELECT tenant_id,par_id,'finalizar','abortada','tela',now(),previa_execucao_id,
                aprovada_por,now(),aprovada_hash
            FROM robo_execucoes WHERE etapa='finalizar'
        """)
        )
    assert datetime.fromisoformat(ultimas("gestor")["excelsior"] or "") == recente


def _envio(owner_engine: Engine, previa: str, situacao: str) -> None:
    """Uma execução 'finalizar' terminada depois do clique, sem reconciliação."""
    with owner_engine.begin() as conn:
        conn.execute(
            text("""
            INSERT INTO robo_execucoes (tenant_id,par_id,etapa,situacao,motivo,concluido_em,
                previa_execucao_id,aprovada_por,aprovada_em,aprovada_hash,intencao_clique_em)
            SELECT tenant_id,par_id,'finalizar',:s,'timeout',now(),id,
                (SELECT u.id FROM usuarios u WHERE u.tenant_id=e.tenant_id LIMIT 1),now(),
                previa_sha256,now()
            FROM robo_execucoes e WHERE id=:previa
        """),
            {"previa": previa, "s": situacao},
        )


def test_so_a_ultima_preparacao_do_par_vale(
    par: str, equipe: dict[str, Pessoa], owner_engine: Engine
) -> None:
    gestor = interno(equipe["gestor"])

    def item() -> tuple[str, str | None, str | None]:
        (i,) = gestor.get("/robos/excelsior/fila").json()
        return i["situacao"], i["preparo_situacao"], i["preparo_motivo"]

    assert item() == ("esperando", None, None)
    _preparo(owner_engine, par, "previa_pronta")
    assert item() == ("previa_pronta", "previa_pronta", None)
    # a prévia antiga ainda não expirou, mas a tentativa mais nova falhou
    _preparo(owner_engine, par, "ja_cadastrado", "ja_cadastrado")
    assert item() == ("esperando", "ja_cadastrado", "ja_cadastrado")
    _preparo(owner_engine, par, "previa_pronta")
    _preparo(owner_engine, par, "revisao_manual", "banco_nao_encontrado")
    assert item() == ("esperando", "revisao_manual", "banco_nao_encontrado")
    cartoes = {c["robo"]: c for c in gestor.get("/robos").json()}
    assert cartoes["excelsior"]["sete_dias"] == {"preparados": 2, "enviados": 0, "falhas": 2}
    assert (
        gestor.post("/robos/excelsior/disparar", json={"par_ids": [par]}).json()["disparados"] == 1
    )
    # enquanto a nova roda, o desfecho antigo não é o da última preparação
    assert item() == ("na_fila", "pendente", None)


@pytest.mark.parametrize("desfecho", ["envio_indeterminado", "abortada"])
def test_envio_sem_reconciliacao_bloqueia_o_par(
    desfecho: str, par: str, equipe: dict[str, Pessoa], owner_engine: Engine
) -> None:
    gestor = interno(equipe["gestor"])
    previa = _preparo(owner_engine, par, "previa_pronta")
    _envio(owner_engine, previa, desfecho)
    (item,) = gestor.get("/robos/excelsior/fila").json()
    assert (item["situacao"], item["motivo"]) == ("bloqueado", "envio_sem_reconciliacao")
    cartoes = {c["robo"]: c for c in gestor.get("/robos").json()}
    assert cartoes["excelsior"]["etapas"]["esperando"] == 1
    assert gestor.post("/robos/excelsior/disparar", json={"par_ids": [par]}).json() == {
        "disparados": 0,
        "ignorados": [{"par_id": par, "motivo": "envio_sem_reconciliacao"}],
    }
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE robo_execucoes SET reconciliada_em=now(), reconciliada_por=aprovada_por"
                " WHERE etapa='finalizar'"
            )
        )
    assert gestor.get("/robos/excelsior/fila").json()[0]["situacao"] == "previa_pronta"


def _tres_pares(portal: TestClient, owner_engine: Engine) -> list[str]:
    """Pares da Excelsior prontos para envio; os mais antigos na fila têm o maior id."""
    for i in range(3):
        dados = pedido(cnpj=cnpj_ficticio(f"1234567800{i:02d}"), seguradoras=("excelsior",))
        assert portal.post("/publico/pedidos", json=dados).status_code == 201
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE seguradora_config SET valores_fixos = CAST(:f AS jsonb)"
                " WHERE seguradora = 'excelsior'"
            ),
            {"f": json.dumps(FIXOS_EXCELSIOR)},
        )
        ids = conn.execute(text("SELECT id::text FROM pedido_seguradoras ORDER BY id")).scalars()
        pares = list(ids)
        for horas, par_id in enumerate(pares):
            conn.execute(
                text(
                    "UPDATE pedido_seguradoras SET status='pronto_para_envio',"
                    " atualizado_em=now()-:h*interval '1 hour' WHERE id=:p"
                ),
                {"h": horas, "p": par_id},
            )
    return pares


def test_lote_trava_os_pares_na_ordem_do_conciliar_base(
    equipe: dict[str, Pessoa], portal: TestClient, owner_engine: Engine
) -> None:
    pares = _tres_pares(portal, owner_engine)
    gestor = interno(equipe["gestor"])
    fila = [i["par_id"] for i in gestor.get("/robos/excelsior/fila").json()]
    assert fila == pares[::-1]  # a tela segue do mais antigo para o mais novo
    with ThreadPoolExecutor(1) as pool, owner_engine.connect() as conn:
        with conn.begin():  # como o conciliar-base: do menor id para o maior
            travar = text("SELECT id FROM pedido_seguradoras WHERE id=:p FOR UPDATE NOWAIT")
            conn.execute(travar, {"p": pares[0]})
            lote = pool.submit(gestor.post, "/robos/excelsior/disparar", json={"par_ids": pares})
            esperando = text(
                "SELECT count(*) FROM pg_stat_activity WHERE datname=current_database()"
                " AND pg_backend_pid() = ANY (pg_blocking_pids(pid))"
            )
            fim = time.monotonic() + 10
            while not conn.scalar(esperando):
                assert time.monotonic() < fim, "o lote não chegou à trava"
                conn.execute(text("SELECT pg_stat_clear_snapshot(), pg_sleep(0.02)"))
            for par_id in pares[1:]:
                conn.execute(travar, {"p": par_id})
        assert lote.result(timeout=10).json() == {"disparados": 3, "ignorados": []}


def test_fila_le_cada_par_uma_vez(
    equipe: dict[str, Pessoa], portal: TestClient, owner_engine: Engine
) -> None:
    pares = _tres_pares(portal, owner_engine)
    for par_id in pares:
        _preparo(owner_engine, par_id, "previa_pronta")
    with owner_engine.connect() as conn, conn.begin() as tx:
        indices = conn.execute(
            text(
                "SELECT indexdef FROM pg_indexes WHERE schemaname='public'"
                " AND tablename IN ('pedido_aceites','pedido_documentos')"
            )
        ).scalars()
        assert sum(i.endswith("btree (tenant_id, pedido_id)") for i in indices) == 2
        # conta as leituras trocando robo_snapshot só dentro desta transação
        conn.execute(text("CREATE SEQUENCE public.leituras"))
        conn.execute(text("ALTER FUNCTION robo_snapshot(uuid,uuid) RENAME TO robo_snapshot_real"))
        conn.execute(
            text("""
            CREATE FUNCTION public.robo_snapshot(p_tenant uuid, p_par uuid) RETURNS jsonb
            LANGUAGE plpgsql STABLE AS $$ BEGIN
                PERFORM nextval('public.leituras');
                RETURN public.robo_snapshot_real(p_tenant, p_par);
            END $$
        """)
        )
        entrar(conn, equipe["gestor"])
        fila = conn.execute(text("SELECT situacao FROM robos_pedidos(NULL)")).scalars().all()
        assert fila == ["previa_pronta"] * 3
        assert conn.scalar(text("SELECT last_value FROM public.leituras")) == 3
        conn.execute(text("UPDATE pedido_seguradoras SET status='solicitado'"))
        assert (
            conn.execute(text("SELECT etapa FROM robos_pedidos(NULL)")).scalars().all()
            == ["falta_dado"] * 3
        )
        assert conn.scalar(text("SELECT last_value FROM public.leituras")) == 3
        tx.rollback()


def test_permissoes_v3(equipe: dict[str, Pessoa]) -> None:
    gestor = interno(equipe["gestor"])
    assert gestor.post("/robos/backup/disparar").status_code == 409
    assert gestor.post("/robos/desconhecido/disparar").status_code == 404
    assert gestor.get("/robos/desconhecido/fila").status_code == 404
    comercial = interno(equipe["comercial"])
    assert comercial.post("/robos/mapfre/disparar").status_code == 403
    assert comercial.get("/robos/mapfre/fila").status_code == 403
    assert gestor.get("/robos/semana").status_code == 404


def test_preparar_apenas_selecao(
    equipe: dict[str, Pessoa], portal: TestClient, owner_engine: Engine
) -> None:
    a, _, _ = _tres_pares(portal, owner_engine)
    gestor = interno(equipe["gestor"])
    resposta = gestor.post("/robos/excelsior/disparar", json={"par_ids": [a, a]})
    assert resposta.status_code == 202 and resposta.json() == {"disparados": 1, "ignorados": []}
    with owner_engine.begin() as db:
        assert db.execute(text("SELECT par_id::text,etapa FROM robo_execucoes")).all() == [
            (a, "preparar")
        ]


def test_sete_dias_conta_envios_e_respeita_periodo_e_tenant(
    par: str, equipe: dict[str, Pessoa], owner_engine: Engine, app_engine: Engine
) -> None:
    previa = _preparo(owner_engine, par, "previa_pronta")
    _envio(owner_engine, previa, "enviado")
    expirado = _preparo(owner_engine, par, "erro", "timeout")
    with owner_engine.begin() as db:
        db.execute(
            text("UPDATE robo_execucoes SET concluido_em=now()-interval '8 days' WHERE id=:p"),
            {"p": expirado},
        )
    for papel in ("gestor", "administrativo", "gestor_t2", "comercial"):
        with app_engine.begin() as db:
            entrar(db, equipe[papel])
            linhas = db.execute(text("SELECT * FROM robos_sete_dias()")).all()
            visivel = papel in ("gestor", "administrativo")
            assert linhas == ([("excelsior", 1, 1, 0)] if visivel else [])
