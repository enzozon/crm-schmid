"""Spec 006 pela API (com a leitura ampla da spec 011): edição fora da carteira 403, responsável
forçado, troca só adm/gestor, dados bancários restritos e auditados, 409/422 sem eco, máscara e
busca. Só dados fictícios."""

import hashlib
import json
import logging
import subprocess
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app.corretores.rotas import erros_corretor
from app.logs import JsonMascarado
from tests.conftest import criar_inquilino, criar_sessao, criar_usuario, logar, novo_cliente
from tests.test_carteira_db import contexto, gerar_cnpj, gerar_cpf

CPF = gerar_cpf("123456789")
CNPJ = gerar_cnpj("123456780001")


def formatar_cpf(d: str) -> str:
    return f"{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}"


def formatar_cnpj(d: str) -> str:
    return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"


class Equipe:
    def __init__(self, owner_engine: Engine, tenant: uuid.UUID) -> None:
        self.ids: dict[str, uuid.UUID] = {}
        self.clientes: dict[str, TestClient] = {}
        for nome, papel in (
            ("gestor", "gestor"),
            ("adm", "administrativo"),
            ("ana", "comercial"),
            ("bruno", "comercial"),
        ):
            email = f"{nome}@exemplo.test"
            self.ids[nome] = criar_usuario(owner_engine, tenant, email, papel)
            self.clientes[nome] = logar(novo_cliente(), email)

    def __getitem__(self, nome: str) -> TestClient:
        return self.clientes[nome]


@pytest.fixture
def equipe(owner_engine: Engine, tenant: uuid.UUID) -> Iterator[Equipe]:
    e = Equipe(owner_engine, tenant)
    yield e
    for c in e.clientes.values():
        c.close()


def criar(cliente: TestClient, documento: str = CPF, **extra: Any) -> dict[str, Any]:
    corpo = {"tipo": "pf", "nome": "Corretor Fictício", "documento": documento, **extra}
    r = cliente.post("/corretores", json=corpo)
    assert r.status_code == 201, r.text
    dados: dict[str, Any] = r.json()
    return dados


def contar(owner_engine: Engine, sql: str, **params: Any) -> int:
    with owner_engine.connect() as conn:
        n: int = conn.execute(text(sql), params).scalar_one()
    return n


def test_sem_sessao_401(cliente: TestClient) -> None:
    assert cliente.get("/corretores").status_code == 401


def test_comercial_ve_outras_carteiras_mas_so_edita_a_propria(equipe: Equipe) -> None:
    """Spec 011, Q21/Q22: leitura e interação para todo interno; edição só na própria carteira."""
    x = criar(equipe["ana"])
    assert equipe["ana"].get("/corretores").json()["total"] == 1
    assert equipe["bruno"].get("/corretores").json()["total"] == 1
    for rota in ("", "/interacoes"):
        assert equipe["bruno"].get(f"/corretores/{x['id']}{rota}").status_code == 200
    assert equipe["bruno"].patch(f"/corretores/{x['id']}", json={"nome": "Y"}).status_code == 403
    r = equipe["bruno"].post(
        f"/corretores/{x['id']}/interacoes", json={"tipo": "ligacao", "resumo": "oi"}
    )
    assert r.status_code == 201
    for papel in ("adm", "gestor"):
        assert equipe[papel].get("/corretores").json()["total"] == 1
        assert equipe[papel].get(f"/corretores/{x['id']}").status_code == 200


def test_comercial_cria_sempre_na_propria_carteira(equipe: Equipe) -> None:
    x = criar(equipe["ana"], responsavel_id=str(equipe.ids["bruno"]))
    assert x["responsavel"] == {"id": str(equipe.ids["ana"]), "nome": "Ana", "valido": True}
    assert x["documento"] == CPF and x["etapa"] == "prospecto"


_REGISTRAR_PROCEDENCIA = text(
    "SELECT public.corretor_registrar_procedencia(:id, :campo, :hash, :fonte)"
)


