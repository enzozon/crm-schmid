"""Tabelas e gravador da produção da Ezze (spec 060, parte 4): PostgreSQL com RLS, sem navegador.

Só dado fictício. Os pacotes saem da própria `Rodada` do leitor.
"""

import itertools
import json
import os
import stat
import time
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from app import cli
from app.ezze import gravar as gravador
from app.ezze import leitura as leitor
from app.ezze import rotas
from app.ezze.coletor import Resposta, RespostasApolice, _corretoras
from app.ezze.leitura import Conhecida, Conhecidas, Rodada, ler_conhecidas
from app.robos import avisos
from tests.conftest import (
    criar_inquilino,
    criar_sessao,
    criar_usuario,
    logar,
    novo_cliente,
)
from tests.test_cadastro_db import _alembic
from tests.test_carteira_db import contexto, inserir_corretor

TABELAS = ("ezze_coletas", "ezze_apolices", "ezze_endossos", "ezze_parcelas")


def linhas(engine: Engine, sql: str, **params: Any) -> list[Any]:
    with engine.begin() as conn:
        return list(conn.execute(text(sql), params).all())


def totais(engine: Engine) -> list[int]:
    return [linhas(engine, f"SELECT count(*) FROM {t}")[0][0] for t in TABELAS]


def semear(engine: Engine, tenant: uuid.UUID) -> None:
    """Uma linha em cada tabela, sem passar pelo gravador."""
    with engine.begin() as conn:
        p = {"t": tenant, "c": uuid.uuid4(), "sha": uuid.uuid4().hex * 2}
        for sql in (
            "INSERT INTO ezze_coletas (id, tenant_id, sha256, coletada_em, periodo_ini,"
            " periodo_fim, situacao, contagens)"
            " VALUES (:c, :t, :sha, now(), '2026-11-01', '2026-12-10', 'ok', '{}')",
            "INSERT INTO ezze_apolices (tenant_id, numero, coleta_id, produto, ramo, emissao,"
            " emissao_lista, vigencia_ini, vigencia_fim, status, forma_pagamento,"
            " valor_total_centavos, valor_detalhe_informativo_centavos, listada_em, na_lista,"
            " a_conferir, comissoes) VALUES (:t, '1', :c, 'P', 'R', '2026-12-01', '2026-12-01',"
            " '2026-12-01', '2027-12-01', 'Emitida', 'Boleto', -1, -1, '{9001}', true, '{}', '[]')",
            "INSERT INTO ezze_endossos (tenant_id, numero_apolice, endosso, coleta_id, tipo,"
            " emissao, valor_total_centavos, diverge)"
            " VALUES (:t, '1', '0', :c, 'Apólice', '2026-12-01', -1, false)",
            "INSERT INTO ezze_parcelas (tenant_id, numero_apolice, endosso, parcela, coleta_id,"
            " vencimento, valor_centavos, status)"
            " VALUES (:t, '1', '0', 1, :c, '2026-12-01', -1, 'Pendente')",
        ):
            conn.execute(text(sql), p)


# --- tabelas ---


def test_so_o_gestor_do_tenant_le(
    owner_engine: Engine, app_engine: Engine, tenant: uuid.UUID
) -> None:
    outro = criar_inquilino(owner_engine, "Outra assessoria")
    semear(owner_engine, tenant)

    def ve(de: uuid.UUID, papel: str) -> list[int]:
        email = f"{uuid.uuid4().hex}@exemplo.test"
        sessao = criar_sessao(owner_engine, de, criar_usuario(owner_engine, de, email, papel))
        with app_engine.begin() as conn:
            contexto(conn, de, sessao)
            return [conn.scalar(text(f"SELECT count(*) FROM {t}")) or 0 for t in TABELAS]

    assert ve(tenant, "gestor") == [1, 1, 1, 1]
    for de, papel in ((tenant, "comercial"), (tenant, "administrativo"), (outro, "gestor")):
        assert ve(de, papel) == [0, 0, 0, 0], papel
    with app_engine.begin() as conn:  # sem sessão
        assert conn.scalar(text("SELECT count(*) FROM ezze_apolices")) == 0


@pytest.mark.parametrize("tabela", TABELAS)
def test_rls_forcada_e_escrita_so_do_dono(owner_engine: Engine, tabela: str) -> None:
    [rls] = linhas(
        owner_engine,
        "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE oid = to_regclass(:t)",
        t=tabela,
    )
    assert tuple(rls) == (True, True)
    acessos = linhas(
        owner_engine,
        "SELECT r, p FROM unnest(ARRAY['crm_app', 'crm_auth', 'crm_publico']) r,"
        " unnest(ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE']) p"
        " WHERE has_table_privilege(r, :t, p)",
        t=tabela,
    )
    assert [tuple(a) for a in acessos] == [("crm_app", "SELECT")]


def test_gestor_nao_escreve(owner_engine: Engine, app_engine: Engine, tenant: uuid.UUID) -> None:
    semear(owner_engine, tenant)
    gestora = criar_usuario(owner_engine, tenant, "gestora@exemplo.test", "gestor")
    sessao = criar_sessao(owner_engine, tenant, gestora)
    for sql in ("UPDATE ezze_apolices SET status = 'x'", "DELETE FROM ezze_parcelas"):
        with pytest.raises(DBAPIError) as erro, app_engine.begin() as conn:
            contexto(conn, tenant, sessao)
            conn.execute(text(sql))
        assert getattr(erro.value.orig, "sqlstate", None) == "42501"


