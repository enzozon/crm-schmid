"""Spec 026: sócios, perguntas novas, dados da Receita e dígito da agência.

Só dados fictícios (CPF/CNPJ gerados, e-mail @exemplo.com); nada sai para a rede.
"""

import json
import os
import uuid
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app.publico import cnpj as consulta_cnpj
from app.publico.rascunho import DadosRascunho
from tests.test_cadastro_db import chamar, erro_chamar
from tests.test_carteira_db import gerar_cnpj
from tests.test_logs import Captura, emitir
from tests.test_logs import logs as logs
from tests.test_producao_db import Pessoa
from tests.test_publico_documentos import PDF, interno
from tests.test_publico_documentos import raiz as raiz
from tests.test_publico_pedido import CNPJ, CNPJ_B, CONTA, pedido, socio
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites

OUTRA = gerar_cnpj("556677880001")  # fictício


def receita(capital: float | None, fantasia: str | None = None) -> consulta_cnpj.CnpjSaida:
    return consulta_cnpj.CnpjSaida(
        receita="ok",
        susep="ok",
        razao_social="Corretora Ficticia Ltda",
        nome_fantasia=fantasia,
        data_abertura=date(2010, 3, 4),
        capital_social=capital,
    )


def criar(portal: TestClient, **mudar: Any) -> str:
    r = portal.post("/publico/pedidos", json=pedido(**mudar))
    assert r.status_code == 201, r.text
    return str(r.json()["token"])


def linha(owner_engine: Engine, sql: str, **params: Any) -> Any:
    with owner_engine.connect() as conn:
        return conn.execute(text(sql), params).one()


@pytest.fixture
def equipe(owner_engine: Engine, tenant: uuid.UUID) -> dict[str, Pessoa]:
    from tests.conftest import criar_inquilino

    outro = criar_inquilino(owner_engine, "Outra")
    return {
        "gestor": Pessoa(owner_engine, tenant, "gestor@exemplo.test", "gestor"),
        "administrativo": Pessoa(owner_engine, tenant, "adm@exemplo.test", "administrativo"),
        "comercial": Pessoa(owner_engine, tenant, "comercial@exemplo.test", "comercial"),
        "gestor_t2": Pessoa(owner_engine, outro, "gestor2@exemplo.test", "gestor"),
    }


