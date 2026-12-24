"""Documento repetido no pedido de cadastro (#518). Só dados fictícios."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from tests.test_cadastro_db import _alembic
from tests.test_carteira_db import contexto
from tests.test_pedido_equipe import (
    CNPJ,
    OUTRO_CNPJ,
    aceitar,
    anexar,
    cartao,
    criar,
    link,
    pares,
    preparar,
    sql,
)
from tests.test_pedido_equipe import adm as adm
from tests.test_pedido_equipe import corretor as corretor
from tests.test_producao_db import Pessoa
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import arquivos, interno
from tests.test_publico_documentos import criar as criar_no_portal
from tests.test_publico_documentos import enviar as enviar_no_portal
from tests.test_publico_documentos import raiz as raiz
from tests.test_publico_pedido import COMPLEMENTO, pedido
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites

PAR_LIBERADO = (409, {"detail": "par_liberado"})
YOUSE_AGUARDA = (409, {"detail": "youse_aguarda_documentos"})
DUPLICADO = (422, {"detail": {"campo": "duplicado"}})


def copiar(owner: Engine, documento: str, raiz: Path, *, da_equipe: bool = True) -> str:
    """Cópia como as que já existem no banco: a rota agora recusa criar outra."""
    [(id_, chave, antiga)] = sql(
        owner,
        "INSERT INTO pedido_documentos (tenant_id, pedido_id, tipo, storage_chave, mime, tamanho,"
        " sha256, situacao, socio_id, da_equipe) SELECT tenant_id, pedido_id, tipo,"
        " tenant_id || '/' || gen_random_uuid(), mime, tamanho, sha256, 'ok', socio_id, :e"
        " FROM pedido_documentos WHERE id = :d RETURNING id, storage_chave,"
        " (SELECT storage_chave FROM pedido_documentos WHERE id = :d)",
        d=documento,
        e=da_equipe,
    )
    (raiz / chave).write_bytes((raiz / antiga).read_bytes())
    return str(id_)


def liberar(adm: TestClient, portal: TestClient, pedido_id: str) -> str:
    aceitar(portal, link(adm, pedido_id), ["excelsior", "mapfre"])
    par = str(pares(adm, pedido_id)["excelsior"]["id"])
    r = preparar(adm, par)
    assert r.status_code == 200, r.text
    return par


def remover(cliente: TestClient, pedido_id: str, documento: str) -> tuple[int, Any]:
    r = cliente.delete(f"/cadastros/pedidos/{pedido_id}/documentos/{documento}")
    return r.status_code, r.json() if r.content else None


def ids(owner: Engine) -> set[str]:
    return {str(x) for (x,) in sql(owner, "SELECT id FROM pedido_documentos")}


@pytest.fixture
def pedido_id(adm: TestClient, corretor: str) -> str:
    return criar(adm, corretor, seguradoras=["excelsior", "mapfre"])


# --- remover ---


def test_liberado_sai_se_sobra_copia_e_o_ultimo_fica(
    adm: TestClient, portal: TestClient, pedido_id: str, owner_engine: Engine, raiz: Path
) -> None:
    um = anexar(adm, owner_engine, pedido_id, cartao(), "contrato_social")
    dois = copiar(owner_engine, um, raiz)
    liberar(adm, portal, pedido_id)
    assert remover(adm, pedido_id, um) == (204, None)
    assert ids(owner_engine) == {dois}
    assert len(arquivos(raiz)) == 1
    for par in pares(adm, pedido_id).values():
        assert par["historico"][-1]["observacao"] == "documento removido: contrato_social"
    trilha = "SELECT campos FROM auditoria_cadastro WHERE acao = 'remover_documento'"
    assert sql(owner_engine, trilha) == [(["contrato_social"],)]
    assert remover(adm, pedido_id, dois) == PAR_LIBERADO
    assert ids(owner_engine) == {dois}


def test_copia_posterior_a_liberacao_herda_a_protecao(
    adm: TestClient, portal: TestClient, pedido_id: str, owner_engine: Engine, raiz: Path
) -> None:
    um = anexar(adm, owner_engine, pedido_id, cartao())
    liberar(adm, portal, pedido_id)
    dois = copiar(owner_engine, um, raiz, da_equipe=False)
    assert remover(adm, pedido_id, um) == (204, None)
    assert remover(adm, pedido_id, dois) == PAR_LIBERADO
    # nem pelo link: a cópia agora vale pela da equipe
    cabecalho = {"X-Completar-Token": link(adm, pedido_id)}
    assert portal.delete(f"/publico/documentos/{dois}", headers=cabecalho).status_code == 422
    assert ids(owner_engine) == {dois}


@pytest.mark.parametrize(
    "mudar",
    [
        "tipo = 'cartao_cnpj'",
        "sha256 = decode(repeat('aa', 32), 'hex')",
        "situacao = 'recusado'",
        "excluir_em = now()",
    ],
)
def test_so_copia_que_vale_libera_a_remocao(
    adm: TestClient,
    portal: TestClient,
    pedido_id: str,
    owner_engine: Engine,
    raiz: Path,
    mudar: str,
) -> None:
    um = anexar(adm, owner_engine, pedido_id, cartao(), "contrato_social")
    dois = copiar(owner_engine, um, raiz)
    sql(owner_engine, f"UPDATE pedido_documentos SET {mudar} WHERE id = :d", d=dois)
    liberar(adm, portal, pedido_id)
    assert remover(adm, pedido_id, um) == PAR_LIBERADO


@pytest.mark.parametrize(
    "situacao, esperado", [("faltam_documentos", YOUSE_AGUARDA), ("revisao_manual", (204, None))]
)
def test_copia_fica_enquanto_o_cadastro_espera_retomada(
    adm: TestClient,
    portal: TestClient,
    pedido_id: str,
    owner_engine: Engine,
    raiz: Path,
    situacao: str,
    esperado: tuple[int, Any],
) -> None:
    """A retomada compara a lista aprovada com a atual: tirar a cópia a travaria."""
    um = anexar(adm, owner_engine, pedido_id, cartao())
    copiar(owner_engine, um, raiz)
    par = liberar(adm, portal, pedido_id)
    sql(
        owner_engine,
        "INSERT INTO robo_execucoes (tenant_id, par_id, pedido_por, situacao)"
        " SELECT tenant_id, id, (SELECT id FROM usuarios LIMIT 1), :s"
        " FROM pedido_seguradoras WHERE id = :p",
        s=situacao,
        p=par,
    )
    assert remover(adm, pedido_id, um) == esperado


@pytest.mark.parametrize(
    "depois_da_previa, esperado", [(False, YOUSE_AGUARDA), (True, (204, None))]
)
def test_copia_anexada_depois_da_liberacao_e_espera_da_youse(
    adm: TestClient,
    portal: TestClient,
    pedido_id: str,
    owner_engine: Engine,
    raiz: Path,
    depois_da_previa: bool,
    esperado: tuple[int, Any],
) -> None:
    """Anexada entre a liberação e a prévia aprovada, está na lista; depois da prévia, não."""
    um = anexar(adm, owner_engine, pedido_id, cartao())
    par = liberar(adm, portal, pedido_id)
    dois = copiar(owner_engine, um, raiz)
    sql(
        owner_engine,
        "INSERT INTO robo_execucoes (tenant_id, par_id, pedido_por, situacao, aprovada_em)"
        " SELECT s.tenant_id, s.id, (SELECT id FROM usuarios LIMIT 1), 'faltam_documentos',"
        " d.criado_em + CASE WHEN :depois THEN -1 ELSE 1 END * interval '1 microsecond'"
        " FROM pedido_seguradoras s, pedido_documentos d WHERE s.id = :p AND d.id = :d",
        depois=depois_da_previa,
        p=par,
        d=dois,
    )
    assert remover(adm, pedido_id, dois) == esperado


def test_mesmo_arquivo_de_outro_socio_nao_e_copia(
    adm: TestClient, portal: TestClient, pedido_id: str, owner_engine: Engine, raiz: Path
) -> None:
    rota = f"/cadastros/pedidos/{pedido_id}"
    assert adm.put(rota + "/complemento", json=COMPLEMENTO).status_code == 200
    um, outro = (x["id"] for x in adm.get(rota).json()["socios"])
    documento = anexar(adm, owner_engine, pedido_id, cartao(), "contrato_social")
    dois = copiar(owner_engine, documento, raiz)
    for id_, socio in ((documento, um), (dois, outro)):
        sql(
            owner_engine,
            "UPDATE pedido_documentos SET tipo = 'socio_rg', socio_id = :s WHERE id = :d",
            s=socio,
            d=id_,
        )
    liberar(adm, portal, pedido_id)
    assert remover(adm, pedido_id, documento) == PAR_LIBERADO


def test_duas_remocoes_juntas_deixam_uma_copia(
    adm: TestClient,
    portal: TestClient,
    pedido_id: str,
    owner_engine: Engine,
    raiz: Path,
    equipe: dict[str, Pessoa],
) -> None:
    um = anexar(adm, owner_engine, pedido_id, cartao())
    dois = copiar(owner_engine, um, raiz)
    liberar(adm, portal, pedido_id)
    juntos = Barrier(2)

    def tirar(papel: str, documento: str) -> int:
        cliente = interno(equipe[papel])
        juntos.wait(10)
        return remover(cliente, pedido_id, documento)[0]

    with ThreadPoolExecutor(2) as grupo:
        a = grupo.submit(tirar, "gestor", um)
        b = grupo.submit(tirar, "administrativo", dois)
        assert sorted((a.result(timeout=20), b.result(timeout=20))) == [204, 409]
    assert len(ids(owner_engine)) == len(arquivos(raiz)) == 1


def test_segunda_remocao_espera_a_primeira(
    adm: TestClient,
    portal: TestClient,
    pedido_id: str,
    owner_engine: Engine,
    app_engine: Engine,
    raiz: Path,
    equipe: dict[str, Pessoa],
) -> None:
    """A segunda começa com a primeira ainda aberta: espera a trava e vê que ficou só uma."""
    um = anexar(adm, owner_engine, pedido_id, cartao())
    dois = copiar(owner_engine, um, raiz)
    liberar(adm, portal, pedido_id)
    with ThreadPoolExecutor(1) as grupo:
        with app_engine.begin() as conn:
            contexto(conn, equipe["gestor"].tenant, equipe["gestor"].token)
            conn.execute(
                text("SELECT cadastro_remover_documento(:p, :d)"), {"p": pedido_id, "d": um}
            )
            segunda = grupo.submit(remover, adm, pedido_id, dois)
            with pytest.raises(TimeoutError):
                segunda.result(timeout=0.5)
        assert segunda.result(timeout=20) == PAR_LIBERADO
    assert ids(owner_engine) == {dois}


def test_robo_em_execucao_trava_ate_a_copia(
    adm: TestClient, portal: TestClient, pedido_id: str, owner_engine: Engine, raiz: Path
) -> None:
    um = anexar(adm, owner_engine, pedido_id, cartao())
    copiar(owner_engine, um, raiz)
    par = liberar(adm, portal, pedido_id)
    sql(
        owner_engine,
        "INSERT INTO robo_execucoes (tenant_id, par_id, etapa, situacao)"
        " SELECT tenant_id, id, 'preparar', 'pendente' FROM pedido_seguradoras WHERE id = :p",
        p=par,
    )
    assert remover(adm, pedido_id, um) == (409, {"detail": "robo_em_execucao"})
    assert len(ids(owner_engine)) == 2


def test_outro_tenant_nao_remove_nem_descobre(
    adm: TestClient,
    portal: TestClient,
    pedido_id: str,
    owner_engine: Engine,
    raiz: Path,
    equipe: dict[str, Pessoa],
) -> None:
    um = anexar(adm, owner_engine, pedido_id, cartao())
    copiar(owner_engine, um, raiz)
    liberar(adm, portal, pedido_id)
    intruso = interno(equipe["gestor_t2"])
    existe = remover(intruso, pedido_id, um)
    assert existe[0] == 404
    assert existe == remover(intruso, pedido_id, str(uuid.uuid4()))
    assert existe == remover(intruso, str(uuid.uuid4()), um)
    r = _anexar(intruso, pedido_id, cartao())
    assert r[0] == 404
    assert remover(interno(equipe["comercial"]), pedido_id, um)[0] == 403
    assert len(ids(owner_engine)) == 2


# --- anexar ---


def _anexar(
    cliente: TestClient, pedido_id: str, conteudo: bytes, tipo: str = "cartao_cnpj"
) -> tuple[int, Any]:
    r = cliente.post(
        f"/cadastros/pedidos/{pedido_id}/documentos",
        params={"tipo": tipo, "extensao": "pdf"},
        content=conteudo,
    )
    return r.status_code, r.json()


def test_equipe_anexa_o_mesmo_arquivo_e_e_avisada(
    adm: TestClient, corretor: str, pedido_id: str, owner_engine: Engine, raiz: Path
) -> None:
    conteudo = cartao()
    anexar(adm, owner_engine, pedido_id, conteudo)
    assert _anexar(adm, pedido_id, conteudo) == DUPLICADO
    assert len(ids(owner_engine)) == len(arquivos(raiz)) == 1
    # outro tipo e outro conteúdo entram
    assert _anexar(adm, pedido_id, conteudo, "contrato_social")[0] == 201
    assert _anexar(adm, pedido_id, cartao(cnpj=OUTRO_CNPJ))[0] == 201


def test_portal_envia_o_mesmo_arquivo_e_e_avisado(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine, raiz: Path
) -> None:
    token = criar_no_portal(portal, ("excelsior", "bradesco"))
    conteudo = cartao()
    assert enviar_no_portal(portal, token, conteudo).status_code == 201
    r = enviar_no_portal(portal, token, conteudo)
    assert (r.status_code, r.json()) == DUPLICADO
    assert len(ids(owner_engine)) == len(arquivos(raiz)) == 1
    assert enviar_no_portal(portal, token, cartao(cnpj=OUTRO_CNPJ)).status_code == 201
    # o mesmo arquivo em outro pedido não é aviso: nada se descobre do pedido alheio
    # (outro CNPJ: com pedido aberto, o portal devolve um token que não abre nada)
    novo = portal.post("/publico/pedidos", json=pedido(OUTRO_CNPJ))
    assert novo.status_code == 201, novo.text
    outro = novo.json()["token"]
    assert enviar_no_portal(portal, outro, conteudo).status_code == 201


def test_portal_mesmo_arquivo_por_socio(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine
) -> None:
    token = criar_no_portal(portal)

    def enviar(ordem: int) -> tuple[int, Any]:
        r = portal.post(
            "/publico/documentos",
            params={"tipo": "socio_rg", "extensao": "pdf", "socio": ordem},
            content=cartao(CNPJ),
            headers={"X-Completar-Token": token, "Content-Type": "application/octet-stream"},
        )
        return r.status_code, r.json()

    assert enviar(1)[0] == 201
    # um PDF com os documentos dos dois sócios vale para cada um
    assert enviar(2)[0] == 201


# --- migração ---


def test_migracao_com_repetidos_no_banco(
    adm: TestClient, portal: TestClient, pedido_id: str, owner_engine: Engine, raiz: Path
) -> None:
    funcoes = (
        "SELECT p.oid::regprocedure::text, md5(p.prosrc), p.prosecdef, p.proconfig,"
        " p.proowner::regrole::text, p.proacl::text FROM pg_proc p WHERE p.proname IN"
        " ('cadastro_remover_documento', 'cadastro_anexar_documento',"
        " 'publico_registrar_documento') ORDER BY 1"
    )
    um = anexar(adm, owner_engine, pedido_id, cartao())
    dois = copiar(owner_engine, um, raiz)
    liberar(adm, portal, pedido_id)
    novas = sql(owner_engine, funcoes)
    try:
        desce = _alembic("downgrade", "0092")
        assert desce.returncode == 0, desce.stderr
        antigas = sql(owner_engine, funcoes)
        assert remover(adm, pedido_id, um) == PAR_LIBERADO
    finally:
        sobe = _alembic("upgrade", "head")
    assert sobe.returncode == 0, sobe.stderr
    assert sql(owner_engine, funcoes) == novas
    # só o corpo muda: dono, SECURITY DEFINER, search_path e permissões são os de antes
    assert [(x[0], *x[2:]) for x in antigas] == [(x[0], *x[2:]) for x in novas]
    assert sum(a[1] != n[1] for a, n in zip(antigas, novas, strict=True)) == 3
    assert ids(owner_engine) == {um, dois}
    assert remover(adm, pedido_id, um) == (204, None)
