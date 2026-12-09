"""Spec 017c no banco: par concluído vira corretora na carteira (regra 17, migração 0018)."""

# ruff: noqa: F811  (os testes recebem a fixture cad importada de test_cadastro_db)

import hashlib
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from queue import Queue
from time import monotonic, sleep
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.base_corretores.normalizacao import normalizar_documento
from app.base_corretores.planilha import ler_planilha
from app.db import get_engine, make_app_engine
from tests.base_corretores.test_importador_db import FIXTURE, carregar
from tests.conftest import criar_usuario, db_url
from tests.test_cadastro_db import (  # noqa: F401  (cad é fixture)
    CNPJ_A,
    MUDAR,
    Cad,
    _alembic,
    cad,
    chamar,
    como,
    criar,
    dados,
    erro_chamar,
    par_de,
)


def enviar(owner_engine: Engine, par: uuid.UUID) -> None:
    """enviado só pelo robô (F4): o teste põe o par direto no estado."""
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE pedido_seguradoras SET status = 'enviado' WHERE id = :p"), {"p": par}
        )


def concluir(app_engine: Engine, owner_engine: Engine, cad: Cad, par: uuid.UUID) -> None:
    enviar(owner_engine, par)
    chamar(app_engine, cad.gestor, MUDAR, p=par, s="concluido", o=None)


def um(owner_engine: Engine, sql: str, **params: Any) -> Any:
    with owner_engine.connect() as conn:
        return conn.execute(text(sql), params).mappings().all()


def nome_seguradora(owner_engine: Engine, codigo: str) -> str:
    nome: str = um(owner_engine, "SELECT nome FROM seguradoras WHERE codigo = :c", c=codigo)[0][
        "nome"
    ]
    return nome


def corretor_existente(owner_engine: Engine, cad: Cad) -> uuid.UUID:
    """Corretor da planilha (spec 011): cidade diferente do pedido, vínculo Excelsior
    'outra_assessoria'."""
    with owner_engine.begin() as conn:
        corretor: uuid.UUID = conn.execute(
            text(
                "INSERT INTO corretores (tenant_id, tipo, nome, documento, cidade, email,"
                " responsavel_id, origem) VALUES (:t, 'pj', 'Nome Planilha', :d, 'Campinas',"
                " 'contato@exemplo.com', :r, 'planilha') RETURNING id"
            ),
            {"t": cad.tenant, "d": CNPJ_A, "r": cad.com.id},
        ).scalar_one()
        conn.execute(
            text(
                "INSERT INTO procedencia_campos (tenant_id, corretor_id, campo, valor_hash, fonte)"
                " VALUES (:t, :c, 'cidade', :h, 'planilha')"
            ),
            {"t": cad.tenant, "c": corretor, "h": hashlib.sha256(b'"Campinas"').hexdigest()},
        )
        conn.execute(
            text(
                "INSERT INTO vinculos_seguradora (tenant_id, corretor_id, seguradora,"
                " status_planilha, status_verificado, fonte)"
                " VALUES (:t, :c, 'excelsior', 'outra_assessoria', 'nao_verificado', 'planilha')"
            ),
            {"t": cad.tenant, "c": corretor},
        )
    return corretor


def fila(owner_engine: Engine) -> list[Any]:
    return list(
        um(owner_engine, "SELECT tipo::text, corretor_id, payload FROM fila_revisao ORDER BY id")
    )