def test_migracao_sobe_desce_e_recusa_com_dados(
    owner_engine: Engine, tenant: uuid.UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    def existem() -> list[bool]:
        return [
            linhas(owner_engine, f"SELECT to_regclass('{t}')")[0][0] is not None for t in TABELAS
        ]

    monkeypatch.delenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", raising=False)
    try:
        assert _alembic("downgrade", "0119").returncode == 0  # vazia: desce sem confirmar
        assert not any(existem())
        assert _alembic("upgrade", "head").returncode == 0
        semear(owner_engine, tenant)
        recusa = _alembic("downgrade", "0119")
        assert recusa.returncode != 0 and "0120 recusado" in recusa.stderr
        assert totais(owner_engine) == [1, 1, 1, 1]
        monkeypatch.setenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", "1")
        assert _alembic("downgrade", "0119").returncode == 0
        assert not any(existem())
    finally:
        sobe = _alembic("upgrade", "head")
    assert sobe.returncode == 0, sobe.stderr
    assert all(existem())


# --- pacotes ---

DIA = date(2026, 12, 10)
A, B, C = "10000000000000001", "10000000000000002", "10000000000000003"
CNPJ = "11222333000181"
VAZIO = "Não existe registro para ser apresentado pelo filtro informado!"
SEGURADO = "Beltrana Segurada Inventada"
Saida = tuple[int, dict[str, Any]]


def resposta(chave: str, itens: list[dict[str, Any]], **extra: Any) -> Resposta:
    return Resposta(200, json.dumps({"codigoHttp": 200, "objetoRetorno": {chave: itens, **extra}}))


def ap(
    numero: str = A,
    endossos: tuple[tuple[Any, ...], ...] = ((0, "Apólice", 300.3, (100.1, 200.2)),),
    lideres: tuple[tuple[Any, ...], ...] = (("true", 9001),),  # líder, código e %
    em: tuple[int, ...] = (9001,),  # corretoras que listam
    emissao: str = "2026-12-01",
    fim: str = "2027-12-01",
    na_lista_em: str | None = None,  # data que a lista mostra, se outra
    parcela_status: str = "Pendente",
    **detalhe: Any,
) -> dict[str, Any]:
    fixo = {
        "NumeroApolice": numero,
        "NomeProduto": "Produto Ficticio",
        "NomeRamo": "Ramo Ficticio",
        "NomeSegurado": SEGURADO,
        "DataEmissao": emissao,
    }
    linha = {
        "ValorTotal": 1.5,
        "DescricaoStatus": "Emitida",
        "DataInicioVigencia": emissao,
        "DataFimVigencia": fim,
        "FormaPagamento": "Boleto",
    }
    respostas = RespostasApolice(
        detalhe=resposta("DetalheApolice", [fixo | linha | detalhe]),
        endossos=resposta(
            "Endossos",
            [
                fixo
                | {
                    "IdEndosso": 7000 + n,
                    "NumeroEndosso": n,
                    "NomeTipoEndosso": tipo,
                    "ValorTotal": valor,
                    "SituacaoParcela": "Pendente",
                }
                for n, tipo, valor, _ in endossos
            ],
        ),
        parcelas={
            7000 + n: resposta(
                "Parcelas",
                [
                    {
                        "NumeroEndosso": n,
                        "NumeroParcela": i,
                        "DataVencimento": "2027-01-10",
                        "ValorParcela": parcela,
                        "NomeStatusParcela": parcela_status,
                    }
                    for i, parcela in enumerate(parcelas, 1)
                ],
            )
            for n, _, _, parcelas in endossos
        },
        corretoras=resposta(
            "CorretoresApolice",
            [
                {
                    "NumeroApolice": int(numero),
                    "CodigoCorretor": codigo,
                    "PeComissao": pct[0] if pct else 20.5,
                    "CorretorLider": lider,
                }
                for lider, codigo, *pct in lideres
            ],
        ),
    )
    lista = fixo | {"DataEmissao": na_lista_em or emissao}
    return {"numero": numero, "em": em, "lista": lista, "respostas": respostas}


def preencher(
    rodada: Rodada,
    listadas: tuple[dict[str, Any], ...],
    achadas: tuple[dict[str, Any], ...] = (),
    so_achadas: tuple[str, ...] = (),
) -> None:
    """O que o leitor teria lido do portal."""
    corretoras = [
        {"CodigoPessoa": c, "NomePessoa": f"Corretora {c} Ficticia", "NumeroCpfCnpj": CNPJ}
        for c in (9001, 9002)
    ]
    rodada.corretoras = resposta("ConsultaCorretoresAssessoria", corretoras)
    rodada.codigos = _corretoras(rodada.corretoras)
    for c in (9001, 9002):
        itens = [a["lista"] for a in listadas if c in a["em"]]
        vazia = Resposta(400, json.dumps({"mensagemRetorno": VAZIO}))
        paginacao = [{"NumeroTotalPaginas": 1}]
        lista = resposta("Apolices", itens, Paginacao=paginacao) if itens else vazia
        rodada.listas[str(c)] = {rodada.periodo: [lista]}
    fechadas = {*rodada.conhecidas.apolices, *so_achadas}
    for a in (*listadas, *achadas):
        rodada.onde[a["numero"]] = (str(a["em"][0]), rodada.periodo)
        if a["numero"] not in fechadas:
            rodada.apolices[a["numero"]] = a["respostas"]


def pacote(
    *listadas: dict[str, Any],
    dia: date = DIA,
    so_lista: tuple[str, ...] = (),  # conhecidas que o leitor não abriu
    achadas: tuple[dict[str, Any], ...] = (),  # fora do período, achadas na procura
    so_achadas: tuple[str, ...] = (),  # das achadas, as que o teto não deixou abrir
    incompleta: bool = False,
    **mudar: Any,
) -> dict[str, Any]:
    periodo = ((dia.replace(day=1) - timedelta(days=1)).replace(day=1), dia)
    conhecidas = {n: Conhecida(emissao=dia, listada_em="9001") for n in so_lista}
    rodada = Rodada(periodo, Conhecidas(apolices=conhecidas), incompleta=incompleta)
    preencher(rodada, listadas, achadas, so_achadas)
    return {
        "versao": 1,
        "falha": None,
        "coletada_em": datetime(dia.year, dia.month, dia.day, 16, tzinfo=UTC).isoformat(),
        "periodo_ini": periodo[0].isoformat(),
        "periodo_fim": periodo[1].isoformat(),
        **rodada.pacote(),
        **mudar,
    }


def depois(dias: int) -> date:
    return DIA + timedelta(days=dias)


@pytest.fixture
def arquivo(tmp_path: Path) -> Path:
    return tmp_path / "estado" / "conhecidas.json"


@pytest.fixture
def gravar(
    tenant: uuid.UUID,
    tmp_path: Path,
    arquivo: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[..., Saida]:
    monkeypatch.setattr(gravador, "_hoje", lambda: DIA)

    def gravar(conteudo: dict[str, Any] | bytes, *opcoes: str) -> Saida:
        dados = conteudo if isinstance(conteudo, bytes) else json.dumps(conteudo).encode()
        origem = tmp_path / "pacote.json"
        origem.write_bytes(dados)
        capsys.readouterr()
        codigo = cli.main(
            ["ezze-gravar", str(origem), "--tenant", str(tenant), "--conhecidas", str(arquivo)]
            + list(opcoes)
        )
        saida = capsys.readouterr()
        for reservado in (SEGURADO, A, B, C, "9001"):  # só códigos e contagens
            assert reservado not in saida.out + saida.err
        return codigo, json.loads(saida.out)

    return gravar


def vigente(engine: Engine, numero: str = A) -> Any:
    return linhas(
        engine,
        "SELECT a.* FROM ezze_apolices a JOIN ezze_coletas c ON c.id = a.coleta_id"
        " WHERE numero = :n ORDER BY c.coletada_em DESC LIMIT 1",
        n=numero,
    )[0]


def recusada(saida: Saida, motivo: str) -> None:
    assert saida == (1, {"resultado": "recusada", "motivo": motivo})


def vincular(
    engine: Engine, tenant: uuid.UUID, codigo: str, base: int, seguradora: str = "ezze"
) -> uuid.UUID:
    dono = criar_usuario(engine, tenant, f"dono{base}@exemplo.test")
    with engine.begin() as conn:
        corretor: uuid.UUID = inserir_corretor(conn, tenant, dono, f"{base:09}")
        conn.execute(
            text(
                "INSERT INTO vinculos_seguradora (tenant_id, corretor_id, seguradora,"
                " codigo_na_seguradora, fonte) VALUES (:t, :c, :s, :cod, 'portal')"
            ),
            {"t": tenant, "c": corretor, "s": seguradora, "cod": codigo},
        )
    return corretor


# --- gravação ---


def test_grava_em_centavos_e_sem_dado_do_segurado(gravar: Any, owner_engine: Engine) -> None:
    endossos = (
        (0, "Apólice", 300.3, (100.1, 200.2)),
        (5, "Cobrança", -50.05, (-50.05,)),
        (9, "Sem Movimento", 0, ()),
    )
    codigo, saida = gravar(pacote(ap(endossos=endossos)))
    assert (codigo, saida["resultado"], saida["situacao"]) == (0, "gravada", "ok")
    assert totais(owner_engine) == [1, 1, 3, 3]
    a = vigente(owner_engine)
    assert (a.valor_total_centavos, a.valor_detalhe_informativo_centavos) == (25025, 150)
    assert (a.corretor_codigo, str(a.comissao_pct), a.na_lista, a.a_conferir) == (
        "9001",
        "20.5",
        True,
        [],
    )
    valores = linhas(
        owner_engine,
        "SELECT endosso, parcela, valor_centavos FROM ezze_parcelas ORDER BY 1, 2",
    )
    assert [tuple(v) for v in valores] == [("0", 1, 10010), ("0", 2, 20020), ("5", 1, -5005)]
    for tabela in TABELAS:
        assert SEGURADO not in str(linhas(owner_engine, f"SELECT * FROM {tabela}"))


def test_mesmo_pacote_duas_vezes_nao_cria_nada(
    gravar: Any, owner_engine: Engine, arquivo: Path
) -> None:
    primeiro = pacote(ap())
    gravar(primeiro)
    antes = totais(owner_engine)
    arquivo.unlink()
    assert gravar(primeiro) == (0, {"resultado": "repetida"})
    assert totais(owner_engine) == antes
    assert ler_conhecidas(arquivo).apolices.keys() == {A}  # refaz o arquivo que faltou


def test_coleta_sem_mudanca_so_cria_a_coleta(gravar: Any, owner_engine: Engine) -> None:
    gravar(pacote(ap()))
    _, saida = gravar(pacote(ap(), dia=depois(1)))
    assert (saida["contagens"]["novas"], saida["contagens"]["alteradas"]) == (0, 0)
    assert totais(owner_engine) == [2, 1, 1, 2]


def test_mudanca_e_versao_nova_e_a_antiga_fica(gravar: Any, owner_engine: Engine) -> None:
    gravar(pacote(ap(), ap(B)))
    antes = linhas(owner_engine, "SELECT * FROM ezze_endossos ORDER BY numero_apolice")
    dois = ((0, "Apólice", 300.3, (100.1, 200.2)), (3, "Cobrança", 10, (10,)))
    _, saida = gravar(pacote(ap(endossos=dois), ap(B), dia=depois(1)))
    assert (saida["contagens"]["novas"], saida["contagens"]["alteradas"]) == (0, 1)
    assert totais(owner_engine) == [2, 3, 4, 7]  # a versão nova vem inteira; a B não mudou
    assert vigente(owner_engine).valor_total_centavos == 31030
    agora = linhas(owner_engine, "SELECT * FROM ezze_endossos")
    assert set(map(tuple, antes)) <= set(map(tuple, agora))


def test_endosso_que_sumiu_nao_soma_na_versao_nova(gravar: Any, owner_engine: Engine) -> None:
    dois = ((0, "Apólice", 300.3, (300.3,)), (3, "Cobrança", 10, (10,)))
    gravar(pacote(ap(endossos=dois)))
    gravar(pacote(ap(), dia=depois(1)))
    a = vigente(owner_engine)
    assert a.valor_total_centavos == 30030
    [(soma,)] = linhas(
        owner_engine,
        "SELECT sum(valor_total_centavos) FROM ezze_endossos WHERE coleta_id = :c",
        c=a.coleta_id,
    )
    assert soma == 30030


def test_so_o_status_da_parcela_muda(gravar: Any, owner_engine: Engine) -> None:
    gravar(pacote(ap()))
    _, saida = gravar(pacote(ap(parcela_status="Quitado"), dia=depois(1)))
    assert saida["contagens"]["alteradas"] == 1
    status = "SELECT DISTINCT status FROM ezze_parcelas WHERE coleta_id = :c"
    assert linhas(owner_engine, status, c=vigente(owner_engine).coleta_id) == [("Quitado",)]


def test_vigente_nao_mistura_endosso_nem_parcela_de_outra_coleta(
    gravar: Any, owner_engine: Engine
) -> None:
    dois = ((0, "Apólice", 300.3, (100.1, 200.2)), (3, "Cobrança", 10, (10,)))
    um = ((0, "Apólice", 300.3, (300.3,)),)
    gravar(pacote(ap(endossos=dois), ap(B)))
    gravar(pacote(ap(endossos=um), ap(B), dia=depois(1)))
    _, saida = gravar(pacote(ap(endossos=um), ap(B), dia=depois(2)))
    assert saida["contagens"]["alteradas"] == 0
    gravar(pacote(ap(B), dia=depois(3)))  # sumiu: a versão é copiada do que o banco tem
    coleta = vigente(owner_engine).coleta_id
    for tabela in ("ezze_endossos", "ezze_parcelas"):
        conta = f"SELECT count(*) FROM {tabela} WHERE coleta_id = :c"
        assert linhas(owner_engine, conta, c=coleta) == [(1,)]


def test_pacote_mais_antigo_nao_vira_o_vigente(gravar: Any, owner_engine: Engine) -> None:
    gravar(pacote(ap()))
    antes = totais(owner_engine)
    velho = pacote(ap(endossos=((0, "Apólice", 1, (1,)),)), dia=depois(-1))
    recusada(gravar(velho), "pacote_antigo")
    mesma_hora = pacote(ap(endossos=((0, "Apólice", 1, (1,)),)))
    recusada(gravar(mesma_hora), "pacote_antigo")
    assert totais(owner_engine) == antes
    assert vigente(owner_engine).valor_total_centavos == 30030


def test_soma_das_parcelas_diferente_marca_sem_recusar(gravar: Any, owner_engine: Engine) -> None:
    codigo, saida = gravar(pacote(ap(endossos=((0, "Apólice", 300.3, (100.1, 200.21)),))))
    assert (codigo, saida["contagens"]["endossos_divergentes"]) == (0, 1)
    assert linhas(owner_engine, "SELECT diverge FROM ezze_endossos")[0][0] is True
    assert vigente(owner_engine).valor_total_centavos == 30030  # vale o endosso


def test_status_e_tipo_desconhecidos_ficam_a_conferir(gravar: Any, owner_engine: Engine) -> None:
    gravar(pacote(ap(endossos=((0, "Outro", 1, (1,)),), DescricaoStatus="Outro")))
    assert vigente(owner_engine).a_conferir == ["status_desconhecido", "tipo_endosso_desconhecido"]


def test_fracao_de_centavo_no_detalhe_informativo_nao_recusa(
    gravar: Any, owner_engine: Engine
) -> None:
    codigo, saida = gravar(pacote(ap(ValorTotal=300.301), ap(B)))
    assert (codigo, saida["contagens"]["detalhe_com_fracao"]) == (0, 1)
    a, b = vigente(owner_engine), vigente(owner_engine, B)
    assert (a.valor_detalhe_informativo_centavos, a.valor_total_centavos) == (None, 30030)
    assert b.valor_detalhe_informativo_centavos == 150
    _, saida = gravar(pacote(ap(ValorTotal=300.301), ap(B), dia=depois(1)))
    assert saida["contagens"]["alteradas"] == 0


# --- fora da lista ---


def test_apolice_que_sumiu_da_lista_fica_marcada_e_pode_voltar(
    gravar: Any, owner_engine: Engine
) -> None:
    gravar(pacote(ap(), ap(B)))
    _, saida = gravar(pacote(ap(B), dia=depois(1), so_lista=(B,)))
    assert saida["contagens"]["sairam_da_lista"] == 1
    assert saida["contagens"]["fora_da_lista"] == 1
    a = vigente(owner_engine)
    assert (a.na_lista, a.valor_total_centavos) == (False, 30030)
    versao = "SELECT count(*) FROM ezze_parcelas WHERE coleta_id = :c"
    assert linhas(owner_engine, versao, c=a.coleta_id)[0][0] == 2  # versão inteira
    assert vigente(owner_engine, B).na_lista is True
    gravar(pacote(ap(), ap(B), dia=depois(2), so_lista=(A, B)))
    assert vigente(owner_engine).na_lista is True


def test_fora_do_periodo_so_marca_quem_foi_procurada(gravar: Any, owner_engine: Engine) -> None:
    antigas = [ap(n, emissao="2026-11-05") for n in (A, B, C)]
    gravar(pacote(*antigas))
    janeiro = date(2027, 1, 5)  # o período já não inclui novembro
    monta = pacote(ap("4", emissao="2027-01-02"), achadas=(antigas[1],), dia=janeiro)
    with pytest.MonkeyPatch.context() as m:
        m.setattr(gravador, "FOLGA_RELOGIO", timedelta(days=3650))
        codigo, _ = gravar(monta | {"refazer_nao_encontradas": [C]})
    assert codigo == 0
    assert [vigente(owner_engine, n).na_lista for n in (A, B, C)] == [True, True, False]


def test_periodo_usa_a_data_da_lista_e_nao_a_emissao(
    gravar: Any, owner_engine: Engine, arquivo: Path
) -> None:
    antiga = ap(emissao="2026-10-20", na_lista_em="2026-12-01")
    gravar(pacote(antiga))
    assert ler_conhecidas(arquivo).apolices[A].emissao == date(2026, 12, 1)
    recusada(gravar(pacote(dia=depois(1))), "portal_vazio")
    gravar(pacote(ap(B), dia=depois(1)))
    assert vigente(owner_engine).na_lista is False


def test_incompleta_tambem_marca_a_que_sumiu(gravar: Any, owner_engine: Engine) -> None:
    """O teto corta entre apólices: as listas vêm inteiras."""
    gravar(pacote(ap(), ap(B)))
    _, saida = gravar(pacote(ap(B), dia=depois(1), so_lista=(B,), incompleta=True))
    assert (saida["situacao"], saida["contagens"]["sairam_da_lista"]) == ("incompleta", 1)
    assert vigente(owner_engine).na_lista is False


def test_listas_cortadas_nao_tiram_ninguem_da_lista(gravar: Any, owner_engine: Engine) -> None:
    """O teto parou a divisão de uma lista: quem falta pode só não ter sido lido."""
    gravar(pacote(ap(em=(9001, 9002)), ap(B)))
    antes = vigente(owner_engine).listada_em
    cortado = pacote(
        ap(em=(9001,)), dia=depois(1), so_lista=(A,), incompleta=True, listas_cortadas=True
    )
    codigo, saida = gravar(cortado)
    assert (codigo, saida["situacao"], saida["contagens"]["sairam_da_lista"]) == (
        0,
        "incompleta",
        0,
    )
    assert vigente(owner_engine, B).na_lista is True
    assert vigente(owner_engine).listada_em == antes and len(antes) == 2
    codigo, saida = gravar(pacote(dia=depois(2), incompleta=True, listas_cortadas=True))
    assert (codigo, saida["contagens"]["sairam_da_lista"]) == (0, 0)  # nem é portal vazio


def test_pacote_de_antes_das_partes_continua_valido(gravar: Any) -> None:
    antigo = pacote(ap())
    del antigo["listas_cortadas"]
    assert gravar(antigo)[0] == 0


@pytest.fixture
def sem_relogio(monkeypatch: pytest.MonkeyPatch) -> None:
    """Aceita pacote com data depois de hoje."""
    monkeypatch.setattr(gravador, "FOLGA_RELOGIO", timedelta(days=3650))


JANEIRO = date(2027, 1, 5)  # o período já não inclui novembro


@pytest.mark.usefixtures("sem_relogio")
@pytest.mark.parametrize("aberta", [True, False])
def test_achada_na_procura_atualiza_quem_a_lista(
    gravar: Any, owner_engine: Engine, arquivo: Path, aberta: bool
) -> None:
    gravar(pacote(ap(emissao="2026-11-05"), ap(B, emissao="2026-11-05")))
    achada = ap(emissao="2026-11-05", em=(9002,))
    fechadas = () if aberta else (A,)
    lido = pacote(achadas=(achada,), so_achadas=fechadas, incompleta=not aberta, dia=JANEIRO)
    assert (lido["refazer_encontradas"], set(lido["apolices"])) == (
        {A: "9002"},
        {A} if aberta else set(),
    )
    codigo, saida = gravar(lido)
    assert (codigo, saida["contagens"]["alteradas"]) == (0, 1)
    a = vigente(owner_engine)
    assert (a.listada_em, a.na_lista, a.valor_total_centavos) == (["9002"], True, 30030)
    assert vigente(owner_engine, B).listada_em == ["9001"]
    assert ler_conhecidas(arquivo).apolices[A].listada_em == "9002"
    # só a aberta foi conferida; a outra continua devendo
    conferidas = linhas(
        owner_engine, "SELECT verificadas FROM ezze_coletas ORDER BY coletada_em DESC LIMIT 1"
    )
    assert conferidas[0][0] == ([A] if aberta else [])


@pytest.mark.usefixtures("sem_relogio")
def test_achada_em_uma_das_corretoras_que_ja_a_listavam_nao_muda(
    gravar: Any, owner_engine: Engine
) -> None:
    antiga = ap(emissao="2026-11-05", em=(9001, 9002))
    gravar(pacote(antiga))
    codigo, saida = gravar(pacote(achadas=(antiga,), dia=JANEIRO))
    assert (codigo, saida["contagens"]["alteradas"]) == (0, 0)
    assert vigente(owner_engine).listada_em == ["9001", "9002"]


@pytest.mark.usefixtures("sem_relogio")
@pytest.mark.parametrize("aberta", [True, False])
def test_marcada_que_volta_fora_do_periodo(gravar: Any, owner_engine: Engine, aberta: bool) -> None:
    antiga = ap(emissao="2026-11-05")
    gravar(pacote(antiga, ap(B)))
    gravar(pacote(ap(B), dia=depois(1)))
    assert vigente(owner_engine).na_lista is False
    fechadas = () if aberta else (A,)
    gravar(
        pacote(ap(B), achadas=(antiga,), so_achadas=fechadas, incompleta=not aberta, dia=JANEIRO)
    )
    assert vigente(owner_engine).na_lista is True


@pytest.mark.usefixtures("sem_relogio")
def test_achada_conhecida_so_de_outro_tenant_e_recusada(gravar: Any, owner_engine: Engine) -> None:
    outro = criar_inquilino(owner_engine, "Outra assessoria")
    gravar(pacote(ap(emissao="2026-11-05")), "--tenant", str(outro))
    antes = totais(owner_engine)
    lido = pacote(achadas=(ap(emissao="2026-11-05"),), dia=JANEIRO)
    recusada(gravar(lido), "conhecidas_desatualizadas")
    assert totais(owner_engine) == antes


def test_pacote_do_leitor_atual_e_aceito(
    gravar: Any, owner_engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Do `main` do leitor ao banco; só a tela é trocada."""
    hoje = leitor._hoje().isoformat()
    monkeypatch.setattr(leitor, "PASTA", tmp_path / "pacotes")
    monkeypatch.setattr(Rodada, "ler", lambda self: preencher(self, (ap(emissao=hoje),)))
    assert leitor.main([]) == 0
    [lido] = (tmp_path / "pacotes").iterdir()
    assert gravar(lido.read_bytes())[1]["resultado"] == "gravada"
    assert vigente(owner_engine).valor_total_centavos == 30030


def test_portal_vazio(gravar: Any, owner_engine: Engine) -> None:
    codigo, saida = gravar(pacote())  # sem nada no CRM, zero é zero
    assert (codigo, saida["contagens"]["apolices"]) == (0, 0)
    gravar(pacote(ap(), dia=depois(1)))
    antes = totais(owner_engine)
    recusada(gravar(pacote(dia=depois(2))), "portal_vazio")
    assert totais(owner_engine) == antes


# --- carga histórica ---


def test_historico_aceita_periodo_longo(gravar: Any, owner_engine: Engine) -> None:
    antigo = pacote(ap(emissao="2026-08-15"), periodo_ini="2026-08-01")
    recusada(gravar(antigo), "pacote_invalido")
    assert gravar(antigo, "--historico")[1]["resultado"] == "gravada"
    assert totais(owner_engine)[:2] == [1, 1]


@pytest.mark.parametrize("campo", ["periodo_ini", "periodo_fim"])
def test_historico_recusa_periodo_incoerente(gravar: Any, owner_engine: Engine, campo: str) -> None:
    # início depois do fim, ou fim depois do dia da coleta (2026-12-10)
    recusada(gravar(pacote(ap()) | {campo: "2026-12-11"}, "--historico"), "pacote_invalido")
    assert totais(owner_engine) == [0, 0, 0, 0]


def test_historico_nao_vale_na_rodada(
    tenant: uuid.UUID,
    owner_engine: Engine,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(gravador, "PASTA", tmp_path)
    (tmp_path / gravador.MARCA).touch()
    assert cli.main(["ezze-gravar", "--rodada", "--historico", "--tenant", str(tenant)]) == 2
    assert "--historico" in capsys.readouterr().err
    assert (tmp_path / gravador.MARCA).exists()
    assert totais(owner_engine) == [0, 0, 0, 0]


def test_historico_ensaio_nao_grava(gravar: Any, owner_engine: Engine, arquivo: Path) -> None:
    antigo = pacote(ap(emissao="2026-08-15"), periodo_ini="2026-08-01")
    assert gravar(antigo, "--historico", "--dry-run")[1]["resultado"] == "ensaio"
    assert totais(owner_engine) == [0, 0, 0, 0]
    assert not arquivo.exists()


def test_historico_e_depois_a_rodada_diaria(
    gravar: Any, rodada: Any, owner_engine: Engine, arquivo: Path, enviados: list[str]
) -> None:
    recente = ap(A, emissao="2026-11-10")
    antigas = [
        ap(B, emissao="2026-06-10"),
        ap(C, emissao="2026-09-10"),
        ap("10000000000000004", emissao="2026-02-10"),
    ]
    periodos = [
        ("2026-11-01", "2026-12-01"),
        ("2026-06-01", "2026-06-30"),
        ("2026-07-01", "2026-10-31"),
        ("2026-01-01", "2026-05-31"),
    ]
    for antes, (apolice, (ini, fim)) in enumerate(zip([recente, *antigas], periodos, strict=True)):
        lido = pacote(apolice, dia=depois(antes - 9), periodo_ini=ini, periodo_fim=fim)
        _, saida = gravar(lido, "--historico")
        assert (saida["contagens"]["novas"], saida["contagens"]["sairam_da_lista"]) == (1, 0)
    conhecidas = ler_conhecidas(arquivo)
    assert conhecidas.apolices.keys() == set(conhecidas.refazer) == {A, B, C, antigas[-1]["numero"]}
    nova = ap("10000000000000005")
    # o teto cortou antes de procurar as antigas: ninguém some
    _, saida = rodada(pacote(recente, nova, incompleta=True, dia=DIA))
    assert (saida["contagens"]["sairam_da_lista"], saida["contagens"]["fora_da_lista"]) == (0, 0)
    # na seguinte, a procura acha as três iguais: nenhuma versão repetida
    _, saida = rodada(pacote(recente, nova, achadas=tuple(antigas), dia=depois(1)))
    contagens = saida["contagens"]
    assert (contagens["novas"], contagens["alteradas"], contagens["fora_da_lista"]) == (0, 0, 0)
    assert (contagens["apolices"], totais(owner_engine)[1]) == (5, 5)
    assert enviados == []


# --- corretora ---


def test_lider_ligada_pelo_codigo_e_sem_vinculo_marcada(
    gravar: Any, owner_engine: Engine, tenant: uuid.UUID
) -> None:
    corretor = vincular(owner_engine, tenant, "9001", 1)
    outro = criar_inquilino(owner_engine, "Outra assessoria")
    vincular(owner_engine, outro, "9002", 2)  # vínculo de outro tenant não vale
    codigo, saida = gravar(
        pacote(
            ap(A, em=(9001, 9002), lideres=(("true", 9001), ("false", 9002))),
            ap(B, em=(9002,), lideres=(("true", 9002),)),
        )
    )
    assert codigo == 0
    a, b = vigente(owner_engine), vigente(owner_engine, B)
    assert (a.corretor_id, a.sem_corretora) == (corretor, False)
    assert (b.corretor_id, b.corretor_codigo, b.sem_corretora) == (None, "9002", True)
    assert (saida["contagens"]["apolices"], saida["contagens"]["sem_corretora"]) == (2, 1)
    assert linhas(owner_engine, "SELECT count(*) FROM corretores")[0][0] == 2  # não cria


def test_vinculo_feito_depois_liga_na_coleta_seguinte(
    gravar: Any, owner_engine: Engine, tenant: uuid.UUID
) -> None:
    gravar(pacote(ap()))
    corretor = vincular(owner_engine, tenant, "9001", 1)
    gravar(pacote(ap(), dia=depois(1), so_lista=(A,)))
    assert vigente(owner_engine).corretor_id == corretor
    assert totais(owner_engine)[1] == 2


def test_vinculo_de_outra_seguradora_nao_liga(
    gravar: Any, owner_engine: Engine, tenant: uuid.UUID
) -> None:
    vincular(owner_engine, tenant, "9001", 1, seguradora="mapfre")
    gravar(pacote(ap()))
    assert vigente(owner_engine).corretor_id is None


def test_pct_e_o_da_lider_e_nao_o_da_primeira(gravar: Any, owner_engine: Engine) -> None:
    gravar(pacote(ap(lideres=(("false", 9002, 5), ("true", 9001, 20.5)))))
    a = vigente(owner_engine)
    assert (a.corretor_codigo, str(a.comissao_pct)) == ("9001", "20.5")


def test_codigo_em_dois_corretores_nao_escolhe(
    gravar: Any, owner_engine: Engine, tenant: uuid.UUID
) -> None:
    vincular(owner_engine, tenant, "9001", 1)
    vincular(owner_engine, tenant, "9001", 2)
    gravar(pacote(ap()))
    a = vigente(owner_engine)
    assert (a.corretor_id, a.sem_corretora) == (None, True)


@pytest.mark.parametrize(
    "lideres",
    [
        (),
        (("false", 9001),),
        (("true", 9001), ("true", 9002)),
        (("true", 9001), ("talvez", 9002)),
        (("true", 8001),),  # fora da lista da assessoria
    ],
)
def test_lider_a_conferir(
    gravar: Any, owner_engine: Engine, tenant: uuid.UUID, lideres: Any
) -> None:
    vincular(owner_engine, tenant, "9001", 1)
    codigo, saida = gravar(pacote(ap(lideres=lideres)))
    assert (codigo, saida["contagens"]["lider_a_conferir"]) == (0, 1)
    a = vigente(owner_engine)
    assert (a.corretor_codigo, a.corretor_id, a.comissao_pct) == (None, None, None)
    assert (a.a_conferir, a.sem_corretora) == (["lider"], False)


DUAS = (("true", 9001, 20.5), ("false", 9002, 5))


def test_guarda_so_codigo_lider_e_pct_de_cada_corretora(gravar: Any, owner_engine: Engine) -> None:
    gravar(pacote(ap(lideres=(*DUAS, ("talvez", 8001, 1.25)))))
    a = vigente(owner_engine)
    assert sorted(a.comissoes, key=lambda c: c["pct"]) == [
        {"codigo": None, "lider": None, "pct": "1.25"},  # fora da assessoria: sem o código
        {"codigo": "9001", "lider": True, "pct": "20.5"},
        {"codigo": "9002", "lider": False, "pct": "5"},
    ]
    assert a.a_conferir == ["lider"]


@pytest.mark.parametrize(
    ("lideres", "muda"),
    [
        (DUAS[:1], True),  # a segunda saiu
        ((DUAS[0], ("false", 9002, 5.5)), True),
        ((DUAS[0], ("talvez", 9002, 5)), True),
        ((DUAS[0], ("false", 8001, 5)), True),
        (DUAS[::-1], False),  # só a ordem do portal
        ((("true", 9001, 20.5), ("false", 9002, 5.0)), False),
    ],
)
def test_mudanca_em_qualquer_corretora_e_versao_nova(
    gravar: Any, owner_engine: Engine, lideres: Any, muda: bool
) -> None:
    gravar(pacote(ap(lideres=DUAS)))
    _, saida = gravar(pacote(ap(lideres=lideres), dia=depois(1)))
    assert saida["contagens"]["alteradas"] == int(muda)
    assert totais(owner_engine)[1] == 1 + muda


# --- recusa ---


def _na_apolice(**mudar: Any) -> Callable[[dict[str, Any]], None]:
    return lambda p: p["apolices"][A].update(mudar)


def _no_endosso(**mudar: Any) -> Callable[[dict[str, Any]], None]:
    return lambda p: p["apolices"][A]["endossos"][0].update(mudar)


@pytest.mark.parametrize(
    ("estragar", "motivo"),
    [
        (lambda p: p.update(versao=2), "pacote_invalido"),
        (lambda p: p.pop("listadas"), "pacote_invalido"),
        (lambda p: p.update(corretoras=0), "pacote_invalido"),
        (lambda p: p.update(coletada_em="2026-12-10T16:00:00"), "pacote_invalido"),
        (lambda p: p.update(coletada_em="2999-12-10T16:00:00Z"), "pacote_invalido"),
        (lambda p: p.update(periodo_ini="2026-12-01"), "pacote_invalido"),
        (lambda p: p.update(periodo_fim="2026-12-11"), "pacote_invalido"),
        (lambda p: p.update(refazer_nao_encontradas=[A]), "pacote_invalido"),
        (lambda p: p.update(incompleta=True, refazer_nao_encontradas=[B]), "pacote_invalido"),
        (lambda p: p.update(listas_cortadas=True), "pacote_invalido"),  # e não incompleta
        (lambda p: p.pop("refazer_encontradas"), "pacote_invalido"),
        (lambda p: p.update(refazer_encontradas=None), "pacote_invalido"),
        (lambda p: p.update(refazer_encontradas={B: 9001}), "pacote_invalido"),
        (lambda p: p.update(refazer_encontradas={B: ["9001"]}), "pacote_invalido"),
        (lambda p: p.update(refazer_encontradas={B: SEGURADO}), "pacote_invalido"),
        (lambda p: p.update(refazer_encontradas={A: "9001"}), "pacote_invalido"),  # já listada
        (
            lambda p: p.update(refazer_encontradas={B: "9001"}, refazer_nao_encontradas=[B]),
            "pacote_invalido",
        ),
        (lambda p: p.update(refazer_encontradas={B: "9001"}), "conhecidas_desatualizadas"),
        (_na_apolice(NomeSegurado=SEGURADO), "pacote_invalido"),
        (_na_apolice(NumeroApolice=B), "pacote_invalido"),
        (_na_apolice(endossos=[]), "pacote_invalido"),
        (_na_apolice(DataEmissao="01/12/2026"), "pacote_invalido"),
        (_na_apolice(corretor_codigo=SEGURADO), "pacote_invalido"),
        (_na_apolice(valor_endossos="300.31"), "conferencia_diferente"),
        (_na_apolice(corretor_codigo="9002"), "conferencia_diferente"),
        (_no_endosso(diverge=True), "conferencia_diferente"),
        (_no_endosso(NomeTipoEndosso="Restituição"), "conferencia_diferente"),  # positiva
        (_no_endosso(ValorTotal="NaN"), "pacote_invalido"),
        (_no_endosso(ValorTotal=300.3), "pacote_invalido"),
        (_no_endosso(ValorTotal="300.301"), "valor_ilegivel"),
        (
            lambda p: p["apolices"][A]["endossos"][0]["parcelas"][0].update(ValorParcela="100.101"),
            "valor_ilegivel",
        ),
        (_no_endosso(ValorTotal="1E+999999999"), "valor_ilegivel"),
        (_no_endosso(ValorTotal="1E+99999999999999999999"), "valor_ilegivel"),
        (_no_endosso(ValorTotal="1E-99999999999999999999"), "valor_ilegivel"),
        (_na_apolice(valor_detalhe_informativo="1E+99999999999999999999"), "valor_ilegivel"),
        (lambda p: p.update(periodo_fim="0001-01-05"), "pacote_invalido"),
        (lambda p: p.update(coletada_em="0001-01-01T00:00:00Z"), "pacote_invalido"),
        (_na_apolice(DataFimVigencia="10000-01-01"), "pacote_invalido"),
        (lambda p: p["apolices"].clear(), "conhecidas_desatualizadas"),
        (lambda p: p["listadas"].clear(), "pacote_invalido"),  # lida sem dizer onde foi achada
        (lambda p: p.update(refazer_nao_encontradas=[B]), "conhecidas_desatualizadas"),
    ],
)
def test_recusa_sem_gravar_nada(
    gravar: Any, owner_engine: Engine, arquivo: Path, estragar: Any, motivo: str
) -> None:
    ruim = pacote(ap())
    estragar(ruim)
    recusada(gravar(ruim), motivo)
    assert totais(owner_engine) == [0, 0, 0, 0]
    assert not arquivo.exists()


def test_recusa_repetidos(gravar: Any, owner_engine: Engine) -> None:
    ruim = pacote(ap())
    endosso = ruim["apolices"][A]["endossos"][0]
    endosso["parcelas"].append(endosso["parcelas"][0])
    recusada(gravar(ruim), "conferencia_diferente")
    ruim = pacote(ap())
    ruim["apolices"][A]["endossos"] *= 2
    recusada(gravar(ruim), "conferencia_diferente")
    # a mesma apólice duas vezes no JSON: a última calaria a primeira
    texto = json.dumps(pacote(ap(), ap(B))).replace(B, A).encode()
    recusada(gravar(texto), "pacote_invalido")
    recusada(gravar(b"\xff{"), "pacote_invalido")
    assert totais(owner_engine) == [0, 0, 0, 0]


def test_erro_no_meio_desfaz_tudo(
    gravar: Any, owner_engine: Engine, arquivo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gravar(pacote(ap()))
    antes, conhecidas = totais(owner_engine), arquivo.read_bytes()
    # a última tabela é a que falha: as outras três já tinham linha
    monkeypatch.setattr(gravador, "_PARCELA", ("vencimento", "valor_centavos"))
    recusada(gravar(pacote(ap(), ap(B), dia=depois(1))), "falha_banco")
    assert totais(owner_engine) == antes
    assert arquivo.read_bytes() == conhecidas


def test_incompleta_entra_e_a_que_faltou_vem_na_proxima(
    gravar: Any, owner_engine: Engine, arquivo: Path
) -> None:
    cortado = pacote(ap(), ap(B), so_lista=(B,), incompleta=True)
    codigo, saida = gravar(cortado)
    assert (codigo, saida["situacao"], saida["contagens"]["pendentes"]) == (0, "incompleta", 1)
    assert ler_conhecidas(arquivo).apolices.keys() == {A}  # a B segue nova para o leitor


# --- ensaio, conhecidas e comando ---


def test_ensaio_conta_e_nao_grava_nada(gravar: Any, owner_engine: Engine, arquivo: Path) -> None:
    codigo, saida = gravar(pacote(ap(), ap(B)), "--dry-run")
    assert (codigo, saida["resultado"], saida["contagens"]["novas"]) == (0, "ensaio", 2)
    assert totais(owner_engine) == [0, 0, 0, 0]
    assert not arquivo.parent.exists()
    recusada(gravar(pacote(ap()) | {"versao": 2}, "--dry-run"), "pacote_invalido")


def test_conhecidas_no_formato_do_leitor(gravar: Any, arquivo: Path) -> None:
    gravar(pacote(ap(em=(9002,)), ap(B, emissao="2026-11-05")))
    assert stat.S_IMODE(arquivo.stat().st_mode) == 0o600
    assert stat.S_IMODE(arquivo.parent.stat().st_mode) == 0o700
    assert [p.name for p in arquivo.parent.iterdir()] == [arquivo.name]  # sem rascunho
    lidas = ler_conhecidas(arquivo)
    assert {n: (c.emissao, c.listada_em) for n, c in lidas.apolices.items()} == {
        A: (date(2026, 12, 1), "9002"),  # quem listou, não a líder
        B: (date(2026, 11, 5), "9001"),
    }


def test_rodizio_passa_por_todas_em_cinco_rodadas(gravar: Any, arquivo: Path) -> None:
    todas = [ap(str(n)) for n in range(1, 8)]
    numeros = {a["numero"] for a in todas}
    gravar(pacote(*todas))
    vistas: list[str] = []
    for i in range(1, 6):
        refazer = ler_conhecidas(arquivo).refazer
        assert len(refazer) == 2  # um quinto de 7, para cima
        vistas += refazer
        gravar(pacote(*todas, dia=depois(i), so_lista=tuple(numeros - set(refazer))))
    assert set(vistas) == numeros
    assert set(vistas[:7]) == numeros  # ninguém repete antes de todas passarem


def test_rodizio_nao_perde_a_vez_nem_prende_a_fila(gravar: Any, arquivo: Path) -> None:
    todas = [ap(str(n)) for n in range(1, 6)]
    numeros = {a["numero"] for a in todas}
    gravar(pacote(*todas))
    assert ler_conhecidas(arquivo).refazer == ["1"]
    # o teto cortou antes dela: continua sendo a primeira
    gravar(pacote(*todas, dia=depois(1), so_lista=tuple(numeros), incompleta=True))
    assert ler_conhecidas(arquivo).refazer == ["1"]
    # procurada e não encontrada: passa a vez
    resto = pacote(*todas[1:], dia=depois(2), so_lista=tuple(numeros - {"1"}))
    gravar(resto | {"refazer_nao_encontradas": ["1"]})
    assert ler_conhecidas(arquivo).refazer == ["2"]


def rodadas(
    gravar: Any,
    arquivo: Path,
    monkeypatch: pytest.MonkeyPatch,
    dias: list[date],
    quantas: int = 10,
    teto: dict[date, int] | None = None,  # só abre estas primeiras
    falhas: tuple[date, ...] = (),
) -> dict[date, list[str]]:
    """Carga no primeiro dia e uma rodada em cada um dos outros: o que o leitor abriu em cada."""
    todas = [ap(str(n), emissao=str(dias[0])) for n in range(1, quantas + 1)]
    abertas: dict[date, list[str]] = {}
    for dia in dias:
        monkeypatch.setattr(gravador, "_hoje", lambda dia=dia: dia)
        if dia == dias[0]:
            abertas[dia] = [a["numero"] for a in todas]
        elif dia in falhas:
            falha = {"versao": 1, "falha": "navegador_sem_login", "coletada_em": f"{dia}T16:00Z"}
            recusada(gravar(falha), "navegador_sem_login")
            continue
        else:
            refazer = ler_conhecidas(arquivo).refazer
            abertas[dia] = refazer[: (teto or {}).get(dia)]
        fechadas = tuple(a["numero"] for a in todas if a["numero"] not in abertas[dia])
        cortada = dia in (teto or {})
        assert gravar(pacote(*todas, dia=dia, so_lista=fechadas, incompleta=cortada))[0] == 0
    return abertas


def maior_espera(abertas: dict[date, list[str]]) -> int:
    """O maior número de dias corridos entre duas leituras da mesma apólice."""
    vistas: dict[str, list[date]] = {}
    for dia, numeros in abertas.items():
        for n in numeros:
            vistas.setdefault(n, []).append(dia)
    fim = max(abertas)
    return max((b - a).days for v in vistas.values() for a, b in pairwise([*v, fim]))


def novembro(*dias: int) -> list[date]:
    return [date(2026, 11, d) for d in dias]


def test_rodizio_semana_normal_e_um_quinto_por_dia(
    gravar: Any, arquivo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dias = novembro(3, 4, 5, 6, 9, 10, 11, 12, 13)
    abertas = rodadas(gravar, arquivo, monkeypatch, dias)
    assert [len(abertas[d]) for d in dias[1:]] == [2] * 8  # o prazo não pede nada a mais
    assert maior_espera(abertas) == 7


def test_rodizio_recupera_a_rodada_cortada_pelo_teto(
    gravar: Any, arquivo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    [carga, cortada, *resto] = novembro(3, 4, 5, 6, 9, 10, 11, 12, 13, 16, 17)
    abertas = rodadas(gravar, arquivo, monkeypatch, [carga, cortada, *resto], teto={cortada: 0})
    # terça, 10: vencem as da carga; o quinto sozinho deixaria duas para quarta, com 8 dias
    assert [len(abertas[d]) for d in resto[:4]] == [2, 2, 2, 4]
    assert maior_espera(abertas) == 7


def test_rodizio_conta_o_feriado(
    gravar: Any, arquivo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dias = novembro(16, 17, 18, 19, 23, 24, 25)  # 20/11 é feriado
    abertas = rodadas(gravar, arquivo, monkeypatch, dias)
    # segunda, 23, é a última chance de quem foi lida na segunda anterior
    assert [len(abertas[d]) for d in dias[1:5]] == [2, 2, 2, 4]
    assert maior_espera(abertas) == 7


def test_rodizio_recupera_a_rodada_com_falha(
    gravar: Any, arquivo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dias = novembro(3, 4, 5, 6, 9, 10, 11, 12, 13, 16, 17)
    quinta = dias[2]
    abertas = rodadas(gravar, arquivo, monkeypatch, dias, falhas=(quinta,))
    assert [len(abertas[d]) for d in dias[3:6]] == [2, 2, 4]
    assert maior_espera(abertas) == 7


def test_falha_no_ultimo_dia_do_prazo_nao_atrasa_as_outras(
    gravar: Any, arquivo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dias = novembro(3, 4, 5, 6, 9, 10, 11, 12, 13)
    quarta = dias[6]  # vencem as lidas no dia 4
    abertas = rodadas(gravar, arquivo, monkeypatch, dias, falhas=(quarta,))
    quinta = dias[7]
    # a falha refaz o arquivo: na quinta vão as atrasadas e também as que vencem nela
    assert set(abertas[quinta]) == {*abertas[dias[1]], *abertas[dias[2]]}


def test_pacote_de_falha_so_refaz_o_arquivo(
    gravar: Any, owner_engine: Engine, arquivo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    gravar(pacote(ap()))
    antes = totais(owner_engine)
    arquivo.unlink()
    recusada(gravar({"falha": "navegador_sem_login"}, "--dry-run"), "navegador_sem_login")
    assert not arquivo.exists()
    recusada(gravar({"falha": SEGURADO}), "falha_na_coleta")
    assert ler_conhecidas(arquivo).apolices.keys() == {A}
    assert totais(owner_engine) == antes


def test_vencida_ha_60_dias_sai_do_rodizio(gravar: Any, arquivo: Path) -> None:
    fim_59, fim_60 = (str(DIA - timedelta(days=n)) for n in (59, 60))
    gravar(pacote(ap(A, fim=fim_60), ap(B, fim=fim_59)))
    lidas = ler_conhecidas(arquivo)
    assert (lidas.refazer, set(lidas.apolices)) == ([B], {A, B})


def test_vencida_nao_volta_ao_rodizio_pelo_prazo(
    gravar: Any, arquivo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gravar(pacote(ap(A, fim=str(depois(-55))), ap(B)))
    monkeypatch.setattr(gravador, "_hoje", lambda: depois(10))  # as duas com o prazo estourado
    recusada(gravar({"falha": "navegador_sem_login"}), "navegador_sem_login")
    assert ler_conhecidas(arquivo).refazer == [B]


def test_dois_tenants_nao_se_misturam(
    gravar: Any, owner_engine: Engine, arquivo: Path, tmp_path: Path
) -> None:
    outro = str(criar_inquilino(owner_engine, "Outra assessoria"))
    do_outro = ("--tenant", outro, "--conhecidas", str(tmp_path / "outro.json"))
    todas = [ap(str(n)) for n in range(1, 6)]
    primeiro = pacote(*todas)
    assert gravar(primeiro)[1]["resultado"] == "gravada"
    assert gravar(primeiro, *do_outro)[1]["resultado"] == "gravada"  # mesmo sha256
    # o outro vai adiante: valor novo, uma apólice a mais e todas conferidas
    valor = ((0, "Apólice", 1, (1,)),)
    gravar(pacote(ap("1", endossos=valor), *todas[1:], ap("6"), dia=depois(3)), *do_outro)
    codigo, saida = gravar(pacote(*todas, dia=depois(1), so_lista=("2", "3", "4", "5")))
    assert (codigo, saida["resultado"]) == (0, "gravada")  # não é antigo neste tenant
    assert (saida["contagens"]["alteradas"], saida["contagens"]["apolices"]) == (0, 5)
    assert ler_conhecidas(arquivo).refazer == ["2"]


def test_gravacao_e_arquivo_esperam_a_trava_do_tenant(
    gravar: Any,
    owner_engine: Engine,
    tenant: uuid.UUID,
    arquivo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outro = str(criar_inquilino(owner_engine, "Outra assessoria"))
    monkeypatch.setenv("PGOPTIONS", "-c lock_timeout=300ms")  # vale para o engine do comando
    engine = create_engine(owner_engine.url)
    try:
        with owner_engine.begin() as conn:
            gravador._travar(conn, tenant)
            recusada(gravar(pacote(ap())), "falha_banco")
            with pytest.raises(DBAPIError) as erro:
                gravador._escrever_conhecidas(engine, tenant, arquivo)
            assert getattr(erro.value.orig, "sqlstate", None) == "55P03"
            livre = ("--tenant", outro, "--conhecidas", str(tmp_path / "outro.json"))
            assert gravar(pacote(ap()), *livre)[0] == 0  # a trava é por tenant
        assert gravar(pacote(ap()))[0] == 0
    finally:
        engine.dispose()


def test_sem_conseguir_escrever_conhecidas_avisa_e_mantem_a_gravacao(
    gravar: Any, owner_engine: Engine, arquivo: Path
) -> None:
    arquivo.mkdir(parents=True)  # uma pasta no lugar do arquivo
    codigo, saida = gravar(pacote(ap()))
    assert (codigo, saida["resultado"], saida["motivo"]) == (
        1,
        "gravada",
        "conhecidas_nao_gravadas",
    )
    assert totais(owner_engine)[0] == 1
    # na falha do leitor, o motivo dele não é encoberto
    recusada(gravar({"falha": "navegador_sem_login"}), "navegador_sem_login")


def test_comando_sem_banco_tenant_ou_arquivo(
    tenant: uuid.UUID, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    falta = str(tmp_path / "nao-existe.json")
    assert cli.main(["ezze-gravar", falta, "--tenant", "Inexistente"]) == 2
    assert "tenant_inexistente" in capsys.readouterr().err
    assert cli.main(["ezze-gravar", falta, "--tenant", str(tenant)]) == 1
    assert json.loads(capsys.readouterr().out)["motivo"] == "pacote_ilegivel"
    assert gravador.ezze_gravar_cli(None, Path(falta), str(tenant), Path(falta), False) == 2


# --- rodada agendada (parte 5) ---


@pytest.fixture
def enviados(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    textos: list[str] = []
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "token-ficticio")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")

    def enviar(texto: str, cliente: object = None) -> bool:
        textos.append(texto)
        return True

    monkeypatch.setattr(avisos, "enviar", enviar)
    return textos


@pytest.fixture
def rodada(
    tenant: uuid.UUID,
    tmp_path: Path,
    arquivo: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[..., Saida]:
    """Toca a marca como a unit do leitor, deixa o pacote (ou nenhum) e roda o gravador."""
    monkeypatch.setattr(gravador, "_hoje", lambda: DIA)
    pasta = tmp_path / "pacotes"
    pasta.mkdir()
    monkeypatch.setattr(gravador, "PASTA", pasta)
    vez = itertools.count()

    def rodar(conteudo: dict[str, Any] | None, *opcoes: str, marcar: bool = True) -> Saida:
        time.sleep(0.02)  # o relógio dos arquivos é grosso
        if marcar:
            (pasta / "rodada").touch()
        if conteudo is not None:
            (pasta / f"ezze_{next(vez):04}.json").write_text(json.dumps(conteudo))
        capsys.readouterr()
        codigo = cli.main(
            ["ezze-gravar", "--rodada", "--tenant", str(tenant), "--conhecidas", str(arquivo)]
            + list(opcoes)
        )
        return codigo, json.loads(capsys.readouterr().out)

    return rodar


def situacoes(engine: Engine) -> list[tuple[str, str | None]]:
    return [
        tuple(r)
        for r in linhas(engine, "SELECT situacao, falha FROM ezze_coletas ORDER BY gravada_em")
    ]


def falhou(codigo: str) -> dict[str, Any]:
    return {"versao": 1, "falha": codigo}


def test_rodada_sem_pacote_novo_nao_regrava_o_anterior(
    rodada: Any, owner_engine: Engine, arquivo: Path, enviados: list[str]
) -> None:
    assert rodada(pacote())[1]["resultado"] == "gravada"
    arquivo.unlink()
    recusada(rodada(None), "sem_pacote")
    recusada(rodada(None, marcar=False), "sem_pacote")  # a marca já foi usada
    assert situacoes(owner_engine) == [
        ("ok", None),
        ("falha", "sem_pacote"),
        ("falha", "sem_pacote"),
    ]
    assert arquivo.exists()  # a rodada perdida também refaz as conhecidas
    assert len(enviados) == 1 and "sem_pacote" in enviados[0]  # um por dia


@pytest.mark.parametrize(
    ("codigo", "trecho"),
    [
        ("navegador_sem_login", "entre no portal"),
        ("captcha_no_portal", "entre no portal"),
        ("formato_novo", "o portal mudou"),
        ("erro_portal", "a coleta de produção falhou"),
    ],
)
def test_aviso_por_situacao_e_voltou_uma_vez(
    rodada: Any, owner_engine: Engine, enviados: list[str], codigo: str, trecho: str
) -> None:
    rodada(falhou(codigo))
    rodada(falhou(codigo))
    assert len(enviados) == 1
    assert enviados[0].startswith("Robô Ezze: ") and trecho in enviados[0]
    assert f"\n{codigo}\n" in enviados[0]
    rodada(pacote())
    rodada(pacote())
    assert len(enviados) == 2 and "voltou" in enviados[1]


def test_ensaio_da_rodada_nao_grava_avisa_nem_usa_a_marca(
    rodada: Any, owner_engine: Engine, enviados: list[str]
) -> None:
    assert rodada(pacote(), "--dry-run")[1]["resultado"] == "ensaio"
    recusada(rodada(falhou("erro_portal"), "--dry-run"), "erro_portal")
    assert situacoes(owner_engine) == [] and enviados == []
    assert rodada(None, marcar=False)[0] == 1  # o pacote da marca é o que falhou


def test_pacote_solto_depois_de_rodada_perdida_nao_passa_por_rodada(rodada: Any) -> None:
    recusada(rodada(None), "sem_pacote")
    recusada(rodada(pacote(), marcar=False), "sem_pacote")


def test_erro_inesperado_nas_conhecidas_tambem_avisa(
    rodada: Any, owner_engine: Engine, enviados: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(gravador, "_escrever_conhecidas", lambda *_: 1 / 0)
    assert rodada(pacote())[1]["motivo"] == "conhecidas_nao_gravadas"
    assert ("falha", "conhecidas_nao_gravadas") in situacoes(owner_engine) and len(enviados) == 1


def test_erro_inesperado_na_rodada_tambem_avisa(
    rodada: Any, owner_engine: Engine, enviados: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(gravador, "_versoes", lambda *_: 1 / 0)
    recusada(rodada(pacote()), "falha_na_gravacao")
    assert situacoes(owner_engine) == [("falha", "falha_na_gravacao")] and len(enviados) == 1


def test_migracao_0121_aceita_ezze_nos_avisos(owner_engine: Engine, tenant: uuid.UUID) -> None:
    def inserir() -> None:
        with owner_engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO robo_avisos (tenant_id, robo, motivo)"
                    " VALUES (:t, 'ezze', 'ezze_coleta_falha')"
                ),
                {"t": tenant},
            )

    inserir()
    try:
        assert _alembic("downgrade", "0120").returncode == 0  # apaga os avisos e desce
        with pytest.raises(IntegrityError):
            inserir()
    finally:
        sobe = _alembic("upgrade", "head")
    assert sobe.returncode == 0, sobe.stderr
    inserir()


def sem_parcelas(*ids: int) -> dict[str, Any]:
    """Apólice de dois endossos em que as parcelas de `ids` respondem como o portal: 400."""
    a = ap(endossos=((0, "Apólice", 300.3, (300.3,)), (3, "Cobrança", 10, (10,))))
    corpo = {"mensagemRetorno": "Não existem parcelas para serem listadas.", "codigoHttp": 400}
    for i in ids:
        a["respostas"].parcelas[i] = Resposta(400, json.dumps(corpo))
    return a


def test_endosso_sem_parcela_grava_e_a_rota_devolve(
    gravar: Any, owner_engine: Engine, tenant: uuid.UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    codigo, saida = gravar(pacote(sem_parcelas(7003)))
    assert (codigo, saida["contagens"]["endossos_divergentes"]) == (0, 1)

    monkeypatch.setattr(rotas, "_hoje", lambda: DIA)
    criar_usuario(owner_engine, tenant, "gestora@exemplo.test", "gestor")
    cliente = logar(novo_cliente(), "gestora@exemplo.test")
    r = cliente.get("/producao/ezze/apolices?mes=2026-12")
    assert r.status_code == 200, r.text
    [a] = r.json()["apolices"]
    assert [(len(e["parcelas"]), e["diverge"]) for e in a["endossos"]] == [(1, False), (0, True)]


def test_restituicao_desconta_no_total_do_mes(
    gravar: Any, owner_engine: Engine, tenant: uuid.UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    endossos = ((0, "Apólice", 300.3, (300.3,)), (3, "Restituição", 50.05, (50.05,)))
    antigo = pacote(ap(endossos=endossos))
    antigo["apolices"][A]["a_conferir"] = ["tipo_endosso_desconhecido"]
    codigo, saida = gravar(antigo)
    assert (codigo, saida["contagens"]["endossos_divergentes"]) == (0, 0)
    assert saida["contagens"]["tipo_endosso_desconhecido"] == 0

    monkeypatch.setattr(rotas, "_hoje", lambda: DIA)
    criar_usuario(owner_engine, tenant, "gestora@exemplo.test", "gestor")
    cliente = logar(novo_cliente(), "gestora@exemplo.test")
    r = cliente.get("/producao/ezze?ano=2026")
    assert r.status_code == 200, r.text
    assert sum(m["atual"]["valor_total_centavos"] for m in r.json()["meses"]) == 25025


def test_endosso_sem_parcela_so_cria_versao_quando_muda(gravar: Any) -> None:
    gravar(pacote(sem_parcelas(7003)))
    for dia, ids, alteradas in ((1, (7003,), 0), (2, (), 1), (3, (7003,), 1), (4, (7003,), 0)):
        _, saida = gravar(pacote(sem_parcelas(*ids), dia=depois(dia)))
        assert saida["contagens"]["alteradas"] == alteradas
