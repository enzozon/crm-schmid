"""Conferência MetLife com sessão real e RLS; apenas dados sintéticos."""

import json
import re
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app.publico.aceite import sha256_aceite
from app.publico.pedido import hash_token
from app.robos.batimento import bater
from app.robos.metlife_worker import preparar_um, processar_acao
from tests.test_producao_db import Pessoa, entrar
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import PDF, arquivos, enviar, interno, remover
from tests.test_publico_documentos import raiz as raiz
from tests.test_publico_pedido import pedido
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites


def test_conferencia_metlife_preserva_rls_e_nao_altera_status(
    portal: TestClient,
    tenant: UUID,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
) -> None:
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO seguradora_config (tenant_id,seguradora,requisitos) "
                "VALUES (:t,'metlife',CAST(:r AS jsonb))"
            ),
            {"t": tenant, "r": json.dumps({"campos": [], "documentos": []})},
        )
    payload = pedido(seguradoras=("metlife",))
    payload["aceite"]["texto_sha256"] = sha256_aceite(["MetLife"])
    criado = portal.post("/publico/pedidos", json=payload)
    assert criado.status_code == 201, criado.text
    with owner_engine.connect() as conn:
        id, status = conn.execute(
            text(
                "SELECT pedido_id,status::text FROM pedido_seguradoras "
                "WHERE tenant_id=:t AND seguradora='metlife'"
            ),
            {"t": tenant},
        ).one()
    rota = f"/cadastros/pedidos/{id}/metlife/conferencia"
    for papel in ("gestor", "administrativo"):
        resposta = interno(equipe[papel]).get(rota)
        assert resposta.status_code == 200, resposta.text
        assert resposta.headers["cache-control"] == "no-store"
        assert resposta.json()["envio_real_habilitado"] is False
        assert "PJ_cnpj" in resposta.json()["campos_mapeados"]
        assert "11222333000181" not in resposta.text
    assert interno(equipe["comercial"]).get(rota).status_code == 403
    fora = interno(equipe["gestor_t2"]).get(rota)
    assert (fora.status_code, fora.json()) == (404, {"detail": "Sem permissão"})
    with owner_engine.connect() as conn:
        assert (
            conn.execute(
                text(
                    "SELECT status::text FROM pedido_seguradoras "
                    "WHERE tenant_id=:t AND pedido_id=:id"
                ),
                {"t": tenant, "id": id},
            ).scalar_one()
            == status
        )


# Continuação: fila comum, worker e ações sem navegador.


def criar_metlife(portal: TestClient, tenant: UUID, engine: Engine) -> UUID:
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO seguradora_config (tenant_id,seguradora,requisitos) "
                "VALUES (:t,'metlife',CAST(:r AS jsonb))"
            ),
            {"t": tenant, "r": json.dumps({"campos": [], "documentos": []})},
        )
    payload = pedido(seguradoras=("metlife",))
    payload["aceite"]["texto_sha256"] = sha256_aceite(["MetLife"])
    assert portal.post("/publico/pedidos", json=payload).status_code == 201
    with engine.begin() as conn:
        return UUID(
            str(
                conn.execute(
                    text(
                        "UPDATE pedido_seguradoras SET status='pronto_para_envio' "
                        "WHERE tenant_id=:t AND seguradora='metlife' RETURNING id"
                    ),
                    {"t": tenant},
                ).scalar_one()
            )
        )


def test_fila_worker_dados_e_isolamento(
    portal: TestClient,
    tenant: UUID,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
) -> None:
    par = criar_metlife(portal, tenant, owner_engine)
    gestor = interno(equipe["gestor"])
    admin = interno(equipe["administrativo"])
    outra = interno(equipe["gestor_t2"])
    rota = f"/cadastros/pares/{par}/metlife"
    assert gestor.post(f"/cadastros/pares/{par}/robo").json() == {"detail": "robo_parado"}
    bater(owner_engine, "metlife", "ok")
    assert gestor.get(rota + "/dados").json() == {"versao": 0, "dados": {}}
    dados = {"versao": 0, "dados": {"dados_pj": {"PJ_banco": "Banco Fictício"}}}
    fonte = gestor.get(rota + "/estado").json()["fonte"]
    assert gestor.put(rota + "/dados", json=dados).json() == {"versao": 1}
    assert gestor.get(rota + "/estado").json()["fonte"] != fonte
    assert gestor.put(rota + "/dados", json=dados).status_code == 409
    assert admin.get(rota + "/dados").status_code == 403
    assert outra.get(rota + "/dados").status_code == 404
    assert outra.get(rota + "/estado").status_code == 404
    assert admin.post(f"/cadastros/pares/{par}/robo").status_code == 201
    assert preparar_um(owner_engine) == "revisao_manual"
    assert preparar_um(owner_engine) is None
    previa = gestor.get(f"/cadastros/pares/{par}/previa").json()
    assert previa["situacao"] == "revisao_manual"
    assert gestor.get("/robos/metlife/fila").status_code == 200
    assert (
        next(c for c in gestor.get("/robos").json() if c["robo"] == "metlife")["envio_real"]
        is False
    )


