"""Vistoria da Youse com respostas simuladas e pedidos fictícios."""

import asyncio
import hashlib
import json
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import AsyncExitStack, asynccontextmanager, contextmanager
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal, cast
from uuid import UUID

import pytest
from playwright.async_api import Page, Response
from sqlalchemy import Connection, Engine, text

from app.base_corretores.importador import _Carga
from app.cadastros import listas, vistoria
from app.cli import main
from tests.conftest import criar_inquilino, criar_usuario
from tests.test_cadastro_db import MUDAR, _alembic, chamar, cnpj_ficticio
from tests.test_carteira_db import Pessoa
from tests.test_robo_excelsior import chromium as chromium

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
        self.cliques: list[str] = []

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
        if "captcha" in seletor or seletor == listas.CAMPO_SENHA:
            return self
        assert seletor in {"input[name=documentNumber]", "a:text-is('02')"}
        self.seletor = seletor
        return self

    async def count(self) -> int:
        return 0

    @property
    def first(self) -> "Pagina":
        return self

    async def click(self, *, timeout: int) -> None:
        assert timeout > 0
        assert self.seletor == "a:text-is('02')"
        assert self.url == vistoria._PORTAL + "/corretoras"
        self.cliques.append("02")
        self.url = vistoria._PORTAL + "/corretoras?page=2"

    async def fill(self, valor: str, *, timeout: int) -> None:
        assert timeout > 0
        assert self.seletor == "input[name=documentNumber]"
        self.campos.append(valor)


def test_vistoria_adaptador_paginas_e_consulta() -> None:
    def lista(cnpj: str, numero: int) -> Resposta:
        return Resposta(
            "queryBrokers",
            numero=numero,
            adminBrokers={
                "pageInfo": {"totalPages": 2, "totalCount": 2, "hasNextPage": numero == 1},
                "nodes": [
                    {"id": cnpj, "documentNumber": cnpj, "regulatoryCode": "F1", "name": "Fictícia"}
                ],
            },
        )

    def consulta(**dados: object) -> Resposta:
        return Resposta("queryCnpjValidator", partnerDocumentAvailability=dados)

    primeiro = _CNPJS[0]
    formatado = f"{primeiro[:2]}.{primeiro[2:5]}.{primeiro[5:8]}/{primeiro[8:12]}-{primeiro[12:]}"
    pagina = Pagina(
        lista(formatado, 1),
        lista(_CNPJS[1], 2),
        consulta(available=False, reason="document_already_registered"),
        consulta(available=True),
        consulta(available=False, reason="document_not_found_or_invalid"),
        consulta(available=False, reason="document_unavailable_on_susep"),
        consulta(available=False, reason="desconhecido"),
    )
    with asyncio.Runner() as runner:
        adaptador = vistoria.Youse(cast(Page, pagina), runner)
        assert adaptador.nossas() == set(_CNPJS[:2])
        assert adaptador.consultar(primeiro) == "ja_existe"
        assert adaptador.consultar(primeiro) == "livre"
        for _ in range(2):
            with pytest.raises(vistoria.FalhaVistoria, match="cnpj_invalido_susep"):
                adaptador.consultar(primeiro)
        with pytest.raises(vistoria.FalhaVistoria, match="resposta_inesperada"):
            adaptador.consultar(primeiro)
    assert [url.rsplit("/", 1)[1] for url in pagina.visitas] == [
        "corretoras",
        *["cadastro"] * 5,
    ]
    assert pagina.cliques == ["02"]
    assert pagina.campos == [primeiro] * 5


