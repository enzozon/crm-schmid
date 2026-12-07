"""Spec 017c no banco: par concluído vira corretora na carteira (regra 17, migração 0018)."""

# ruff: noqa: F811  (os testes recebem a fixture cad importada de test_cadastro_db)

import hashlib
import uuid
from typing import Any

from sqlalchemy import Engine, text

from tests.test_cadastro_db import (  # noqa: F401  (cad é fixture)
    CNPJ_A,
    MUDAR,
    Cad,
    _alembic,
    cad,
    chamar,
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
                " status_planilha, fonte) VALUES (:t, :c, 'excelsior', 'outra_assessoria',"
                " 'planilha')"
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
    criar(publico_engine, dados())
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
    # bradesco: vínculo novo, sem divergência; o 2º pedido só muda o protocolo dos itens de campo
    tipos = [i["tipo"] for i in fila(owner_engine)[itens:]]
    assert "divergencia_status" not in tipos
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


def test_promover_nao_executavel_pelo_app(
    app_engine: Engine, owner_engine: Engine, cad: Cad
) -> None:
    acl = um(
        owner_engine,
        "SELECT has_function_privilege(r, 'carteira_promover_pedido(uuid)', 'EXECUTE') AS ok"
        " FROM unnest(ARRAY['crm_app', 'crm_publico']) r",
    )
    assert [a["ok"] for a in acl] == [False, False]
    [f] = um(
        owner_engine,
        "SELECT prosecdef, proconfig FROM pg_proc WHERE proname = 'carteira_promover_pedido'",
    )
    assert f["prosecdef"] and f["proconfig"] == ["search_path=pg_catalog, public, pg_temp"]


def test_migracao_0018_desce_e_sobe(owner_engine: Engine, limpa_auth: None) -> None:
    def existe() -> bool:
        return bool(um(owner_engine, "SELECT 1 FROM pg_proc WHERE proname ="
                       " 'carteira_promover_pedido'"))  # fmt: skip

    try:
        desce = _alembic("downgrade", "0017")
        assert desce.returncode == 0, desce.stderr
        assert not existe()
        [src] = um(owner_engine, "SELECT prosrc FROM pg_proc WHERE proname ="
                   " 'cadastro_mudar_status'")  # fmt: skip
        assert "promover" not in src["prosrc"]
    finally:
        sobe = _alembic("upgrade", "head")
        assert sobe.returncode == 0, sobe.stderr
    assert existe()