def test_acoes_locais_cancelamento_expiracao_e_bloqueio_portal(
    portal: TestClient,
    tenant: UUID,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
) -> None:
    par = criar_metlife(portal, tenant, owner_engine)
    bater(owner_engine, "metlife", "ok")
    gestor = interno(equipe["gestor"])
    rota = f"/cadastros/pares/{par}/metlife"
    fonte = gestor.get(rota + "/estado").json()["fonte"]
    payload = {"acao": "validar_documentos", "versao_fonte": fonte}
    job = gestor.post(rota + "/acoes", json=payload)
    assert job.status_code == 202, job.text
    assert gestor.post(rota + "/acoes", json=payload).status_code == 409
    with owner_engine.begin() as conn:
        with pytest.raises(DBAPIError, match="robo_em_execucao"), conn.begin_nested():
            conn.execute(
                text(
                    "UPDATE pedidos_cadastro SET contato_nome='Ficticio' WHERE id="
                    "(SELECT pedido_id FROM pedido_seguradoras WHERE id=:p)"
                ),
                {"p": par},
            )
    assert processar_acao(owner_engine) == "concluida"
    assert processar_acao(owner_engine) is None
    estado = gestor.get(rota + "/estado").json()
    assert estado["acoes"][0]["resultado"]["situacao"] == "documentacao_pendente"
    assert gestor.get(rota + f"/acoes/{job.json()['id']}/arquivo").status_code == 404
    for acao in ("gerar", "enviar_documentos", "acompanhar"):
        assert gestor.post(rota + "/acoes", json={**payload, "acao": acao}).json() == {
            "detail": "homologacao_metlife_pendente"
        }
    cancelar = gestor.post(rota + "/acoes", json=payload).json()["id"]
    from app.robos.metlife_rotas import router as metlife_router

    cancelar_local = metlife_router.url_path_for("cancelar", par_id=str(par), acao_id=cancelar)
    assert gestor.post(str(cancelar_local)).status_code == 204
    assert processar_acao(owner_engine) is None
    with owner_engine.begin() as conn:
        with pytest.raises(DBAPIError, match="homologacao_metlife_pendente"), conn.begin_nested():
            conn.execute(
                text(
                    "UPDATE seguradora_config SET envio_real_ativo=true "
                    "WHERE tenant_id=:t AND seguradora='metlife'"
                ),
                {"t": tenant},
            )
        with pytest.raises(DBAPIError, match="homologacao_metlife_pendente"), conn.begin_nested():
            conn.execute(
                text(
                    "INSERT INTO metlife_acoes(tenant_id,par_id,usuario_id,acao,fonte,parametros)"
                    " VALUES(:t,:p,:u,'gerar',:f,'{}')"
                ),
                {"t": tenant, "p": par, "u": equipe["gestor"].id, "f": fonte},
            )
    assert (
        gestor.put("/cadastros/config/metlife/robo", json={"envio_real_ativo": True}).status_code
        == 409
    )


def test_migracao_metlife_sobe_desce_sobe(owner_engine: Engine, limpa_auth: None) -> None:
    from tests.test_cadastro_db import _alembic

    descida = _alembic("downgrade", "0068")
    assert descida.returncode == 0, descida.stderr
    subida = _alembic("upgrade", "head")
    assert subida.returncode == 0, subida.stderr
    # Reproduz o problema após roundtrip: a constraint não pode continuar vetando MetLife.
    bater(owner_engine, "metlife", "ok")
    with owner_engine.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM robo_batimentos WHERE robo='metlife'")) == 1