def test_concluir_cnpj_novo_cria_corretora_e_vinculo(
    app_engine: Engine, owner_engine: Engine, publico_engine: Engine, cad: Cad
) -> None:
    criar(publico_engine, dados(multicalculo=[" Agger ", "", "  "]))
    par = par_de(owner_engine, "excelsior")
    concluir(app_engine, owner_engine, cad, par)

    [c] = um(owner_engine, "SELECT * FROM corretores WHERE documento = :d", d=CNPJ_A)
    assert (c["tipo"], c["origem"], c["nome"]) == ("pj", "forms", "Corretora Ficticia Ltda")
    assert (c["susep"], c["etapa"], c["email"]) == ("SUSEP-FICT", "ativo", "contato@exemplo.com")
    assert (c["cidade"], c["uf"], c["cep"], c["multicalculo"]) == (
        "Sao Paulo",
        "SP",
        "01001000",
        "Agger",
    )
    [resp] = um(owner_engine, "SELECT papel::text, sistema FROM usuarios WHERE id = :i",
                i=c["responsavel_id"])  # fmt: skip
    assert (resp["papel"], resp["sistema"]) == ("comercial", True)

    proc = {
        r["campo"]: r
        for r in um(
            owner_engine, "SELECT * FROM procedencia_campos WHERE corretor_id = :c", c=c["id"]
        )  # fmt: skip
    }
    assert {r["fonte"] for r in proc.values()} == {"cadastro"}
    assert proc["cidade"]["valor_hash"] == hashlib.sha256(b'"Sao Paulo"').hexdigest()
    assert "complemento" not in proc  # vazio no pedido

    [v] = um(owner_engine, "SELECT * FROM vinculos_seguradora WHERE corretor_id = :c", c=c["id"])
    assert (v["seguradora"], v["status_verificado"], v["status_planilha"], v["fonte"]) == (
        "excelsior",
        "cadastrado",
        "nao_verificado",
        "manual",
    )
    assert v["verificado_por"] == cad.gestor.id and v["verificado_em"] is not None

    [p] = um(owner_engine, "SELECT corretor_id FROM pedidos_cadastro")
    assert p["corretor_id"] == c["id"]
    acoes = [
        r["acao"]
        for r in um(owner_engine, "SELECT acao FROM auditoria_cadastro WHERE par_id = :p", p=par)
    ]
    assert sorted(acoes) == ["mudar_status", "promover_carteira"]
    assert fila(owner_engine) == []


def test_sem_susep_vira_prospecto_e_responsavel_do_pedido(
    app_engine: Engine, owner_engine: Engine, publico_engine: Engine, cad: Cad
) -> None:
    criar(publico_engine, dados(susep=None, seguradoras=("excelsior",)))
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE pedidos_cadastro SET responsavel_id = :r"), {"r": cad.com.id})
    concluir(app_engine, owner_engine, cad, par_de(owner_engine, "excelsior"))
    [c] = um(owner_engine, "SELECT etapa::text, susep, responsavel_id FROM corretores")
    assert (c["etapa"], c["susep"], c["responsavel_id"]) == ("prospecto", None, cad.com.id)


def test_corretora_existente_nao_pisa_e_manda_divergencia(
    app_engine: Engine, owner_engine: Engine, publico_engine: Engine, cad: Cad
) -> None:
    corretor = corretor_existente(owner_engine, cad)
    criar(publico_engine, dados(seguradoras=("excelsior",)))
    concluir(app_engine, owner_engine, cad, par_de(owner_engine, "excelsior"))

    [c] = um(owner_engine, "SELECT * FROM corretores")
    assert (c["id"], c["nome"], c["cidade"], c["origem"]) == (
        corretor,
        "Nome Planilha",
        "Campinas",
        "planilha",
    )
    [proc] = um(owner_engine, "SELECT campo, fonte FROM procedencia_campos")
    assert (proc["campo"], proc["fonte"]) == ("cidade", "planilha")

    itens = fila(owner_engine)
    planilha = {i["payload"]["campo"]: i["payload"] for i in itens
                if i["tipo"] == "divergencia_planilha"}  # fmt: skip
    assert planilha["cidade"] == {
        "campo": "cidade",
        "planilha": "Sao Paulo",
        "sistema": "Campinas",
        "origem": "cadastro",
        "protocolo": planilha["cidade"]["protocolo"],
    }
    assert planilha["nome"]["planilha"] == "Corretora Ficticia Ltda"
    assert "email" not in planilha  # igual nos dois
    assert all(i["corretor_id"] == corretor for i in itens)

    [v] = um(owner_engine, "SELECT * FROM vinculos_seguradora")
    assert (v["status_planilha"], v["status_verificado"], v["fonte"]) == (
        "outra_assessoria",
        "cadastrado",
        "manual",
    )
    [status] = [i["payload"] for i in itens if i["tipo"] == "divergencia_status"]
    assert status["seguradora"] == nome_seguradora(owner_engine, "excelsior")
    assert (status["motivo"], status["status_anterior"], status["status_verificado"]) == (
        "cadastro_concluido",
        "outra_assessoria",
        "cadastrado",
    )
    [p] = um(owner_engine, "SELECT corretor_id FROM pedidos_cadastro")
    assert p["corretor_id"] == corretor