def test_cadastro_grava_procedencia_manual(
    equipe: Equipe, tenant: uuid.UUID, app_engine: Engine, owner_engine: Engine
) -> None:
    corretor = criar(equipe["ana"], documento=formatar_cpf(CPF))
    with app_engine.begin() as conn:
        contexto(conn, tenant, criar_sessao(owner_engine, tenant, equipe.ids["ana"]))
        conn.execute(
            _REGISTRAR_PROCEDENCIA,
            {"id": corretor["id"], "campo": "nome", "hash": "0" * 64, "fonte": "manual"},
        )

    with owner_engine.connect() as conn:
        linhas = conn.execute(
            text(
                "SELECT campo, valor_hash, fonte FROM procedencia_campos"
                " WHERE tenant_id = :tenant AND corretor_id = :id ORDER BY campo"
            ),
            {"tenant": tenant, "id": corretor["id"]},
        ).all()
    assert linhas == [
        (campo, hashlib.sha256(json.dumps(corretor[campo]).encode()).hexdigest(), "manual")
        for campo in ("documento", "nome")
    ]


@pytest.mark.parametrize(
    ("caso", "campo", "fonte", "hash_valor", "sqlstate"),
    [
        ("outro tenant", "nome", "manual", "0" * 64, "42501"),
        ("sem tenant", "nome", "manual", "0" * 64, "42501"),
        ("sem sessão", "nome", "manual", "0" * 64, "42501"),
        ("corretor", "nome", "manual", "0" * 64, "42501"),
        ("outra carteira", "nome", "manual", "0" * 64, "42501"),
        ("anonimizado", "nome", "manual", "0" * 64, "42501"),
        ("campo inválido", "telefone", "manual", "0" * 64, "23514"),
        ("campo nulo", None, "manual", "0" * 64, "23514"),
        ("fonte inválida", "nome", "planilha", "0" * 64, "23514"),
        ("receita", "nome", "receita", "0" * 64, "23514"),
        ("portal", "nome", "portal", "0" * 64, "23514"),
        ("fonte nula", "nome", None, "0" * 64, "23514"),
        ("hash nulo", "nome", "manual", None, "23514"),
        ("hash curto", "nome", "manual", "0" * 63, "23514"),
        ("hash longo", "nome", "manual", "0" * 65, "23514"),
        ("hash maiúsculo", "nome", "manual", "A" * 64, "23514"),
        ("hash não hexadecimal", "nome", "manual", "g" * 64, "23514"),
    ],
)
def test_procedencia_recusa_argumentos_invalidos(
    equipe: Equipe,
    tenant: uuid.UUID,
    app_engine: Engine,
    owner_engine: Engine,
    caso: str,
    campo: str | None,
    fonte: str | None,
    hash_valor: str | None,
    sqlstate: str,
) -> None:
    corretor_id = criar(equipe["ana"])["id"]
    usuario = equipe.ids["ana"]
    if caso == "outro tenant":
        tenant = criar_inquilino(owner_engine, "Outro tenant fictício")
        usuario = criar_usuario(owner_engine, tenant, "outro-gestor@exemplo.test", "gestor")
    if caso == "corretor":
        usuario = criar_usuario(
            owner_engine,
            tenant,
            "corretor@exemplo.test",
            "corretor",
            corretor_id=uuid.UUID(corretor_id),
        )
    if caso == "outra carteira":
        usuario = equipe.ids["bruno"]
    if caso == "anonimizado":
        with owner_engine.begin() as conn:
            conn.execute(
                text("UPDATE corretores SET anonimizado_em = now() WHERE id = :id"),
                {"id": corretor_id},
            )
    token = None if caso == "sem sessão" else criar_sessao(owner_engine, tenant, usuario)
    with pytest.raises(DBAPIError) as erro, app_engine.begin() as conn:
        contexto(conn, tenant, token)
        if caso == "sem tenant":
            conn.execute(text("SELECT set_config('app.tenant', '', true)"))
        conn.execute(
            _REGISTRAR_PROCEDENCIA,
            {"id": corretor_id, "campo": campo, "hash": hash_valor, "fonte": fonte},
        )
    assert getattr(erro.value.orig, "sqlstate", None) == sqlstate


_ASSINATURA_PROCEDENCIA = "public.corretor_registrar_procedencia(uuid, text, text, text)"


def test_migracao_procedencia_desce_e_sobe(owner_engine: Engine) -> None:
    backend = Path(__file__).resolve().parents[1]
    try:
        subprocess.run(
            ["alembic", "downgrade", "0019"], cwd=backend, check=True, capture_output=True
        )
        with owner_engine.connect() as conn:
            assert conn.scalar(
                text("SELECT to_regprocedure(:funcao) IS NULL"),
                {"funcao": _ASSINATURA_PROCEDENCIA},
            )
    finally:
        subprocess.run(["alembic", "upgrade", "head"], cwd=backend, check=True, capture_output=True)
    _verificar_acl_da_procedencia(owner_engine)


