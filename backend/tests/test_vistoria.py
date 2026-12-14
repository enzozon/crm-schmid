"""Vistoria da Youse com respostas simuladas e pedidos fictícios."""

import asyncio
import json
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from datetime import date
from types import SimpleNamespace
from typing import Any, Literal, cast
from uuid import UUID

import pytest
from playwright.async_api import Page, Response
from sqlalchemy import Engine, text

from app.base_corretores.importador import _Carga
from app.cadastros import vistoria
from app.cli import main
from tests.conftest import criar_inquilino
from tests.test_cadastro_db import _alembic, cnpj_ficticio

_CNPJS = tuple(cnpj_ficticio(f"111222{i:02d}0001") for i in range(8))


class Resposta:
    ok = True
    status = 200
    url = vistoria._GRAPHQL

    def __init__(self, operacao: str, *, numero: int = 0, **dados: Any):
        self.request = SimpleNamespace(
            method="POST",
            post_data_json={"operationName": operacao, "variables": {"number": numero}},
        )
        self.dados = dados

    async def json(self) -> dict[str, object]:
        return {"data": self.dados}


class Pagina:
    def __init__(self, *respostas: Resposta, login: bool = True):
        self.respostas = iter(respostas)
        self.login = login
        self.url = "about:blank"
        self.visitas: list[str] = []
        self.campos: list[str] = []

    async def goto(self, url: str, **opcoes: object) -> None:
        assert opcoes["wait_until"] == "domcontentloaded"
        self.url = url if self.login else vistoria._PORTAL + "/login"
        self.visitas.append(url)

    @asynccontextmanager
    async def expect_response(
        self, filtro: Callable[[Response], bool], *, timeout: int
    ) -> AsyncIterator[SimpleNamespace]:
        assert timeout > 0

        async def aguardar() -> Resposta:
            resposta = next(self.respostas)
            assert filtro(cast(Response, resposta))
            return resposta

        tarefa = asyncio.create_task(aguardar()) if self.login else None
        yield SimpleNamespace(value=tarefa)

    def locator(self, seletor: str) -> "Pagina":
        assert seletor == "input[name=documentNumber]"
        return self

    async def fill(self, valor: str, *, timeout: int) -> None:
        assert timeout > 0
        self.campos.append(valor)


def test_vistoria_adaptador_paginas_e_consulta() -> None:
    def lista(cnpj: str, numero: int) -> Resposta:
        return Resposta(
            "queryBrokers",
            numero=numero,
            adminBrokers={
                "pageInfo": {"totalPages": 2, "totalCount": 2},
                "nodes": [{"documentNumber": cnpj, "regulatoryCode": "F1", "name": "Fictícia"}],
            },
        )

    def consulta(**dados: object) -> Resposta:
        return Resposta("queryCnpjValidator", partnerDocumentAvailability=dados)

    primeiro = _CNPJS[0]
    formatado = f"{primeiro[:2]}.{primeiro[2:5]}.{primeiro[5:8]}/{primeiro[8:12]}-{primeiro[12:]}"
    pagina = Pagina(
        lista(formatado, 0),
        lista(_CNPJS[1], 1),
        consulta(available=False, reason="document_already_registered"),
        consulta(available=True),
        consulta(available=False, reason="document_not_found_or_invalid"),
        consulta(available=False, reason="desconhecido"),
    )
    with asyncio.Runner() as runner:
        adaptador = vistoria.Youse(cast(Page, pagina), runner)
        assert adaptador.nossas() == set(_CNPJS[:2])
        assert adaptador.consultar(primeiro) == "ja_existe"
        assert adaptador.consultar(primeiro) == "livre"
        with pytest.raises(vistoria.FalhaVistoria, match="cnpj_invalido_susep"):
            adaptador.consultar(primeiro)
        with pytest.raises(vistoria.FalhaVistoria, match="resposta_inesperada"):
            adaptador.consultar(primeiro)
    assert [url.rsplit("/", 1)[1] for url in pagina.visitas] == [
        "corretoras?page=1",
        "corretoras?page=2",
        *["cadastro"] * 4,
    ]
    assert pagina.campos == [primeiro] * 4


@pytest.mark.parametrize("operacao", ["nossas", "consultar"])
def test_vistoria_adaptador_sem_login(operacao: str) -> None:
    with asyncio.Runner() as runner:
        adaptador = vistoria.Youse(cast(Page, Pagina(login=False)), runner)
        with pytest.raises(vistoria.FalhaVistoria, match="navegador_sem_login"):
            if operacao == "nossas":
                adaptador.nossas()
            else:
                adaptador.consultar(_CNPJS[0])


class AdaptadorFalso:
    registros = {
        _CNPJS[0]: vistoria.CorretoraPortal("F10", "Corretora Fictícia"),
        _CNPJS[5]: vistoria.CorretoraPortal("F15", "Fictícia sem pedido"),
    }

    def __init__(self) -> None:
        self.expirar = False

    def nossas(self) -> set[str]:
        return set(self.registros)

    def consultar(self, cnpj: str) -> Literal["ja_existe", "livre"]:
        if self.expirar and cnpj == _CNPJS[1]:
            raise vistoria.FalhaVistoria("navegador_sem_login")
        if cnpj == _CNPJS[3]:
            raise vistoria.FalhaVistoria("timeout")
        return "ja_existe" if cnpj == _CNPJS[1] else "livre"


