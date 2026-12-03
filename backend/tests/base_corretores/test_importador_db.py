"""Importador da planilha no banco (spec 011, regras 1–7). Só dados fictícios."""

import dataclasses
import hashlib
import uuid
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

from app import cli
from app.auth.seguranca import verificar_senha
from app.base_corretores.importador import RelatorioCarga, importar
from app.base_corretores.planilha import LinhaPlanilha, ler_planilha
from tests.fixtures.base_corretores.gerar_planilha import ALFA, BETA, GAMA, NOME_ALFA

FIXTURE = Path(__file__).parent.parent / "fixtures" / "base_corretores" / "planilha_ficticia.xlsx"
CARGA = date(2026, 6, 1)


def carregar(
    owner_engine: Engine, tenant: uuid.UUID, linhas: list[LinhaPlanilha] | None = None
) -> RelatorioCarga:
    lidas, contatos = ler_planilha(FIXTURE)
    with owner_engine.begin() as conn:
        return importar(conn, tenant, lidas if linhas is None else linhas, contatos, CARGA)


def consultar(owner_engine: Engine, sql: str, **params: Any) -> list[Any]:
    with owner_engine.begin() as conn:
        return list(conn.execute(text(sql), params).all())


def corretor(owner_engine: Engine, doc: str) -> Any:
    return consultar(owner_engine, "SELECT * FROM corretores WHERE documento = :d", d=doc)[0]


def revisoes(owner_engine: Engine) -> list[tuple[str, Any, Any]]:
    return [
        (r.tipo, r.corretor_id, r.payload)
        for r in consultar(owner_engine, "SELECT * FROM fila_revisao ORDER BY id")
    ]


def test_carga_soma_confere(owner_engine: Engine, tenant: uuid.UUID) -> None:
    r = carregar(owner_engine, tenant)
    assert r.total_linhas == 8
    assert (r.inseridos, r.atualizados, r.inalterados, r.rejeitadas) == (5, 0, 0, 3)
    assert r.inseridos + r.atualizados + r.inalterados + r.rejeitadas == r.total_linhas
    assert r.inseridos + sum(
        r.em_revisao[t] for t in ("sem_cnpj", "cnpj_invalido", "duplicado")
    ) == (r.total_linhas)
    assert r.em_revisao == {
        "sem_cnpj": 1,
        "duplicado": 1,
        "cnpj_invalido": 1,
        "susep_faltando": 1,
        "divergencia_status": 1,
        "contato_sem_corretor": 1,
        "divergencia_planilha": 2,  # data e dias ilegíveis na ZETA
    }
    itens = revisoes(owner_engine)
    assert len(itens) == sum(r.em_revisao.values())
    alfa = corretor(owner_engine, ALFA)
    duplicado = next(i for i in itens if i[0] == "duplicado")
    assert duplicado[1] == alfa.id and duplicado[2]["outra"]["nome"] == "ALFA REPETIDA CORRETORA"
    assert duplicado[2]["linha"] == 7  # só no topo: a chave de dedup ignora "linha"
    assert "linha" not in duplicado[2]["outra"] and "linha" not in duplicado[2]["mantida"]
    zeta = consultar(owner_engine, "SELECT id FROM corretores WHERE nome = 'ZETA CORRETORA'")[0].id
    ilegiveis = sorted(
        (i[2]["campo"], i[2]["valor"]) for i in itens if i[0] == "divergencia_planilha"
    )
    assert ilegiveis == [("intervalo_dias", "trinta"), ("ultima_visita", "ontem fictício")]
    assert {(i[1], i[2]["motivo"]) for i in itens if i[0] == "divergencia_planilha"} == {
        (zeta, "valor ilegível")
    }
    status = next(i for i in itens if i[0] == "divergencia_status")[2]
    assert (status["seguradora"], status["valor"]) == ("Zurich", "Status Fictício")
    vinculos = dict(
        consultar(
            owner_engine,
            "SELECT s.nome, v.status_planilha::text FROM vinculos_seguradora v"
            " JOIN seguradoras s ON s.codigo = v.seguradora WHERE v.corretor_id = :c",
            c=alfa.id,
        )
    )
    assert len(vinculos) == 13 and vinculos["Mapfre"] == "cadastrado"
    assert vinculos["Bradesco"] == "nao_verificado"
    assert {
        f for (f,) in consultar(owner_engine, "SELECT fonte::text FROM vinculos_seguradora")
    } == {"planilha"}
    # responsável e autor são usuários de sistema sem login
    usuarios = {
        u.nome: u
        for u in consultar(
            owner_engine, "SELECT * FROM usuarios WHERE email LIKE '%sistema.invalid'"
        )
    }
    distribuir, importacao = usuarios["A distribuir"], usuarios["Importação planilha"]
    assert alfa.responsavel_id == distribuir.id and distribuir.papel == "comercial"
    assert not verificar_senha(distribuir.senha_hash, "qualquer") and not importacao.ativo
    assert importacao.senha_hash is None and distribuir.sistema and importacao.sistema
    assert (alfa.origem, alfa.grupo_economico, alfa.cidade) == ("planilha", None, "Vitória")
    assert corretor(owner_engine, BETA).grupo_economico == "ALFA"
    procedencia = consultar(
        owner_engine, "SELECT campo FROM procedencia_campos WHERE corretor_id = :c", c=alfa.id
    )
    assert len(procedencia) == 8