def _verificar_acl_da_procedencia(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        acl = conn.execute(
            text("""
                SELECT
                    p.prosecdef, p.proconfig, p.proowner::regrole::text,
                    has_function_privilege('crm_app', :funcao, 'EXECUTE'),
                    has_function_privilege('crm_auth', :funcao, 'EXECUTE'),
                    has_function_privilege('crm_publico', :funcao, 'EXECUTE'),
                    has_table_privilege('crm_app', 'public.procedencia_campos', 'INSERT'),
                    ARRAY(
                        SELECT a.grantee::regrole::text
                        FROM aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) a
                        WHERE a.privilege_type = 'EXECUTE'
                        ORDER BY 1
                    )
                FROM pg_proc p WHERE p.oid = to_regprocedure(:funcao)
            """),
            {"funcao": _ASSINATURA_PROCEDENCIA},
        ).one()
    assert acl == (
        True,
        ["search_path=pg_catalog, public, pg_temp"],
        "crm_owner",
        True,
        False,
        False,
        False,
        ["crm_app", "crm_owner"],
    )


def test_adm_cria_para_comercial_e_gestor_nao_e_responsavel(equipe: Equipe) -> None:
    x = criar(equipe["adm"], responsavel_id=str(equipe.ids["bruno"]))
    assert x["responsavel"]["id"] == str(equipe.ids["bruno"])
    r = equipe["gestor"].post(
        "/corretores", json={"tipo": "pf", "nome": "Z", "documento": gerar_cpf("111444777")}
    )
    assert r.status_code == 422


def test_troca_de_responsavel_so_adm_ou_gestor(equipe: Equipe) -> None:
    x = criar(equipe["ana"])
    rota = f"/corretores/{x['id']}"
    corpo = {"responsavel_id": str(equipe.ids["bruno"])}
    assert equipe["ana"].put(f"{rota}/responsavel", json=corpo).status_code == 403
    assert equipe["ana"].patch(rota, json=corpo).status_code == 422
    assert equipe["ana"].get(rota).json()["responsavel"]["id"] == str(equipe.ids["ana"])

    r = equipe["adm"].put(f"{rota}/responsavel", json=corpo)
    assert r.status_code == 200 and r.json()["responsavel"]["id"] == str(equipe.ids["bruno"])
    assert equipe["ana"].patch(rota, json={"nome": "Y"}).status_code == 403
    gestor_como_resp = {"responsavel_id": str(equipe.ids["gestor"])}
    assert equipe["gestor"].put(f"{rota}/responsavel", json=gestor_como_resp).status_code == 422
    r = equipe["gestor"].put(f"/corretores/{uuid.uuid4()}/responsavel", json=corpo)
    assert r.status_code == 404


def test_responsaveis_so_adm_e_gestor(equipe: Equipe) -> None:
    assert equipe["ana"].get("/usuarios/responsaveis").status_code == 403
    for papel in ("adm", "gestor"):
        r = equipe[papel].get("/usuarios/responsaveis")
        assert r.status_code == 200
        assert [u["nome"] for u in r.json()] == ["Ana", "Bruno"]


BANCARIO = {
    "banco": "001",
    "agencia": "1234",
    "conta": "56789-0",
    "tipo_conta": "corrente",
    "titular_tipo": "corretor",
}


def test_dados_bancarios_restritos_e_auditados(equipe: Equipe, owner_engine: Engine) -> None:
    x = criar(equipe["ana"])
    rota = f"/corretores/{x['id']}/dados-bancarios"
    assert equipe["ana"].get(rota).status_code == 403
    assert equipe["ana"].put(rota, json=BANCARIO).status_code == 403
    assert "dados_bancarios" not in equipe["ana"].get(f"/corretores/{x['id']}").text

    vazio = equipe["adm"].get(rota)
    assert vazio.status_code == 204 and vazio.content == b""
    r = equipe["adm"].put(rota, json=BANCARIO)
    assert r.status_code == 200, r.text
    assert r.json()["atualizado_por"] == {"id": str(equipe.ids["adm"]), "nome": "Adm"}
    lido = equipe["gestor"].get(rota)
    assert lido.status_code == 200 and lido.json()["conta"] == "56789-0"

    acoes = sql_auditoria(owner_engine, x["id"])
    assert acoes == [
        ("ler", equipe.ids["adm"]),
        ("gravar", equipe.ids["adm"]),
        ("ler", equipe.ids["gestor"]),
    ]
    assert equipe["adm"].get(f"/corretores/{uuid.uuid4()}/dados-bancarios").status_code == 404


def sql_auditoria(owner_engine: Engine, corretor: str) -> list[tuple[str, uuid.UUID]]:
    with owner_engine.connect() as conn:
        linhas = conn.execute(
            text(
                "SELECT acao, usuario_id FROM auditoria_dados_bancarios"
                " WHERE corretor_id = :c ORDER BY id"
            ),
            {"c": corretor},
        ).all()
    return [(a, u) for a, u in linhas]


def test_dados_bancarios_titular_corretora(equipe: Equipe) -> None:
    x = criar(equipe["ana"])
    rota = f"/corretores/{x['id']}/dados-bancarios"
    sem_cnpj = {"pix": "chave-ficticia", "titular_tipo": "corretora", "titular_razao_social": "C"}
    assert equipe["adm"].put(rota, json=sem_cnpj).status_code == 422
    invalido = {**sem_cnpj, "titular_cnpj": "11.111.111/1111-11"}
    r = equipe["adm"].put(rota, json=invalido)
    assert r.status_code == 422 and "11.111" not in r.text
    ok = {**sem_cnpj, "titular_cnpj": formatar_cnpj(CNPJ)}
    r = equipe["adm"].put(rota, json=ok)
    assert r.status_code == 200 and r.json()["titular_cnpj"] == CNPJ
    assert equipe["adm"].put(rota, json={"titular_tipo": "corretor"}).status_code == 422
    # conta: os 4 campos juntos ou nenhum, mesmo com Pix
    parcial = {"banco": "001", "pix": "chave-ficticia", "titular_tipo": "corretor"}
    assert equipe["adm"].put(rota, json=parcial).status_code == 422
    sem_tipo = {k: v for k, v in BANCARIO.items() if k != "tipo_conta"}
    assert equipe["adm"].put(rota, json=sem_tipo).status_code == 422


def test_documento_duplicado_409_e_invalido_422_sem_eco(equipe: Equipe) -> None:
    criar(equipe["ana"])
    r = equipe["bruno"].post(
        "/corretores", json={"tipo": "pf", "nome": "Outro", "documento": formatar_cpf(CPF)}
    )
    assert r.status_code == 409
    assert r.json() == {"detail": "Corretor já cadastrado, fale com o administrativo"}
    assert CPF[3:9] not in r.text

    invalido = "123.456.789-00"
    r = equipe["ana"].post("/corretores", json={"tipo": "pf", "nome": "X", "documento": invalido})
    assert r.status_code == 422 and "456" not in r.text
    r = equipe["ana"].post("/corretores", json={"tipo": "pj", "nome": "X", "documento": CPF})
    assert r.status_code == 422 and CPF[3:9] not in r.text


def test_validacoes_de_cadastro(equipe: Equipe) -> None:
    base = {"tipo": "pf", "nome": "X", "documento": CPF}
    for extra in (
        {"uf": "SPX"},
        {"email": "sem-arroba"},
        {"susep": "abc"},
        {"etapa": "ativo"},
        {"nome_fantasia": "Fantasia"},
        {"etapa": "desconhecida"},
    ):
        r = equipe["ana"].post("/corretores", json={**base, **extra})
        assert r.status_code == 422, extra
    x = criar(equipe["ana"], uf="sc", email=" Corretor@Exemplo.TEST ", susep="10.2002845.2")
    assert (x["uf"], x["email"], x["susep"]) == ("SC", "corretor@exemplo.test", "1020028452")


def test_ativo_sem_susep_422_e_etapa_fim_parceria(equipe: Equipe) -> None:
    x = criar(equipe["ana"])
    rota = f"/corretores/{x['id']}"
    r = equipe["ana"].patch(rota, json={"etapa": "ativo"})
    assert r.status_code == 422
    r = equipe["ana"].patch(rota, json={"etapa": "ativo", "susep": "12345"})
    assert r.status_code == 200 and r.json()["etapa"] == "ativo"
    r = equipe["ana"].patch(rota, json={"etapa": "encerrado"})
    assert r.json()["fim_parceria_em"] is not None
    r = equipe["ana"].patch(rota, json={"etapa": "ativo"})
    assert r.status_code == 200 and r.json()["fim_parceria_em"] is None


def test_anonimizado_409(equipe: Equipe, owner_engine: Engine) -> None:
    x = criar(equipe["ana"])
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE corretores SET documento = NULL, nome = 'Corretor anonimizado',"
                " anonimizado_em = now() WHERE id = :id"
            ),
            {"id": x["id"]},
        )
    rota = f"/corretores/{x['id']}"
    assert equipe["ana"].patch(rota, json={"nome": "Volta"}).status_code == 409
    r = equipe["ana"].post(f"{rota}/interacoes", json={"tipo": "ligacao", "resumo": "oi"})
    assert r.status_code == 409
    assert equipe["adm"].put(f"{rota}/dados-bancarios", json=BANCARIO).status_code == 409
    lista = equipe["ana"].get("/corretores").json()["itens"]
    assert lista[0]["documento"] is None and lista[0]["nome"] == "Corretor anonimizado"