def test_pedido_grava_socios_receita_e_digito(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(consulta_cnpj, "receita_do_pedido", lambda _c: receita(10000))
    conta = {"banco_codigo": "237", "agencia": "1234", "conta": "5678", "digito": "9"}
    criar(portal, bancario=conta | {"agencia_digito": "x"})
    p = linha(
        owner_engine,
        "SELECT data_fundacao, capital_social, nome_fantasia, retem_inss, outra_corretora,"
        " (SELECT count(*) FROM pedido_socios) AS socios,"
        " (SELECT agencia_digito FROM pedido_dados_bancarios) AS digito FROM pedidos_cadastro",
    )
    # sem nome fantasia na Receita, vale a razão social
    assert tuple(p) == (date(2010, 3, 4), 10000, "Corretora Ficticia Ltda", False, False, 2, "X")
    # capital diferente da soma das quotas (5000 + 5000)
    monkeypatch.setattr(consulta_cnpj, "receita_do_pedido", lambda _c: receita(9000))
    r = portal.post("/publico/pedidos", json=pedido(cnpj=CNPJ_B))
    assert r.json() == {"detail": {"campo": "socios.quota"}}


@pytest.mark.parametrize(
    ("mudar", "campo"),
    [
        ({"socios": [socio(1, tipo="sem_susep", susep=None), socio(2)]}, "socios"),
        ({"socios": [socio(1, responsavel=False), socio(2)]}, "socios.responsavel"),
        ({"socios": [socio(1), socio(2, responsavel=True)]}, "socios.responsavel"),
        ({"socios": [socio(1, susep=None), socio(2)]}, "socios.0.susep"),
        ({"socios": [socio(1), socio(2, cpf="12345678900")]}, "socios.1.cpf"),
        ({"socios": [socio(1), socio(2, cpf=socio(1)["cpf"])]}, "socios.1.cpf"),
        ({"socios": [socio(1), socio(2, quota=0)]}, "socios.1.quota"),
        ({"socios": [socio(1), socio(2, rg_uf="XYZ")]}, "socios.1.rg_uf"),
        ({"socios": []}, "socios"),
        ({"retem_inss": True}, "retem_inss_seguradora"),
        ({"outra_corretora": True}, "outras_corretoras_cnpj"),
        ({"outra_corretora": True, "outras_corretoras_cnpj": [CNPJ]}, "outras_corretoras_cnpj"),
        (
            {"bancario": CONTA | {"agencia_digito": "12"}},
            "agencia_digito",
        ),
    ],
)
def test_regras_do_complemento(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine, mudar: Any, campo: str
) -> None:
    r = portal.post("/publico/pedidos", json=pedido(**mudar))
    assert r.status_code == 422
    assert r.json() == {"detail": {"campo": campo}}
    assert linha(owner_engine, "SELECT count(*) FROM pedidos_cadastro")[0] == 0


def test_responsavel_tecnico_pode_ter_quota_zero(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine
) -> None:
    rt = socio(3, tipo="responsavel_tecnico", responsavel=False, quota=0, susep="SUSEP-RT")
    criar(
        portal,
        socios=[socio(1), rt],
        retem_inss=True,
        retem_inss_seguradora="Seg Ficticia",
        retem_inss_cnpj=OUTRA,
        outra_corretora=True,
        outras_corretoras_cnpj=[CNPJ_B],
    )
    assert tuple(
        linha(
            owner_engine,
            "SELECT retem_inss_cnpj, outras_corretoras_cnpj,"
            " (SELECT quota FROM pedido_socios WHERE tipo = 'responsavel_tecnico')"
            " FROM pedidos_cadastro",
        )
    ) == (OUTRA, [CNPJ_B], 0)


def test_banco_valida_sem_a_api(publico_engine: Engine, tenant: uuid.UUID) -> None:
    """A função do portal confere tudo de novo (o crm_publico não passa pela API)."""
    base = pedido() | {"requisitos_versao": {"excelsior": 1, "bradesco": 1}}
    casos: list[tuple[dict[str, Any], str]] = [
        ({"capital_social": 9000}, "socios.quota"),
        ({"socios": [socio(1), socio(2, responsavel=True)]}, "socios.responsavel"),
        ({"socios": [socio(1), socio(2, tipo="com_susep", susep=None)]}, "socios.1.susep"),
        ({"bancario": base["bancario"] | {"agencia_digito": "Y"}}, "agencia_digito"),
    ]
    for mudar, campo in casos:
        with publico_engine.connect() as conn, pytest.raises(DBAPIError) as erro:  # noqa: PT012
            conn.execute(
                text("SELECT publico_criar_pedido(CAST(:d AS jsonb), :h)"),
                {"d": json.dumps(base | mudar), "h": os.urandom(32)},
            )
        diag: Any = getattr(erro.value.orig, "diag", None)
        assert (diag.message_primary, diag.message_detail) == ("pedido_invalido", campo), mudar


def test_rls_e_colunas_dos_socios(
    portal: TestClient,
    tenant: uuid.UUID,
    app_engine: Engine,
    publico_engine: Engine,
    equipe: dict[str, Pessoa],
) -> None:
    criar(portal)
    gestor = equipe["gestor"]
    assert len(chamar(app_engine, gestor, "SELECT nome, quota, susep FROM pedido_socios")) == 2
    assert len(chamar(app_engine, equipe["administrativo"], "SELECT id FROM pedido_socios")) == 2
    assert chamar(app_engine, equipe["comercial"], "SELECT id FROM pedido_socios") == []
    assert chamar(app_engine, equipe["gestor_t2"], "SELECT id FROM pedido_socios") == []
    for coluna in ("cpf", "rg", "nascimento", "email", "celular", "logradouro"):
        assert erro_chamar(app_engine, gestor, f"SELECT {coluna} FROM pedido_socios") == "42501"
    for sql in ("UPDATE pedido_socios SET nome = 'x'", "DELETE FROM pedido_socios"):
        assert erro_chamar(app_engine, gestor, sql) == "42501"
    with publico_engine.connect() as conn, pytest.raises(DBAPIError):
        conn.execute(text("SELECT 1 FROM pedido_socios"))


def test_crm_le_auditado_e_edita(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    criar(portal)
    pedido_id = linha(owner_engine, "SELECT id FROM pedidos_cadastro")[0]
    url = f"/cadastros/pedidos/{pedido_id}"
    adm = interno(equipe["administrativo"])
    detalhe = adm.get(url).json()
    assert [s["nome"] for s in detalhe["socios"]] == ["Socio Ficticio 1", "Socio Ficticio 2"]
    assert "cpf" not in detalhe["socios"][0] and detalhe["retem_inss"] is False
    assert interno(equipe["comercial"]).get(url).json()["socios"] is None
    assert interno(equipe["comercial"]).get(f"{url}/socios").status_code == 403
    assert interno(equipe["gestor_t2"]).get(f"{url}/socios").status_code == 404

    socios = adm.get(f"{url}/socios").json()
    assert socios[0]["cpf"] == socio(1)["cpf"] and socios[1]["rg_uf"] == "ES"
    acoes = "SELECT count(*) FROM auditoria_cadastro WHERE acao = :a"
    assert linha(owner_engine, acoes, a="ler_socios")[0] == 1

    # tira o sócio 2 e muda a pergunta do INSS; o sócio 1 mantém o id
    um = socio(1, quota=10000) | {"id": socios[0]["id"]}
    corpo = {
        "socios": [um],
        "retem_inss": True,
        "retem_inss_seguradora": "Seg Ficticia",
        "retem_inss_cnpj": OUTRA,
        "outra_corretora": False,
        "capital_social": 10000,
    }
    r = adm.put(f"{url}/complemento", json=corpo)
    assert r.status_code == 200, r.text
    assert set(r.json()["campos_alterados"]) >= {"socios", "retem_inss", "capital_social"}
    assert tuple(linha(owner_engine, "SELECT count(*), min(id::text) FROM pedido_socios")) == (
        1,
        socios[0]["id"],
    )
    assert linha(owner_engine, acoes, a="editar_complemento")[0] == 1
    errado = adm.put(f"{url}/complemento", json=corpo | {"capital_social": 9000})
    assert errado.json() == {"detail": {"campo": "socios.quota"}}
    assert interno(equipe["comercial"]).put(f"{url}/complemento", json=corpo).status_code == 403


def test_crm_edita_digito_da_agencia(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    criar(portal)
    pedido_id = linha(owner_engine, "SELECT id FROM pedidos_cadastro")[0]
    url = f"/cadastros/pedidos/{pedido_id}/bancarios"
    gestor = interno(equipe["gestor"])
    r = gestor.put(url, json=CONTA | {"agencia_digito": "x"})
    assert r.status_code == 200, r.text
    assert r.json() == {"campos_alterados": ["agencia_digito"]}
    assert linha(owner_engine, "SELECT agencia_digito FROM pedido_dados_bancarios")[0] == "X"
    assert gestor.get(f"{url}/mascarados").json()["agencia_digito"] == "X"
    assert gestor.put(url, json=CONTA | {"agencia_digito": "12"}).status_code == 422


def _enviar(portal: TestClient, token: str, tipo: str, socio_: int | None = None) -> Any:
    params: dict[str, Any] = {"tipo": tipo, "extensao": "pdf"}
    if socio_ is not None:
        params["socio"] = socio_
    return portal.post(
        "/publico/documentos",
        params=params,
        content=PDF,
        headers={"X-Completar-Token": token, "Content-Type": "application/octet-stream"},
    )


def test_documentos_por_socio(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine, raiz: Path
) -> None:
    token = criar(portal)
    tipos = portal.post("/publico/completar/ler", json={"token": token}).json()["documentos"]
    assert {"tipo": "socio_rg", "max": 4} in tipos and {"tipo": "socio_susep", "max": 1} in tipos
    assert {"tipo": "declaracao_simples", "max": 1} in tipos
    assert _enviar(portal, token, "socio_rg").json() == {"detail": {"campo": "socio"}}
    assert _enviar(portal, token, "contrato_social", 1).json() == {"detail": {"campo": "socio"}}
    assert _enviar(portal, token, "socio_rg", 3).json() == {"detail": {"campo": "socio"}}
    # o sócio 2 é sem SUSEP: não tem habilitação
    assert _enviar(portal, token, "socio_susep", 2).json() == {"detail": {"campo": "socio"}}
    for _ in range(2):
        assert _enviar(portal, token, "socio_rg", 1).status_code == 201
    assert _enviar(portal, token, "socio_rg", 1).json() == {"detail": {"campo": "cota"}}
    assert _enviar(portal, token, "socio_susep", 1).status_code == 201
    assert _enviar(portal, token, "socio_cpf", 2).status_code == 201
    contagem = linha(
        owner_engine,
        "SELECT count(*) FILTER (WHERE s.ordem = 1), count(*) FILTER (WHERE s.ordem = 2)"
        " FROM pedido_documentos d JOIN pedido_socios s ON s.id = d.socio_id",
    )
    assert tuple(contagem) == (3, 1)


def test_completar_dados_de_pedido_antigo(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine
) -> None:
    token = criar(portal)
    with owner_engine.begin() as conn:  # como um pedido de antes da spec 026
        conn.execute(text("DELETE FROM pedido_socios"))
        conn.execute(text("UPDATE pedidos_cadastro SET retem_inss = NULL, outra_corretora = NULL"))
    ler = portal.post("/publico/completar/ler", json={"token": token}).json()
    assert (ler["socios"], ler["faltam_dados"]) == (0, True)
    corpo = {"token": token, "socios": [socio(1)], "retem_inss": False, "outra_corretora": False}
    assert portal.post("/publico/completar/dados", json=corpo).status_code == 204
    ler = portal.post("/publico/completar/ler", json={"token": token}).json()
    assert (ler["socios"], ler["faltam_dados"]) == (1, False)
    de_novo = portal.post("/publico/completar/dados", json=corpo)
    assert de_novo.json() == {"detail": {"campo": "ja_preenchido"}}
    sem = portal.post("/publico/completar/dados", json=corpo | {"socios": []})
    assert sem.json() == {"detail": {"campo": "socios"}}


def test_rascunho_nao_guarda_socios() -> None:
    with pytest.raises(ValidationError):
        DadosRascunho.model_validate({"socios": [socio(1)]})
    with pytest.raises(ValidationError):
        DadosRascunho.model_validate({"retem_inss_cnpj": OUTRA})


def test_expurgo_dos_socios(portal: TestClient, tenant: uuid.UUID, owner_engine: Engine) -> None:
    criar(portal)
    criar(portal, cnpj=CNPJ_B)
    with owner_engine.begin() as conn:
        # o primeiro abandonado há 7 meses; o segundo recente
        conn.execute(
            text(
                "UPDATE pedidos_cadastro SET criado_em = now() - interval '7 months'"
                " WHERE cnpj = :c"
            ),
            {"c": CNPJ},
        )
        conn.execute(
            text(
                "UPDATE pedido_historico h SET criado_em = now() - interval '7 months'"
                " FROM pedido_seguradoras s JOIN pedidos_cadastro c ON c.id = s.pedido_id"
                " WHERE s.id = h.par_id AND c.cnpj = :c"
            ),
            {"c": CNPJ},
        )
        conn.execute(
            text(
                "UPDATE pedido_socios x SET atualizado_em = now() - interval '7 months'"
                " FROM pedidos_cadastro c WHERE c.id = x.pedido_id AND c.cnpj = :c"
            ),
            {"c": CNPJ},
        )
        apagados = conn.execute(text("SELECT cadastro_expurgar_socios(6, 12)")).scalar_one()
    assert apagados == 2
    restantes = linha(
        owner_engine,
        "SELECT count(*) FROM pedido_socios s JOIN pedidos_cadastro c ON c.id = s.pedido_id"
        " WHERE c.cnpj = :c",
        c=CNPJ_B,
    )
    assert restantes[0] == 2
    assert linha(owner_engine, "SELECT count(*) FROM pedido_socios")[0] == 2


def test_logs_omitem_documento_do_socio(logs: Captura) -> None:
    dados = {
        "rg": "1234567",
        "rg_emissao": "2000-01-10",
        "nascimento": "1980-05-20",
        "telefone_fixo": "2733334444",
        "nome": "Socio Ficticio",
    }
    emitir(logs, "%(dados)s", {"dados": dados})
    for valor in ("1234567", "2000-01-10", "1980-05-20", "2733334444"):
        assert valor not in logs.texto
