"""Portal: remoção com o robô usando a lista (#522, #529) ou pedido liberado (#538). Fictício."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.publico.pedido import hash_token
from tests.test_cadastro_db import _alembic
from tests.test_carteira_db import contexto
from tests.test_documento_repetido import ids
from tests.test_documento_repetido import pedido_id as pedido_id
from tests.test_pedido_equipe import aceitar, anexar, cartao, link, pares, preparar, sql
from tests.test_pedido_equipe import adm as adm
from tests.test_pedido_equipe import corretor as corretor
from tests.test_producao_db import Pessoa
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import arquivos, enviar, remover
from tests.test_publico_documentos import criar as criar_no_portal
from tests.test_publico_documentos import raiz as raiz
from tests.test_publico_pedido import CNPJ_B, pedido
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites

INDISPONIVEL = (422, {"detail": {"campo": "remocao_indisponivel"}})
# SQL de `aprovada_em` para o documento anexado depois da aprovação
DEPOIS_DA_APROVACAO = "d.criado_em - interval '1 microsecond'"


def execucao(
    owner: Engine, documento: str, situacao: str, aprovada: str, seguradora: str | None = None
) -> None:
    """Execução do par do pedido do documento; `aprovada` é SQL relativo a d.criado_em."""
    sql(
        owner,
        "INSERT INTO robo_execucoes (tenant_id, par_id, pedido_por, situacao, trava_dono,"
        " trava_ate, aprovada_em) SELECT s.tenant_id, s.id,"
        " (SELECT u.id FROM usuarios u WHERE u.tenant_id = s.tenant_id LIMIT 1), :s,"
        " CASE WHEN :s = 'rodando' THEN gen_random_uuid() END,"
        " CASE WHEN :s = 'rodando' THEN now() + interval '5 minutes' END,"
        f" {aprovada} FROM pedido_seguradoras s"
        " JOIN pedido_documentos d ON (d.tenant_id, d.pedido_id) = (s.tenant_id, s.pedido_id)"
        " WHERE d.id = :d AND s.seguradora = coalesce(:g, s.seguradora) LIMIT 1",
        s=situacao,
        d=documento,
        g=seguradora,
    )


def resposta(r: Any) -> tuple[int, Any]:
    return r.status_code, r.json() if r.content else None


@pytest.fixture
def token(portal: TestClient, tenant: uuid.UUID, equipe: dict[str, Pessoa]) -> str:
    return criar_no_portal(portal)


@pytest.mark.parametrize(
    "status, situacao, aprovada, esperado",
    [
        # o par segue pronto_para_envio enquanto a Youse espera documento (0064)
        (
            "pronto_para_envio",
            "faltam_documentos",
            "d.criado_em + interval '1 microsecond'",
            INDISPONIVEL,
        ),
        ("pronto_para_envio", "faltam_documentos", "d.criado_em", INDISPONIVEL),
        ("pronto_para_envio", "faltam_documentos", "NULL", INDISPONIVEL),
        # anexado depois da aprovação: fora da lista
        ("pronto_para_envio", "faltam_documentos", DEPOIS_DA_APROVACAO, (204, None)),
        # só a espera de documentos abre a exceção do par liberado
        ("pronto_para_envio", "revisao_manual", DEPOIS_DA_APROVACAO, INDISPONIVEL),
        ("em_analise", "revisao_manual", "NULL", (204, None)),
    ],
)
def test_portal_nao_remove_o_que_a_retomada_usa(
    portal: TestClient,
    token: str,
    owner_engine: Engine,
    raiz: Path,
    status: str,
    situacao: str,
    aprovada: str,
    esperado: tuple[int, Any],
) -> None:
    documento = enviar(portal, token, cartao()).json()["id"]
    _status(owner_engine, "excelsior", status)
    execucao(owner_engine, documento, situacao, aprovada)
    assert resposta(remover(portal, token, documento)) == esperado
    sobra = 1 if esperado == INDISPONIVEL else 0
    assert len(ids(owner_engine)) == len(arquivos(raiz)) == sobra
    removidos = "SELECT count(*) > 0 FROM pedido_historico WHERE observacao LIKE 'documento rem%'"
    assert sql(owner_engine, removidos) == [(not sobra,)]


def test_portal_remove_depois_da_reconciliacao(
    portal: TestClient, token: str, owner_engine: Engine
) -> None:
    documento = enviar(portal, token, cartao()).json()["id"]
    execucao(owner_engine, documento, "faltam_documentos", "NULL")
    assert resposta(remover(portal, token, documento)) == INDISPONIVEL
    sql(
        owner_engine,
        "UPDATE robo_execucoes SET reconciliada_em = now(),"
        " reconciliada_por = (SELECT id FROM usuarios LIMIT 1)",
    )
    assert remover(portal, token, documento).status_code == 204


def test_espera_de_um_pedido_nao_vale_nem_aparece_em_outro(
    portal: TestClient, token: str, owner_engine: Engine, raiz: Path
) -> None:
    documento = enviar(portal, token, cartao()).json()["id"]
    execucao(owner_engine, documento, "faltam_documentos", "NULL")
    novo = portal.post("/publico/pedidos", json=pedido(cnpj=CNPJ_B))
    assert novo.status_code == 201, novo.text
    outro = novo.json()["token"]
    # o token alheio recebe a mesma resposta de um documento que não existe
    alheio = resposta(remover(portal, outro, documento))
    assert alheio == resposta(remover(portal, outro, str(uuid.uuid4())))
    assert alheio == (422, {"detail": {"campo": "documento"}})
    assert len(ids(owner_engine)) == len(arquivos(raiz)) == 1
    dele = enviar(portal, outro, cartao()).json()["id"]
    assert remover(portal, outro, dele).status_code == 204


def test_documento_da_equipe_continua_invisivel_para_o_link(
    adm: TestClient, portal: TestClient, pedido_id: str, owner_engine: Engine
) -> None:
    documento = anexar(adm, owner_engine, pedido_id, cartao())
    execucao(owner_engine, documento, "faltam_documentos", "NULL")
    r = remover(portal, link(adm, pedido_id), documento)
    assert resposta(r) == (422, {"detail": {"campo": "documento"}})


def test_migracao_sobe_desce_e_sobe(
    portal: TestClient, token: str, owner_engine: Engine, raiz: Path
) -> None:
    funcao = (
        "SELECT p.prosrc, p.prosecdef, p.proconfig, p.proowner::regrole::text, p.proacl::text"
        " FROM pg_proc p WHERE p.oid = 'publico_remover_documento(bytea, uuid)'::regprocedure"
    )
    documento = enviar(portal, token, cartao()).json()["id"]
    execucao(owner_engine, documento, "faltam_documentos", "NULL")
    [nova] = sql(owner_engine, funcao)
    try:
        desce = _alembic("downgrade", "0094")
        assert desce.returncode == 0, desce.stderr
        [antiga] = sql(owner_engine, funcao)
    finally:
        sobe = _alembic("upgrade", "head")
    assert sobe.returncode == 0, sobe.stderr
    assert "remocao_indisponivel" in nova[0] and "remocao_indisponivel" not in antiga[0]
    # só o corpo muda: dono, SECURITY DEFINER, search_path e permissões são os de antes
    assert antiga[1:] == nova[1:]
    assert sql(owner_engine, funcao) == [nova]
    assert resposta(remover(portal, token, documento)) == INDISPONIVEL


FUNCAO = (
    "SELECT pg_get_functiondef(p.oid), p.proowner::regrole::text, p.proacl::text"
    " FROM pg_proc p WHERE p.oid = 'publico_remover_documento(bytea, uuid)'::regprocedure"
)


@pytest.mark.parametrize("situacao", ["pendente", "rodando"])
@pytest.mark.parametrize("fim", ["previa_pronta", "erro"])
def test_portal_espera_o_robo_terminar(
    portal: TestClient, token: str, owner_engine: Engine, raiz: Path, situacao: str, fim: str
) -> None:
    documento = enviar(portal, token, cartao()).json()["id"]
    # fora de pronto_para_envio, que já recusa sozinho (#538): aqui quem barra é o robô
    sql(owner_engine, "UPDATE pedido_seguradoras SET status = 'em_analise'")
    execucao(owner_engine, documento, situacao, "NULL")
    assert resposta(remover(portal, token, documento)) == INDISPONIVEL
    assert len(ids(owner_engine)) == len(arquivos(raiz)) == 1
    # documento que não existe continua com a resposta dele
    inexistente = resposta(remover(portal, token, str(uuid.uuid4())))
    assert inexistente == (422, {"detail": {"campo": "documento"}})
    previa = (
        ", previa = '[]', dados_sha256 = sha256('a'), previa_sha256 = sha256('b'),"
        " config_versao = 1, expira_em = now() + interval '1 hour'"
    )
    sql(
        owner_engine,
        "UPDATE robo_execucoes SET situacao = :s, trava_dono = NULL, trava_ate = NULL,"
        f" concluido_em = now(){previa if fim == 'previa_pronta' else ''}",
        s=fim,
    )
    assert remover(portal, token, documento).status_code == 204
    assert ids(owner_engine) == set() and arquivos(raiz) == []


def test_robo_de_outro_pedido_ou_inquilino_nao_interfere(
    portal: TestClient,
    token: str,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    tenant: uuid.UUID,
) -> None:
    documento = enviar(portal, token, cartao()).json()["id"]
    vizinho = portal.post("/publico/pedidos", json=pedido(cnpj=CNPJ_B)).json()["token"]
    execucao(owner_engine, enviar(portal, vizinho, cartao()).json()["id"], "pendente", "NULL")
    # o mesmo CNPJ no outro inquilino, criado pelo portal dele
    outro = equipe["gestor_t2"].tenant
    sql(
        owner_engine,
        "INSERT INTO seguradora_config (tenant_id, seguradora, requisitos)"
        " SELECT :o, seguradora, requisitos FROM seguradora_config WHERE tenant_id = :t",
        o=outro,
        t=tenant,
    )
    sql(owner_engine, "UPDATE portal_inquilino SET tenant_id = :o", o=outro)
    alheio = enviar(portal, criar_no_portal(portal), cartao()).json()["id"]
    sql(owner_engine, "UPDATE portal_inquilino SET tenant_id = :t", t=tenant)
    execucao(owner_engine, alheio, "rodando", "NULL")
    assert sql(owner_engine, "SELECT count(DISTINCT tenant_id) FROM robo_execucoes") == [(2,)]
    # nem aparece: documento de fora responde como inexistente
    assert resposta(remover(portal, token, alheio)) == (422, {"detail": {"campo": "documento"}})
    assert remover(portal, token, documento).status_code == 204


def test_documento_da_equipe_nao_revela_o_robo(
    adm: TestClient, portal: TestClient, pedido_id: str, owner_engine: Engine
) -> None:
    documento = anexar(adm, owner_engine, pedido_id, cartao())
    execucao(owner_engine, documento, "rodando", "NULL")
    r = remover(portal, link(adm, pedido_id), documento)
    assert resposta(r) == (422, {"detail": {"campo": "documento"}})


def _par_na_fila(owner: Engine) -> str:
    [(par,)] = sql(owner, "UPDATE pedido_seguradoras SET status = 'pronto_para_envio' RETURNING id")
    return str(par)


def test_execucao_nascendo_segura_a_remocao(
    portal: TestClient,
    token: str,
    owner_engine: Engine,
    app_engine: Engine,
    raiz: Path,
    equipe: dict[str, Pessoa],
) -> None:
    """Disparo ainda sem commit: a remoção espera e então vê a execução."""
    documento = enviar(portal, token, cartao()).json()["id"]
    par = _par_na_fila(owner_engine)
    with ThreadPoolExecutor(1) as grupo:
        with app_engine.begin() as conn:
            contexto(conn, equipe["gestor"].tenant, equipe["gestor"].token)
            conn.execute(text("SELECT cadastro_disparar_robo(:p)"), {"p": par})
            remocao = grupo.submit(remover, portal, token, documento)
            with pytest.raises(TimeoutError):
                remocao.result(timeout=0.5)
        assert resposta(remocao.result(timeout=20)) == INDISPONIVEL
    assert len(ids(owner_engine)) == len(arquivos(raiz)) == 1


def test_disparo_espera_a_remocao_aberta(
    portal: TestClient,
    token: str,
    owner_engine: Engine,
    app_engine: Engine,
    publico_engine: Engine,
    equipe: dict[str, Pessoa],
) -> None:
    """Remoção ainda sem commit: liberação e execução só vêm depois, já com a lista nova."""
    documento = enviar(portal, token, cartao()).json()["id"]
    [(par,)] = sql(owner_engine, "UPDATE pedido_seguradoras SET status = 'em_analise' RETURNING id")

    def disparar() -> None:
        with app_engine.begin() as conn:
            contexto(conn, equipe["gestor"].tenant, equipe["gestor"].token)
            conn.execute(
                text("SELECT cadastro_mudar_status(:p, 'pronto_para_envio', NULL)"), {"p": par}
            )
            conn.execute(text("SELECT cadastro_disparar_robo(:p)"), {"p": par})

    with ThreadPoolExecutor(1) as grupo:
        with publico_engine.begin() as conn:
            conn.execute(
                text("SELECT publico_remover_documento(:h, :d)"),
                {"h": hash_token(token), "d": documento},
            )
            disparo = grupo.submit(disparar)
            with pytest.raises(TimeoutError):
                disparo.result(timeout=0.5)
        disparo.result(timeout=20)
    assert ids(owner_engine) == set()
    assert sql(owner_engine, "SELECT situacao FROM robo_execucoes") == [("pendente",)]


def test_migracao_0106_sobe_desce_e_sobe(
    portal: TestClient, token: str, owner_engine: Engine, raiz: Path
) -> None:
    documento = enviar(portal, token, cartao()).json()["id"]
    execucao(owner_engine, documento, "pendente", "NULL")
    [nova] = sql(owner_engine, FUNCAO)
    try:
        assert _alembic("downgrade", "0104").returncode == 0
        [antiga] = sql(owner_engine, FUNCAO)
        assert "metlife_acoes" in nova[0] and "metlife_acoes" not in antiga[0]
        assert "remocao_indisponivel" in antiga[0]
        # dono, permissões e cabeçalho (SECURITY DEFINER, search_path) são os de antes
        assert antiga[1:] == nova[1:]
        assert antiga[0].split("$function$")[0] == nova[0].split("$function$")[0]
    finally:
        sobe = _alembic("upgrade", "head")
    assert sobe.returncode == 0, sobe.stderr
    assert sql(owner_engine, FUNCAO) == [nova]
    assert resposta(remover(portal, token, documento)) == INDISPONIVEL


def _status(owner: Engine, seguradora: str, status: str) -> None:
    sql(
        owner,
        "UPDATE pedido_seguradoras SET status = CAST(:s AS status_pedido_seguradora)"
        " WHERE seguradora = :g",
        s=status,
        g=seguradora,
    )


def test_portal_nao_remove_de_pedido_liberado(
    portal: TestClient, token: str, owner_engine: Engine, raiz: Path
) -> None:
    documento = enviar(portal, token, cartao()).json()["id"]
    _status(owner_engine, "excelsior", "pronto_para_envio")
    assert resposta(remover(portal, token, documento)) == INDISPONIVEL
    assert ids(owner_engine) == {documento} and len(arquivos(raiz)) == 1
    removidos = "SELECT count(*) FROM pedido_historico WHERE observacao LIKE 'documento rem%'"
    assert sql(owner_engine, removidos) == [(0,)]
    # documento que não existe continua com a resposta dele
    inexistente = resposta(remover(portal, token, str(uuid.uuid4())))
    assert inexistente == (422, {"detail": {"campo": "documento"}})


@pytest.mark.parametrize("status", ["solicitado", "em_analise", "pendente"])
def test_portal_remove_com_o_par_em_outro_estado_aberto(
    portal: TestClient, token: str, owner_engine: Engine, raiz: Path, status: str
) -> None:
    documento = enviar(portal, token, cartao()).json()["id"]
    _status(owner_engine, "excelsior", status)
    assert remover(portal, token, documento).status_code == 204
    assert ids(owner_engine) == set() and arquivos(raiz) == []


@pytest.mark.parametrize("liberado", ["excelsior", "mapfre"])
def test_um_par_liberado_basta_para_recusar(
    portal: TestClient,
    tenant: uuid.UUID,
    equipe: dict[str, Pessoa],
    owner_engine: Engine,
    raiz: Path,
    liberado: str,
) -> None:
    token = criar_no_portal(portal, ("excelsior", "mapfre"))
    documento = enviar(portal, token, cartao()).json()["id"]
    _status(owner_engine, liberado, "pronto_para_envio")
    assert sql(owner_engine, "SELECT count(*), count(DISTINCT status) FROM pedido_seguradoras") == [
        (2, 2)
    ]
    assert resposta(remover(portal, token, documento)) == INDISPONIVEL
    assert ids(owner_engine) == {documento} and len(arquivos(raiz)) == 1


def test_youse_aprovado_fica_e_anexado_depois_sai(
    portal: TestClient,
    tenant: uuid.UUID,
    equipe: dict[str, Pessoa],
    owner_engine: Engine,
    raiz: Path,
) -> None:
    sql(
        owner_engine,
        "INSERT INTO seguradora_config (tenant_id, seguradora, requisitos)"
        " SELECT tenant_id, 'youse', requisitos FROM seguradora_config"
        " WHERE tenant_id = :t AND seguradora = 'bradesco'",
        t=tenant,
    )
    token = criar_no_portal(portal, ("youse", "mapfre"))
    aprovado = enviar(portal, token, cartao()).json()["id"]
    a_mais = enviar(portal, token, cartao() + b"\n").json()["id"]
    _status(owner_engine, "youse", "pronto_para_envio")
    # a execução da Youse só nasce com o serviço batendo (0064)
    sql(
        owner_engine,
        "INSERT INTO robo_batimentos (robo, resultado, ultimo_em) VALUES ('youse', 'ok', now())",
    )
    # aprovada entre os dois anexos
    execucao(owner_engine, a_mais, "faltam_documentos", DEPOIS_DA_APROVACAO, "youse")
    # outra seguradora liberada no mesmo pedido segura os dois
    _status(owner_engine, "mapfre", "pronto_para_envio")
    assert resposta(remover(portal, token, a_mais)) == INDISPONIVEL
    assert ids(owner_engine) == {aprovado, a_mais} and len(arquivos(raiz)) == 2
    _status(owner_engine, "mapfre", "em_analise")
    assert resposta(remover(portal, token, aprovado)) == INDISPONIVEL
    assert remover(portal, token, a_mais).status_code == 204
    assert ids(owner_engine) == {aprovado} and len(arquivos(raiz)) == 1


def test_execucao_reconciliada_nao_solta_o_par_liberado(
    portal: TestClient, token: str, owner_engine: Engine, raiz: Path
) -> None:
    documento = enviar(portal, token, cartao()).json()["id"]
    _status(owner_engine, "excelsior", "pronto_para_envio")
    execucao(owner_engine, documento, "faltam_documentos", DEPOIS_DA_APROVACAO)
    sql(
        owner_engine,
        "UPDATE robo_execucoes SET reconciliada_em = now(),"
        " reconciliada_por = (SELECT id FROM usuarios LIMIT 1)",
    )
    assert resposta(remover(portal, token, documento)) == INDISPONIVEL
    assert ids(owner_engine) == {documento} and len(arquivos(raiz)) == 1


def test_liberado_de_outra_corretora_nao_interfere(
    portal: TestClient, token: str, owner_engine: Engine
) -> None:
    documento = enviar(portal, token, cartao()).json()["id"]
    _status(owner_engine, "excelsior", "pronto_para_envio")
    vizinho = portal.post("/publico/pedidos", json=pedido(cnpj=CNPJ_B)).json()["token"]
    dele = enviar(portal, vizinho, cartao()).json()["id"]
    # de fora, dos dois lados, responde como inexistente
    alheio = (422, {"detail": {"campo": "documento"}})
    assert resposta(remover(portal, vizinho, documento)) == alheio
    assert resposta(remover(portal, token, dele)) == alheio
    assert remover(portal, vizinho, dele).status_code == 204
    assert ids(owner_engine) == {documento}


def test_documento_da_equipe_nao_revela_a_liberacao(
    adm: TestClient, portal: TestClient, pedido_id: str, owner_engine: Engine
) -> None:
    documento = anexar(adm, owner_engine, pedido_id, cartao())
    token = link(adm, pedido_id)
    aceitar(portal, token, ["excelsior", "mapfre"])
    assert preparar(adm, str(pares(adm, pedido_id)["excelsior"]["id"])).status_code == 200
    r = remover(portal, token, documento)
    assert resposta(r) == (422, {"detail": {"campo": "documento"}})


def test_migracao_0109_sobe_desce_e_sobe(
    portal: TestClient, token: str, owner_engine: Engine, raiz: Path
) -> None:
    documento = enviar(portal, token, cartao()).json()["id"]
    _status(owner_engine, "excelsior", "pronto_para_envio")
    [nova] = sql(owner_engine, FUNCAO)
    try:
        assert _alembic("downgrade", "0106").returncode == 0
        [antiga] = sql(owner_engine, FUNCAO)
        assert "pronto_para_envio" in nova[0] and "pronto_para_envio" not in antiga[0]
        assert "metlife_acoes" in antiga[0]
        # dono, permissões e cabeçalho (SECURITY DEFINER, search_path) são os de antes
        assert antiga[1:] == nova[1:]
        assert antiga[0].split("$function$")[0] == nova[0].split("$function$")[0]
    finally:
        sobe = _alembic("upgrade", "head")
    assert sobe.returncode == 0, sobe.stderr
    assert sql(owner_engine, FUNCAO) == [nova]
    assert resposta(remover(portal, token, documento)) == INDISPONIVEL
