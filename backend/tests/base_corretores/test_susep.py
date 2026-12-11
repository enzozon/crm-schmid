"""Cruzamento com a SUSEP sem rede (httpx.MockTransport). Só CNPJs fictícios."""

import io
import json
import logging
import re
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import Engine, text

from app.base_corretores import susep
from app.base_corretores.importador import importar
from app.base_corretores.planilha import ler_planilha
from app.base_corretores.susep import (
    RegistroSusep,
    consultar_susep,
    corrigir_susep_uuid,
    cruzar_susep,
)
from app.logs import configurar_logs
from tests.base_corretores.test_importador_db import CARGA, FIXTURE
from tests.fixtures.base_corretores.gerar_planilha import ALFA, BETA, CPF, GAMA

CNPJ = "11222333000181"


UUID_FICTICIO = "00000000-0000-4000-8000-000000000001"


def resposta(cnpj: str, situacao: str = "Ativo", numero: object = "123456") -> dict[str, Any]:
    # como a API: corretorId é UUID interno; o número da SUSEP vem em "protocolo"
    reg = {
        "corretorId": UUID_FICTICIO, "cpfCnpj": cnpj, "protocolo": numero, "nome": "ALFA LTDA",
        "recadastrado": True, "situacao": situacao, "produtos": "Vida",
    }  # fmt: skip
    return {"retorno": {"totalRegistros": 1, "registros": [reg]}}


VAZIA = {"retorno": {"totalRegistros": 0, "registros": []}}


def cliente(handler: Any) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def sem_rede(request: httpx.Request) -> httpx.Response:
    raise AssertionError("não deveria chamar a rede")


def test_encontrada_normaliza_e_grava_cache(tmp_path: Path) -> None:
    pedidos: list[httpx.URL] = []

    def handler(req: httpx.Request) -> httpx.Response:
        pedidos.append(req.url)
        return httpx.Response(200, json=resposta(CNPJ, "Ativo"))

    r = consultar_susep(CNPJ, tmp_path, cliente(handler), lambda s: None)
    assert r == RegistroSusep("123456", CNPJ, "ALFA LTDA", "ATIVO", True, "Vida")
    assert pedidos[0].params["cpfCnpj"] == CNPJ and pedidos[0].params["page"] == "1"
    assert (tmp_path / f"{CNPJ}.json").exists() and not list(tmp_path.glob("*.tmp"))
    assert consultar_susep(CNPJ, tmp_path, cliente(sem_rede), lambda s: None) == r


def test_numero_vem_do_protocolo_nunca_do_corretor_id(tmp_path: Path) -> None:
    c = cliente(lambda req: httpx.Response(200, json=resposta(CNPJ, "Ativo", "900000001")))
    r = consultar_susep(CNPJ, tmp_path, c, lambda s: None)
    assert isinstance(r, RegistroSusep) and r.numero == "900000001"
    assert UUID_FICTICIO not in r


@pytest.mark.parametrize("protocolo", [None, "", "abc", "9000-0001", True, "１２３", "1" * 19])
def test_protocolo_ausente_ou_nao_numerico_vira_none(tmp_path: Path, protocolo: object) -> None:
    c = cliente(lambda req: httpx.Response(200, json=resposta(CNPJ, "Ativo", protocolo)))
    r = consultar_susep(CNPJ, tmp_path, c, lambda s: None)
    assert isinstance(r, RegistroSusep) and r.numero is None and r.situacao == "ATIVO"


def test_protocolo_de_18_digitos_ainda_vale(tmp_path: Path) -> None:
    c = cliente(lambda req: httpx.Response(200, json=resposta(CNPJ, "Ativo", "9" * 18)))
    r = consultar_susep(CNPJ, tmp_path, c, lambda s: None)
    assert isinstance(r, RegistroSusep) and r.numero == "9" * 18