def test_lista_mascara_documento_e_busca(equipe: Equipe) -> None:
    criar(equipe["ana"], susep="99887")
    criar(equipe["ana"], documento=CNPJ, tipo="pj", nome="Corretora Fictícia Ltda")
    itens = {i["nome"]: i for i in equipe["ana"].get("/corretores").json()["itens"]}
    assert itens["Corretor Fictício"]["documento"] == f"***.{CPF[3:6]}.{CPF[6:9]}-**"
    assert itens["Corretora Fictícia Ltda"]["documento"] == f"{CNPJ[:2]}.***.***/{CNPJ[8:12]}-**"

    def nomes(**query: Any) -> list[str]:
        r = equipe["ana"].get("/corretores", params=query)
        assert r.status_code == 200, r.text
        return [i["nome"] for i in r.json()["itens"]]

    assert nomes(busca=CPF) == nomes(busca=formatar_cpf(CPF)) == ["Corretor Fictício"]
    assert nomes(busca=formatar_cnpj(CNPJ)) == ["Corretora Fictícia Ltda"]
    assert nomes(busca="99887") == ["Corretor Fictício"]
    assert nomes(busca="ltda") == ["Corretora Fictícia Ltda"]
    # a ordem entre os dois depende da collation do banco (C local × en_US no CI)
    assert sorted(nomes(etapa=["prospecto", "ativo"])) == [
        "Corretor Fictício",
        "Corretora Fictícia Ltda",
    ]
    assert nomes(etapa="perdido") == []
    r = equipe["ana"].get("/corretores", params={"por_pagina": 1, "pagina": 2})
    assert r.json()["total"] == 2 and len(r.json()["itens"]) == 1
    assert equipe["ana"].get("/corretores", params={"por_pagina": 101}).status_code == 422
    assert equipe["ana"].get("/corretores", params={"pagina": 100_001}).status_code == 422


