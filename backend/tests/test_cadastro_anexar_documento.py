"""Spec 032. Upload pelo CRM com arquivos, usuários e pedidos fictícios."""

import asyncio
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app.publico import documentos as docs
from tests.test_cadastro_api import cadastro as cadastro
from tests.test_carteira_db import contexto
from tests.test_producao_db import Pessoa
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import PDF, arquivos, interno
from tests.test_publico_documentos import raiz as raiz
from tests.test_publico_pedido import COMPLEMENTO


@pytest.fixture
def url(cadastro: tuple[UUID, UUID], owner_engine: Engine) -> str:
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE pedidos_cadastro SET token_hash=NULL"))
        conn.execute(
            text("""UPDATE seguradora_config SET requisitos=
            '{"documentos":["comprovante_susep","contrato_social"]}'""")
        )
    return f"/cadastros/pedidos/{cadastro[0]}/documentos"


def enviar(
    cliente: TestClient,
    url: str,
    corpo: bytes = PDF,
    tipo: str = "comprovante_susep",
    extensao: str = "pdf",
    socio: str | None = None,
) -> Response:
    params = {"tipo": tipo, "extensao": extensao}
    if socio is not None:
        params["socio"] = socio
    return cliente.post(url, params=params, content=corpo)


def test_importado_sem_link(url: str, equipe: dict[str, Pessoa], owner_engine: Engine) -> None:
    adm = interno(equipe["administrativo"])
    tipos = adm.get(url + "/tipos").json()
    assert tipos[-1] == {"tipo": "contrato_social", "max": 1, "usados": 1}
    assert all(not t["tipo"].startswith("socio_") for t in tipos)
    resposta = enviar(adm, url)
    assert resposta.status_code == 201, resposta.text
    doc = resposta.json()["id"]
    detalhe = adm.get(url.removesuffix("/documentos")).json()
    assert doc in {d["id"] for d in detalhe["documentos"]}
    link = adm.post(f"/cadastros/documentos/{doc}/link")
    assert adm.get(link.json()["caminho"]).content == PDF
    with owner_engine.connect() as conn:
        assert conn.scalar(text("SELECT token_hash FROM pedidos_cadastro")) is None
        assert conn.execute(
            text("SELECT usuario_id,campos FROM auditoria_cadastro WHERE acao='editar_pedido'")
        ).one() == (equipe["administrativo"].id, ["anexar_documento", "comprovante_susep"])
        assert conn.execute(
            text(
                "SELECT h.usuario_id, h.de=h.para AND h.para=s.status,"
                " h.observacao FROM pedido_historico h"
                " JOIN pedido_seguradoras s ON s.id=h.par_id"
            )
        ).one() == (equipe["administrativo"].id, True, "Documento anexado: comprovante_susep")


@pytest.mark.parametrize(("papel", "status"), [("gestor_t2", 404), ("comercial", 403)])
def test_acesso(
    url: str,
    cadastro: tuple[UUID, UUID],
    equipe: dict[str, Pessoa],
    app_engine: Engine,
    papel: str,
    status: int,
    raiz: Path,
) -> None:
    cliente = interno(equipe[papel])
    assert cliente.get(url + "/tipos").status_code == status
    assert enviar(cliente, url).status_code == status
    assert not arquivos(raiz)
    pessoa = equipe[papel]
    with app_engine.connect() as conn:
        contexto(conn, pessoa.tenant, pessoa.token)
        with pytest.raises(DBAPIError) as erro:
            conn.execute(
                text("""
                SELECT cadastro_anexar_documento(:id,'comprovante_susep',NULL,NULL,0,NULL,NULL)
            """),
                {"id": cadastro[0]},
            )
        assert getattr(erro.value.orig, "sqlstate", None) == ("42501" if status == 403 else "P0002")


@pytest.mark.parametrize("motivo", ["final", "expurgo", "tipo", "socio", "csrf"])
def test_recusa_antes_do_corpo(
    url: str,
    equipe: dict[str, Pessoa],
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    motivo: str,
    raiz: Path,
) -> None:
    def prematuro(*args: object) -> None:
        pytest.fail("A rota tentou receber o corpo antes de validar o pedido")

    monkeypatch.setattr(docs, "receber", prematuro)
    with owner_engine.begin() as conn:
        if motivo == "final":
            conn.execute(text("UPDATE pedido_seguradoras SET status='concluido'"))
        elif motivo == "expurgo":
            conn.execute(text("UPDATE pedido_documentos SET excluir_em=now()"))
            assert conn.scalar(text("SELECT cadastro_expurgar_documentos(6)"))
    cliente = interno(equipe["gestor"])
    if motivo == "csrf":
        del cliente.headers["X-Requested-With"]
    resposta = enviar(
        cliente,
        url,
        tipo="inexistente" if motivo == "tipo" else "comprovante_susep",
        socio=str(uuid4()) if motivo == "socio" else None,
    )
    assert resposta.status_code == {"csrf": 403, "final": 409, "expurgo": 409}.get(motivo, 422)
    assert not arquivos(raiz)