def test_concluir_de_novo_nao_duplica(
    app_engine: Engine, owner_engine: Engine, publico_engine: Engine, cad: Cad
) -> None:
    corretor_existente(owner_engine, cad)
    criar(publico_engine, dados())
    concluir(app_engine, owner_engine, cad, par_de(owner_engine, "excelsior"))
    itens = len(fila(owner_engine))
    concluir(app_engine, owner_engine, cad, par_de(owner_engine, "bradesco"))
    # pedido novo do mesmo CNPJ para a Excelsior, concluído de novo
    criar(publico_engine, dados(seguradoras=("excelsior",)))
    [novo] = um(
        owner_engine,
        "SELECT id FROM pedido_seguradoras WHERE seguradora = 'excelsior' AND status = 'pendente'",
    )
    concluir(app_engine, owner_engine, cad, novo["id"])

    assert len(um(owner_engine, "SELECT 1 FROM corretores")) == 1
    vinculos = um(owner_engine, "SELECT seguradora, status_verificado::text FROM"
                  " vinculos_seguradora ORDER BY seguradora")  # fmt: skip
    assert [(v["seguradora"], v["status_verificado"]) for v in vinculos] == [
        ("bradesco", "cadastrado"),
        ("excelsior", "cadastrado"),
    ]
    assert len(fila(owner_engine)) == itens
    assert len({r["corretor_id"] for r in um(owner_engine, "SELECT corretor_id FROM"
                                             " pedidos_cadastro")}) == 1  # fmt: skip


def test_cnpj_novo_concluido_duas_vezes_um_corretor(
    app_engine: Engine, owner_engine: Engine, publico_engine: Engine, cad: Cad
) -> None:
    criar(publico_engine, dados())
    concluir(app_engine, owner_engine, cad, par_de(owner_engine, "excelsior"))
    concluir(app_engine, owner_engine, cad, par_de(owner_engine, "bradesco"))
    assert len(um(owner_engine, "SELECT 1 FROM corretores")) == 1
    assert len(um(owner_engine, "SELECT 1 FROM vinculos_seguradora")) == 2
    assert fila(owner_engine) == []  # o segundo par acha os mesmos valores


def test_erro_na_promocao_desfaz_o_status(
    app_engine: Engine, owner_engine: Engine, publico_engine: Engine, cad: Cad
) -> None:
    criar(publico_engine, dados(seguradoras=("excelsior",)))
    par = par_de(owner_engine, "excelsior")
    enviar(owner_engine, par)
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "CREATE FUNCTION public._t118_falha() RETURNS trigger LANGUAGE plpgsql AS"
                " $$ BEGIN RAISE EXCEPTION 'falha' USING ERRCODE = 'P0099'; END $$"
            )
        )
        conn.execute(
            text(
                "CREATE TRIGGER _t118_falha BEFORE INSERT ON vinculos_seguradora"
                " FOR EACH ROW EXECUTE FUNCTION public._t118_falha()"
            )
        )
    try:
        assert erro_chamar(app_engine, cad.gestor, MUDAR, p=par, s="concluido", o=None) == "P0099"
    finally:
        with owner_engine.begin() as conn:
            conn.execute(text("DROP TRIGGER _t118_falha ON vinculos_seguradora"))
            conn.execute(text("DROP FUNCTION public._t118_falha()"))
    [s] = um(owner_engine, "SELECT status::text FROM pedido_seguradoras")
    assert s["status"] == "enviado"
    assert um(owner_engine, "SELECT 1 FROM corretores") == []