def test_download_metlife_integridade_auditoria_e_tenant(
    portal: TestClient,
    tenant: UUID,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
) -> None:
    import hashlib

    from app.robos.metlife_executor import pasta_par

    par = criar_metlife(portal, tenant, owner_engine)
    gestor = interno(equipe["gestor"])
    fonte = gestor.get(f"/cadastros/pares/{par}/metlife/estado").json()["fonte"]
    job = uuid4()
    conteudo = b"X-Unsent: 1\r\n\r\nRascunho ficticio"
    meta = {
        "situacao": "rascunho_criado",
        "arquivo_tipo": "eml",
        "tamanho": len(conteudo),
        "arquivo_sha256": hashlib.sha256(conteudo).hexdigest(),
    }
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO metlife_acoes(id,tenant_id,par_id,usuario_id,acao,fonte,"
                "parametros,situacao,resultado) VALUES(:id,:t,:p,:u,'rascunho_provisionamento',"
                ":f,'{}','concluida',CAST(:r AS jsonb))"
            ),
            {
                "id": job,
                "t": tenant,
                "p": par,
                "u": equipe["gestor"].id,
                "r": json.dumps(meta),
                "f": fonte,
            },
        )
    caminho = pasta_par(tenant, par) / (str(job) + ".eml")
    caminho.write_bytes(conteudo)
    rota = f"/cadastros/pares/{par}/metlife/acoes/{job}/arquivo"
    gestor = interno(equipe["gestor"])
    r = gestor.get(rota)
    assert r.status_code == 200 and r.content == conteudo
    assert r.headers["cache-control"] == "no-store"
    assert interno(equipe["administrativo"]).get(rota).status_code == 403
    assert interno(equipe["gestor_t2"]).get(rota).status_code == 404
    caminho.write_bytes(b"alterado")
    assert gestor.get(rota).status_code == 409
    with owner_engine.connect() as conn:
        assert (
            conn.scalar(
                text(
                    "SELECT count(*) FROM metlife_auditoria "
                    "WHERE tenant_id=:t AND par_id=:p AND acao='baixar_artefato'"
                ),
                {"t": tenant, "p": par},
            )
            == 1
        )

    # A fonte também é conferida, para não baixar rascunho antigo após alteração.
    caminho.write_bytes(conteudo)
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE pedidos_cadastro SET susep='SUSEP-EDITADA' WHERE id="
                "(SELECT pedido_id FROM pedido_seguradoras WHERE id=:p)"
            ),
            {"p": par},
        )
    assert gestor.get(rota).json() == {"detail": "hash_divergente"}
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE pedidos_cadastro SET documentos_expurgados_em=now() WHERE id="
                "(SELECT pedido_id FROM pedido_seguradoras WHERE id=:p)"
            ),
            {"p": par},
        )
    assert gestor.get(rota).status_code == 404
    from app.robos.metlife_retencao import expurgar

    assert expurgar(owner_engine, 6, 12) == 1
    assert not caminho.parent.exists()


def test_worker_metlife_expirado_nao_repete_acao(
    portal: TestClient,
    tenant: UUID,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
) -> None:
    par = criar_metlife(portal, tenant, owner_engine)
    bater(owner_engine, "metlife", "ok")
    gestor = interno(equipe["gestor"])
    rota = f"/cadastros/pares/{par}/metlife"
    fonte = gestor.get(rota + "/estado").json()["fonte"]
    job = gestor.post(rota + "/acoes", json={"acao": "validar_documentos", "versao_fonte": fonte})
    assert job.status_code == 202
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE metlife_acoes SET situacao='rodando',dono=gen_random_uuid(),"
                "trava_ate=now()-interval '1 second' WHERE id=:i"
            ),
            {"i": UUID(job.json()["id"])},
        )
    assert processar_acao(owner_engine) is None
    atual = gestor.get(rota + "/estado").json()["acoes"][0]
    assert (atual["situacao"], atual["motivo"]) == ("erro", "lease_vencida")


