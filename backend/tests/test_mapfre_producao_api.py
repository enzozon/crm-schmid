"""Aceite da publicação mensal da MAPFRE com planilhas fictícias."""

import os
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from io import BytesIO
from threading import Barrier
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from openpyxl import Workbook
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from app.mapfre_producao import rotas
from app.mapfre_producao.arquivo import MAX_CORPO
from app.producao.mapfre_relatorio import MAX_ARQUIVO
from tests.conftest import criar_inquilino, criar_usuario, logar, novo_cliente
from tests.test_carteira_db import inserir_corretor

BASE = "/producao/mapfre"
MES = "2026-03"
NOME = "relatorio-ficticio.xlsx"
CPF = "529.982.247-25"
SEGURADO = "Segurado Inventado da Silva"
APOLICE = "FICT-AP-000123"


@pytest.fixture(autouse=True)
def calendario(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rotas, "_hoje", lambda: date(2026, 6, 15))


@pytest.fixture
def gestor(owner_engine: Engine, tenant: UUID) -> TestClient:
    criar_usuario(owner_engine, tenant, "gestor@exemplo.test", "gestor")
    return logar(novo_cliente(), "gestor@exemplo.test")


def planilha(*linhas: tuple[str, int, str], mes: str = MES, nome_aba: str = "Produção") -> bytes:
    wb = Workbook()
    aba = wb.active
    assert aba is not None
    aba.title = nome_aba
    aba.append(
        [
            "Data Emissão",
            "$ Premio Emitido Líquido",
            "Código Corretor",
            "Nome Corretor",
            "Número Apólice",
            "CPF",
            "Nome Segurado",
        ]
    )
    for i, (codigo, reais, nome) in enumerate(linhas or (("001", 10, "Corretora A"),)):
        aba.append(
            [date.fromisoformat(mes + "-02"), reais, codigo, nome, f"{APOLICE}-{i}", CPF, SEGURADO]
        )
    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def previa(gestor: TestClient, arquivo: bytes, mes: str = MES, nome: str = NOME) -> Response:
    return gestor.post(BASE + "/previa", data={"mes": mes}, files={"arquivo": (nome, arquivo)})


def publicar(gestor: TestClient, arquivo: bytes, dados: dict[str, Any]) -> Response:
    return gestor.post(
        BASE + "/relatorios",
        data={
            "mes": dados["mes"],
            "sha256": dados["sha256"],
            "substitui": dados["substitui"] or "",
        },
        files={"arquivo": (NOME, arquivo)},
    )


def conferir(gestor: TestClient, arquivo: bytes, mes: str = MES) -> dict[str, Any]:
    r = previa(gestor, arquivo, mes)
    assert r.status_code == 200, r.text
    dados: dict[str, Any] = r.json()
    return dados


def consultar(gestor: TestClient, ano: int = 2026) -> dict[str, Any]:
    r = gestor.get(BASE, params={"ano": ano})
    assert r.status_code == 200, r.text
    dados: dict[str, Any] = r.json()
    return dados


def contagem(owner: Engine) -> tuple[int, int]:
    with owner.begin() as conn:
        return tuple(
            conn.execute(
                text(
                    "SELECT count(*), count(*) FILTER (WHERE substituido_em IS NULL)"
                    " FROM mapfre_relatorios"
                )
            ).one()
        )


