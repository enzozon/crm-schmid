"""#650: GET /auditoria/pottencial, quem abriu cada ficha. Só dados fictícios."""

import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app.auth.deps import nome_cookie
from tests.conftest import criar_inquilino, criar_sessao, criar_usuario
from tests.test_carteira_db import inserir_corretor

ROTA = "/auditoria/pottencial"
# nada disto pode sair na resposta
PESSOAIS = ("52998224725", "27999991234", "socia@exemplo.test", "Sócia Fictícia", "11222333000181")


def pedido(owner_engine: Engine, tenant: uuid.UUID) -> uuid.UUID:
    with owner_engine.begin() as conn:
        novo: uuid.UUID = conn.execute(
            text(
                "INSERT INTO pedidos_cadastro"
                " (tenant_id, protocolo, cnpj, razao_social, email, origem)"
                " VALUES (:t, :p, '11222333000181', 'Corretora Fictícia Ltda',"
                " 'socia@exemplo.test', 'equipe') RETURNING id"
            ),
            {"t": tenant, "p": uuid.uuid4().hex[:10].upper()},
        ).scalar_one()
        conn.execute(
            text(
                "INSERT INTO pedido_socios (tenant_id, pedido_id, ordem, tipo, responsavel, cpf,"
                " nome, nascimento, rg, rg_orgao, rg_uf, rg_emissao, quota, celular, email, cep,"
                " logradouro, numero, bairro, cidade, uf) VALUES (:t, :p, 1,"
                " 'sem_susep', true, '52998224725', 'Sócia Fictícia', '1980-01-01',"
                " '1234567', 'SSP', 'ES', '2000-01-01', 100, '27999991234', 'socia@exemplo.test',"
                " '29000000', 'Rua Fictícia', '1', 'Centro', 'Vitória', 'ES')"
            ),
            {"t": tenant, "p": novo},
        )
    return novo


def abertura(
    owner_engine: Engine,
    tenant: uuid.UUID,
    usuario: uuid.UUID | None,
    pedido_id: uuid.UUID,
    em: str | None = None,
    acao: str = "abrir_pottencial",
) -> None:
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO auditoria_cadastro (tenant_id, usuario_id, acao, pedido_id, em)"
                " VALUES (:t, :u, :a, :p, coalesce(CAST(:em AS timestamptz), now()))"
            ),
            {"t": tenant, "u": usuario, "a": acao, "p": pedido_id, "em": em},
        )


def entrar(
    cliente: TestClient, owner_engine: Engine, tenant: uuid.UUID, usuario: uuid.UUID
) -> None:
    cliente.cookies.set(nome_cookie(), criar_sessao(owner_engine, tenant, usuario))


def itens(cliente: TestClient, **params: Any) -> list[dict[str, Any]]:
    resposta = cliente.get(ROTA, params=params)
    assert resposta.status_code == 200, resposta.text
    lista: list[dict[str, Any]] = resposta.json()["itens"]
    return lista


def total(owner_engine: Engine, tenant: uuid.UUID) -> int:
    with owner_engine.connect() as conn:
        quantos: int = conn.execute(
            text("SELECT count(*) FROM auditoria_cadastro WHERE tenant_id = :t"), {"t": tenant}
        ).scalar_one()
    return quantos


def test_gestor_ve_so_aberturas_do_proprio_tenant_sem_dado_pessoal(
    cliente: TestClient, owner_engine: Engine, tenant: uuid.UUID, gestor: uuid.UUID
) -> None:
    quem = criar_usuario(owner_engine, tenant, "quem.abriu@exemplo.test", "comercial")
    meu = pedido(owner_engine, tenant)
    sumido = uuid.uuid4()  # pedido_id não tem FK: é o pedido apagado
    abertura(owner_engine, tenant, quem, meu)
    abertura(owner_engine, tenant, None, sumido)
    abertura(owner_engine, tenant, quem, meu, acao="ler_bancarios")
    outro = criar_inquilino(owner_engine, "Outra")
    alheio = criar_usuario(owner_engine, outro, "gestor.b@exemplo.test", "gestor")
    abertura(owner_engine, outro, alheio, pedido(owner_engine, outro))
    antes = total(owner_engine, tenant)

    entrar(cliente, owner_engine, tenant, gestor)
    resposta = cliente.get(ROTA)
    assert resposta.status_code == 200, resposta.text
    # duas transações: a segunda inserção é a mais recente
    apagado, normal = resposta.json()["itens"]
    assert set(normal) == {"id", "em", "usuario_id", "usuario_nome", "pedido_id", "razao_social"}
    assert (normal["usuario_id"], normal["usuario_nome"]) == (str(quem), "Quem.Abriu")
    assert (normal["pedido_id"], normal["razao_social"]) == (str(meu), "Corretora Fictícia Ltda")
    assert (apagado["usuario_id"], apagado["usuario_nome"]) == (None, None)
    assert (apagado["pedido_id"], apagado["razao_social"]) == (str(sumido), None)
    assert not [dado for dado in PESSOAIS if dado in resposta.text]
    assert total(owner_engine, tenant) == antes  # consultar não grava

    entrar(cliente, owner_engine, outro, alheio)
    [dele] = itens(cliente)
    assert dele["usuario_id"] == str(alheio)