def test_dois_workers_metlife_reivindicam_uma_vez(
    portal: TestClient,
    tenant: UUID,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    par = criar_metlife(portal, tenant, owner_engine)
    bater(owner_engine, "metlife", "ok")
    gestor = interno(equipe["gestor"])
    rota = f"/cadastros/pares/{par}/metlife"
    fonte = gestor.get(rota + "/estado").json()["fonte"]
    assert (
        gestor.post(
            rota + "/acoes", json={"acao": "validar_documentos", "versao_fonte": fonte}
        ).status_code
        == 202
    )
    iniciou, liberar = Event(), Event()
    chamadas = []

    class Falso:
        def __init__(self, *args: Any) -> None:
            pass

        def executar(self, *args: Any) -> dict[str, str]:
            chamadas.append(1)
            iniciou.set()
            assert liberar.wait(15)
            return {"situacao": "documentacao_pendente"}

    with ThreadPoolExecutor(max_workers=2) as pool:
        primeiro = pool.submit(processar_acao, owner_engine, Falso)
        assert iniciou.wait(15)
        try:
            segundo = pool.submit(processar_acao, owner_engine, Falso)
            assert segundo.result(timeout=10) is None
        finally:
            liberar.set()
        assert primeiro.result(timeout=10) == "concluida"
    assert chamadas == [1]


def _acao(
    engine: Engine, tenant: UUID, par: UUID, usuario: UUID, colunas: str, valores: str
) -> UUID:
    with engine.begin() as conn:
        return UUID(
            str(
                conn.execute(
                    text(
                        "INSERT INTO metlife_acoes(tenant_id,par_id,usuario_id,acao,fonte,"
                        f"parametros,{colunas}) VALUES(:t,:p,:u,'validar_documentos',:f,'{{}}',"
                        f"{valores}) RETURNING id"
                    ),
                    {"t": tenant, "p": par, "u": usuario, "f": "0" * 64},
                ).scalar_one()
            )
        )


@pytest.mark.parametrize(
    ("colunas", "valores", "motivo"),
    [
        ("criado_em", "now()-interval '25 hours'", "acao_expirada"),
        (
            "situacao,dono,trava_ate",
            "'rodando',gen_random_uuid(),now()-interval '1 minute'",
            "lease_vencida",
        ),
    ],
)
def test_acao_orfa_nao_trava_o_expurgo_diario(
    portal: TestClient,
    tenant: UUID,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    colunas: str,
    valores: str,
    motivo: str,
) -> None:
    from app.cadastros.expurgo import expurgar_tudo

    monkeypatch.setenv("CRM_RAIZ", str(tmp_path))
    par = criar_metlife(portal, tenant, owner_engine)
    with owner_engine.begin() as conn:
        pedido_id = conn.scalar(
            text("SELECT pedido_id FROM pedido_seguradoras WHERE id=:p"), {"p": par}
        )
        # Encerrado há mais de 12 meses: sai por cadastro_expurgar_socios; o documento
        # vencido sai por cadastro_expurgar_documentos.
        conn.execute(
            text(
                "UPDATE pedido_seguradoras SET status='cancelado',"
                "atualizado_em=now()-interval '13 months' WHERE id=:p"
            ),
            {"p": par},
        )
        conn.execute(
            text(
                "INSERT INTO pedido_documentos(tenant_id,pedido_id,tipo,storage_chave,sha256,"
                "tamanho,mime,situacao,excluir_em) VALUES(:t,:c,'contrato_social',:k,"
                "sha256('ficticio'),8,'application/pdf','ok',now()-interval '1 day')"
            ),
            {"t": tenant, "c": pedido_id, "k": f"{tenant}/{pedido_id}"},
        )
        assert conn.scalar(
            text("SELECT count(*) FROM pedido_socios WHERE pedido_id=:c"), {"c": pedido_id}
        )
    acao = _acao(owner_engine, tenant, par, equipe["gestor"].id, colunas, valores)

    assert expurgar_tudo(owner_engine)[0] == 1

    with owner_engine.connect() as conn:
        assert conn.execute(
            text("SELECT situacao,motivo FROM metlife_acoes WHERE id=:a"), {"a": acao}
        ).one() == ("erro", motivo)
        assert conn.scalar(
            text("SELECT socios_expurgados_em IS NOT NULL FROM pedidos_cadastro WHERE id=:c"),
            {"c": pedido_id},
        )


def test_congelamento_vale_para_o_papel_comercial(
    portal: TestClient,
    tenant: UUID,
    owner_engine: Engine,
    app_engine: Engine,
    equipe: dict[str, Pessoa],
) -> None:
    par = criar_metlife(portal, tenant, owner_engine)
    _acao(owner_engine, tenant, par, equipe["gestor"].id, "situacao", "'pendente'")
    # crm_app não tem DML direto nas tabelas congeladas; uma tabela descartável com o mesmo
    # gatilho mostra o que a função enxerga na sessão do comercial.
    with owner_engine.begin() as conn:
        pedido_id = conn.scalar(
            text("SELECT pedido_id FROM pedido_seguradoras WHERE id=:p"), {"p": par}
        )
        conn.execute(text("CREATE TABLE teste_congelar(tenant_id uuid,pedido_id uuid)"))
        conn.execute(text("GRANT INSERT ON teste_congelar TO crm_app"))
        conn.execute(
            text(
                "CREATE TRIGGER t BEFORE INSERT ON teste_congelar "
                "FOR EACH ROW EXECUTE FUNCTION metlife_congelar_edicao()"
            )
        )
    try:
        with app_engine.connect() as conn, conn.begin():
            entrar(conn, equipe["comercial"])
            with pytest.raises(DBAPIError, match="robo_em_execucao"):
                conn.execute(
                    text("INSERT INTO teste_congelar VALUES(:t,:c)"), {"t": tenant, "c": pedido_id}
                )
    finally:
        with owner_engine.begin() as conn:
            conn.execute(text("DROP TABLE teste_congelar"))


def test_lease_vencida_encerra_execucao_metlife(
    portal: TestClient, tenant: UUID, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    from app.robos.finalizar import reivindicar

    par = criar_metlife(portal, tenant, owner_engine)
    bater(owner_engine, "metlife", "ok")
    inserir = text(
        "INSERT INTO robo_execucoes(tenant_id,par_id,etapa,situacao,trava_dono,trava_ate,"
        "intencao_clique_em,previa_execucao_id,aprovada_por,aprovada_em,aprovada_hash) "
        "VALUES(:t,:p,'finalizar','rodando',gen_random_uuid(),now()-interval '1 minute',"
        "now()-interval '2 minutes',:previa,:u,now(),sha256('ficticio')) RETURNING id"
    )
    with owner_engine.begin() as conn:
        previa = conn.scalar(
            text(
                "INSERT INTO robo_execucoes(tenant_id,par_id,situacao) "
                "VALUES(:t,:p,'erro') RETURNING id"
            ),
            {"t": tenant, "p": par},
        )
        valores = {"t": tenant, "p": par, "previa": previa, "u": equipe["gestor"].id}
        with pytest.raises(DBAPIError, match="homologacao_metlife_pendente"), conn.begin_nested():
            conn.execute(inserir, valores)
        # Só a entrada é impossível hoje; o encerramento tem de funcionar.
        conn.execute(text("ALTER TABLE robo_execucoes DISABLE TRIGGER metlife_finalizar_bloqueado"))
        execucao = conn.scalar(inserir, valores)
        conn.execute(text("ALTER TABLE robo_execucoes ENABLE TRIGGER metlife_finalizar_bloqueado"))
        with pytest.raises(DBAPIError, match="homologacao_metlife_pendente"), conn.begin_nested():
            conn.execute(
                text("UPDATE robo_execucoes SET trava_ate=now()+interval '1 hour' WHERE id=:e"),
                {"e": execucao},
            )
        conn.execute(
            text(
                "UPDATE pedidos_cadastro SET documentos_expurgados_em=now() WHERE id="
                "(SELECT pedido_id FROM pedido_seguradoras WHERE id=:p)"
            ),
            {"p": par},
        )

    assert reivindicar(owner_engine, uuid4(), seguradora="metlife") is None

    with owner_engine.connect() as conn:
        assert conn.execute(
            text("SELECT situacao,motivo FROM robo_execucoes WHERE id=:e"), {"e": execucao}
        ).one() == ("envio_indeterminado", "lease_vencida")


def test_preparo_de_par_expurgado_termina_bloqueado(
    portal: TestClient, tenant: UUID, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    par = criar_metlife(portal, tenant, owner_engine)
    bater(owner_engine, "metlife", "ok")
    assert interno(equipe["gestor"]).post(f"/cadastros/pares/{par}/robo").status_code == 201
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE pedidos_cadastro SET documentos_expurgados_em=now() WHERE id="
                "(SELECT pedido_id FROM pedido_seguradoras WHERE id=:p)"
            ),
            {"p": par},
        )
    assert preparar_um(owner_engine) == "bloqueado"


def test_seguradora_tem_robo_preserva_robos_de_outras_migracoes(
    owner_engine: Engine, limpa_auth: None
) -> None:
    from tests.test_cadastro_db import _alembic

    def corpo() -> str:
        with owner_engine.connect() as conn:
            return str(
                conn.scalar(
                    text("SELECT pg_get_functiondef('seguradora_tem_robo(text)'::regprocedure)")
                )
            )

    com_metlife = corpo()
    assert _alembic("downgrade", "0068").returncode == 0
    original = corpo()
    outro = original.replace("'youse')", "'youse', 'ficticia')")
    assert outro != original and "metlife" not in original
    try:
        with owner_engine.begin() as conn:
            conn.exec_driver_sql(outro)
        subida = _alembic("upgrade", "head")
        assert subida.returncode == 0, subida.stderr
        assert "'ficticia'" in corpo() and "'metlife'" in corpo()
        descida = _alembic("downgrade", "0068")
        assert descida.returncode == 0, descida.stderr
        assert corpo() == outro
    finally:
        with owner_engine.begin() as conn:
            conn.exec_driver_sql(original)
        assert _alembic("upgrade", "head").returncode == 0
    assert corpo() == com_metlife


@pytest.mark.parametrize("destino", [None, "provisionamento@exemplo.invalid"])
def test_destinatario_do_provisionamento_vem_da_config(
    portal: TestClient,
    tenant: UUID,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    destino: str | None,
) -> None:
    par = criar_metlife(portal, tenant, owner_engine)
    bater(owner_engine, "metlife", "ok")
    if destino:
        with owner_engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE seguradora_config SET valores_fixos=CAST(:v AS jsonb) "
                    "WHERE tenant_id=:t AND seguradora='metlife'"
                ),
                {"t": tenant, "v": json.dumps({"destinatario_provisionamento": destino})},
            )
    gestor = interno(equipe["gestor"])
    rota = f"/cadastros/pares/{par}/metlife"
    fonte = gestor.get(rota + "/estado").json()["fonte"]
    pedir = {"acao": "rascunho_provisionamento", "versao_fonte": fonte}
    assert gestor.post(rota + "/acoes", json=pedir).status_code == 202
    recebidos = []

    class Falso:
        def __init__(self, *args: Any) -> None:
            pass

        def executar(self, *args: Any) -> dict[str, str]:
            recebidos.append(args[-1])
            if args[-1] is None:
                raise ValueError("destinatario_provisionamento_pendente")
            return {"situacao": "rascunho_criado"}

    assert processar_acao(owner_engine, Falso) == ("concluida" if destino else "bloqueada")
    assert recebidos == [destino]
    motivo = gestor.get(rota + "/estado").json()["acoes"][0]["motivo"]
    assert motivo == (None if destino else "destinatario_provisionamento_pendente")


