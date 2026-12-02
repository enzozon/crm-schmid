"""Q26: adoção em lote dos dados da Receita (divergencia_receita). Só dados fictícios."""

import dataclasses
import json
import uuid
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import Engine, text

from app import cli
from app.base_corretores.planilha import ler_planilha
from app.base_corretores.receita import adotar_receita, enriquecer
from tests.base_corretores.test_importador_db import FIXTURE, carregar, consultar, corretor
from tests.base_corretores.test_receita_db import brasil, rodar
from tests.fixtures.base_corretores.gerar_planilha import ALFA, CPF, GAMA, NOME_ALFA


def preparar(owner_engine: Engine, tenant: uuid.UUID, tmp: Path) -> None:
    alfa = brasil(ALFA, "ALFA NOVA RAZAO FICTICIA LTDA", "Ativa", "SERRA")
    alfa["bairro"] = "JARDIM FICTICIO"
    gama = brasil(GAMA, "GAMA BAIXADA FICTICIA LTDA", "Baixada")
    rodar(owner_engine, tenant, tmp, {ALFA: alfa, GAMA: gama})


def itens(owner_engine: Engine, tipo: str) -> list[Any]:
    return consultar(
        owner_engine,
        "SELECT corretor_id, payload, decisao, resolvido_por, resolvido_em FROM fila_revisao"
        " WHERE tipo = CAST(:tipo AS tipo_revisao)",
        tipo=tipo,
    )


def test_adota_tres_campos_fecha_item_e_registra_historico(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    preparar(owner_engine, tenant, tmp_path)
    contagem = adotar_receita(owner_engine, tenant)
    assert contagem == {
        "itens": 2, "aplicados": 1, "ignorados_nao_ativa": 1, "ignorados_editado": 0,
        "sem_valor_receita": 0, "campos_nome": 1, "campos_cidade": 1, "campos_bairro": 1,
    }  # fmt: skip
    alfa = corretor(owner_engine, ALFA)
    assert (alfa.nome, alfa.cidade, alfa.bairro) == (
        "ALFA NOVA RAZAO FICTICIA LTDA", "SERRA", "JARDIM FICTICIO",
    )  # fmt: skip
    assert alfa.nome_fantasia == NOME_ALFA  # busca pelo nome antigo continua achando
    assert alfa.etapa == "ativo" and alfa.documento == ALFA
    sistema = consultar(owner_engine, "SELECT id FROM usuarios WHERE nome = 'Importação planilha'")[
        0
    ].id
    (fechado,) = [i for i in itens(owner_engine, "divergencia_receita") if i.corretor_id == alfa.id]
    assert fechado.decisao == "aprovar" and fechado.resolvido_por == sistema
    assert fechado.resolvido_em is not None and fechado.payload["decisao_lote"] == "Q26"
    historico = consultar(
        owner_engine,
        "SELECT tipo, autor_id, resumo FROM interacoes_corretor WHERE corretor_id = :c"
        " AND resumo LIKE 'Q26:%'",
        c=alfa.id,
    )
    assert len(historico) == 1 and historico[0].autor_id == sistema
    assert historico[0].tipo == "outro"
    assert f"nome={NOME_ALFA}" in historico[0].resumo and "cidade=Vitória" in historico[0].resumo
    gama = corretor(owner_engine, GAMA)  # não ATIVA: fica para a revisão manual
    assert gama.nome == "GAMA CORRETORA" and gama.nome_fantasia is None
    abertos = [i for i in itens(owner_engine, "divergencia_receita") if i.decisao is None]
    assert [i.corretor_id for i in abertos] == [gama.id]
    assert all(i.decisao is None for i in itens(owner_engine, "inativar_receita"))


def test_reexecucao_nao_muda_nada(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path, capsys: Any
) -> None:
    preparar(owner_engine, tenant, tmp_path)
    adotar_receita(owner_engine, tenant)
    antes = consultar(owner_engine, "SELECT count(*) AS n FROM interacoes_corretor")[0].n
    segunda = adotar_receita(owner_engine, tenant)
    assert segunda["aplicados"] == 0 and segunda["itens"] == 1  # só o não ATIVA, de novo
    assert consultar(owner_engine, "SELECT count(*) AS n FROM interacoes_corretor")[0].n == antes
    assert cli.main(["base-corretores", "adotar-receita", "--tenant", str(tenant)]) == 0
    saida = capsys.readouterr().out
    assert "'aplicados': 0" in saida and "ALFA" not in saida


def test_nome_fantasia_existente_nao_e_trocado(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    preparar(owner_engine, tenant, tmp_path)
    with owner_engine.begin() as conn:
        conn.exec_driver_sql(
            "UPDATE corretores SET nome_fantasia = 'FANTASIA FICTICIA' WHERE documento = %s",
            (ALFA,),
        )
    adotar_receita(owner_engine, tenant)
    assert corretor(owner_engine, ALFA).nome_fantasia == "FANTASIA FICTICIA"


def item_pf(owner_engine: Engine, tenant: uuid.UUID, razao: str | None) -> Any:
    """PF com item de nome aberto (enriquecer só consulta PJ; o item é montado à mão)."""
    carregar(owner_engine, tenant)
    pf = corretor(owner_engine, CPF)
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE corretores SET situacao_receita = 'ATIVA', razao_social_receita = :r"
                " WHERE id = :c"
            ),
            {"r": razao, "c": pf.id},
        )
        conn.execute(
            text(
                "INSERT INTO fila_revisao (tenant_id, tipo, corretor_id, payload) VALUES"
                " (:t, 'divergencia_receita', :c, CAST(:p AS jsonb))"
            ),
            {"t": tenant, "c": pf.id, "p": json.dumps(
                {"campos": {"nome": {"planilha": pf.nome, "receita": "X"}}}
            )},
        )  # fmt: skip
    return pf


