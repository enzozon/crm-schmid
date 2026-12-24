"""Spec 026: sócios, perguntas novas, dados da Receita e dígito da agência.

Só dados fictícios (CPF/CNPJ gerados, e-mail @exemplo.com); nada sai para a rede.
"""

import json
import os
import time
import uuid
from collections import OrderedDict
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
from tests.test_publico_pedido import CNPJ, CNPJ_B, COMPLEMENTO, CONTA, pedido, socio
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites

OUTRA = gerar_cnpj("556677880001")  # fictício
RECEITA_DO_PEDIDO = consulta_cnpj.receita_do_pedido  # a original (o conftest troca no teste)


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


def _enviar(
    portal: TestClient, token: str, tipo: str, socio_: int | None = None, corpo: bytes = PDF
) -> Any:
    params: dict[str, Any] = {"tipo": tipo, "extensao": "pdf"}
    if socio_ is not None:
        params["socio"] = socio_
    return portal.post(
        "/publico/documentos",
        params=params,
        content=corpo,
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
    assert _enviar(portal, token, "socio_rg", 1).status_code == 201
    assert _enviar(portal, token, "socio_rg", 1).json() == {"detail": {"campo": "duplicado"}}
    assert _enviar(portal, token, "socio_rg", 1, PDF + b"%").status_code == 201
    terceiro = _enviar(portal, token, "socio_rg", 1, PDF + b"%%")
    assert terceiro.json() == {"detail": {"campo": "cota"}}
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


def _envelhecer(owner_engine: Engine, cnpj: str, meses: int) -> None:
    """Pedido, histórico, documentos e sócios com `meses` de idade (abandono)."""
    idade = f"now() - interval '{meses} months'"
    with owner_engine.begin() as conn:
        for sql in (
            f"UPDATE pedidos_cadastro SET criado_em = {idade} WHERE cnpj = :c",
            f"UPDATE pedido_historico h SET criado_em = {idade} FROM pedido_seguradoras s"
            " JOIN pedidos_cadastro c ON c.id = s.pedido_id WHERE s.id = h.par_id AND c.cnpj = :c",
            f"UPDATE pedido_documentos d SET criado_em = {idade} FROM pedidos_cadastro c"
            " WHERE c.id = d.pedido_id AND c.cnpj = :c",
            f"UPDATE pedido_socios x SET atualizado_em = {idade} FROM pedidos_cadastro c"
            " WHERE c.id = x.pedido_id AND c.cnpj = :c",
        ):
            conn.execute(text(sql), {"c": cnpj})


def _arquivos(raiz: Path) -> list[Path]:
    return [p for p in raiz.rglob("*") if p.is_file()] if raiz.exists() else []


def test_expurgo_do_abandonado_apaga_socios_e_documentos_deles(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine, raiz: Path
) -> None:
    velho = criar(portal)
    criar(portal, cnpj=CNPJ_B)
    for tipo, ordem in (("socio_rg", 1), ("socio_cpf", 2), ("socio_susep", 1)):
        assert _enviar(portal, velho, tipo, ordem).status_code == 201
    assert _enviar(portal, velho, "contrato_social").status_code == 201
    _envelhecer(owner_engine, CNPJ, 7)
    with owner_engine.begin() as conn:
        chaves = list(conn.execute(text("SELECT cadastro_expurgar_socios(6, 12)")).scalars())
    assert len(chaves) == 3
    contagem = linha(
        owner_engine,
        "SELECT (SELECT count(*) FROM pedido_socios s JOIN pedidos_cadastro c"
        "         ON c.id = s.pedido_id WHERE c.cnpj = :a),"
        " (SELECT count(*) FROM pedido_socios s JOIN pedidos_cadastro c"
        "   ON c.id = s.pedido_id WHERE c.cnpj = :b),"
        " (SELECT array_agg(tipo) FROM pedido_documentos),"
        " (SELECT socios_expurgados_em IS NOT NULL FROM pedidos_cadastro WHERE cnpj = :a),"
        " (SELECT socios_expurgados_em IS NULL FROM pedidos_cadastro WHERE cnpj = :b)",
        a=CNPJ,
        b=CNPJ_B,
    )
    assert tuple(contagem) == (0, 2, ["contrato_social"], True, True)
    # pedido expurgado: o link não pede os sócios de novo (decisão do orquestrador)
    ler = portal.post("/publico/completar/ler", json={"token": velho}).json()
    assert (ler["socios"], ler["faltam_dados"]) == (0, False)
    corpo = {"token": velho, "socios": [socio(1)], "retem_inss": False, "outra_corretora": False}
    assert portal.post("/publico/completar/dados", json=corpo).json() == {
        "detail": {"campo": "expurgado"}
    }


def test_expurgo_12_meses_com_pares_finais_apaga_os_arquivos(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine, raiz: Path
) -> None:
    from app.cadastros import expurgo

    token = criar(portal)
    for tipo, ordem in (("socio_rg", 1), ("socio_susep", 1)):
        assert _enviar(portal, token, tipo, ordem).status_code == 201
    assert _enviar(portal, token, "contrato_social").status_code == 201
    assert len(_arquivos(raiz)) == 3
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE pedido_seguradoras SET status = 'concluido'"))
        conn.execute(
            text("UPDATE pedido_seguradoras SET atualizado_em = now() - interval '11 months'")
        )
    with owner_engine.begin() as conn:  # 11 meses: ainda não
        assert list(conn.execute(text("SELECT cadastro_expurgar_socios(6, 12)")).scalars()) == []
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE pedido_seguradoras SET atualizado_em = now() - interval '13 months'")
        )
    expurgo.expurgar_tudo(owner_engine)
    assert linha(owner_engine, "SELECT count(*) FROM pedido_socios")[0] == 0
    assert linha(owner_engine, "SELECT array_agg(tipo) FROM pedido_documentos")[0] == [
        "contrato_social"
    ]
    assert len(_arquivos(raiz)) == 1  # só o contrato social ficou no disco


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