def test_conferencia_usa_complemento_salvo(
    portal: TestClient,
    tenant: UUID,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
) -> None:
    par = criar_metlife(portal, tenant, owner_engine)
    with owner_engine.connect() as conn:
        pedido_id = conn.execute(
            text("SELECT pedido_id FROM pedido_seguradoras WHERE id=:p"), {"p": par}
        ).scalar_one()
    gestor = interno(equipe["gestor"])
    bater(owner_engine, "metlife", "ok")
    conf = f"/cadastros/pedidos/{pedido_id}/metlife/conferencia"
    antes = gestor.get(conf).json()
    dados = {"versao": 0, "dados": {"dados_pj": {"PJ_banco": "Banco Fictício"}}}
    assert gestor.put(f"/cadastros/pares/{par}/metlife/dados", json=dados).status_code == 200
    depois = gestor.get(conf).json()
    assert depois["versao_fonte"] != antes["versao_fonte"]
    assert "PJ_banco" in depois["campos_mapeados"]
    assert not any("PJ_banco" in str(p) for p in depois["pendencias"])


def test_edicao_com_acao_metlife_pendente_da_409(
    portal: TestClient,
    tenant: UUID,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
) -> None:
    par = criar_metlife(portal, tenant, owner_engine)
    with owner_engine.begin() as conn:
        pedido_id = conn.execute(
            text("SELECT pedido_id FROM pedido_seguradoras WHERE id=:p"), {"p": par}
        ).scalar_one()
        fonte = conn.execute(
            text("SELECT encode(robo_dados_sha256(:t,:p),'hex')"), {"t": tenant, "p": par}
        ).scalar_one()
        conn.execute(
            text(
                "INSERT INTO metlife_acoes(tenant_id,par_id,usuario_id,acao,fonte,parametros)"
                " VALUES(:t,:p,:u,'validar_documentos',:f,'{}')"
            ),
            {"t": tenant, "p": par, "u": equipe["gestor"].id, "f": fonte},
        )
    gestor = interno(equipe["gestor"])
    r = gestor.patch(f"/cadastros/pedidos/{pedido_id}", json={"contato_nome": "Ficticio"})
    assert (r.status_code, r.json()) == (409, {"detail": "robo_em_execucao"})
    banco = {"banco_codigo": "001", "agencia": "1234", "conta": "12345", "digito": "6"}
    r = gestor.put(f"/cadastros/pedidos/{pedido_id}/bancarios", json=banco)
    assert (r.status_code, r.json()) == (409, {"detail": "robo_em_execucao"})