def test_vistoria_filtro_rejeita_numero_de_pagina_diferente() -> None:
    resposta = cast(Response, Resposta("queryBrokers", numero=1))
    assert not vistoria._operacao(resposta, "queryBrokers", pagina=2)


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
        _CNPJS[3]: vistoria.CorretoraPortal("F13", "Nome fictício do portal"),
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
    owner: Engine,
    tenant: UUID,
    indice: int,
    status: str,
    seguradora: str = "youse",
    *,
    protocolo: str | None = None,
) -> UUID:
    params = {"t": tenant, "cnpj": _CNPJS[indice], "protocolo": protocolo or f"{indice:010X}"}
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
    tmp_path: Path,
    owner_engine: Engine,
    app_engine: Engine,
    tenant: UUID,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(listas, "_TRAVA_CHROME", tmp_path / "chrome.trava")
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
    def cliente(_reservar_login: Callable[[], None]) -> Iterator[AdaptadorFalso]:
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
    assert main([*args, "--dry-run"]) == 1
    previa = json.loads(capsys.readouterr().out)
    assert previa["consultados"] == 4
    assert previa["corretor_criado"] == 1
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
        "nossas_no_portal": 3,
        "consultados": 4,
        "concluido": 1,
        "outra_assessoria": 1,
        "sem_cadastro": 1,
        "corretor_criado": 1,
        "corretor_anonimizado": 0,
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
            (pares[1], "já cadastrada em outra assessoria na Youse"),
        }
        assert set(conn.execute(text("SELECT par_id, acao FROM auditoria_cadastro"))) == {
            (pares[0], "vistoria"),
            (pares[1], "vistoria"),
            (pares[0], "promover_carteira"),
            (pares[1], "criar_corretor_vistoria"),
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
            ("cadastrado", "F15", "portal", True),
            ("outra_assessoria", None, "portal", True),
        }
        assert (
            conn.scalar(
                text("SELECT count(*) FROM corretores WHERE tenant_id = :t AND documento = :cnpj"),
                {"t": tenant, "cnpj": _CNPJS[1]},
            )
            == 1
        )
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


def test_vistoria_cria_corretor_com_procedencia_da_promocao(
    owner_engine: Engine, app_engine: Engine, tenant: UUID
) -> None:
    par = _pedido(owner_engine, tenant, 1, "solicitado")
    comercial = criar_usuario(
        owner_engine, tenant, "comercial@exemplo.com", codigo_comercial="ficticio"
    )
    gestor = Pessoa(owner_engine, tenant, "gestor@exemplo.com", "gestor")
    campos = {
        "nome": "Corretora Fictícia",
        "susep": "FICTICIO",
        "email": "contato@exemplo.com",
        "telefone": "11900000000",
        "whatsapp": "11900000001",
        "cep": "01001000",
        "logradouro": "Rua Fictícia",
        "numero": "10",
        "complemento": "Sala 2",
        "bairro": "Centro",
        "cidade": "São Paulo",
        "uf": "SP",
        "multicalculo": "Agger, Quiver",
    }
    with owner_engine.begin() as conn:
        pedido = conn.execute(
            text("""
                UPDATE pedidos_cadastro SET susep = ' FICTICIO ', email = 'Contato@Exemplo.com',
                    telefone = ' 11900000000 ', whatsapp = '11900000001', cep = '01001000',
                    logradouro = 'Rua Fictícia', numero = '10', complemento = 'Sala 2',
                    bairro = 'Centro', cidade = 'São Paulo', uf = 'SP',
                    multicalculo = ARRAY[' Agger ', '', 'Quiver'], responsavel_id = :resp
                WHERE id = (SELECT pedido_id FROM pedido_seguradoras WHERE id = :par)
                RETURNING id
            """),
            {"par": par, "resp": comercial},
        ).scalar_one()
        outro_par = conn.execute(
            text("""
                INSERT INTO pedido_seguradoras (tenant_id, pedido_id, seguradora, cnpj, status)
                VALUES (:t, :p, 'excelsior', :cnpj, 'enviado') RETURNING id
            """),
            {"t": tenant, "p": pedido, "cnpj": _CNPJS[1]},
        ).scalar_one()

    resumo = vistoria.vistoriar(owner_engine, AdaptadorFalso(), tenant, pausa=0)
    assert resumo["corretor_criado"] == 1
    with owner_engine.connect() as conn:
        corretor = (
            conn.execute(
                text("""
                SELECT c.*, u.nome AS responsavel, u.sistema
                  FROM corretores c JOIN usuarios u ON u.id = c.responsavel_id
                 WHERE c.tenant_id = :t AND c.documento = :cnpj
            """),
                {"t": tenant, "cnpj": _CNPJS[1]},
            )
            .mappings()
            .one()
        )
        assert {campo: corretor[campo] for campo in campos} == campos
        assert (corretor["origem"], corretor["etapa"]) == ("forms", "ativo")
        assert (corretor["responsavel"], corretor["sistema"]) == ("A distribuir", True)
        assert set(
            conn.execute(
                text("""
                SELECT campo, valor_hash, fonte FROM procedencia_campos WHERE corretor_id = :c
            """),
                {"c": corretor["id"]},
            )
        ) == {
            (
                campo,
                hashlib.sha256(json.dumps(valor, ensure_ascii=False).encode()).hexdigest(),
                "cadastro",
            )
            for campo, valor in campos.items()
        }

    chamar(app_engine, gestor, MUDAR, p=outro_par, s="concluido", o=None)
    with owner_engine.connect() as conn:
        assert (
            conn.scalar(
                text("SELECT corretor_id FROM pedidos_cadastro WHERE id = :p"), {"p": pedido}
            )
            == corretor["id"]
        )
        assert (
            conn.scalar(
                text("SELECT count(*) FROM fila_revisao WHERE corretor_id = :c"),
                {"c": corretor["id"]},
            )
            == 0
        )