def test_promover_acl(owner_engine: Engine) -> None:
    acl = um(
        owner_engine,
        "SELECT has_function_privilege(r, 'carteira_promover_pedido(uuid)', 'EXECUTE') AS ok"
        " FROM unnest(ARRAY['crm_app', 'crm_auth', 'crm_publico']) r",
    )
    assert [a["ok"] for a in acl] == [False, False, False]
    [f] = um(
        owner_engine,
        "SELECT prosecdef, proconfig, proowner::regrole::text AS dono, EXISTS ("
        " SELECT 1 FROM aclexplode(coalesce(proacl, acldefault('f', proowner)))"
        " WHERE grantee = 0 AND privilege_type = 'EXECUTE') AS publico"
        " FROM pg_proc WHERE oid = 'public.carteira_promover_pedido(uuid)'::regprocedure",
    )
    assert (f["dono"], f["publico"]) == ("crm_owner", False)
    assert f["prosecdef"] and f["proconfig"] == ["search_path=pg_catalog, public, pg_temp"]


def test_migracao_0018_desce_e_sobe(
    app_engine: Engine,
    owner_engine: Engine,
    publico_engine: Engine,
    cad: Cad,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    criar(publico_engine, dados(seguradoras=("excelsior",)))
    concluir(app_engine, owner_engine, cad, par_de(owner_engine, "excelsior"))
    monkeypatch.delenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", raising=False)

    def existe() -> bool:
        return bool(um(owner_engine, "SELECT 1 FROM pg_proc WHERE proname ="
                       " 'carteira_promover_pedido'"))  # fmt: skip

    auditoria = "SELECT 1 FROM auditoria_cadastro WHERE acao = 'promover_carteira'"
    try:
        recusado = _alembic("downgrade", "0017")
        assert recusado.returncode != 0
        assert "CRM_PERMITIR_DOWNGRADE_COM_DADOS=1" in recusado.stderr
        assert existe()
        assert um(owner_engine, auditoria)
        monkeypatch.setenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", "1")
        desce = _alembic("downgrade", "0017")
        assert desce.returncode == 0, desce.stderr
        assert not existe()
        assert not um(
            owner_engine, "SELECT 1 FROM auditoria_cadastro WHERE acao = 'promover_carteira'"
        )
        assert len(um(owner_engine, "SELECT 1 FROM corretores")) == 1
        [src] = um(owner_engine, "SELECT prosrc FROM pg_proc WHERE proname ="
                   " 'cadastro_mudar_status'")  # fmt: skip
        assert "promover" not in src["prosrc"]
    finally:
        sobe = _alembic("upgrade", "head")
        # O downgrade da 0027 recria o enum de status e invalida os planos PL/pgSQL.
        app_engine.dispose()
        get_engine().dispose()
        assert sobe.returncode == 0, sobe.stderr
    assert existe()


def test_cnpj_em_outro_tenant_e_administrativo_conclui(
    app_engine: Engine, owner_engine: Engine, publico_engine: Engine, cad: Cad
) -> None:
    comercial = criar_usuario(owner_engine, cad.tenant2, "comercial2@exemplo.test", "comercial")
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO corretores (tenant_id, tipo, documento, nome, responsavel_id)"
                " VALUES (:t, 'pj', :d, 'Corretora de outro tenant', :r)"
            ),
            {"t": cad.tenant2, "d": CNPJ_A, "r": comercial},
        )
    criar(publico_engine, dados(seguradoras=("excelsior",)))
    par = par_de(owner_engine, "excelsior")
    enviar(owner_engine, par)
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE pedidos_cadastro SET responsavel_id = :r"), {"r": cad.adm.id})
    chamar(app_engine, cad.adm, MUDAR, p=par, s="concluido", o=None)

    assert {
        r["tenant_id"]
        for r in um(
            owner_engine,
            "SELECT tenant_id FROM corretores WHERE documento = :d",
            d=CNPJ_A,
        )
    } == {cad.tenant, cad.tenant2}
    [v] = um(owner_engine, "SELECT tenant_id, verificado_por FROM vinculos_seguradora")
    assert (v["tenant_id"], v["verificado_por"]) == (cad.tenant, cad.adm.id)
    [r] = um(
        owner_engine,
        "SELECT u.nome, u.sistema FROM corretores c JOIN usuarios u"
        " ON u.id = c.responsavel_id WHERE c.tenant_id = :t",
        t=cad.tenant,
    )
    assert (r["nome"], r["sistema"]) == ("A distribuir", True)
    assert fila(owner_engine) == []