def _documento(engine: Engine, tenant: UUID, pedido_id: UUID, excluir_em: str = "NULL") -> UUID:
    with engine.begin() as conn:
        return UUID(
            str(
                conn.scalar(
                    text(
                        "INSERT INTO pedido_documentos(tenant_id,pedido_id,tipo,storage_chave,"
                        "sha256,tamanho,mime,situacao,excluir_em) VALUES(:t,:c,'contrato_social',"
                        f":k,sha256('ficticio'),8,'application/pdf','ok',{excluir_em}) RETURNING id"
                    ),
                    {"t": tenant, "c": pedido_id, "k": f"{tenant}/{uuid4()}"},
                )
            )
        )


@pytest.mark.parametrize(
    ("status", "meses", "sai"),
    [
        ("concluido", 13, True),
        ("concluido", 11, False),
        ("pendente", 7, True),
        ("pendente", 5, False),
        ("enviado", 13, False),
    ],
)
def test_expurgo_diario_apaga_metlife_pelo_prazo_do_par_sem_worker(
    portal: TestClient,
    tenant: UUID,
    owner_engine: Engine,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    status: str,
    meses: int,
    sai: bool,
) -> None:
    from app.cadastros.expurgo import expurgar_tudo

    monkeypatch.setenv("CRM_RAIZ", str(tmp_path))
    par = criar_metlife(portal, tenant, owner_engine)
    with owner_engine.begin() as conn:
        # Sem sócios nem documentos o pedido nunca recebe marca de expurgo.
        conn.execute(text("DELETE FROM pedido_socios WHERE tenant_id=:t"), {"t": tenant})
        conn.execute(
            text(
                "INSERT INTO metlife_dados(tenant_id,par_id,dados,atualizado_em) "
                "VALUES(:t,:p,'{}',now()-make_interval(months=>:m))"
            ),
            {"t": tenant, "p": par, "m": meses},
        )
        conn.execute(
            text(
                "UPDATE pedido_seguradoras SET status=CAST(:s AS status_pedido_seguradora),"
                "atualizado_em=now()-make_interval(months=>:m) WHERE id=:p"
            ),
            {"p": par, "s": status, "m": meses},
        )
    pasta = tmp_path / "metlife" / str(tenant) / str(par)
    pasta.mkdir(parents=True)
    (pasta / "snapshot-original.json").write_text("{}")

    from app.cadastros.expurgo import executar

    assert executar(owner_engine, dry_run=True).pares_metlife == int(sai)
    assert (pasta / "snapshot-original.json").exists()
    with owner_engine.connect() as conn:
        assert (
            conn.scalar(text("SELECT count(*) FROM metlife_dados WHERE par_id=:p"), {"p": par}) == 1
        )
    for _ in range(2):  # idempotente
        expurgar_tudo(owner_engine)
        with owner_engine.connect() as conn:
            restou = conn.scalar(
                text("SELECT count(*) FROM metlife_dados WHERE par_id=:p"), {"p": par}
            )
            assert not conn.scalar(
                text(
                    "SELECT bool_or(documentos_expurgados_em IS NOT NULL "
                    "OR socios_expurgados_em IS NOT NULL) FROM pedidos_cadastro WHERE tenant_id=:t"
                ),
                {"t": tenant},
            )
        assert (restou, pasta.exists()) == ((0, False) if sai else (1, True))