def test_previa_publicacao_e_privacidade(
    gestor: TestClient, owner_engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    arquivo = planilha(("001", 10, f"Corretora {CPF}"), ("002", -3, "Corretora B"))
    pre = previa(gestor, arquivo)
    assert pre.status_code == 200, pre.text
    assert pre.json()["linhas"][0]["nome"] == "Corretora ***.***.***-25"
    assert contagem(owner_engine) == (0, 0)
    r = publicar(gestor, arquivo, pre.json())
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "publicado"
    painel = consultar(gestor)
    [mes] = painel["meses"]
    assert mes["total_centavos"] == painel["total_centavos"] == pre.json()["total_centavos"] == 700
    assert mes["lancamentos"] == 2
    assert painel["meses_publicados"] == 1
    assert painel["meses_faltantes"] == ["2026-04-01", "2026-05-01"]
    assert mes["sem_corretora"] == [
        {k: v for k, v in linha.items() if k != "corretor_id"} for linha in pre.json()["linhas"]
    ]
    with owner_engine.begin() as conn:
        relatorios = conn.execute(text("SELECT to_jsonb(r) FROM mapfre_relatorios r")).all()
        totais = conn.execute(text("SELECT to_jsonb(t) FROM mapfre_totais t")).all()
        nome_gravado = conn.execute(
            text("SELECT corretor_nome FROM mapfre_totais WHERE corretor_codigo = '001'")
        ).scalar_one()
    assert nome_gravado == "Corretora ***.***.***-25"
    superficies = (pre.text, r.text, str(painel), str((relatorios, totais)), caplog.text)
    for marcador in (NOME, CPF, APOLICE, SEGURADO):
        assert all(marcador not in superficie for superficie in superficies)


def test_mes_errado_e_arquivo_trocado(gestor: TestClient, owner_engine: Engine) -> None:
    outro_mes = planilha(mes="2026-04")
    erro = previa(gestor, outro_mes)
    assert erro.status_code == 422
    assert "abril/2026" in erro.text
    dados = conferir(gestor, planilha())
    erro = publicar(gestor, outro_mes, dados)
    assert erro.status_code == 409
    assert contagem(owner_engine) == (0, 0)


def test_ja_publicado_com_bytes_diferentes(gestor: TestClient, owner_engine: Engine) -> None:
    arquivo = planilha()
    dados = conferir(gestor, arquivo)
    assert publicar(gestor, arquivo, dados).status_code == 200
    segundo = planilha(nome_aba="Outra aba")
    nova = conferir(gestor, segundo)
    assert nova["sha256"] != dados["sha256"]
    r = publicar(gestor, segundo, nova)
    assert r.status_code == 200
    assert r.json()["status"] == "ja_publicado"
    assert contagem(owner_engine) == (1, 1)
    assert consultar(gestor)["total_centavos"] == 1000


def test_substituicao_e_previa_desatualizada(gestor: TestClient, owner_engine: Engine) -> None:
    original = planilha()
    assert publicar(gestor, original, conferir(gestor, original)).status_code == 200
    correcao = planilha(("001", 13, "Corretora Renomeada"))
    dados = conferir(gestor, correcao)
    assert dados["diferenca_centavos"] == 300
    assert dados["total_atual_centavos"] == 1000
    assert any("última publicação" in a for a in dados["avisos"])
    r = publicar(gestor, correcao, dados)
    assert r.status_code == 200, r.text
    assert publicar(gestor, correcao, dados).status_code == 409
    assert contagem(owner_engine) == (2, 1)
    assert consultar(gestor)["total_centavos"] == 1300


@pytest.mark.parametrize("com_vigente", [False, True])
def test_publicacao_concorrente(
    gestor: TestClient,
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    com_vigente: bool,
) -> None:
    if com_vigente:
        original = planilha()
        assert publicar(gestor, original, conferir(gestor, original)).status_code == 200
    arquivos = [planilha(("001", valor, "Corretora A")) for valor in (11, 12)]
    previas = [conferir(gestor, arquivo) for arquivo in arquivos]

    original_execute = Session.execute

    def executar_lento(self: Session, statement: Any, *args: Any, **kwargs: Any) -> Any:
        resultado = original_execute(self, statement, *args, **kwargs)
        if "SELECT id, lancamentos FROM mapfre_relatorios" in str(statement):
            time.sleep(0.2)
        return resultado

    monkeypatch.setattr(Session, "execute", executar_lento)
    barreira = Barrier(2)

    def enviar(indice: int) -> int:
        barreira.wait(timeout=10)
        return publicar(gestor, arquivos[indice], previas[indice]).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(enviar, range(2))) == [200, 409]
    assert contagem(owner_engine) == (1 + int(com_vigente), 1)