def test_cache_com_numero_nulo_e_hit(tmp_path: Path) -> None:
    sem = resposta(CNPJ, "Ativo", None) | {"numero": None}  # SUSEP sem protocolo: vale
    (tmp_path / f"{CNPJ}.json").write_text(json.dumps(sem))
    r = consultar_susep(CNPJ, tmp_path, cliente(sem_rede), lambda s: None)
    assert isinstance(r, RegistroSusep) and r.numero is None


def test_cache_sem_chave_numero_conta_como_miss(tmp_path: Path) -> None:
    # formato antigo: resposta bruta sem a chave "numero", mesmo com protocolo
    (tmp_path / f"{CNPJ}.json").write_text(json.dumps(resposta(CNPJ, "Ativo", "900000009")))
    c = cliente(lambda req: httpx.Response(200, json=resposta(CNPJ, "Ativo", "900000001")))
    r = consultar_susep(CNPJ, tmp_path, c, lambda s: None)
    assert isinstance(r, RegistroSusep) and r.numero == "900000001"
    assert consultar_susep(CNPJ, tmp_path, cliente(sem_rede), lambda s: None) == r


def test_zero_registros_nao_encontrada(tmp_path: Path) -> None:
    c = cliente(lambda req: httpx.Response(200, json=VAZIA))
    assert consultar_susep(CNPJ, tmp_path, c, lambda s: None) is None
    assert (tmp_path / f"{CNPJ}.json").exists()


def test_filtro_ignorado_171k_linhas_e_falha(tmp_path: Path) -> None:
    grande = {
        "retorno": {
            "totalRegistros": 171000,
            "registros": [resposta(CNPJ)["retorno"]["registros"][0]] * 25,
        }
    }
    c = cliente(lambda req: httpx.Response(200, json=grande))
    assert consultar_susep(CNPJ, tmp_path, c, lambda s: None) == "falha"
    assert not list(tmp_path.iterdir())


def test_cnpj_devolvido_diferente_e_falha(tmp_path: Path) -> None:
    c = cliente(lambda req: httpx.Response(200, json=resposta("99888777000166")))
    assert consultar_susep(CNPJ, tmp_path, c, lambda s: None) == "falha"
    assert not list(tmp_path.iterdir())


def test_5xx_retenta_com_esperas_e_nao_cacheia(tmp_path: Path) -> None:
    esperas: list[float] = []
    chamadas: list[int] = []

    def handler(req: httpx.Request) -> httpx.Response:
        chamadas.append(1)
        return httpx.Response(503)

    assert consultar_susep(CNPJ, tmp_path, cliente(handler), esperas.append) == "falha"
    assert len(chamadas) == 3 and 1 in esperas and 2 in esperas and 4 in esperas
    assert not list(tmp_path.iterdir())


def test_404_nao_retenta(tmp_path: Path) -> None:
    chamadas: list[int] = []

    def handler(req: httpx.Request) -> httpx.Response:
        chamadas.append(1)
        return httpx.Response(404)

    assert consultar_susep(CNPJ, tmp_path, cliente(handler), lambda s: None) == "falha"
    assert len(chamadas) == 1


def test_cache_nao_objeto_e_ignorado_e_renovar(tmp_path: Path) -> None:
    (tmp_path / f"{CNPJ}.json").write_text("[1, 2]")
    c = cliente(lambda req: httpx.Response(200, json=resposta(CNPJ, "Cancelado")))
    r = consultar_susep(CNPJ, tmp_path, c, lambda s: None)
    assert isinstance(r, RegistroSusep) and r.situacao == "CANCELADO"
    r2 = consultar_susep(
        CNPJ, tmp_path, cliente(lambda req: httpx.Response(200, json=resposta(CNPJ, "Ativa"))),
        lambda s: None, renovar=True,
    )  # fmt: skip
    assert isinstance(r2, RegistroSusep) and r2.situacao == "ATIVA"


def test_pausa_entre_consultas_reais(tmp_path: Path) -> None:
    esperas: list[float] = []
    c = cliente(lambda req: httpx.Response(200, json=VAZIA))
    consultar_susep(CNPJ, tmp_path, c, esperas.append)
    consultar_susep("22333444000181", tmp_path, c, esperas.append)
    assert any(e > 0 for e in esperas)