def test_acao_metlife_viva_so_trava_o_que_entra_no_snapshot(
    portal: TestClient,
    tenant: UUID,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
) -> None:
    par = criar_metlife(portal, tenant, owner_engine)
    with owner_engine.begin() as conn:
        pedido_id, excelsior = conn.execute(
            text(
                "INSERT INTO pedido_seguradoras(tenant_id,pedido_id,seguradora,cnpj,status) "
                "SELECT tenant_id,pedido_id,'excelsior',cnpj,'enviado' FROM pedido_seguradoras "
                "WHERE id=:p RETURNING pedido_id,id"
            ),
            {"p": par},
        ).one()
    _acao(owner_engine, tenant, par, equipe["gestor"].id, "situacao", "'pendente'")
    gestor = interno(equipe["gestor"])
    r = gestor.post(f"/cadastros/pares/{excelsior}/status", json={"para": "concluido"})
    assert r.status_code == 200, r.text
    r = gestor.post(f"/cadastros/pedidos/{pedido_id}/link")
    assert r.status_code == 201, r.text
    with owner_engine.connect() as conn:
        assert conn.scalar(
            text(
                "SELECT corretor_id IS NOT NULL AND token_hash IS NOT NULL "
                "FROM pedidos_cadastro WHERE id=:c"
            ),
            {"c": pedido_id},
        )
        # A lista do gatilho acompanha o robo_snapshot: coluna nova esquecida cai aqui.
        chaves = set(
            conn.scalar(
                text(
                    "SELECT array(SELECT jsonb_object_keys(robo_snapshot(:t,:p)->'pedido')::text)"
                ),
                {"t": tenant, "p": par},
            )
        )
        colunas = set(
            conn.execute(
                text(
                    "SELECT attname::text FROM pg_attribute WHERE attnum>0 AND NOT attisdropped "
                    "AND attrelid='pedidos_cadastro'::regclass"
                )
            ).scalars()
        )
        corpo = str(
            conn.scalar(text("SELECT prosrc FROM pg_proc WHERE proname='metlife_congelar_edicao'"))
        )
    lista = set(re.findall(r"'(\w+)'", corpo.partition("ARRAY[")[2].partition("]")[0]))
    assert lista == colunas - chaves | {"socios_expurgados_em", "documentos_expurgados_em"}
    with pytest.raises(DBAPIError, match="robo_em_execucao"), owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE pedidos_cadastro SET susep='FICTICIA' WHERE id=:c"), {"c": pedido_id}
        )