def test_vistoria_recusa_com_corretor_existente(owner_engine: Engine, tenant: UUID) -> None:
    par = _pedido(owner_engine, tenant, 1, "solicitado")
    with owner_engine.begin() as conn:
        carga = _Carga(conn, tenant, date.today())
        corretor = carga.sql(
            "INSERT INTO corretores (tenant_id, tipo, documento, nome, responsavel_id)"
            " VALUES (:t, 'pj', :cnpj, 'Fictícia da base', :resp) RETURNING id",
            cnpj=_CNPJS[1],
            resp=carga.a_distribuir,
        ).scalar_one()

    resumo = vistoria.vistoriar(owner_engine, AdaptadorFalso(), tenant, pausa=0)
    assert resumo["outra_assessoria"] == 1
    assert resumo["corretor_criado"] == 0
    with owner_engine.connect() as conn:
        assert conn.execute(
            text("""
                SELECT c.nome, v.status_verificado, v.fonte FROM corretores c
                  JOIN vinculos_seguradora v ON v.corretor_id = c.id
                 WHERE c.id = :c AND v.seguradora = 'youse'
            """),
            {"c": corretor},
        ).one() == ("Fictícia da base", "outra_assessoria", "portal")
        assert conn.execute(
            text("SELECT acao FROM auditoria_cadastro WHERE par_id = :par"), {"par": par}
        ).scalars().all() == ["vistoria"]


@pytest.mark.parametrize(("indice", "estado"), [(1, "recusado"), (0, "concluido")])
def test_vistoria_fecha_par_com_corretor_anonimizado_e_continua(
    owner_engine: Engine, tenant: UUID, indice: int, estado: str
) -> None:
    par = _pedido(owner_engine, tenant, indice, "solicitado")
    seguinte = _pedido(owner_engine, tenant, 1 - indice, "solicitado")
    with owner_engine.begin() as conn:
        carga = _Carga(conn, tenant, date.today())
        corretor = carga.sql(
            "INSERT INTO corretores"
            " (tenant_id, tipo, documento, nome, responsavel_id, anonimizado_em)"
            " VALUES (:t, 'pj', :cnpj, 'Anonimizado', :resp, now()) RETURNING id",
            cnpj=_CNPJS[indice],
            resp=carga.a_distribuir,
        ).scalar_one()

    previa = vistoria.vistoriar(owner_engine, AdaptadorFalso(), tenant, dry_run=True, pausa=0)
    resumo = vistoria.vistoriar(owner_engine, AdaptadorFalso(), tenant, pausa=0)
    assert previa == resumo
    assert resumo["corretor_anonimizado"] == 1
    assert resumo["corretor_criado"] == int(indice == 0)
    assert resumo["concluido"] == resumo["outra_assessoria"] == 1
    assert resumo["falha"] == {}
    with owner_engine.connect() as conn:
        assert set(conn.execute(text("SELECT id, status FROM pedido_seguradoras"))) == {
            (par, estado),
            (seguinte, "concluido" if estado == "recusado" else "recusado"),
        }
        assert conn.execute(
            text("""
                SELECT p.corretor_id, s.motivo_recusa, h.para, a.acao
                  FROM pedido_seguradoras s
                  JOIN pedidos_cadastro p ON p.id = s.pedido_id
                  JOIN pedido_historico h ON h.par_id = s.id
                  JOIN auditoria_cadastro a ON a.par_id = s.id
                 WHERE s.id = :par
            """),
            {"par": par},
        ).one() == (None, "outra_assessoria" if estado == "recusado" else None, estado, "vistoria")
        assert (
            conn.scalar(
                text("SELECT count(*) FROM vinculos_seguradora WHERE corretor_id = :c"),
                {"c": corretor},
            )
            == 0
        )