def test_contagem_por_etapa(equipe: Equipe) -> None:
    criar(equipe["ana"])
    criar(
        equipe["ana"], documento=CNPJ, tipo="pj", nome="Corretora Fictícia Ltda", etapa="negociando"
    )
    criar(equipe["bruno"], documento=gerar_cpf("111444777"))

    def por_etapa(cliente: str, **query: Any) -> dict[str, int]:
        r = equipe[cliente].get("/corretores", params=query)
        assert r.status_code == 200, r.text
        contagem: dict[str, int] = r.json()["por_etapa"]
        return contagem

    # Comercial conta a base inteira (spec 011, Q21); o filtro de etapa não altera os chips.
    assert por_etapa("ana") == {"prospecto": 2, "negociando": 1}
    assert por_etapa("ana", etapa="perdido") == {"prospecto": 2, "negociando": 1}
    assert por_etapa("bruno") == {"prospecto": 2, "negociando": 1}
    assert por_etapa("adm") == {"prospecto": 2, "negociando": 1}
    # Busca e responsável filtram a contagem.
    assert por_etapa("ana", busca="ltda") == {"negociando": 1}
    assert por_etapa("adm", responsavel_id=str(equipe.ids["bruno"])) == {"prospecto": 1}


def test_filtro_por_responsavel(equipe: Equipe) -> None:
    criar(equipe["ana"])
    criar(equipe["bruno"], documento=gerar_cpf("111444777"))
    r = equipe["adm"].get("/corretores", params={"responsavel_id": str(equipe.ids["bruno"])})
    assert [i["responsavel"]["nome"] for i in r.json()["itens"]] == ["Bruno"]