def _pedido(
    owner: Engine, tenant: UUID, indice: int, status: str, seguradora: str = "youse"
) -> UUID:
    params = {"t": tenant, "cnpj": _CNPJS[indice], "protocolo": f"{indice:010X}"}
    with owner.begin() as conn:
        pedido = conn.scalar(
            text("""
                INSERT INTO pedidos_cadastro (tenant_id, protocolo, cnpj, razao_social, origem)
                VALUES (:t, :protocolo, :cnpj, 'Corretora Fictícia', :origem) RETURNING id
            """),
            {**params, "origem": "importado" if indice % 2 else "portal"},
        )
        par: UUID = conn.execute(
            text("""
                INSERT INTO pedido_seguradoras (tenant_id, pedido_id, seguradora, cnpj, status)
                VALUES (:t, :pedido, :seg, :cnpj, CAST(:status AS status_pedido_seguradora))
                RETURNING id
            """),
            {**params, "pedido": pedido, "seg": seguradora, "status": status},
        ).scalar_one()
        return par


def test_vistoria_lote_cli(
    owner_engine: Engine,
    app_engine: Engine,
    tenant: UUID,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    estados = ["solicitado", "em_analise", "pendente", "pronto_para_envio", "enviado"]
    pares = [_pedido(owner_engine, tenant, i, estado) for i, estado in enumerate(estados)]
    outro = criar_inquilino(owner_engine, "Inquilino fictício")
    par_outro = _pedido(owner_engine, outro, 1, "solicitado")
    par_outra_seg = _pedido(owner_engine, tenant, 6, "solicitado", "bradesco")
    with owner_engine.begin() as conn:
        carga = _Carga(conn, tenant, date.today())
        carga.sql(
            "INSERT INTO corretores (tenant_id, tipo, documento, nome, responsavel_id)"
            " VALUES (:t, 'pj', :cnpj, 'Fictícia sem pedido', :resp)",
            cnpj=_CNPJS[5],
            resp=carga.a_distribuir,
        )
    adaptador = AdaptadorFalso()

    @contextmanager
    def cliente() -> Iterator[AdaptadorFalso]:
        yield adaptador

    monkeypatch.setattr(vistoria, "cliente_youse", cliente)
    args = ["vistoria", "youse", "--tenant", str(tenant), "--pausa", "0"]

    def sem_gravacao() -> None:
        with owner_engine.connect() as conn:
            for tabela in ("vinculos_seguradora", "pedido_historico", "auditoria_cadastro"):
                assert conn.scalar(text(f"SELECT count(*) FROM {tabela}")) == 0
            assert (
                conn.scalar(
                    text(
                        "SELECT count(*) FROM pedido_seguradoras "
                        "WHERE status IN ('concluido', 'recusado')"
                    )
                )
                == 0
            )

    assert main([*args, "--dry-run", "--limite", "1"]) == 0
    assert json.loads(capsys.readouterr().out)["consultados"] == 1
    sem_gravacao()
    adaptador.expirar = True
    assert main(args) == 2
    assert capsys.readouterr().err.strip() == "navegador_sem_login"
    sem_gravacao()
    adaptador.expirar = False

    assert main(args) == 1  # timeout em um par, os outros foram vistoriados
    captura = capsys.readouterr()
    assert not captura.err
    assert json.loads(captura.out) == {
        "nossas_no_portal": 2,
        "consultados": 4,
        "concluido": 1,
        "outra_assessoria": 1,
        "sem_cadastro": 1,
        "divergente": 1,
        "falha": {"timeout": 1},
    }
    assert main(args) == 1
    assert json.loads(capsys.readouterr().out)["consultados"] == 2

    with owner_engine.connect() as conn:
        status = {
            id_: (estado, motivo)
            for id_, estado, motivo in conn.execute(
                text("SELECT id, status::text, motivo_recusa FROM pedido_seguradoras")
            )
        }
        assert [status[par] for par in pares] == [
            ("concluido", None),
            ("recusado", "outra_assessoria"),
            *((estado, None) for estado in estados[2:]),
        ]
        assert status[par_outro] == status[par_outra_seg] == ("solicitado", None)
        assert set(conn.execute(text("SELECT par_id, observacao FROM pedido_historico"))) == {
            (pares[0], "vistoria:youse:concluido"),
            (pares[1], "vistoria:youse:outra_assessoria"),
        }
        assert set(conn.execute(text("SELECT par_id, acao FROM auditoria_cadastro"))) == {
            (pares[0], "vistoria"),
            (pares[1], "vistoria"),
            (pares[0], "promover_carteira"),
        }
        assert set(
            conn.execute(
                text("""
            SELECT status_verificado, codigo_na_seguradora, fonte, verificado_em IS NOT NULL
              FROM vinculos_seguradora
        """)
            )
        ) == {
            ("cadastrado", "F10", "portal", True),
            ("outra_assessoria", None, "portal", True),
            ("cadastrado", "F15", "portal", True),
        }
    desce = _alembic("downgrade", "0056")
    assert desce.returncode != 0
    assert "23514" in desce.stderr
    with owner_engine.connect() as conn:
        assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "0057"
    with app_engine.connect() as conn:
        assert (
            conn.scalar(
                text("""
            SELECT has_function_privilege(
                current_user, 'cadastro_fechar_vistoria(uuid, uuid, text, text)', 'EXECUTE'
            )
        """)
            )
            is False
        )
    with pytest.raises(vistoria.FalhaVistoria, match="papel_invalido"):
        vistoria.vistoriar(app_engine, adaptador, tenant, pausa=0)