def test_reimportar_nao_muda_nada(owner_engine: Engine, tenant: uuid.UUID) -> None:
    carregar(owner_engine, tenant)
    contagem = (
        "SELECT (SELECT count(*) FROM fila_revisao), (SELECT count(*) FROM interacoes_corretor),"
        " (SELECT count(*) FROM contatos_corretor), (SELECT count(*) FROM vinculos_seguradora),"
        " (SELECT count(*) FROM usuarios), (SELECT max(atualizado_em) FROM corretores),"
        " (SELECT max(gravado_em) FROM procedencia_campos)"
    )
    antes = consultar(owner_engine, contagem)
    r2 = carregar(owner_engine, tenant)
    assert (r2.inseridos, r2.atualizados) == (0, 0)
    assert (r2.inalterados, r2.rejeitadas, r2.total_linhas) == (5, 3, 8)
    assert r2.em_revisao == {}  # só conta item novo na fila
    assert consultar(owner_engine, contagem) == antes


def test_reimportar_com_linhas_deslocadas_nao_duplica_revisao(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    carregar(owner_engine, tenant)
    antes = len(revisoes(owner_engine))
    linhas, _ = ler_planilha(FIXTURE)
    r = carregar(
        owner_engine, tenant, [dataclasses.replace(ln, linha=ln.linha + 10) for ln in linhas]
    )
    assert r.em_revisao == {}
    assert len(revisoes(owner_engine)) == antes


def test_campo_editado_no_sistema_nao_e_sobrescrito(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    carregar(owner_engine, tenant)
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE corretores SET cidade = 'Serra' WHERE documento = :d"), {"d": ALFA}
        )
    linhas, _ = ler_planilha(FIXTURE)
    linhas[0] = dataclasses.replace(linhas[0], cidade="Cariacica", bairro="Praia do Canto")
    r = carregar(owner_engine, tenant, linhas)
    alfa = corretor(owner_engine, ALFA)
    assert (alfa.cidade, alfa.bairro) == ("Serra", "Praia do Canto")  # bairro não foi editado
    assert (r.atualizados, r.em_revisao["divergencia_planilha"]) == (1, 1)
    item = next(i for i in revisoes(owner_engine) if i[2].get("campo") == "cidade")
    assert item[1] == alfa.id
    assert (item[2]["campo"], item[2]["planilha"], item[2]["sistema"]) == (
        "cidade",
        "Cariacica",
        "Serra",
    )
    carregar(owner_engine, tenant, linhas)  # a mesma divergência não duplica o item
    assert [i[2].get("campo") for i in revisoes(owner_engine)].count("cidade") == 1


ILEGIVEIS = {"ultima_visita": "31/02/2026", "intervalo_dias": "quinzenal"}


def test_celula_ilegivel_nao_apaga_visita_nem_intervalo(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    linhas, _ = ler_planilha(FIXTURE)
    linhas[0] = dataclasses.replace(linhas[0], ultima_visita=date(2026, 5, 1), intervalo_dias=30)
    carregar(owner_engine, tenant, linhas)
    linhas[0] = dataclasses.replace(
        linhas[0], ultima_visita=None, intervalo_dias=None, ilegiveis=ILEGIVEIS
    )
    carregar(owner_engine, tenant, linhas)
    alfa = corretor(owner_engine, ALFA)
    assert (alfa.ultima_visita, alfa.intervalo_visita_dias) == (date(2026, 5, 1), 30)
    campos = [i[2].get("campo") for i in revisoes(owner_engine) if "motivo" in i[2]]
    assert {"ultima_visita", "intervalo_dias"} <= set(campos)


def test_celula_vazia_ainda_limpa_visita_e_intervalo(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    linhas, _ = ler_planilha(FIXTURE)
    linhas[0] = dataclasses.replace(linhas[0], ultima_visita=date(2026, 5, 1), intervalo_dias=30)
    carregar(owner_engine, tenant, linhas)
    linhas[0] = dataclasses.replace(linhas[0], ultima_visita=None, intervalo_dias=None)
    carregar(owner_engine, tenant, linhas)
    alfa = corretor(owner_engine, ALFA)
    assert (alfa.ultima_visita, alfa.intervalo_visita_dias) == (None, None)


def test_insercao_com_celula_ilegivel_fica_nula_e_vai_para_revisao(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    linhas, _ = ler_planilha(FIXTURE)
    linhas[0] = dataclasses.replace(
        linhas[0], ultima_visita=None, intervalo_dias=None, ilegiveis=ILEGIVEIS
    )
    carregar(owner_engine, tenant, linhas)
    alfa = corretor(owner_engine, ALFA)
    assert (alfa.ultima_visita, alfa.intervalo_visita_dias) == (None, None)
    campos = [i[2].get("campo") for i in revisoes(owner_engine) if "motivo" in i[2]]
    assert {"ultima_visita", "intervalo_dias"} <= set(campos)


def test_etapa_ativo_exige_cadastro_e_susep(owner_engine: Engine, tenant: uuid.UUID) -> None:
    carregar(owner_engine, tenant)
    etapas = dict(consultar(owner_engine, "SELECT nome, etapa::text FROM corretores"))
    assert etapas == {
        NOME_ALFA: "ativo",  # Cadastrado + SUSEP
        "BETA CORRETORA": "prospecto",  # sem status
        "GAMA CORRETORA": "prospecto",  # Cadastrado sem SUSEP
        "ZETA CORRETORA": "prospecto",  # Não aprovado
        "Fulano Corretor Fictício": "ativo",  # Produtor + SUSEP (PF)
    }


def test_sem_susep_com_cadastro_vai_para_revisao(owner_engine: Engine, tenant: uuid.UUID) -> None:
    carregar(owner_engine, tenant)
    gama = corretor(owner_engine, GAMA)
    assert gama.susep is None
    assert ("susep_faltando", gama.id, {"linha": 5}) in revisoes(owner_engine)


def test_observacoes_viram_interacoes(owner_engine: Engine, tenant: uuid.UUID) -> None:
    carregar(owner_engine, tenant)
    linhas = consultar(
        owner_engine,
        "SELECT c.nome, i.tipo::text, i.em::date, i.resumo, u.nome AS autor"
        " FROM interacoes_corretor i JOIN corretores c ON c.id = i.corretor_id"
        " JOIN usuarios u ON u.id = i.autor_id ORDER BY c.nome, i.em",
    )
    assert [tuple(r) for r in linhas] == [
        (NOME_ALFA, "outro", date(2026, 3, 10), "[ano inferido] 10/03 - visita fictícia",
         "Importação planilha"),
        (NOME_ALFA, "outro", date(2026, 4, 15), "[ano inferido] 15/04: retorno fictício",
         "Importação planilha"),
        ("Fulano Corretor Fictício", "outro", CARGA, "observação fictícia sem data",
         "Importação planilha"),
    ]  # fmt: skip


def test_contato_sem_corretor_vai_para_revisao(owner_engine: Engine, tenant: uuid.UUID) -> None:
    carregar(owner_engine, tenant)
    alfa = corretor(owner_engine, ALFA)
    contatos = consultar(
        owner_engine,
        "SELECT nome, telefone FROM contatos_corretor WHERE corretor_id = :c ORDER BY nome",
        c=alfa.id,
    )
    assert [tuple(c) for c in contatos] == [
        ("Contato Fictício Alfa", None),  # coluna Contato da OFICIAL
        ("Contato Fictício Um", "27999990000"),  # aba CONTATOS, ligado pelo nome normalizado
    ]
    gama = corretor(owner_engine, GAMA)
    assert consultar(
        owner_engine,
        "SELECT nome, telefone FROM contatos_corretor WHERE corretor_id = :c",
        c=gama.id,
    ) == [(None, "27988887777")]  # linha de 2 colunas; a de 1 coluna não tem o que gravar
    item = next(i for i in revisoes(owner_engine) if i[0] == "contato_sem_corretor")
    assert item[1] is None
    assert item[2] == {
        "corretora": "Corretora Inexistente Fictícia",
        "telefone": "(27) 3333-0000",
        "contato": "Contato Fictício Dois",
        "candidatos": [],
    }


def test_sumiu_da_planilha(owner_engine: Engine, tenant: uuid.UUID) -> None:
    carregar(owner_engine, tenant)
    linhas, _ = ler_planilha(FIXTURE)
    r = carregar(owner_engine, tenant, [ln for ln in linhas if ln.nome != "BETA CORRETORA"])
    beta = corretor(owner_engine, BETA)
    assert r.em_revisao["sumiu_da_planilha"] == 1
    assert ("sumiu_da_planilha", beta.id, {}) in revisoes(owner_engine)
    # recarga da mesma planilha: o índice único não deixa repetir o item
    sem_beta = [ln for ln in linhas if ln.nome != "BETA CORRETORA"]
    assert carregar(owner_engine, tenant, sem_beta).em_revisao["sumiu_da_planilha"] == 0
    sumiu = [r for r in revisoes(owner_engine) if r[0] == "sumiu_da_planilha"]
    assert sumiu == [("sumiu_da_planilha", beta.id, {})]
    assert (beta.etapa, beta.anonimizado_em) == ("prospecto", None)  # nunca inativa sozinha


def test_erro_desfaz_a_carga_inteira(owner_engine: Engine, tenant: uuid.UUID) -> None:
    linhas, contatos = ler_planilha(FIXTURE)
    with pytest.raises(IntegrityError), owner_engine.begin() as conn:
        quebrada = dataclasses.replace(linhas[1], intervalo_dias=0)  # CHECK > 0 no banco
        importar(conn, tenant, [linhas[0], quebrada], contatos, CARGA)
    assert consultar(owner_engine, "SELECT count(*) FROM corretores")[0][0] == 0


def test_cli_nao_imprime_nome(
    owner_engine: Engine, tenant: uuid.UUID, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = ["base-corretores", "importar", str(FIXTURE), "--tenant", str(tenant)]
    assert cli.main([*argv, "--data-carga", "2026-06-01"]) == 0
    saida = capsys.readouterr()
    impresso = saida.out + saida.err
    assert "Inseridos: 5" in saida.out
    for segredo in (NOME_ALFA, "ALFA", "Fictício", ALFA, "123456", "27999990000", "visita"):
        assert segredo not in impresso


def test_corretor_anonimizado_nao_volta(owner_engine: Engine, tenant: uuid.UUID) -> None:
    carregar(owner_engine, tenant)
    beta = corretor(owner_engine, BETA)
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE corretores SET etapa = 'perdido' WHERE id = :c"), {"c": beta.id})
        conn.execute(
            text("UPDATE corretores SET fim_parceria_em = current_date - 800 WHERE id = :c"),
            {"c": beta.id},
        )
        assert conn.execute(text("SELECT corretores_anonimizar_vencidos()")).scalar_one() == 1
    # PJ: CNPJ é dado público de registro; o hash fica para barrar a recriação
    assert consultar(
        owner_engine, "SELECT documento, documento_hash FROM corretores WHERE id = :c", c=beta.id
    ) == [(None, hashlib.sha256(BETA.encode()).hexdigest())]
    r = carregar(owner_engine, tenant)
    assert (r.inseridos, r.rejeitadas, r.inalterados) == (0, 4, 4)
    assert r.inseridos + r.atualizados + r.inalterados + r.rejeitadas == r.total_linhas
    assert consultar(owner_engine, "SELECT count(*) FROM corretores")[0][0] == 5
    assert (
        consultar(owner_engine, "SELECT count(*) FROM corretores WHERE documento = :d", d=BETA)[0][
            0
        ]
        == 0
    )
    assert ("divergencia_planilha", beta.id, {"linha": 4, "motivo": "anonimizado"}) in revisoes(
        owner_engine
    )


def test_cli_erro_inesperado_sem_detalhes(
    owner_engine: Engine,
    tenant: uuid.UUID,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def explode(*_: Any) -> None:
        raise RuntimeError(NOME_ALFA)

    monkeypatch.setattr(cli, "importar_planilha", explode)
    argv = ["base-corretores", "importar", str(FIXTURE), "--tenant", str(tenant)]
    assert cli.main(argv) == 1
    saida = capsys.readouterr()
    assert "nada foi gravado" in saida.err
    assert NOME_ALFA not in saida.out + saida.err