def test_interacoes(equipe: Equipe) -> None:
    x = criar(equipe["ana"])
    rota = f"/corretores/{x['id']}/interacoes"
    r = equipe["ana"].post(rota, json={"tipo": "whatsapp", "resumo": "Primeiro contato"})
    assert r.status_code == 201, r.text
    assert r.json()["autor"] == {"id": str(equipe.ids["ana"]), "nome": "Ana"}
    r = equipe["adm"].post(
        rota, json={"tipo": "reuniao", "resumo": "Reunião", "em": "2020-01-01T10:00:00Z"}
    )
    assert r.status_code == 201
    corpo = {"tipo": "ligacao", "resumo": "x", "autor_id": str(equipe.ids["bruno"])}
    assert equipe["ana"].post(rota, json=corpo).status_code == 422
    assert (
        equipe["ana"].post(rota, json={"tipo": "ligacao", "resumo": "x" * 2001}).status_code == 422
    )
    lista = equipe["ana"].get(rota).json()
    assert lista["total"] == 2 and [i["tipo"] for i in lista["itens"]] == ["whatsapp", "reuniao"]


def test_cnpj_invalido_ou_duplicado_sem_eco(equipe: Equipe) -> None:
    pj = {"tipo": "pj", "nome": "Corretora Fictícia Ltda"}
    criar(equipe["ana"], documento=CNPJ, **pj)
    r = equipe["bruno"].post("/corretores", json={**pj, "documento": formatar_cnpj(CNPJ)})
    assert r.status_code == 409 and CNPJ[2:12] not in r.text and "Fictícia" not in r.text
    invalido = formatar_cnpj(CNPJ[:-1] + str((int(CNPJ[-1]) + 1) % 10))
    r = equipe["ana"].post("/corretores", json={**pj, "documento": invalido})
    assert r.status_code == 422 and invalido not in r.text and CNPJ[2:12] not in r.text
    # só dígitos e pontuação: letras no meio são recusadas, mesmo com dígitos válidos
    for lixo in (f"CPF {formatar_cpf(CPF)}", f"{CPF[:3]}x{CPF[3:]}"):
        r = equipe["ana"].post("/corretores", json={"tipo": "pf", "nome": "X", "documento": lixo})
        assert r.status_code == 422 and CPF[3:9] not in r.text


def test_patch_409_e_422_sem_eco(equipe: Equipe) -> None:
    criar(equipe["ana"])
    outro = gerar_cpf("111444777")
    y = criar(equipe["ana"], documento=outro)
    rota = f"/corretores/{y['id']}"
    r = equipe["ana"].patch(rota, json={"documento": formatar_cpf(CPF)})
    assert r.status_code == 409 and CPF[3:9] not in r.text
    r = equipe["ana"].patch(rota, json={"documento": "123.456.789-00"})
    assert r.status_code == 422 and "456" not in r.text
    r = equipe["ana"].patch(rota, json={"tipo": "pj"})  # CPF em PJ: CHECK do banco
    assert r.status_code == 422
    assert r.json() == {"detail": "Dados do corretor inválidos"} and outro[3:9] not in r.text


def test_papel_corretor_sem_acesso(equipe: Equipe, owner_engine: Engine, tenant: uuid.UUID) -> None:
    x = criar(equipe["ana"])
    with owner_engine.begin() as conn:  # spec 010: só corretor ativo/inativo entra no portal
        conn.execute(
            text("UPDATE corretores SET etapa = 'ativo', susep = '123' WHERE id = :c"),
            {"c": x["id"]},
        )
    criar_usuario(owner_engine, tenant, "corretor@exemplo.test", "corretor", corretor_id=x["id"])
    with logar(novo_cliente(), "corretor@exemplo.test") as corretor:
        rota = f"/corretores/{x['id']}"
        for metodo, caminho, corpo in (
            ("GET", "/corretores", None),
            ("POST", "/corretores", {"tipo": "pf", "nome": "X", "documento": CPF}),
            ("GET", rota, None),
            ("PATCH", rota, {"nome": "Y"}),
            ("GET", f"{rota}/interacoes", None),
            ("POST", f"{rota}/interacoes", {"tipo": "ligacao", "resumo": "oi"}),
            ("GET", f"{rota}/dados-bancarios", None),
        ):
            assert corretor.request(metodo, caminho, json=corpo).status_code == 403, caminho