def test_pf_nao_ganha_nome_fantasia(owner_engine: Engine, tenant: uuid.UUID) -> None:
    item_pf(owner_engine, tenant, "FULANO NOVO FICTICIO")
    assert adotar_receita(owner_engine, tenant)["campos_nome"] == 1
    depois = corretor(owner_engine, CPF)
    assert depois.nome == "FULANO NOVO FICTICIO" and depois.nome_fantasia is None


def test_sem_valor_da_receita_deixa_item_aberto(owner_engine: Engine, tenant: uuid.UUID) -> None:
    pf = item_pf(owner_engine, tenant, None)
    contagem = adotar_receita(owner_engine, tenant)
    assert contagem["sem_valor_receita"] == 1 and contagem["aplicados"] == 0
    assert corretor(owner_engine, CPF).nome == pf.nome
    (item,) = itens(owner_engine, "divergencia_receita")
    assert item.decisao is None


def test_valor_editado_depois_da_deteccao_nao_e_sobrescrito(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    preparar(owner_engine, tenant, tmp_path)
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE corretores SET cidade = 'CIDADE EDITADA' WHERE documento = :d"),
            {"d": ALFA},
        )
    contagem = adotar_receita(owner_engine, tenant)
    assert contagem["ignorados_editado"] == 1 and contagem["aplicados"] == 0
    alfa = corretor(owner_engine, ALFA)
    assert (alfa.nome, alfa.cidade) == (NOME_ALFA, "CIDADE EDITADA")
    abertos = [i for i in itens(owner_engine, "divergencia_receita") if i.corretor_id == alfa.id]
    assert [i.decisao for i in abertos] == [None]


def test_reverter_e_reenriquecer_nao_duplica_item(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    preparar(owner_engine, tenant, tmp_path)
    adotar_receita(owner_engine, tenant)
    with owner_engine.begin() as conn:  # alguém volta os valores da planilha à mão
        conn.execute(
            text(
                "UPDATE corretores SET nome = :n, cidade = 'Vitória', bairro = 'Centro'"
                " WHERE documento = :d"
            ),
            {"n": NOME_ALFA, "d": ALFA},
        )
    falha = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    enriquecer(owner_engine, tenant, tmp_path, falha, lambda s: None)  # lê do cache
    alfa = corretor(owner_engine, ALFA)
    doalfa = [i for i in itens(owner_engine, "divergencia_receita") if i.corretor_id == alfa.id]
    assert len(doalfa) == 1


def divergencias_alfa(owner_engine: Engine) -> list[Any]:
    alfa = corretor(owner_engine, ALFA)
    return [
        i.payload["campo"]
        for i in itens(owner_engine, "divergencia_planilha")
        if i.corretor_id == alfa.id and "campo" in i.payload
    ]


def test_reimportar_planilha_igual_nao_desfaz_nem_abre_item(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    preparar(owner_engine, tenant, tmp_path)
    adotar_receita(owner_engine, tenant)
    carregar(owner_engine, tenant)
    alfa = corretor(owner_engine, ALFA)
    assert (alfa.nome, alfa.cidade, alfa.bairro) == (
        "ALFA NOVA RAZAO FICTICIA LTDA", "SERRA", "JARDIM FICTICIO",
    )  # fmt: skip
    assert divergencias_alfa(owner_engine) == []


def test_reimportar_planilha_mudada_abre_um_item(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    preparar(owner_engine, tenant, tmp_path)
    adotar_receita(owner_engine, tenant)
    lidas, _ = ler_planilha(FIXTURE)
    mudadas = [
        dataclasses.replace(x, cidade="CARIACICA") if x.nome == NOME_ALFA else x for x in lidas
    ]
    carregar(owner_engine, tenant, mudadas)
    carregar(owner_engine, tenant, mudadas)
    assert corretor(owner_engine, ALFA).cidade == "SERRA"
    assert divergencias_alfa(owner_engine) == ["cidade"]