def test_vistoria_previa_deduplica_cnpj_e_revalida_elegibilidade(
    owner_engine: Engine, tenant: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    class AdaptadorComMudanca(AdaptadorFalso):
        def nossas(self) -> set[str]:
            with owner_engine.begin() as conn:
                conn.execute(
                    text("UPDATE pedido_seguradoras SET status = 'cancelado' WHERE id = :par"),
                    {"par": inelegivel},
                )
            return super().nossas()

    with owner_engine.connect() as conn:
        # Simula pares abertos duplicados numa transação que também restaura o índice.
        conn.execute(text("DROP INDEX pedido_seguradoras_ativo"))

        @contextmanager
        def transacao_teste() -> Iterator[Connection]:
            with conn.begin_nested():
                yield conn

        with monkeypatch.context() as patch:
            patch.setattr(owner_engine, "begin", transacao_teste)
            inelegivel = _pedido(owner_engine, tenant, 1, "solicitado")
            _pedido(owner_engine, tenant, 1, "em_analise", protocolo="0000000011")
            _pedido(owner_engine, tenant, 1, "pendente", protocolo="0000000012")
            previa = vistoria.vistoriar(
                owner_engine, AdaptadorComMudanca(), tenant, dry_run=True, pausa=0
            )
            assert previa["consultados"] == 3
            assert previa["outra_assessoria"] == 2
            assert previa["corretor_criado"] == 1
            resumo = vistoria.vistoriar(owner_engine, AdaptadorFalso(), tenant, pausa=0)
            assert resumo["outra_assessoria"] == 2
            assert resumo["corretor_criado"] == 1


@pytest.mark.parametrize(
    ("indice", "status", "verificado", "resultado"),
    [
        (1, "cadastrado", "outra_assessoria", "recusado"),
        (1, "outra_assessoria", "outra_assessoria", "recusado"),
        (0, "outra_assessoria", "cadastrado", "concluido"),
    ],
)
def test_vistoria_preserva_vinculo_manual(
    owner_engine: Engine, tenant: UUID, indice: int, status: str, verificado: str, resultado: str
) -> None:
    par = _pedido(owner_engine, tenant, indice, "solicitado")
    with owner_engine.begin() as conn:
        carga = _Carga(conn, tenant, date.today())
        corretor = carga.sql(
            "INSERT INTO corretores (tenant_id, tipo, documento, nome, responsavel_id)"
            " VALUES (:t, 'pj', :cnpj, 'Corretora fictícia manual', :resp) RETURNING id",
            cnpj=_CNPJS[indice],
            resp=carga.a_distribuir,
        ).scalar_one()
        carga.sql(
            "INSERT INTO vinculos_seguradora (tenant_id, corretor_id, seguradora,"
            " status_planilha, status_verificado, codigo_na_seguradora, fonte, verificado_por)"
            " VALUES (:t, :c, 'youse', 'filial', CAST(:status AS status_vinculo),"
            " 'FICTICIO', 'manual', :u)",
            c=corretor,
            status=status,
            u=carga.importacao,
        )
        verificador = carga.importacao

    resumo = vistoria.vistoriar(owner_engine, AdaptadorFalso(), tenant, pausa=0)
    assert resumo["outra_assessoria" if indice == 1 else "concluido"] == 1
    assert resumo["corretor_criado"] == 0
    with owner_engine.connect() as conn:
        assert conn.execute(
            text("""
                SELECT status_verificado, fonte, codigo_na_seguradora, verificado_por
                  FROM vinculos_seguradora WHERE corretor_id = :c
            """),
            {"c": corretor},
        ).one() == (status, "manual", "FICTICIO", verificador)
        assert (
            conn.scalar(text("SELECT status FROM pedido_seguradoras WHERE id = :par"), {"par": par})
            == resultado
        )
        revisoes = (
            conn.execute(
                text(
                    "SELECT payload FROM fila_revisao"
                    " WHERE corretor_id = :c AND tipo = 'divergencia_status'"
                ),
                {"c": corretor},
            )
            .scalars()
            .all()
        )
        if status != verificado:
            nome = conn.scalar(text("SELECT nome FROM seguradoras WHERE codigo = 'youse'"))
            assert revisoes == [
                {
                    "seguradora": nome,
                    "motivo": "manual_diverge",
                    "codigo": "F10" if indice == 0 else None,
                    "status_planilha": "filial",
                    "status_manual": status,
                    "status_verificado": verificado,
                }
            ]
        else:
            assert revisoes == []


def test_vistoria_downgrade_preserva_auditoria(owner_engine: Engine, tenant: UUID) -> None:
    par = _pedido(owner_engine, tenant, 0, "solicitado")
    vistoria.vistoriar(owner_engine, AdaptadorFalso(), tenant, pausa=0)

    desce = _alembic("downgrade", "0056")
    assert desce.returncode != 0
    assert "23514" in desce.stderr
    with owner_engine.connect() as conn:
        assert (
            conn.scalar(
                text("SELECT count(*) FROM pedido_seguradoras WHERE motivo_recusa IS NOT NULL")
            )
            == 0
        )
        assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "0057"
        assert (
            conn.scalar(
                text(
                    "SELECT count(*) FROM auditoria_cadastro"
                    " WHERE par_id = :par AND acao = 'vistoria'"
                ),
                {"par": par},
            )
            == 1
        )


def test_vistoria_cli_oculta_erro_inesperado(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def falhar(*args: object, **kwargs: object) -> None:
        raise RuntimeError("detalhe interno fictício")

    monkeypatch.setattr(vistoria, "create_engine", falhar)
    assert vistoria.vistoria_cli("postgresql://ficticio", "youse", "ficticio", True, None, 0) == 2
    captura = capsys.readouterr()
    assert captura.out == ""
    assert captura.err == "erro_inesperado\n"


@pytest.mark.parametrize("muda", [{}, {"id": "2", "regulatoryCode": "Y"}])
def test_youse_rejeita_identidade_repetida(muda: dict[str, str]) -> None:
    node = {"id": "1", "documentNumber": _CNPJS[0], "regulatoryCode": "X", "name": "Ficticia"}
    pagina = Pagina(
        Resposta(
            "queryBrokers",
            numero=1,
            adminBrokers={
                "pageInfo": {"totalPages": 1, "totalCount": 2},
                "nodes": [node, node | muda],
            },
        )
    )
    with (
        asyncio.Runner() as runner,
        pytest.raises(vistoria.FalhaVistoria, match="lista_inesperada"),
    ):
        vistoria.Youse(cast(Page, pagina), runner).nossas()


def test_youse_conta_uma_vez_a_corretora_com_dois_pre_cadastros() -> None:
    node = {"id": "1", "documentNumber": _CNPJS[0], "regulatoryCode": "X", "name": "Ficticia"}
    pagina = Pagina(
        Resposta(
            "queryBrokers",
            numero=1,
            adminBrokers={
                "pageInfo": {"totalPages": 1, "totalCount": 2},
                "nodes": [node, node | {"id": "2"}],
            },
        )
    )
    with asyncio.Runner() as runner:
        assert vistoria.Youse(cast(Page, pagina), runner).nossas() == {_CNPJS[0]}


def test_youse_captcha_sem_redirecionamento() -> None:
    class Captcha(Pagina):
        async def count(self) -> int:
            return 1

        def locator(self, seletor: str) -> "Pagina":
            assert "captcha" in seletor
            return self

    with (
        asyncio.Runner() as runner,
        pytest.raises(vistoria.FalhaVistoria, match="captcha_no_portal"),
    ):
        vistoria.Youse(cast(Page, Captcha(login=False)), runner).consultar(_CNPJS[0])


@pytest.mark.parametrize(
    "modo", ["autofill", "vazio", "captcha", "raiz", "reservado", "recusado", "origem"]
)
def test_youse_login_na_raiz(chromium: None, modo: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from playwright.async_api import Route, async_playwright

    # Simula a marca de autofill em dois campos fictícios sem usar um perfil real.
    monkeypatch.setattr(listas, "_AUTOFILL", "e => e.hasAttribute('data-autofill')")
    monkeypatch.setattr(
        listas, "_PREENCHIDO", listas._PREENCHIDO.replace(":-webkit-autofill", "[data-autofill]")
    )
    reservas: list[None] = []
    cliques: list[None] = []
    visitas: list[str] = []
    com_autofill = {"autofill", "reservado", "recusado", "origem"}
    marcar = "data-autofill" if modo in com_autofill else ""
    captcha = "Confirme que não sou um robô" if modo == "captcha" else ""
    monkeypatch.setattr(vistoria, "_PORTAL", "https://youse-ficticia.invalid")

    def reservar() -> None:
        reservas.append(None)
        if modo == "reservado":
            raise listas.FalhaLista("login_bloqueado")

    async def abrir(recursos: AsyncExitStack) -> Page:
        pw = await recursos.enter_async_context(async_playwright())
        navegador = await pw.chromium.launch()
        recursos.push_async_callback(navegador.close)
        pagina = await navegador.new_page()

        espera_original = pagina.wait_for_timeout

        async def espera(ms: float) -> None:
            await espera_original(min(ms, 100))

        monkeypatch.setattr(pagina, "wait_for_timeout", espera)

        async def responder(rota: Route) -> None:
            url = rota.request.url
            if url in (vistoria._PORTAL + "/corretoras/cadastro", outra):
                visitas.append(url)
                if cliques:
                    await rota.fulfill(
                        body="""<input name="documentNumber">
                        <script>
                        document.querySelector('input').oninput = () =>
                            fetch('/graphql', {method:'POST',
                                body:'{"operationName":"queryCnpjValidator"}'});
                        </script>""",
                        content_type="text/html",
                    )
                else:
                    await rota.fulfill(
                        body=f"""<meta charset="utf-8"><p>{captcha}</p>
                          <script>history.replaceState(null, '', '/')</script>
                          <form method="post" action="/sessao">
                            <input {marcar} name="usuario"><input {marcar} type="password">
                            <button>Entrar</button>
                          </form>""",
                        content_type="text/html",
                    )
            elif url == vistoria._PORTAL + "/sessao" and rota.request.method == "POST":
                cliques.append(None)
                corpo = '<input type="password">' if modo == "recusado" else "<p>Bem-vindo</p>"
                await rota.fulfill(body=corpo, content_type="text/html")
            elif url == vistoria._GRAPHQL:
                await rota.fulfill(
                    json={"data": {"partnerDocumentAvailability": {"available": True}}}
                )
            else:
                await rota.abort()

        await pagina.route("**/*", responder)
        return pagina

    monkeypatch.setattr(vistoria, "_GRAPHQL", vistoria._PORTAL + "/graphql")
    outra = "https://outra-ficticia.invalid/"
    if modo == "origem":
        # A aba troca de origem entre achar o formulário e entrar.
        async def entrar_em_outra_origem(
            pagina: Page, portal: str, reservar_login: Callable[[], None]
        ) -> None:
            await pagina.goto(outra)
            await listas.entrar_youse(pagina, portal, reservar_login)

        monkeypatch.setattr(vistoria, "entrar_youse", entrar_em_outra_origem)
    with asyncio.Runner() as runner:
        recursos = AsyncExitStack()
        try:
            pagina = runner.run(abrir(recursos))
            adaptador = (
                vistoria.Youse(pagina, runner)
                if modo == "raiz"
                else vistoria.Youse(pagina, runner, reservar)
            )
            if modo == "autofill":
                assert adaptador.consultar(_CNPJS[0]) == "livre"
                assert len(visitas) == 2
                assert len(reservas) == len(cliques) == 1
            elif modo == "recusado":
                with pytest.raises(vistoria.FalhaVistoria, match="login_recusado"):
                    adaptador.consultar(_CNPJS[0])
                assert len(visitas) == 1
                assert len(reservas) == len(cliques) == 1
            else:
                motivos = {
                    "vazio": "login_campo_vazio",
                    "captcha": "login_captcha",
                    "raiz": "navegador_sem_login",
                    "reservado": "navegador_sem_login",
                    "origem": "login_fora_do_portal",
                }
                with pytest.raises(vistoria.FalhaVistoria, match=motivos[modo]):
                    adaptador.consultar(_CNPJS[0])
                assert len(visitas) == (2 if modo == "origem" else 1)
                assert len(reservas) == int(modo == "reservado")
                assert not cliques
        finally:
            runner.run(recursos.aclose())