def test_vinculo_posterior_e_zeros(gestor: TestClient, owner_engine: Engine, tenant: UUID) -> None:
    arquivo = planilha(("001", 10, "Corretora A"), ("1", 2, "Corretora A"))
    dados = conferir(gestor, arquivo)
    assert [x["codigo"] for x in dados["linhas"]] == ["001", "1"]
    assert any("zeros" in a for a in dados["avisos"])
    assert publicar(gestor, arquivo, dados).status_code == 200
    assert len(consultar(gestor)["meses"][0]["sem_corretora"]) == 2

    dono = criar_usuario(owner_engine, tenant, "dono@exemplo.test", "comercial")
    with owner_engine.begin() as conn:
        corretor = inserir_corretor(conn, tenant, dono, "100000001")
        segundo = inserir_corretor(conn, tenant, dono, "200000002")
        conn.execute(
            text("""
            INSERT INTO aliases_seguradora
                (tenant_id, seguradora, codigo, corretor_id, status_revisao)
            VALUES (:t, 'mapfre', '0001', :c, 'aprovado')
        """),
            {"t": tenant, "c": corretor},
        )
    [linha] = consultar(gestor)["meses"][0]["corretoras"]
    assert (linha["corretor_id"], linha["valor_centavos"]) == (str(corretor), 1200)
    with owner_engine.begin() as conn:
        conn.execute(
            text("""
            INSERT INTO vinculos_seguradora
                (tenant_id, corretor_id, seguradora, codigo_na_seguradora, fonte)
            VALUES (:t, :c, 'mapfre', '001', 'manual')
        """),
            {"t": tenant, "c": segundo},
        )
    [mes] = consultar(gestor)["meses"]
    assert mes["corretoras"][0]["corretor_id"] == str(segundo)
    assert [linha["codigo"] for linha in mes["sem_corretora"]] == ["1"]


@pytest.mark.parametrize("papel", ["administrativo", "comercial", "corretor"])
def test_papeis_negados(owner_engine: Engine, tenant: UUID, papel: str) -> None:
    corretor = None
    if papel == "corretor":
        dono = criar_usuario(owner_engine, tenant, "dono@exemplo.test", "comercial")
        with owner_engine.begin() as conn:
            corretor = inserir_corretor(
                conn, tenant, dono, "100000001", etapa="ativo", susep="FICT"
            )
    criar_usuario(owner_engine, tenant, "usuario@exemplo.test", papel, corretor_id=corretor)
    cliente = logar(novo_cliente(), "usuario@exemplo.test")
    assert cliente.get(BASE, params={"ano": 2026}).status_code == 403
    arquivo = planilha()
    assert previa(cliente, arquivo).status_code == 403
    assert (
        publicar(cliente, arquivo, {"mes": MES, "sha256": "a" * 64, "substitui": None}).status_code
        == 403
    )


def test_outro_tenant_nao_le_nem_substitui(gestor: TestClient, owner_engine: Engine) -> None:
    arquivo = planilha()
    assert publicar(gestor, arquivo, conferir(gestor, arquivo)).status_code == 200
    publicado = conferir(gestor, arquivo)
    tenant = criar_inquilino(owner_engine, "Outro escritório")
    criar_usuario(owner_engine, tenant, "outro@exemplo.test", "gestor")
    outro = logar(novo_cliente(), "outro@exemplo.test")
    assert consultar(outro)["meses"] == []
    assert conferir(outro, arquivo)["substitui"] is None
    assert publicar(outro, arquivo, publicado).status_code == 409
    assert contagem(owner_engine) == (1, 1)


def test_limite_e_sugestoes(gestor: TestClient) -> None:
    assert previa(gestor, b"x" * (MAX_ARQUIVO + 1)).status_code == 413
    assert (
        previa(gestor, planilha(), mes="", nome="3 - Emissão Março - 2026 - MAPFRE.xlsx").json()[
            "mes"
        ]
        == "2026-03-01"
    )
    arquivo = planilha()
    assert publicar(gestor, arquivo, conferir(gestor, arquivo)).status_code == 200
    assert conferir(gestor, planilha(mes="2026-04"), mes="")["mes"] == "2026-04-01"


