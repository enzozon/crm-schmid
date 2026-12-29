"""Cotador Auto da Ezze: tabelas, gravador e junção com o Portal (spec 060, #664).

PostgreSQL com RLS, só dado fictício.
"""

import json
import os
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from threading import Thread
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from app import cli
from app.ezze import cotador
from app.ezze.gravar import _travar
from tests.conftest import criar_inquilino, criar_sessao, criar_usuario
from tests.test_cadastro_db import _alembic
from tests.test_carteira_db import contexto, inserir_corretor
from tests.test_ezze_producao_api import ap, inserir_coleta

TABELAS = ("ezze_cotador_leituras", "ezze_cotador_apolices", "ezze_fora")


def linhas(engine: Engine, sql: str, **params: Any) -> list[Any]:
    with engine.begin() as conn:
        return list(conn.execute(text(sql), params).all())


def totais(engine: Engine) -> list[int]:
    return [linhas(engine, f"SELECT count(*) FROM {t}")[0][0] for t in TABELAS]


def semear(engine: Engine, tenant: uuid.UUID) -> None:
    """Uma linha em cada tabela, sem passar pelo gravador."""
    with engine.begin() as conn:
        p = {"t": tenant, "l": uuid.uuid4()}
        for sql in (
            "INSERT INTO ezze_cotador_leituras (id, tenant_id, contagens) VALUES (:l, :t, '{}')",
            "INSERT INTO ezze_cotador_apolices (tenant_id, numero, leitura_id, emissao, situacao,"
            " valor_centavos, corretor_codigo)"
            " VALUES (:t, '1', :l, '2026-12-01', 'Emitida', 1, 'C1')",
            "INSERT INTO ezze_fora (tenant_id, numero, leitura_id, motivo)"
            " VALUES (:t, '1', :l, 'motivo fictício')",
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

    assert ve(tenant, "gestor") == [1, 1, 1]
    for de, papel in ((tenant, "comercial"), (tenant, "administrativo"), (outro, "gestor")):
        assert ve(de, papel) == [0, 0, 0], papel
    with app_engine.begin() as conn:  # sem sessão
        assert conn.scalar(text("SELECT count(*) FROM ezze_cotador_apolices")) == 0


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
    for sql in ("UPDATE ezze_cotador_apolices SET situacao = 'x'", "DELETE FROM ezze_fora"):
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
        assert _alembic("downgrade", "0128").returncode == 0  # vazia: desce sem confirmar
        assert not any(existem())
        assert _alembic("upgrade", "head").returncode == 0
        semear(owner_engine, tenant)
        recusa = _alembic("downgrade", "0128")
        assert recusa.returncode != 0 and "0130 recusado" in recusa.stderr
        assert totais(owner_engine) == [1, 1, 1]
        monkeypatch.setenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", "1")
        assert _alembic("downgrade", "0128").returncode == 0
        assert not any(existem())
    finally:
        sobe = _alembic("upgrade", "head")
    assert sobe.returncode == 0, sobe.stderr
    assert all(existem())


# --- gravador ---

AP1, AP2, AP3 = "10000000000000001", "10000000000000002", "10000000000000003"
CORRETORA = "Corretora Inventada Ltda"
MOTIVO = "Motivo Reservado Ficticio"
NOV = "2026-11-01"
Saida = tuple[int, dict[str, Any]]
Cotar = Callable[..., Saida]


def prop(apolice: Any = AP1, valor: Any = "100.00", **mudar: Any) -> dict[str, Any]:
    return {
        "apolice": apolice,
        "codigo": "C77",
        "nome": CORRETORA,
        "emissao": "2026-11-10",
        "situacao": "Emitida",
        "valor": valor,
        "endosso": None,
    } | mudar


@pytest.fixture
def cotar(tenant: uuid.UUID, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Cotar:
    def cotar(*propostas: Any, opcoes: tuple[str, ...] = (), dono: uuid.UUID = tenant) -> Saida:
        origem = tmp_path / "propostas.json"
        if len(propostas) == 1 and isinstance(propostas[0], bytes):
            origem.write_bytes(propostas[0])
        else:
            origem.write_text(json.dumps({str(700 + i): p for i, p in enumerate(propostas)}))
        capsys.readouterr()
        codigo = cli.main(["ezze-cotador-gravar", str(origem), "--tenant", str(dono), *opcoes])
        saida = capsys.readouterr()
        for reservado in (AP1, AP2, AP3, "Inventada", MOTIVO, "C77"):  # só códigos e contagens
            assert reservado not in saida.out + saida.err
        return codigo, json.loads(saida.out)

    return cotar


@pytest.fixture
def portal(owner_engine: Engine, tenant: uuid.UUID) -> Callable[..., None]:
    def portal(quando: str, *versoes: Any) -> None:
        inserir_coleta(owner_engine, tenant, quando, *versoes)

    return portal


@pytest.fixture
def corretor(owner_engine: Engine, tenant: uuid.UUID) -> Callable[..., uuid.UUID]:
    dono = criar_usuario(owner_engine, tenant, "dona@exemplo.test", "comercial")
    bases = iter(range(1, 99))

    def criar(nome: str) -> uuid.UUID:
        with owner_engine.begin() as conn:
            return inserir_corretor(conn, tenant, dono, f"{next(bases):09}", nome=nome)

    return criar


def boleto(numero: str, *valores: int, emissao: str = "2026-11-10", **mudar: Any) -> Any:
    """Apólice do Portal com um endosso e uma parcela por valor."""
    mudar = {"forma_pagamento": "FICHA DE COMPENSAÇÃO"} | mudar
    numero, versao = ap(numero, (emissao, sum(valores)), **mudar)
    versao["endossos"]["0"]["parcelas"] = {
        i: {"vencimento": emissao, "valor_centavos": v, "status": "Pendente"}
        for i, v in enumerate(valores, 1)
    }
    return numero, versao


def soma(apolices: int, liquido: int) -> dict[str, int]:
    return {"apolices": apolices, "liquido_centavos": liquido}


def recusada(saida: Saida, motivo: str) -> None:
    assert saida == (1, {"resultado": "recusada", "motivo": motivo})


def test_ensaio_mostra_o_total_por_origem_e_nao_grava(
    cotar: Cotar, portal: Any, owner_engine: Engine
) -> None:
    portal(
        "2026-12-02",
        ap(AP1, ("2026-11-10", 99999)),  # nos dois: vale o do Cotador
        ap(AP3, ("2026-11-10", 10738)),
    )
    codigo, saida = cotar(prop(AP1, "100.00"), prop(AP2, "50.5"), opcoes=("--dry-run",))
    assert (codigo, saida["resultado"]) == (0, "ensaio")
    assert saida["totais"]["por_origem"] == {
        "cotador": soma(1, 5050),
        "portal": soma(1, 10000),
        "os_dois": soma(1, 10000),
    }
    assert totais(owner_engine) == [0, 0, 0]


def test_regravar_igual_nao_duplica_e_mudanca_e_versao_nova(
    cotar: Cotar, owner_engine: Engine
) -> None:
    fora = ("--fora", f"{AP2}={MOTIVO}")
    assert cotar(prop(), prop(AP2), opcoes=fora)[1]["resultado"] == "gravada"
    assert totais(owner_engine) == [1, 2, 1]
    codigo, saida = cotar(prop(), prop(AP2), opcoes=fora)
    assert (codigo, saida["resultado"]) == (0, "repetida")
    assert totais(owner_engine) == [1, 2, 1]
    _, saida = cotar(prop(valor="80.00"), prop(AP2))
    assert (saida["contagens"]["novas"], saida["contagens"]["alteradas"]) == (0, 1)
    assert totais(owner_engine) == [2, 3, 1]  # a versão antiga fica
    # voltar ao valor antigo também é mudança; a apólice que não veio no arquivo continua
    _, saida = cotar(prop())
    assert (saida["resultado"], saida["contagens"]["apolices"]) == ("gravada", 2)
    assert saida["totais"]["por_origem"]["cotador"] == soma(1, 10000)


def test_fora_sai_do_total_com_motivo_e_continua_valendo(
    cotar: Cotar, portal: Any, owner_engine: Engine
) -> None:
    portal("2026-12-02", ap(AP2, ("2026-11-10", 10738)))
    opcoes = ("--fora", f"{AP1}={MOTIVO}", "--fora", f"{AP2}=outro=motivo", "--fora", "9=x")
    _, saida = cotar(prop(AP1), prop(AP3), opcoes=opcoes)
    assert saida["totais"]["por_origem"]["portal"] == soma(0, 0)
    assert saida["totais"]["por_origem"]["cotador"] == soma(1, 10000)
    assert saida["totais"]["fora_do_total"]["fora"] == soma(2, 20000)
    assert (saida["contagens"]["fora"], saida["contagens"]["fora_nao_encontradas"]) == (3, 1)
    assert dict(linhas(owner_engine, "SELECT numero, motivo FROM ezze_fora")) == {
        AP1: MOTIVO,
        AP2: "outro=motivo",
        "9": "x",
    }
    _, saida = cotar(prop(AP1), prop(AP3))  # sem repetir o parâmetro
    assert (saida["resultado"], saida["contagens"]["fora"]) == ("repetida", 3)
    assert saida["totais"]["fora_do_total"]["fora"]["apolices"] == 2


@pytest.mark.parametrize(
    "fora", [(AP1,), (f"{AP1}= ",), ("abc=x",), (f"{AP1}=a", f"{AP1}=b"), (f"{AP1}={'x' * 201}",)]
)
def test_fora_mal_escrita_recusa(cotar: Cotar, owner_engine: Engine, fora: tuple[str, ...]) -> None:
    opcoes = tuple(o for f in fora for o in ("--fora", f))
    recusada(cotar(prop(), opcoes=opcoes), "fora_invalida")
    assert totais(owner_engine) == [0, 0, 0]


def test_cancelada_situacao_nova_endosso_e_sem_apolice_nao_somam(
    cotar: Cotar, portal: Any, owner_engine: Engine
) -> None:
    portal("2026-12-02", ap(AP1, ("2026-11-10", 10738)))  # cancelada no Cotador, mesmo no Portal
    _, saida = cotar(
        prop(AP1, situacao="CANCELADA"),
        prop(AP2, situacao="Em análise"),
        prop(AP3, endosso="0"),
        prop(AP3, "9.00", endosso="12"),
        prop(None, None, emissao=None, situacao=None),
    )
    assert saida["totais"]["por_origem"] == {
        "cotador": soma(1, 10000),
        "portal": soma(0, 0),
        "os_dois": soma(0, 0),
    }
    a_parte = saida["totais"]["fora_do_total"]
    assert a_parte["cancelada"]["apolices"] == a_parte["situacao_a_conferir"]["apolices"] == 1
    contagens = saida["contagens"]
    assert (contagens["com_endosso"], contagens["sem_apolice"]) == (1, 1)
    assert totais(owner_engine) == [1, 3, 0]


def test_mesmo_numero_em_duas_propostas(cotar: Cotar, owner_engine: Engine) -> None:
    cancelada = prop(AP1, "70.00", situacao="Cancelada", emissao="2026-12-01")
    _, saida = cotar(cancelada, prop(AP1))
    assert saida["contagens"]["repetidas"] == 1
    assert saida["totais"]["por_origem"]["cotador"] == soma(1, 10000)
    recusada(cotar(prop(AP2), prop(AP2, "3.00")), "apolice_repetida")
    assert totais(owner_engine) == [1, 1, 0]


def test_liga_pelo_nome_normalizado_e_conta_as_sem_vinculo(
    cotar: Cotar, corretor: Any, owner_engine: Engine
) -> None:
    ligada = corretor("CORRETORA INVENTADA LTDA.")
    corretor("Homônima Inventada")
    corretor("Homonima  Inventada")
    propostas = (
        prop(AP1, nome="Corretora  inventáda ltda"),
        prop(AP2, nome="Homonima Inventada"),
        prop(AP3, nome="Desconhecida Inventada"),
    )
    _, saida = cotar(*propostas)
    contagens = saida["contagens"]
    assert (contagens["sem_vinculo"], contagens["nome_ambiguo"]) == (1, 1)
    sql = "SELECT corretor_id FROM ezze_cotador_apolices ORDER BY numero, leitura_id"
    assert [r[0] for r in linhas(owner_engine, sql)] == [ligada, None, None]
    # cadastrada depois: o mesmo arquivo liga, como versão nova
    corretor("Desconhecida Inventada")
    _, saida = cotar(*propostas)
    assert (saida["resultado"], saida["contagens"]["alteradas"]) == ("gravada", 1)
    assert saida["contagens"]["sem_vinculo"] == 0


def test_corretor_de_outro_tenant_nao_liga(
    cotar: Cotar, corretor: Any, owner_engine: Engine
) -> None:
    corretor(CORRETORA)
    outro = criar_inquilino(owner_engine, "Outra assessoria")
    _, saida = cotar(prop(), dono=outro)
    assert saida["contagens"]["sem_vinculo"] == 1
    # nem a gravação de um muda o total do outro
    assert cotar(prop(AP2))[1]["contagens"]["apolices"] == 1


@pytest.mark.parametrize(
    ("conteudo", "motivo"),
    [
        (b"[]", "pacote_invalido"),
        (b"{}", "pacote_vazio"),
        (b"\xff", "pacote_invalido"),
        (b'{"1": {}, "1": {}}', "pacote_invalido"),
        (prop(segurado="Beltrana"), "pacote_invalido"),
        (prop(valor=100.0), "pacote_invalido"),  # número com vírgula flutuante não é texto decimal
        (prop(valor="1.234,56"), "pacote_invalido"),
        (prop(valor="1.005"), "valor_ilegivel"),
        (prop(emissao="10/11/2026"), "pacote_invalido"),
        (prop(apolice="AB-1"), "apolice_invalida"),
        (prop(valor=None), "campo_vazio"),
        (prop(situacao=" "), "campo_vazio"),
    ],
)
def test_recusa_sem_gravar_nada(
    cotar: Cotar, owner_engine: Engine, conteudo: Any, motivo: str
) -> None:
    recusada(cotar(conteudo) if isinstance(conteudo, bytes) else cotar(prop(AP2), conteudo), motivo)
    assert totais(owner_engine) == [0, 0, 0]


def test_erro_no_meio_desfaz_tudo(cotar: Cotar, owner_engine: Engine) -> None:
    with owner_engine.begin() as conn:
        conn.execute(text("ALTER TABLE ezze_fora ADD CONSTRAINT teste CHECK (motivo <> 'quebra')"))
    try:
        recusada(cotar(prop(), opcoes=("--fora", f"{AP1}=quebra")), "falha_banco")
    finally:
        with owner_engine.begin() as conn:
            conn.execute(text("ALTER TABLE ezze_fora DROP CONSTRAINT teste"))
    assert totais(owner_engine) == [0, 0, 0]


def test_espera_a_trava_do_tenant(cotar: Cotar, tenant: uuid.UUID, owner_engine: Engine) -> None:
    saidas: list[Saida] = []
    with owner_engine.begin() as conn:
        _travar(conn, tenant)
        tarefa = Thread(target=lambda: saidas.append(cotar(prop())))
        tarefa.start()
        for _ in range(100):
            if linhas(
                owner_engine,
                "SELECT 1 FROM pg_locks WHERE locktype = 'advisory' AND NOT granted"
                " AND database = (SELECT oid FROM pg_database WHERE datname = current_database())",
            ):
                break
            time.sleep(0.05)
        else:
            pytest.fail("não esperou a trava")
        assert not saidas
    tarefa.join(10)
    assert saidas[0][1]["resultado"] == "gravada"


def test_comando_sem_banco_tenant_ou_arquivo(
    tenant: uuid.UUID, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    falta = tmp_path / "nao-existe.json"
    assert cli.main(["ezze-cotador-gravar", str(falta), "--tenant", "Inexistente"]) == 2
    assert "tenant_inexistente" in capsys.readouterr().err
    assert cli.main(["ezze-cotador-gravar", str(falta), "--tenant", str(tenant)]) == 1
    assert json.loads(capsys.readouterr().out)["motivo"] == "pacote_ilegivel"
    assert cotador.ezze_cotador_gravar_cli(None, falta, str(tenant), [], False) == 2