@pytest.mark.parametrize(("corpo", "extensao"), [(PDF, "png"), (b"", "pdf")])
def test_arquivo_recusado(
    url: str, equipe: dict[str, Pessoa], raiz: Path, corpo: bytes, extensao: str
) -> None:
    assert enviar(interno(equipe["gestor"]), url, corpo, extensao=extensao).status_code == 422
    assert not arquivos(raiz)


def test_ultima_vaga(
    url: str, equipe: dict[str, Pessoa], raiz: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    juntos = Barrier(2)
    receber = docs.receber

    async def sincronizado(corpo: AsyncIterator[bytes], destino: str) -> docs.Recebido:
        await asyncio.to_thread(juntos.wait, 10)
        return await receber(corpo, destino)

    monkeypatch.setattr(docs, "receber", sincronizado)
    with ThreadPoolExecutor(2) as grupo:
        respostas = [
            grupo.submit(enviar, interno(equipe[p]), url) for p in ("gestor", "administrativo")
        ]
        assert sorted(f.result(timeout=20).status_code for f in respostas) == [201, 422]
    assert len(arquivos(raiz)) == 1


def test_por_socio(url: str, equipe: dict[str, Pessoa], raiz: Path, owner_engine: Engine) -> None:
    cliente = interno(equipe["gestor"])
    assert (
        cliente.put(url.removesuffix("documentos") + "complemento", json=COMPLEMENTO).status_code
        == 200
    )
    pedido = url.removesuffix("/documentos")
    um, dois = (x["id"] for x in cliente.get(pedido).json()["socios"])
    assert enviar(cliente, url, tipo="socio_cpf").status_code == 422
    assert enviar(cliente, url, tipo="socio_susep", socio=dois).status_code == 422
    assert enviar(cliente, url, tipo="socio_rg", socio=str(uuid4())).status_code == 422
    assert enviar(cliente, url, tipo="socio_cpf", socio=um).status_code == 201
    assert enviar(cliente, url, tipo="socio_cpf", socio=um).status_code == 422
    criado = enviar(cliente, url, tipo="socio_cpf", socio=dois)
    assert criado.status_code == 201
    with owner_engine.connect() as conn:
        dono = conn.scalar(
            text("SELECT socio_id FROM pedido_documentos WHERE id=:d"), {"d": criado.json()["id"]}
        )
    assert str(dono) == dois
    assert len(arquivos(raiz)) == 2


@pytest.mark.parametrize(("falha", "status"), [("grande", 413), ("disco", 503), ("prazo", 408)])
def test_limites_de_upload(
    url: str,
    equipe: dict[str, Pessoa],
    raiz: Path,
    monkeypatch: pytest.MonkeyPatch,
    falha: str,
    status: int,
) -> None:
    if falha == "disco":
        monkeypatch.setattr(docs, "RESERVA_DISCO", 1 << 60)
    elif falha == "prazo":
        receber = docs.receber

        async def receber_lento(corpo: AsyncIterator[bytes], destino: str) -> docs.Recebido:
            async def pausado() -> AsyncIterator[bytes]:
                async for pedaco in corpo:
                    yield pedaco
                    await asyncio.sleep(5)

            return await receber(pausado(), destino)

        monkeypatch.setattr(docs, "receber", receber_lento)
        monkeypatch.setattr(docs, "PRAZO_UPLOAD", 0.05)
    corpo = PDF if falha != "grande" else bytes(docs.MAX_ARQUIVO + 1)
    assert enviar(interno(equipe["administrativo"]), url, corpo).status_code == status
    assert not arquivos(raiz)


def test_recusa_depois_de_publicar(
    url: str,
    equipe: dict[str, Pessoa],
    owner_engine: Engine,
    raiz: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    publicar = docs.publicar

    def encerrar(recebido: docs.Recebido, tenant: str) -> Path:
        arquivo = publicar(recebido, tenant)
        assert arquivo.is_file()
        with owner_engine.begin() as conn:
            conn.execute(text("UPDATE pedido_seguradoras SET status='cancelado'"))
        return arquivo

    monkeypatch.setattr(docs, "publicar", encerrar)
    assert enviar(interno(equipe["gestor"]), url).status_code == 409
    assert not arquivos(raiz)
    with owner_engine.connect() as conn:
        assert (
            conn.scalar(
                text("SELECT count(*) FROM pedido_documentos WHERE tipo='comprovante_susep'")
            )
            == 0
        )
        assert conn.scalar(text("SELECT count(*) FROM auditoria_cadastro")) == 0


def test_permissoes_das_funcoes(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        for papel in ("crm_app", "crm_publico", "crm_auth"):
            for nome in (
                "cadastro_documento_cota",
                "cadastro_preparar_anexo",
                "cadastro_documentos_oferecidos",
                "cadastro_anexar_documento",
            ):
                acesso = conn.execute(
                    text("""
                    SELECT has_function_privilege(:papel, p.oid, 'EXECUTE')
                      FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
                     WHERE n.nspname='public' AND p.proname=:nome
                """),
                    {"papel": papel, "nome": nome},
                ).scalar_one()
                assert acesso == (papel == "crm_app" and nome != "cadastro_documento_cota")