def test_ligacao_prioridade_e_exclusoes(
    gestor: TestClient, owner_engine: Engine, tenant: UUID
) -> None:
    dono = criar_usuario(owner_engine, tenant, "dono@exemplo.test", "comercial")
    with owner_engine.begin() as conn:
        por_alias = inserir_corretor(conn, tenant, dono, "100000001")
        por_vinculo = inserir_corretor(conn, tenant, dono, "200000002")
        anonimizado = inserir_corretor(
            conn, tenant, dono, "300000003", anonimizado_em=datetime.now(UTC)
        )
        por_nome = inserir_corretor(conn, tenant, dono, "400000004")
        auto = inserir_corretor(conn, tenant, dono, "500000005")
        pendente = inserir_corretor(conn, tenant, dono, "600000006")
        rejeitado = inserir_corretor(conn, tenant, dono, "700000007")
        conn.execute(
            text("""
                INSERT INTO aliases_seguradora
                    (tenant_id, seguradora, codigo, corretor_id, status_revisao)
                VALUES
                    (:t, 'mapfre', '001', :por_alias, 'aprovado'),
                    (:t, 'mapfre', 'nome-corretora-c', :por_nome, 'aprovado'),
                    (:t, 'mapfre', '003', :auto, 'auto'),
                    (:t, 'mapfre', '004', :pendente, 'pendente'),
                    (:t, 'mapfre', '005', :rejeitado, 'rejeitado')
            """),
            {
                "t": tenant,
                "por_alias": por_alias,
                "por_nome": por_nome,
                "auto": auto,
                "pendente": pendente,
                "rejeitado": rejeitado,
            },
        )
        conn.execute(
            text("""
                INSERT INTO vinculos_seguradora
                    (tenant_id, corretor_id, seguradora, codigo_na_seguradora, fonte)
                VALUES
                    (:t, :por_vinculo, 'mapfre', '001', 'manual'),
                    (:t, :anonimizado, 'mapfre', '002', 'manual')
            """),
            {"t": tenant, "por_vinculo": por_vinculo, "anonimizado": anonimizado},
        )

    arquivo = planilha(
        ("001", 10, "Corretora A"),
        ("002", 20, "Corretora B"),
        ("nome-corretora-c", 30, "Corretora C"),
        ("003", 40, "Corretora D"),
        ("004", 50, "Corretora E"),
        ("005", 60, "Corretora F"),
    )
    dados = conferir(gestor, arquivo)
    por_codigo = {linha["codigo"]: linha["corretor_id"] for linha in dados["linhas"]}
    assert por_codigo == {
        "001": str(por_vinculo),
        "002": None,
        "nome-corretora-c": None,
        "003": str(auto),
        "004": None,
        "005": None,
    }
    assert publicar(gestor, arquivo, dados).status_code == 200
    [mes] = consultar(gestor)["meses"]
    assert {c["corretor_id"]: c["valor_centavos"] for c in mes["corretoras"]} == {
        str(por_vinculo): 1000,
        str(auto): 4000,
    }
    assert [linha["codigo"] for linha in mes["sem_corretora"]] == [
        "002",
        "004",
        "005",
        "nome-corretora-c",
    ]


def test_corpo_gigante_sem_content_length(gestor: TestClient) -> None:
    fronteira = "lim-ficticio"
    inicio = (f'--{fronteira}\r\nContent-Disposition: form-data; name="mes"\r\nX-Lixo: ').encode()
    fim = (
        (
            f"\r\n\r\n{MES}\r\n"
            f"--{fronteira}\r\n"
            f'Content-Disposition: form-data; name="arquivo"; filename="{NOME}"\r\n'
            "Content-Type: application/vnd.openxmlformats-officedocument.spreadsheetml.sheet\r\n"
            "\r\n"
        ).encode()
        + planilha()
        + f"\r\n--{fronteira}--\r\n".encode()
    )

    def pedacos() -> Iterator[bytes]:
        yield inicio
        bloco = b"a" * 65536
        enviado = len(inicio)
        while enviado <= MAX_CORPO:
            yield bloco
            enviado += len(bloco)
        yield fim

    r = gestor.post(
        BASE + "/previa",
        headers={"Content-Type": f"multipart/form-data; boundary={fronteira}"},
        content=pedacos(),
    )
    assert r.status_code == 413


def test_virada_de_ano(gestor: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rotas, "_hoje", lambda: date(2027, 2, 10))
    dezembro = planilha(("001", 15, "Corretora Dez"), mes="2026-12")
    dados_dez = conferir(gestor, dezembro, mes="2026-12")
    assert publicar(gestor, dezembro, dados_dez).status_code == 200

    painel_2026 = consultar(gestor, ano=2026)
    assert [m["mes"] for m in painel_2026["meses"]] == ["2026-12-01"]
    assert painel_2026["meses_faltantes"] == []

    painel_2027 = consultar(gestor, ano=2027)
    assert painel_2027["meses"] == []
    assert painel_2027["meses_faltantes"] == ["2027-01-01"]

    janeiro = planilha(("001", 25, "Corretora Jan"), mes="2027-01")
    dados_jan = previa(gestor, janeiro, mes="")
    assert dados_jan.status_code == 200, dados_jan.text
    assert dados_jan.json()["mes"] == "2027-01-01"
    assert publicar(gestor, janeiro, dados_jan.json()).status_code == 200

    assert consultar(gestor, ano=2026)["total_centavos"] == 1500
    painel_2027 = consultar(gestor, ano=2027)
    assert [m["mes"] for m in painel_2027["meses"]] == ["2027-01-01"]
    assert painel_2027["meses_faltantes"] == []
    assert painel_2027["total_centavos"] == 2500