# --- banco ---


def consulta(owner_engine: Engine, sql: str, **p: Any) -> list[Any]:
    with owner_engine.begin() as conn:
        return list(conn.execute(text(sql), p).all())


def rodar(
    owner_engine: Engine, tenant: uuid.UUID, tmp: Path, respostas: dict[str, dict[str, Any]]
) -> Any:
    def handler(req: httpx.Request) -> httpx.Response:
        doc = req.url.params["cpfCnpj"]
        return httpx.Response(200, json=respostas.get(doc, VAZIA))

    lidas, contatos = ler_planilha(FIXTURE)
    with owner_engine.begin() as conn:
        importar(conn, tenant, lidas, contatos, CARGA)
    return cruzar_susep(owner_engine, tenant, tmp, cliente(handler), lambda s: None)


def motivos(owner_engine: Engine, doc: str) -> list[str]:
    return sorted(
        i.payload["motivo"]
        for i in consulta(
            owner_engine,
            "SELECT f.payload FROM fila_revisao f JOIN corretores c ON c.id = f.corretor_id"
            " WHERE f.tipo = 'divergencia_susep' AND c.documento = :d",
            d=doc,
        )
    )


def test_cruza_regular_divergente_e_nao_encontrada(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    contagem = rodar(
        owner_engine, tenant, tmp_path,
        {
            ALFA: resposta(ALFA, "Ativo", "123456"),
            BETA: resposta(BETA, "Cancelado", "777"),
        },
    )  # fmt: skip
    assert contagem["regular"] == 1 and contagem["divergente"] == 1
    assert contagem["nao_encontrada"] >= 1 and contagem["nao_consultado"] == 0
    alfa = consulta(owner_engine, "SELECT * FROM corretores WHERE documento = :d", d=ALFA)[0]
    assert alfa.susep_situacao == "ATIVO" and alfa.susep_consultada_em is not None
    assert alfa.susep == "123456" and alfa.etapa == "ativo"
    assert motivos(owner_engine, ALFA) == []
    assert motivos(owner_engine, BETA) == ["situacao"]
    assert motivos(owner_engine, GAMA) == ["nao_encontrada"]


def test_numero_diferente_gera_divergencia(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    contagem = rodar(owner_engine, tenant, tmp_path, {ALFA: resposta(ALFA, "Ativo", "999")})
    assert contagem["divergente"] == 1
    assert motivos(owner_engine, ALFA) == ["numero"]
    item = consulta(
        owner_engine, "SELECT payload FROM fila_revisao WHERE payload->>'motivo' = 'numero'"
    )[0]
    assert item.payload["oficial"] == "999" and item.payload["planilha"] == "123456"
    alfa = consulta(owner_engine, "SELECT susep FROM corretores WHERE documento = :d", d=ALFA)[0]
    assert alfa.susep == "123456"


def test_pf_e_consultada_pelo_cpf(owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path) -> None:
    contagem = rodar(owner_engine, tenant, tmp_path, {CPF: resposta(CPF, "Ativo", "555")})
    pf = consulta(owner_engine, "SELECT * FROM corretores WHERE documento = :d", d=CPF)[0]
    assert pf.susep_situacao == "ATIVO" and pf.susep_consultada_em is not None
    assert contagem["reconsulta_mudou"] == 0


def test_segunda_consulta_vence_e_conta(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    vistos: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        doc = req.url.params["cpfCnpj"]
        if doc != ALFA:
            return httpx.Response(200, json=VAZIA)
        vistos.append(doc)
        corpo = VAZIA if len(vistos) == 1 else resposta(ALFA, "Ativo", "123456")
        return httpx.Response(200, json=corpo)

    lidas, contatos = ler_planilha(FIXTURE)
    with owner_engine.begin() as conn:
        importar(conn, tenant, lidas, contatos, CARGA)
    contagem = cruzar_susep(owner_engine, tenant, tmp_path, cliente(handler), lambda s: None)
    assert contagem["reconsulta_mudou"] == 1 and len(vistos) == 2
    alfa = consulta(
        owner_engine, "SELECT susep_situacao FROM corretores WHERE documento = :d", d=ALFA
    )
    assert alfa[0].susep_situacao == "ATIVO" and motivos(owner_engine, ALFA) == []


def test_segunda_consulta_falha_mantem_primeira(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    n = {"alfa": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.params["cpfCnpj"] != ALFA:
            return httpx.Response(200, json=VAZIA)
        n["alfa"] += 1
        if n["alfa"] == 1:
            return httpx.Response(200, json=resposta(ALFA, "Cancelado", "123456"))
        return httpx.Response(404)

    lidas, contatos = ler_planilha(FIXTURE)
    with owner_engine.begin() as conn:
        importar(conn, tenant, lidas, contatos, CARGA)
    contagem = cruzar_susep(owner_engine, tenant, tmp_path, cliente(handler), lambda s: None)
    assert contagem["reconsulta_falhou"] == 1 and contagem["reconsulta_mudou"] == 0
    assert motivos(owner_engine, ALFA) == ["situacao"]
    alfa = consulta(
        owner_engine, "SELECT susep_situacao FROM corretores WHERE documento = :d", d=ALFA
    )
    assert alfa[0].susep_situacao == "CANCELADO"


def test_documento_fora_de_payload_e_log(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    configurar_logs("production", stream=io.StringIO())  # como o CLI (executar)
    with caplog.at_level(logging.INFO):
        rodar(owner_engine, tenant, tmp_path, {BETA: resposta(BETA, "Cancelado", "777")})
    payloads = [
        json.dumps(i.payload)
        for i in consulta(
            owner_engine, "SELECT payload FROM fila_revisao WHERE tipo = 'divergencia_susep'"
        )
    ]
    assert payloads and not any(re.search(r"\d{11}", p) for p in payloads)
    assert not any(re.search(r"\d{11}", r.getMessage()) for r in caplog.records)


def _rodar_alfa(
    owner_engine: Engine, tenant: uuid.UUID, tmp: Path, sequencia: Sequence[dict[str, Any] | None]
) -> Any:
    """ALFA responde `sequencia` em ordem (None = 404); os demais, VAZIA."""
    fila = list(sequencia)

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.params["cpfCnpj"] != ALFA:
            return httpx.Response(200, json=VAZIA)
        corpo = fila.pop(0)
        return httpx.Response(404) if corpo is None else httpx.Response(200, json=corpo)

    lidas, contatos = ler_planilha(FIXTURE)
    with owner_engine.begin() as conn:
        importar(conn, tenant, lidas, contatos, CARGA)
    return cruzar_susep(owner_engine, tenant, tmp, cliente(handler), lambda s: None)


def test_nao_encontrada_duas_vezes_nao_conta_mudanca(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    contagem = _rodar_alfa(owner_engine, tenant, tmp_path, [VAZIA, VAZIA])
    assert contagem["reconsulta_mudou"] == 0 and contagem["reconsulta_falhou"] == 0
    assert motivos(owner_engine, ALFA) == ["nao_encontrada"]


def test_suspenso_vira_ativo_na_segunda(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    seq = [resposta(ALFA, "Suspenso", "123456"), resposta(ALFA, "Ativo", "123456")]
    contagem = _rodar_alfa(owner_engine, tenant, tmp_path, seq)
    assert contagem["reconsulta_mudou"] == 1 and motivos(owner_engine, ALFA) == []


def test_falha_na_segunda_apos_cache_preserva_cache(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    cancelado = resposta(ALFA, "Cancelado", "123456") | {"numero": "123456"}
    (tmp_path / f"{ALFA}.json").write_text(json.dumps(cancelado))
    contagem = _rodar_alfa(owner_engine, tenant, tmp_path, [None])
    assert contagem["reconsulta_falhou"] == 1 and motivos(owner_engine, ALFA) == ["situacao"]
    assert "Cancelado" in (tmp_path / f"{ALFA}.json").read_text()


def test_cpfcnpj_inteiro_e_documento_de_tamanho_estranho(tmp_path: Path) -> None:
    cpf = "01234567890"
    reg = resposta(cpf)
    reg["retorno"]["registros"][0]["cpfCnpj"] = int(cpf)
    c = cliente(lambda req: httpx.Response(200, json=reg))
    assert isinstance(consultar_susep(cpf, tmp_path, c, lambda s: None), RegistroSusep)
    assert consultar_susep("123", tmp_path, c, lambda s: None) == "falha"


@pytest.mark.parametrize("mudanca", ["anonimizado", "documento_trocado"])
def test_mudou_durante_consulta_nao_grava_nem_cria_revisao(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path, mudanca: str
) -> None:
    sqls = {
        "anonimizado": "UPDATE corretores SET anonimizado_em = now(), documento = NULL"
        " WHERE documento = :d",
        "documento_trocado": "UPDATE corretores SET documento = '11222333000181'"
        " WHERE documento = :d",
    }

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.params["cpfCnpj"] != ALFA:
            return httpx.Response(200, json=VAZIA)
        with owner_engine.begin() as conn:  # a mudança acontece entre a consulta e a gravação
            conn.execute(text(sqls[mudanca]), {"d": ALFA})
        return httpx.Response(200, json=resposta(ALFA, "Cancelado", "999"))

    lidas, contatos = ler_planilha(FIXTURE)
    with owner_engine.begin() as conn:
        importar(conn, tenant, lidas, contatos, CARGA)
    contagem = cruzar_susep(owner_engine, tenant, tmp_path, cliente(handler), lambda s: None)
    assert contagem["mudou_durante_consulta"] == 1 and contagem["divergente"] == 0
    assert not consulta(owner_engine, "SELECT 1 FROM corretores WHERE susep_situacao = 'CANCELADO'")
    assert not consulta(
        owner_engine,
        "SELECT 1 FROM fila_revisao WHERE tipo = 'divergencia_susep'"
        " AND payload->>'motivo' = 'situacao'",
    )


def test_cpf_mascarado_da_susep(tmp_path: Path) -> None:
    cpf = "01234567890"

    def com(mascara: str) -> httpx.Client:
        reg = resposta(cpf)
        reg["retorno"]["registros"][0]["cpfCnpj"] = mascara
        return cliente(lambda req: httpx.Response(200, json=reg))

    def consultar(mascara: str, pasta: str) -> Any:
        d = tmp_path / pasta
        d.mkdir()
        return consultar_susep(cpf, d, com(mascara), lambda s: None)

    assert isinstance(consultar("***345678**", "ok"), RegistroSusep)
    assert consultar("***999999**", "outro") == "falha"
    assert consultar("**345678**", "forma1") == "falha"
    assert consultar("***345678*", "forma2") == "falha"
    assert consultar("***34567890", "forma3") == "falha"


def _ativo_sem_numero(owner_engine: Engine, doc: str) -> None:
    # ativo sem número só é aceito com SUSEP ativa no cadastro oficial (Q31)
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE corretores SET susep = NULL, etapa = 'ativo', susep_situacao = 'ATIVO'"
                " WHERE documento = :d"
            ),
            {"d": doc},
        )


def _rodar_depois(owner_engine: Engine, tenant: uuid.UUID, tmp: Path, resp: dict[str, Any]) -> Any:
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=resp.get(req.url.params["cpfCnpj"], VAZIA))

    return cruzar_susep(owner_engine, tenant, tmp, cliente(handler), lambda s: None)


def test_ativo_sem_numero_e_suspenso_volta_a_prospecto(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    lidas, contatos = ler_planilha(FIXTURE)
    with owner_engine.begin() as conn:
        importar(conn, tenant, lidas, contatos, CARGA)
    _ativo_sem_numero(owner_engine, ALFA)
    contagem = _rodar_depois(
        owner_engine, tenant, tmp_path, {ALFA: resposta(ALFA, "Suspenso", "123456")}
    )
    assert contagem["rebaixado_prospecto"] == 1 and contagem["falha_gravacao"] == 0
    alfa = consulta(
        owner_engine, "SELECT etapa::text AS e FROM corretores WHERE documento = :d", d=ALFA
    )
    assert alfa[0].e == "prospecto" and motivos(owner_engine, ALFA) == ["situacao"]


def test_ativo_com_numero_e_suspenso_continua_ativo(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    contagem = rodar(owner_engine, tenant, tmp_path, {ALFA: resposta(ALFA, "Suspenso", "123456")})
    assert contagem["rebaixado_prospecto"] == 0
    alfa = consulta(
        owner_engine, "SELECT etapa::text AS e FROM corretores WHERE documento = :d", d=ALFA
    )
    assert alfa[0].e == "ativo" and motivos(owner_engine, ALFA) == ["situacao"]


def test_falha_de_gravacao_nao_aborta_a_rodada(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "ALTER TABLE corretores ADD CONSTRAINT teste_sem_cancelado"
                " CHECK (susep_situacao IS DISTINCT FROM 'CANCELADO')"
            )
        )
    try:
        contagem = rodar(
            owner_engine, tenant, tmp_path,
            {ALFA: resposta(ALFA, "Ativo", "123456"), BETA: resposta(BETA, "Cancelado", "777")},
        )  # fmt: skip
    finally:
        with owner_engine.begin() as conn:
            conn.execute(text("ALTER TABLE corretores DROP CONSTRAINT teste_sem_cancelado"))
    assert contagem["falha_gravacao"] == 1 and contagem["regular"] == 1
    assert motivos(owner_engine, BETA) == [] and motivos(owner_engine, GAMA) == ["nao_encontrada"]


def test_zero_a_esquerda_nao_e_divergencia_de_numero(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    rodar(owner_engine, tenant, tmp_path, {ALFA: resposta(ALFA, "Ativo", "000123456")})
    assert motivos(owner_engine, ALFA) == []


def test_corrigir_susep_uuid_ensaio_aplica_e_e_idempotente(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    uuids = {d: str(uuid.uuid4()) for d in (ALFA, BETA, GAMA)}
    lidas, contatos = ler_planilha(FIXTURE)
    with owner_engine.begin() as conn:
        importar(conn, tenant, lidas, contatos, CARGA)
        for doc, u in uuids.items():
            conn.execute(
                text("UPDATE corretores SET susep = :u WHERE documento = :d"), {"u": u, "d": doc}
            )
        # BETA sai da etapa ativo (NULL passa); GAMA ativo sem situação ativa: CHECK recusa NULL
        conn.execute(text("UPDATE corretores SET etapa = 'prospecto' WHERE documento = :d"),
                     {"d": BETA})  # fmt: skip
        conn.execute(text("UPDATE corretores SET etapa = 'ativo', susep_situacao = NULL"
                          " WHERE documento = :d"), {"d": GAMA})  # fmt: skip
        conn.execute(
            text(
                "INSERT INTO pedidos_cadastro (tenant_id, protocolo, cnpj, razao_social, origem,"
                " susep) VALUES (:t, '00000000A1', :c, 'Fictícia', 'importado', :u),"
                " (:t, '00000000A2', :c, 'Fictícia', 'importado', '900000002')"
            ),
            {"t": tenant, "c": ALFA, "u": uuids[ALFA].upper()},
        )
    chamadas: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        chamadas.append(req.url.params["cpfCnpj"])
        corpo = resposta(ALFA, "Ativo", "900000001") if chamadas[-1] == ALFA else VAZIA
        return httpx.Response(200, json=corpo)

    def rodada(aplicar: bool) -> dict[str, int]:
        c = corrigir_susep_uuid(owner_engine, tenant, tmp_path, cliente(handler), aplicar,
                                lambda s: None)  # fmt: skip
        return {k: v for k, v in c.items() if v}

    def suseps() -> list[Any]:
        pedidos = consulta(owner_engine, "SELECT susep FROM pedidos_cadastro ORDER BY protocolo")
        return pedidos + consulta(
            owner_engine,
            "SELECT susep FROM corretores WHERE documento IN (:a, :b, :g) ORDER BY documento",
            a=ALFA, b=BETA, g=GAMA,
        )  # fmt: skip

    antes = suseps()
    esperado = {
        "pedidos_uuid": 1, "pedidos_numero": 1,
        "corretores_uuid": 3, "corretores_numero": 1, "corretores_nulo": 2,
    }  # fmt: skip
    assert rodada(False) == esperado
    assert suseps() == antes  # ensaio não grava
    esperado |= {"corretores_nulo": 1, "corretores_falha_gravacao": 1}
    assert rodada(True) == esperado
    por_doc = dict(
        consulta(
            owner_engine,
            "SELECT documento, susep FROM corretores WHERE documento IN (:a, :b, :g)",
            a=ALFA, b=BETA, g=GAMA,
        )
    )  # fmt: skip
    assert por_doc == {ALFA: "900000001", BETA: None, GAMA: uuids[GAMA]}
    pedidos = consulta(owner_engine, "SELECT susep FROM pedidos_cadastro ORDER BY protocolo")
    assert [p.susep for p in pedidos] == ["900000001", "900000002"]
    n = len(chamadas)
    assert rodada(True) == {"corretores_uuid": 1, "corretores_falha_gravacao": 1}
    assert len(chamadas) == n  # tudo do cache


def test_corrigir_susep_uuid_falha_de_consulta_nao_grava(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    u = str(uuid.uuid4())
    lidas, contatos = ler_planilha(FIXTURE)
    with owner_engine.begin() as conn:
        importar(conn, tenant, lidas, contatos, CARGA)
        conn.execute(
            text("UPDATE corretores SET susep = :u WHERE documento = :d"), {"u": u, "d": ALFA}
        )
    c = corrigir_susep_uuid(
        owner_engine, tenant, tmp_path, cliente(lambda r: httpx.Response(404)), True, lambda s: None
    )
    assert c["corretores_falha_consulta"] == 1
    assert (
        consulta(owner_engine, "SELECT susep FROM corretores WHERE documento = :d", d=ALFA)[0].susep
        == u
    )


def test_corrigir_susep_uuid_normaliza_documento_e_pula_invalido(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    u1, u2 = str(uuid.uuid4()), str(uuid.uuid4())
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO pedidos_cadastro (tenant_id, protocolo, cnpj, razao_social, origem,"
                " susep) VALUES (:t, '00000000B1', :c, 'Fictícia', 'importado', :u1),"
                " (:t, '00000000B2', :c, 'Fictícia', 'importado', :u2)"
            ),
            {"t": tenant, "c": ALFA, "u1": u1, "u2": u2},
        )
    # o banco só aceita documento válido: a seleção devolve um formatado e um inválido
    formatado = f"{ALFA[:2]}.{ALFA[2:5]}.{ALFA[5:8]}/{ALFA[8:12]}-{ALFA[12:]}"
    monkeypatch.setitem(
        susep._COM_UUID,
        "pedidos",
        "SELECT id, CASE protocolo WHEN '00000000B1' THEN :f ELSE '12.3' END AS documento,"
        " susep FROM pedidos_cadastro WHERE tenant_id = :t AND susep ~ :re ORDER BY id"
        .replace(":f", f"'{formatado}'"),
    )  # fmt: skip
    chamadas: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        chamadas.append(req.url.params["cpfCnpj"])
        return httpx.Response(200, json=resposta(ALFA, "Ativo", "900000001"))

    c = corrigir_susep_uuid(owner_engine, tenant, tmp_path, cliente(handler), True, lambda s: None)
    assert (c["pedidos_numero"], c["pedidos_falha_consulta"]) == (1, 1)
    assert chamadas == [ALFA]
    pedidos = consulta(owner_engine, "SELECT susep FROM pedidos_cadastro ORDER BY protocolo")
    assert [p.susep for p in pedidos] == ["900000001", u2]