def test_portal_antigo_sem_complemento_cria_e_o_link_pede_depois(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine
) -> None:
    """Portal (Pages) e API sobem separados: o corpo antigo, sem a spec 026, continua valendo."""
    antigo = {k: v for k, v in pedido().items() if k not in COMPLEMENTO}
    r = portal.post("/publico/pedidos", json=antigo)
    assert r.status_code == 201, r.text
    ler = portal.post("/publico/completar/ler", json={"token": r.json()["token"]}).json()
    assert (ler["socios"], ler["faltam_dados"]) == (0, True)
    assert tuple(
        linha(
            owner_engine,
            "SELECT retem_inss, outra_corretora, outras_corretoras_cnpj FROM pedidos_cadastro",
        )
    ) == (None, None, [])
    # veio uma parte: o resto é obrigatório
    meio = antigo | {"cnpj": CNPJ_B, "socios": [socio(1)]}
    assert portal.post("/publico/pedidos", json=meio).json() == {"detail": {"campo": "retem_inss"}}
    # chave desconhecida continua recusada
    extra = antigo | {"cnpj": CNPJ_B, "socio_extra": 1}
    assert portal.post("/publico/pedidos", json=extra).status_code == 422


def test_crm_sem_chave_da_receita_nao_apaga(
    portal: TestClient,
    tenant: uuid.UUID,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(consulta_cnpj, "receita_do_pedido", lambda _c: receita(10000, "Fantasia"))
    criar(portal)
    pedido_id = linha(owner_engine, "SELECT id FROM pedidos_cadastro")[0]
    corpo = {"socios": [socio(1, quota=10000)], "retem_inss": False, "outra_corretora": False}
    r = interno(equipe["gestor"]).put(f"/cadastros/pedidos/{pedido_id}/complemento", json=corpo)
    assert r.status_code == 200, r.text
    assert "capital_social" not in r.json()["campos_alterados"]
    assert tuple(
        linha(
            owner_engine,
            "SELECT data_fundacao, capital_social, nome_fantasia FROM pedidos_cadastro",
        )
    ) == (date(2010, 3, 4), 10000, "Fantasia")


def test_receita_do_pedido_so_do_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    """O envio não faz consulta externa: sem cache, os campos ficam nulos."""

    def nao_consultar(_cnpj: str) -> None:
        raise AssertionError("consulta externa no envio")

    monkeypatch.setattr(consulta_cnpj, "consultar", nao_consultar)
    monkeypatch.setattr(consulta_cnpj, "_cache", OrderedDict())
    assert RECEITA_DO_PEDIDO(CNPJ) is None
    saida = receita(5000)
    consulta_cnpj._cache[CNPJ] = (time.monotonic() + 60, saida, False)
    assert RECEITA_DO_PEDIDO(CNPJ) is saida
    consulta_cnpj._cache[CNPJ] = (time.monotonic() - 1, saida, False)  # vencido
    assert RECEITA_DO_PEDIDO(CNPJ) is None


def test_upload_de_socio_recusado_antes_de_receber(
    portal: TestClient, tenant: uuid.UUID, monkeypatch: pytest.MonkeyPatch, raiz: Path
) -> None:
    from app.publico import documentos as docs

    token = criar(portal)

    async def nao_receber(*_a: Any, **_k: Any) -> None:
        raise AssertionError("recebeu o arquivo")

    monkeypatch.setattr(docs, "receber", nao_receber)
    assert _enviar(portal, token, "socio_cpf").json() == {"detail": {"campo": "socio"}}
    assert _enviar(portal, token, "contrato_social", 1).json() == {"detail": {"campo": "socio"}}
    assert _arquivos(raiz) == []


def test_completar_dados_token_turnstile_e_limite(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine
) -> None:
    from app.main import app
    from tests.conftest import criar_inquilino
    from tests.test_cadastro_db import portal_para

    antigo = {k: v for k, v in pedido().items() if k not in COMPLEMENTO}
    token = portal.post("/publico/pedidos", json=antigo).json()["token"]
    corpo = {"token": token, "socios": [socio(1)], "retem_inss": False, "outra_corretora": False}
    url = "/publico/completar/dados"
    for ajuste in ("token_revogado_em = now()", "token_expira_em = now() - interval '1 s'"):
        with owner_engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE pedidos_cadastro SET token_revogado_em = NULL,"
                    " token_expira_em = now() + interval '1 day'"
                )
            )
            conn.execute(text(f"UPDATE pedidos_cadastro SET {ajuste}"))
        assert portal.post(url, json=corpo).json() == {"detail": {"campo": "token"}}
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE pedidos_cadastro SET token_revogado_em = NULL,"
                " token_expira_em = now() + interval '1 day'"
            )
        )
    # o portal agora é de outro tenant: o token do pedido não vale lá
    portal_para(owner_engine, criar_inquilino(owner_engine, "Outra"))
    assert portal.post(url, json=corpo).json() == {"detail": {"campo": "token"}}
    portal_para(owner_engine, tenant)
    # sem Turnstile
    sem = TestClient(app, headers={"Origin": os.environ["PORTAL_ORIGIN"]})
    assert sem.post(url, json=corpo).status_code == 403
    assert linha(owner_engine, "SELECT count(*) FROM pedido_socios")[0] == 0
    # limite de taxa por IP (5 por minuto)
    status = [portal.post(url, json=corpo | {"token": "x" * 43}).status_code for _ in range(8)]
    assert 429 in status
    assert linha(owner_engine, "SELECT count(*) FROM pedido_socios")[0] == 0


def test_downgrade_recusado_com_socios(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine
) -> None:
    from tests.test_cadastro_db import _alembic

    criar(portal)
    desce = _alembic("downgrade", "0052")
    assert desce.returncode != 0
    assert "RuntimeError" in desce.stderr  # a trava (o log não traz a mensagem)
    assert linha(owner_engine, "SELECT count(*) FROM pedido_socios")[0] == 2