def test_cnpj_de_anonimizado_cria_novo_corretor(
    app_engine: Engine, owner_engine: Engine, publico_engine: Engine, cad: Cad
) -> None:
    antigo = corretor_existente(owner_engine, cad)
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE corretores SET etapa = 'perdido' WHERE id = :c"), {"c": antigo})
        conn.execute(
            text("UPDATE corretores SET fim_parceria_em = current_date - 800 WHERE id = :c"),
            {"c": antigo},
        )
        assert conn.execute(text("SELECT corretores_anonimizar_vencidos()")).scalar_one() == 1
    criar(publico_engine, dados(seguradoras=("excelsior",)))
    concluir(app_engine, owner_engine, cad, par_de(owner_engine, "excelsior"))
    [novo] = um(owner_engine, "SELECT id FROM corretores WHERE documento = :d", d=CNPJ_A)
    [pedido] = um(owner_engine, "SELECT corretor_id FROM pedidos_cadastro")
    assert novo["id"] == pedido["corretor_id"] != antigo


def test_conclusoes_concorrentes_esperam_a_trava_do_portal(
    owner_engine: Engine, publico_engine: Engine, cad: Cad
) -> None:
    criar(publico_engine, dados())
    pares = [par_de(owner_engine, seg) for seg in ("excelsior", "bradesco")]
    for par in pares:
        enviar(owner_engine, par)
    pids: Queue[int] = Queue()

    def mudar(par: uuid.UUID) -> None:
        with app_engine.begin() as conn:
            como(conn, cad.gestor)
            conn.execute(text("SET LOCAL statement_timeout = '15s'"))
            pids.put(conn.execute(text("SELECT pg_backend_pid()")).scalar_one())
            conn.execute(text(MUDAR), {"p": par, "s": "concluido", "o": None})

    app_engine = make_app_engine(db_url("DATABASE_URL"), pool_size=2, max_overflow=0)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            with owner_engine.begin() as conn:
                conn.execute(
                    text("SELECT pg_advisory_xact_lock(hashtextextended(:chave, 0))"),
                    {"chave": f"cadastro:{cad.tenant}:{CNPJ_A}"},
                )
                futuros = [pool.submit(mudar, par) for par in pares]
                aguardados = {pids.get(timeout=5), pids.get(timeout=5)}
                limite = monotonic() + 5
                while True:
                    bloqueados = set(
                        conn.execute(
                            text(
                                "SELECT pid FROM pg_locks WHERE locktype = 'advisory'"
                                " AND NOT granted AND pid = ANY(:pids)"
                            ),
                            {"pids": list(aguardados)},
                        ).scalars()
                    )
                    if bloqueados == aguardados:
                        break
                    assert monotonic() < limite and not any(f.done() for f in futuros)
                    sleep(0.01)
            for futuro in futuros:
                futuro.result(timeout=15)
    finally:
        app_engine.dispose()
    assert len(um(owner_engine, "SELECT 1 FROM corretores")) == 1
    assert len(um(owner_engine, "SELECT 1 FROM vinculos_seguradora")) == 2
    assert fila(owner_engine) == []


def test_importador_preserva_procedencia_do_cadastro(
    app_engine: Engine, owner_engine: Engine, publico_engine: Engine, cad: Cad
) -> None:
    criar(publico_engine, dados(seguradoras=("excelsior",)))
    concluir(app_engine, owner_engine, cad, par_de(owner_engine, "excelsior"))

    linhas, _ = ler_planilha(FIXTURE)
    linha = replace(linhas[0], documento=normalizar_documento(CNPJ_A), cidade="Campinas")
    carregar(owner_engine, cad.tenant, [linha])
    [cidade] = um(
        owner_engine,
        "SELECT c.cidade, p.fonte FROM corretores c JOIN procedencia_campos p"
        " ON p.corretor_id = c.id WHERE c.documento = :d AND p.campo = 'cidade'",
        d=CNPJ_A,
    )
    assert (cidade["cidade"], cidade["fonte"]) == ("Sao Paulo", "cadastro")
    assert any(i["payload"].get("campo") == "cidade" for i in fila(owner_engine))