def test_expurgo_passa_com_acao_metlife_viva(
    portal: TestClient,
    tenant: UUID,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.cadastros.expurgo import expurgar_tudo

    monkeypatch.setenv("CRM_RAIZ", str(tmp_path))
    par = criar_metlife(portal, tenant, owner_engine)
    with owner_engine.begin() as conn:
        pedido_id = conn.scalar(
            text(
                "UPDATE pedido_seguradoras SET status='cancelado',"
                "atualizado_em=now()-interval '13 months' WHERE id=:p RETURNING pedido_id"
            ),
            {"p": par},
        )
        conn.execute(
            text("INSERT INTO metlife_dados(tenant_id,par_id,dados) VALUES(:t,:p,'{}')"),
            {"t": tenant, "p": par},
        )
    assert pedido_id is not None
    _documento(owner_engine, tenant, pedido_id, "now()-interval '1 day'")
    acao = _acao(owner_engine, tenant, par, equipe["gestor"].id, "situacao", "'pendente'")

    def restam() -> tuple[Any, ...]:
        with owner_engine.connect() as conn:
            return tuple(
                conn.execute(
                    text(
                        "SELECT (SELECT count(*) FROM pedido_documentos WHERE pedido_id=:c),"
                        "(SELECT count(*) FROM pedido_socios WHERE pedido_id=:c),"
                        "(SELECT count(*) FROM metlife_dados WHERE par_id=:p)"
                    ),
                    {"c": pedido_id, "p": par},
                ).one()
            )

    assert restam()[1] > 0
    assert expurgar_tudo(owner_engine)[0] == 1
    assert restam() == (0, 0, 1)  # o complemento espera a ação viva terminar
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE metlife_acoes SET criado_em=now()-interval '25 hours' WHERE id=:a"),
            {"a": acao},
        )
    expurgar_tudo(owner_engine)
    assert restam() == (0, 0, 0)


@pytest.mark.parametrize(
    ("colunas", "valores"),
    [
        ("situacao", "'pendente'"),
        (
            "situacao,dono,trava_ate",
            "'rodando',gen_random_uuid(),now()+interval '5 minutes'",
        ),
    ],
)
def test_portal_com_acao_metlife_viva_nao_muda_documentos(
    portal: TestClient,
    tenant: UUID,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    raiz: Path,
    colunas: str,
    valores: str,
) -> None:
    par = criar_metlife(portal, tenant, owner_engine)
    token = "token-ficticio-" + "x" * 20
    with owner_engine.begin() as conn:
        pedido_id = conn.scalar(
            text(
                "UPDATE pedidos_cadastro SET token_hash=:h,token_revogado_em=NULL,"
                "token_expira_em=now()+interval '1 day' WHERE id="
                "(SELECT pedido_id FROM pedido_seguradoras WHERE id=:p) RETURNING id"
            ),
            {"h": hash_token(token), "p": par},
        )
        conn.execute(
            text(
                "UPDATE seguradora_config SET requisitos=jsonb_set(requisitos,'{documentos}',"
                "CAST(:r AS jsonb)) WHERE tenant_id=:t AND seguradora='metlife'"
            ),
            {"t": tenant, "r": json.dumps([{"tipo": "contrato_social", "max": 2}])},
        )
    assert pedido_id is not None
    documento = _documento(owner_engine, tenant, pedido_id)
    acao = _acao(owner_engine, tenant, par, equipe["gestor"].id, colunas, valores)
    # fora de pronto_para_envio, que já recusa sozinho (#538): aqui quem barra é a ação viva
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE pedido_seguradoras SET status='em_analise' WHERE id=:p"), {"p": par}
        )
    # a remoção recusa sem citar o robô (#529); o envio continua parando no gatilho
    r = remover(portal, token, str(documento))
    assert (r.status_code, r.json()) == (422, {"detail": {"campo": "remocao_indisponivel"}})
    r = enviar(portal, token, PDF)
    assert (r.status_code, r.json()) == (503, {"detail": "repetir"})
    assert arquivos(raiz) == []
    with owner_engine.begin() as conn:
        assert conn.scalar(
            text("SELECT count(*) FROM pedido_documentos WHERE id=:d"), {"d": documento}
        )
        conn.execute(text("UPDATE metlife_acoes SET situacao='cancelada' WHERE id=:a"), {"a": acao})
    assert remover(portal, token, str(documento)).status_code == 204