def test_responsavel_pendente_nao_e_valido(equipe: Equipe, owner_engine: Engine) -> None:
    x = criar(equipe["ana"])
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE usuarios SET senha_hash = NULL WHERE id = :u"), {"u": equipe.ids["ana"]}
        )
    assert equipe["adm"].get(f"/corretores/{x['id']}").json()["responsavel"]["valido"] is False
    corpo = {"responsavel_id": str(equipe.ids["ana"])}
    y = criar(equipe["bruno"], documento=gerar_cpf("111444777"))
    r = equipe["adm"].put(f"/corretores/{y['id']}/responsavel", json=corpo)
    assert r.status_code == 422


def test_erro_de_rls_vira_403_generico() -> None:
    class Orig(Exception):
        sqlstate = "42501"

    msg = 'new row violates row-level security policy for table "interacoes_corretor"'
    with pytest.raises(HTTPException) as erro, erros_corretor():
        raise DBAPIError("INSERT", {}, Orig(msg))
    assert erro.value.status_code == 403
    assert erro.value.detail == "Operação não permitida"


def test_busca_fora_do_log_de_acesso() -> None:
    """Formato antigo do uvicorn.access: o handler JSON corta a query (com documento fictício)."""
    for registro in (
        logging.makeLogRecord(
            {
                "name": "uvicorn.access",
                "msg": '%s - "%s %s HTTP/%s" %d',
                "args": ("127.0.0.1:1", "GET", f"/corretores?busca={CPF}", "1.1", 200),
            }
        ),
        logging.makeLogRecord(
            {"name": "uvicorn.access", "msg": f'"GET /corretores?busca={CPF}&p=2 HTTP/1.1" 200'}
        ),
    ):
        saida = JsonMascarado().format(registro)
        assert "/corretores HTTP/1.1" in saida
        assert CPF not in saida and "busca" not in saida


def test_campo_extra_422_sem_eco_da_chave(equipe: Equipe) -> None:
    r = equipe["ana"].post(
        "/corretores", json={"tipo": "pf", "nome": "X", "documento": CPF, f"cpf_{CPF}": 1}
    )
    assert r.status_code == 422
    assert CPF[3:9] not in r.text
    assert [e["loc"] for e in r.json()["detail"]] == [["body", "campo_desconhecido"]]


def test_campos_do_cadastro_base(equipe: Equipe) -> None:
    campos = {
        "nome_fantasia": "Fantasia fictícia",
        "susep": "12.3456",
        "bairro": "Bairro fictício",
        "grupo_economico": "Grupo fictício",
        "multicalculo": "Sistema fictício",
        "ultima_visita": "2026-11-20",
        "intervalo_visita_dias": 30,
    }
    corretor = criar(equipe["ana"], CNPJ, tipo="pj", **campos)
    rota = f"/corretores/{corretor['id']}"
    assert {campo: corretor[campo] for campo in campos} == {**campos, "susep": "123456"}
    for papel in ("gestor", "adm", "ana"):
        r = equipe[papel].patch(rota, json={"grupo_economico": papel, "ultima_visita": None})
        assert r.status_code == 200
        assert r.json()["grupo_economico"] == papel and r.json()["ultima_visita"] is None
    assert equipe["bruno"].patch(rota, json={"multicalculo": None}).status_code == 403
    for invalido in (
        {"intervalo_visita_dias": 0},
        {"intervalo_visita_dias": 2**31},
        {"intervalo_visita_dias": "30"},
        {"ultima_visita": "2026-02-30"},
        {"ultima_visita": 0},
        {"situacao_receita": "ATIVA"},
        {"razao_social_receita": "Nome fictício"},
    ):
        resposta = equipe["ana"].patch(rota, json=invalido)
        assert resposta.status_code == 422 and resposta.json()["detail"][0]["type"]