@pytest.mark.parametrize("papel", [None, "comercial", "administrativo", "corretor"])
def test_so_gestor(
    cliente: TestClient, owner_engine: Engine, tenant: uuid.UUID, papel: str | None
) -> None:
    if papel:
        corretor_id = None
        if papel == "corretor":
            resp = criar_usuario(owner_engine, tenant, "resp@exemplo.test", "comercial")
            with owner_engine.begin() as conn:
                corretor_id = inserir_corretor(
                    conn, tenant, resp, "100000001", etapa="ativo", susep="SUSEP-TST"
                )
        usuario = criar_usuario(
            owner_engine, tenant, f"{papel}@exemplo.test", papel, corretor_id=corretor_id
        )
        entrar(cliente, owner_engine, tenant, usuario)
    assert cliente.get(ROTA).status_code == (403 if papel else 401)


def test_filtros_de_data_em_sao_paulo_e_usuario(
    cliente: TestClient, owner_engine: Engine, tenant: uuid.UUID, gestor: uuid.UUID
) -> None:
    outro = criar_usuario(owner_engine, tenant, "outro@exemplo.test", "comercial")
    meu = pedido(owner_engine, tenant)
    # 10/06 em São Paulo (UTC-3) vai de 03:00Z do dia 10 até 03:00Z do dia 11
    for usuario, em in (
        (gestor, "2026-06-10T02:59:00Z"),
        (gestor, "2026-06-10T03:00:00Z"),
        (outro, "2026-06-11T02:59:00Z"),
        (gestor, "2026-06-11T03:00:00Z"),
    ):
        abertura(owner_engine, tenant, usuario, meu, em)
    entrar(cliente, owner_engine, tenant, gestor)
    dia = {"de": "2026-06-10", "ate": "2026-06-10"}
    assert [i["usuario_id"] for i in itens(cliente, **dia)] == [str(outro), str(gestor)]
    assert [i["usuario_id"] for i in itens(cliente, **dia, usuario_id=str(outro))] == [str(outro)]


@pytest.mark.parametrize(
    "consulta",
    [
        "de=2025-01-01&ate=2026-02-05",
        "de=2026-02-05&ate=2026-02-01",
        "usuario_id=invalido",
        "pagina=0",
        "pagina=99999999999",
    ],
)
def test_filtros_invalidos(
    cliente: TestClient,
    owner_engine: Engine,
    tenant: uuid.UUID,
    gestor: uuid.UUID,
    consulta: str,
) -> None:
    entrar(cliente, owner_engine, tenant, gestor)
    assert cliente.get(f"{ROTA}?{consulta}").status_code == 422


def test_paginacao_mais_recente_primeiro_com_desempate(
    cliente: TestClient, owner_engine: Engine, tenant: uuid.UUID, gestor: uuid.UUID
) -> None:
    with owner_engine.begin() as conn:
        conn.execute(  # uma transação só: todas com o mesmo "em"
            text(
                "INSERT INTO auditoria_cadastro (tenant_id, usuario_id, acao, pedido_id)"
                " SELECT :t, :u, 'abrir_pottencial', gen_random_uuid()"
                " FROM generate_series(1, 51)"
            ),
            {"t": tenant, "u": gestor},
        )
    entrar(cliente, owner_engine, tenant, gestor)
    primeira = cliente.get(ROTA).json()
    segunda = cliente.get(ROTA, params={"pagina": 2}).json()
    assert (primeira["pagina"], primeira["tem_proxima"]) == (1, True)
    assert (segunda["pagina"], segunda["tem_proxima"]) == (2, False)
    ids = [i["id"] for i in primeira["itens"] + segunda["itens"]]
    assert len(ids) == 51 and ids == sorted(ids, reverse=True)


def test_crm_app_sem_select_e_grants(owner_engine: Engine, app_engine: Engine) -> None:
    funcao = "public.auditoria_pottencial_listar(timestamptz,timestamptz,uuid,integer,integer)"
    with owner_engine.connect() as conn:
        assert not conn.execute(
            text("SELECT has_table_privilege('crm_app', 'auditoria_cadastro', 'SELECT')")
        ).scalar_one()
        for papel, pode in (("crm_app", True), ("public", False)):
            assert (
                conn.execute(
                    text("SELECT has_function_privilege(:p, :f, 'EXECUTE')"),
                    {"p": papel, "f": funcao},
                ).scalar_one()
                is pode
            )
    with pytest.raises(DBAPIError) as erro, app_engine.connect() as conn:
        conn.execute(text("SELECT * FROM auditoria_cadastro"))
    assert getattr(erro.value.orig, "sqlstate", None) == "42501"


def test_migracao_0132_desce_e_sobe_sem_apagar(
    owner_engine: Engine, tenant: uuid.UUID, gestor: uuid.UUID, volta_ao_head: None
) -> None:
    abertura(owner_engine, tenant, gestor, uuid.uuid4())

    def alembic(*args: str) -> None:
        subprocess.run(
            [sys.executable, "-m", "alembic", *args],
            cwd=Path(__file__).resolve().parents[1],
            check=True,
            capture_output=True,
        )

    def existe() -> bool:
        with owner_engine.connect() as conn:
            achou: bool = conn.execute(
                text("SELECT count(*) = 1 FROM pg_proc WHERE proname = :n"),
                {"n": "auditoria_pottencial_listar"},
            ).scalar_one()
        return achou

    alembic("downgrade", "0131")
    assert not existe()
    assert total(owner_engine, tenant) == 1
    alembic("upgrade", "head")
    assert existe()
