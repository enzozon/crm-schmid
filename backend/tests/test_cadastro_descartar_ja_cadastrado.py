"""#546: descarte da marca "já cadastrado", preso à execução ou à sondagem que a gerou."""

import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep
from typing import Any

import pytest
from sqlalchemy import Engine, event, text
from sqlalchemy.exc import DBAPIError

from app.db import get_engine
from app.robos.bradesco_cadastro import registrar_sondagem
from tests.test_cadastro_db import _alembic
from tests.test_carteira_db import contexto
from tests.test_producao_db import Pessoa
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import interno
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites
from tests.test_robo_excelsior import par as par

MOTIVO = "Conferido no portal: cadastro ficticio"
SEM_MARCA = {"detail": "sem_marca_ja_cadastrado"}
EM_ANDAMENTO = {"detail": "execucao_em_andamento"}
DESCARTAR = "SELECT cadastro_descartar_ja_cadastrado(:p, :m)"
MUDOU = {"detail": "marca_mudou"}
CORPO = {"motivo": MOTIVO, "marca": "x"}
TRAVA_CNPJ = (
    "SELECT pg_advisory_xact_lock(hashtextextended("
    "format('cadastro:%s:%s', tenant_id, cnpj), 0)) FROM pedido_seguradoras WHERE id = :p"
)


def url(par: str) -> str:
    return f"/cadastros/pares/{par}/ja-cadastrado/descartar"


def owner(engine: Engine, sql: str, **params: Any) -> list[Any]:
    with engine.begin() as conn:
        resultado = conn.execute(text(sql), params)
        return list(resultado.mappings()) if resultado.returns_rows else []


def marcar_execucao(
    engine: Engine, par: str, situacao: str = "ja_cadastrado", motivo: str | None = "ja_cadastrado"
) -> None:
    owner(
        engine,
        "INSERT INTO robo_execucoes (tenant_id, par_id, situacao, motivo, criado_em, concluido_em,"
        " trava_dono, trava_ate)"
        " SELECT tenant_id, id, :s, :m, clock_timestamp(),"
        " CASE WHEN :s NOT IN ('pendente', 'rodando') THEN clock_timestamp() END,"
        " CASE WHEN :s = 'rodando' THEN gen_random_uuid() END,"
        " CASE WHEN :s = 'rodando' THEN now() + interval '5 minutes' END"
        " FROM pedido_seguradoras WHERE id = :p",
        p=par,
        s=situacao,
        m=motivo,
    )


def marcar_sondagem(engine: Engine, par: str, resultado: str = "ja_cadastrado") -> None:
    [linha] = owner(engine, "SELECT tenant_id, id FROM pedido_seguradoras WHERE id = :p", p=par)
    registrar_sondagem(engine, linha["tenant_id"], linha["id"], resultado, {})


def marcas(cliente: Any) -> list[str]:
    dados = cliente.get("/cadastros/acompanhamento").json()
    filtrado = cliente.get("/cadastros/acompanhamento", params={"ja_cadastrado": "true"}).json()
    assert filtrado["total"] == len(dados["ja_cadastrados"])
    return [m["origem_sinal"] for m in dados["ja_cadastrados"]]


def marca_vista(cliente: Any, par: str) -> str:
    [pedido] = cliente.get("/cadastros/pares").json()["itens"][:1]
    dados = cliente.get(f"/cadastros/pedidos/{pedido['pedido_id']}").json()
    [linha] = [p for p in dados["pares"] if p["id"] == par]
    return linha["marca_ja_cadastrado"] or ""


def descartar(cliente: Any, par: str, motivo: str | None = MOTIVO) -> Any:
    marca = marca_vista(cliente, par)
    return cliente.post(url(par), json={"motivo": motivo, "marca": marca})


def faltas(cliente: Any, par: str) -> list[str]:
    resposta = cliente.get(f"/cadastros/pares/{par}/robo/conferencia").json()
    return [f["codigo"] for f in resposta["faltas"]]


def retrato(engine: Engine) -> tuple[list[Any], list[Any], list[Any]]:
    return (
        owner(engine, "SELECT * FROM pedido_seguradoras ORDER BY id"),
        owner(engine, "SELECT * FROM robo_execucoes ORDER BY id"),
        owner(engine, "SELECT * FROM pedido_historico ORDER BY id"),
    )


@pytest.mark.parametrize(
    ("marcar", "origem", "prefixo"),
    [(marcar_execucao, "robo", "execucao:"), (marcar_sondagem, "sondagem", "sondagem:")],
)
@pytest.mark.parametrize("papel", ["gestor", "administrativo"])
def test_descarta_so_a_marca_vista_e_a_posterior_volta_a_bloquear(
    par: str,
    equipe: dict[str, Pessoa],
    owner_engine: Engine,
    marcar: Callable[[Engine, str], None],
    origem: str,
    prefixo: str,
    papel: str,
) -> None:
    marcar(owner_engine, par)
    cliente = interno(equipe[papel])
    assert marcas(cliente) == [origem]
    assert faltas(cliente, par) == ["ja_cadastrado"]
    antes = retrato(owner_engine)

    vista = marca_vista(cliente, par)
    resposta = cliente.post(url(par), json={"motivo": f"  {MOTIVO}  ", "marca": vista})
    assert resposta.status_code == 204, resposta.text
    assert marcas(cliente) == []
    assert faltas(cliente, par) == []
    # não muda status nem histórico, não enfileira e não reescreve a execução nem a sondagem
    assert retrato(owner_engine) == antes

    [descarte] = owner(owner_engine, "SELECT * FROM cadastro_marcas_descartadas")
    assert descarte["motivo"] == MOTIVO
    assert descarte["usuario_id"] == equipe[papel].id
    [auditoria] = owner(
        owner_engine, "SELECT * FROM auditoria_cadastro WHERE acao = 'descartar_ja_cadastrado'"
    )
    assert auditoria["usuario_id"] == equipe[papel].id
    assert str(auditoria["par_id"]) == par
    assert auditoria["em"] is not None
    [marca] = auditoria["campos"]
    assert marca.startswith(prefixo)
    assert MOTIVO not in str(dict(auditoria))

    repetido = cliente.post(url(par), json={"motivo": MOTIVO, "marca": vista})
    assert (repetido.status_code, repetido.json()) == (409, SEM_MARCA)

    marcar(owner_engine, par)
    assert marcas(cliente) == [origem]
    assert faltas(cliente, par) == ["ja_cadastrado"]
    assert descartar(cliente, par).status_code == 204
    assert marcas(cliente) == []


def test_duas_marcas_saem_juntas_e_cada_uma_volta_sozinha(
    par: str, equipe: dict[str, Pessoa], owner_engine: Engine
) -> None:
    marcar_execucao(owner_engine, par, "revisao_manual")
    marcar_sondagem(owner_engine, par)
    cliente = interno(equipe["gestor"])
    assert marcas(cliente) == ["robo"]
    assert descartar(cliente, par).status_code == 204
    assert marcas(cliente) == []
    [auditoria] = owner(
        owner_engine, "SELECT campos FROM auditoria_cadastro WHERE acao = 'descartar_ja_cadastrado'"
    )
    assert [c.split(":")[0] for c in auditoria["campos"]] == ["execucao", "sondagem"]

    marcar_sondagem(owner_engine, par)
    assert marcas(cliente) == ["sondagem"]


def test_mesma_execucao_que_conclui_de_novo_volta_a_marcar(
    par: str, equipe: dict[str, Pessoa], owner_engine: Engine
) -> None:
    marcar_execucao(owner_engine, par, "revisao_manual")
    cliente = interno(equipe["gestor"])
    assert descartar(cliente, par).status_code == 204
    owner(owner_engine, "UPDATE robo_execucoes SET concluido_em = clock_timestamp()")
    assert marcas(cliente) == ["robo"]


def test_descarte_nao_pula_outra_falta_e_o_disparo_segue_humano(
    par: str, equipe: dict[str, Pessoa], owner_engine: Engine
) -> None:
    marcar_sondagem(owner_engine, par)
    cliente = interno(equipe["gestor"])
    owner(owner_engine, "UPDATE pedido_seguradoras SET status = 'em_analise'")
    assert descartar(cliente, par).status_code == 204
    assert faltas(cliente, par) == ["status_invalido"]
    owner(owner_engine, "UPDATE pedido_seguradoras SET status = 'pronto_para_envio'")
    assert owner(owner_engine, "SELECT 1 FROM robo_execucoes") == []
    assert cliente.post(f"/cadastros/pares/{par}/robo").status_code == 201


@pytest.mark.parametrize("situacao", ["pendente", "rodando"])
def test_execucao_em_andamento_recusa_sem_alterar(
    par: str, equipe: dict[str, Pessoa], owner_engine: Engine, situacao: str
) -> None:
    marcar_sondagem(owner_engine, par)
    marcar_execucao(owner_engine, par, situacao, None)
    antes = retrato(owner_engine)
    cliente = interno(equipe["gestor"])
    resposta = descartar(cliente, par)
    assert (resposta.status_code, resposta.json()) == (409, EM_ANDAMENTO)
    assert retrato(owner_engine) == antes
    assert marcas(cliente) == ["sondagem"]
    assert owner(owner_engine, "SELECT 1 FROM cadastro_marcas_descartadas") == []


def test_sem_marca_ou_par_final_responde_409(
    par: str, equipe: dict[str, Pessoa], owner_engine: Engine
) -> None:
    cliente = interno(equipe["gestor"])
    assert descartar(cliente, par).json() == SEM_MARCA
    marcar_sondagem(owner_engine, par)
    owner(owner_engine, "UPDATE pedido_seguradoras SET status = 'concluido'")
    resposta = descartar(cliente, par)
    assert (resposta.status_code, resposta.json()) == (409, SEM_MARCA)


@pytest.mark.parametrize(
    ("papel", "status", "sqlstate"), [("comercial", 403, "42501"), ("gestor_t2", 404, "P0002")]
)
def test_papel_e_tenant_valem_na_rota_e_no_banco(
    par: str,
    equipe: dict[str, Pessoa],
    owner_engine: Engine,
    app_engine: Engine,
    papel: str,
    status: int,
    sqlstate: str,
) -> None:
    marcar_sondagem(owner_engine, par)
    pessoa = equipe[papel]
    assert (
        interno(pessoa).post(url(par), json={"motivo": MOTIVO, "marca": "x"}).status_code == status
    )
    with pytest.raises(DBAPIError) as erro, app_engine.begin() as conn:
        contexto(conn, pessoa.tenant, pessoa.token)
        conn.execute(text(DESCARTAR), {"p": par, "m": MOTIVO})
    assert getattr(erro.value.orig, "sqlstate", None) == sqlstate
    assert marcas(interno(equipe["gestor"])) == ["sondagem"]


def test_par_inexistente_e_sem_sessao(equipe: dict[str, Pessoa], par: str) -> None:
    from tests.conftest import novo_cliente

    outro = "00000000-0000-4000-8000-000000000000"
    assert interno(equipe["gestor"]).post(url(outro), json=CORPO).status_code == 404
    assert novo_cliente().post(url(par), json=CORPO).status_code == 401


@pytest.mark.parametrize("motivo", [None, "", "    ", " abcd ", "x" * 301, "abc\u0000defgh"])
def test_motivo_invalido_nao_descarta_nem_ecoa(
    par: str,
    equipe: dict[str, Pessoa],
    owner_engine: Engine,
    caplog: pytest.LogCaptureFixture,
    motivo: str | None,
) -> None:
    marcar_sondagem(owner_engine, par)
    cliente = interno(equipe["gestor"])
    resposta = cliente.post(url(par), json={"motivo": motivo, "marca": "x"})
    assert resposta.status_code == 422
    if motivo and motivo.strip():
        assert motivo not in resposta.text and motivo not in caplog.text
    assert marcas(cliente) == ["sondagem"]


def test_banco_confere_o_motivo_sem_repetir_o_texto(
    par: str, equipe: dict[str, Pessoa], owner_engine: Engine, app_engine: Engine
) -> None:
    marcar_sondagem(owner_engine, par)
    gestor = equipe["gestor"]
    for motivo in (None, "abcd", " texto ficticio", "texto ficticio\n", "z" * 301):
        with pytest.raises(DBAPIError) as erro, app_engine.begin() as conn:
            contexto(conn, gestor.tenant, gestor.token)
            conn.execute(text(DESCARTAR), {"p": par, "m": motivo})
        assert getattr(erro.value.orig, "sqlstate", None) == "22023"
        assert motivo is None or motivo not in str(erro.value.orig)


def test_motivo_fica_fora_do_log(
    par: str, equipe: dict[str, Pessoa], owner_engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    marcar_sondagem(owner_engine, par)
    cliente = interno(equipe["gestor"])
    assert descartar(cliente, par).status_code == 204
    assert MOTIVO not in cliente.post(url(par), json=CORPO).text
    assert MOTIVO not in caplog.text


def esperar_travas(conn: Any, quantas: int) -> None:
    limite = monotonic() + 10
    consulta = text(
        "SELECT count(*) FROM pg_locks l JOIN pg_database d ON d.oid = l.database"
        " WHERE d.datname = current_database() AND l.locktype = 'advisory' AND NOT l.granted"
    )
    while conn.execute(consulta).scalar_one() < quantas:
        assert monotonic() < limite
        sleep(0.01)


def test_dois_cliques_juntos_um_descarta_e_o_outro_recebe_409(
    par: str, equipe: dict[str, Pessoa], owner_engine: Engine
) -> None:
    marcar_sondagem(owner_engine, par)
    clientes = [interno(equipe["gestor"]), interno(equipe["administrativo"])]
    vista = marca_vista(clientes[0], par)
    with ThreadPoolExecutor(2) as fios:
        with owner_engine.begin() as conn:
            # a trava do CNPJ vem antes da do par: com ela presa, o par continua livre
            conn.execute(text(TRAVA_CNPJ), {"p": par})
            corpo = {"motivo": MOTIVO, "marca": vista}
            cliques = [fios.submit(c.post, url(par), json=corpo) for c in clientes]
            esperar_travas(conn, 2)
            conn.execute(
                text("SELECT 1 FROM pedido_seguradoras WHERE id = :p FOR UPDATE NOWAIT"), {"p": par}
            )
        respostas = [c.result(timeout=15) for c in cliques]
    assert sorted(r.status_code for r in respostas) == [204, 409]
    assert next(r for r in respostas if r.status_code == 409).json() == SEM_MARCA
    assert len(owner(owner_engine, "SELECT 1 FROM cadastro_marcas_descartadas")) == 1


def test_sondagem_iniciada_antes_do_descarte_e_gravada_depois_volta_a_bloquear(
    par: str, equipe: dict[str, Pessoa], owner_engine: Engine
) -> None:
    """sondar_um grava a hora do início: a comparação é por igualdade, não por "mais nova"."""
    marcar_sondagem(owner_engine, par)
    cliente = interno(equipe["gestor"])
    assert descartar(cliente, par).status_code == 204
    owner(
        owner_engine,
        "UPDATE pedido_seguradoras SET sondagem_em = sondagem_em - interval '1 second'",
    )
    assert marcas(cliente) == ["sondagem"]


def test_disparo_que_entra_antes_do_descarte_vence(
    par: str, equipe: dict[str, Pessoa], owner_engine: Engine
) -> None:
    """Vale para quem toma a trava de CNPJ, como a confirmação do envio (0030), não a prévia."""
    marcar_sondagem(owner_engine, par)
    cliente = interno(equipe["gestor"])
    corpo = {"motivo": MOTIVO, "marca": marca_vista(cliente, par)}
    with ThreadPoolExecutor(1) as fio:
        with owner_engine.begin() as conn:
            conn.execute(text(TRAVA_CNPJ), {"p": par})
            conn.execute(
                text("SELECT 1 FROM pedido_seguradoras WHERE id = :p FOR UPDATE"), {"p": par}
            )
            clique = fio.submit(cliente.post, url(par), json=corpo)
            limite = monotonic() + 10
            while not conn.execute(
                text(
                    "SELECT count(*) FROM pg_locks WHERE NOT granted"
                    " AND pg_backend_pid() = ANY(pg_blocking_pids(pid))"
                )
            ).scalar_one():
                assert monotonic() < limite
                sleep(0.01)
            conn.execute(
                text(
                    "INSERT INTO robo_execucoes (tenant_id, par_id)"
                    " SELECT tenant_id, id FROM pedido_seguradoras WHERE id = :p"
                ),
                {"p": par},
            )
        resposta = clique.result(timeout=15)
    assert (resposta.status_code, resposta.json()) == (409, EM_ANDAMENTO)


def test_tabela_e_funcoes_com_privilegio_minimo(owner_engine: Engine) -> None:
    [linha] = owner(
        owner_engine,
        """
        SELECT c.relrowsecurity AND c.relforcerowsecurity AS rls,
               EXISTS (SELECT FROM unnest(ARRAY['crm_app', 'crm_publico', 'crm_auth']) r
                        WHERE has_table_privilege(r, c.oid,
                              'SELECT,INSERT,UPDATE,DELETE,TRUNCATE')) AS acesso
          FROM pg_class c WHERE c.oid = 'public.cadastro_marcas_descartadas'::regclass
        """,
    )
    assert dict(linha) == {"rls": True, "acesso": False}
    for funcao in (
        "cadastro_descartar_ja_cadastrado(uuid, text)",
        "cadastro_pares_ja_cadastrado()",
    ):
        [f] = owner(
            owner_engine,
            "SELECT p.prosecdef, p.proconfig, has_function_privilege('crm_app', p.oid, 'EXECUTE')"
            " AS app, has_function_privilege('crm_publico', p.oid, 'EXECUTE') AS publico"
            " FROM pg_proc p WHERE p.oid = CAST(:f AS regprocedure)",
            f=funcao,
        )
        assert f["prosecdef"] and f["app"] and not f["publico"]
        assert f["proconfig"] == ["search_path=pg_catalog, public, pg_temp"]


def test_expurgo_da_execucao_leva_o_motivo(
    par: str, equipe: dict[str, Pessoa], owner_engine: Engine
) -> None:
    marcar_execucao(owner_engine, par)
    cliente = interno(equipe["gestor"])
    assert descartar(cliente, par).status_code == 204
    owner(
        owner_engine,
        "UPDATE pedido_seguradoras SET status = 'cancelado',"
        " atualizado_em = now() - interval '13 months'",
    )
    owner(owner_engine, "SELECT robo_expurgar_execucoes(12)")
    assert owner(owner_engine, "SELECT 1 FROM cadastro_marcas_descartadas") == []
    acoes = owner(
        owner_engine, "SELECT 1 FROM auditoria_cadastro WHERE acao = 'descartar_ja_cadastrado'"
    )
    assert len(acoes) == 1


def test_migracao_desce_e_sobe(
    par: str,
    equipe: dict[str, Pessoa],
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    marcar_sondagem(owner_engine, par)
    assert descartar(interno(equipe["gestor"]), par).status_code == 204
    monkeypatch.delenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", raising=False)
    try:
        recusa = _alembic("downgrade", "0093")
        assert recusa.returncode != 0
        assert "CRM_PERMITIR_DOWNGRADE_COM_DADOS=1" in recusa.stderr
        monkeypatch.setenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", "1")
        desce = _alembic("downgrade", "0093")
        assert desce.returncode == 0, desce.stderr
        [antigo] = owner(
            owner_engine,
            "SELECT to_regclass('public.cadastro_marcas_descartadas') IS NULL AS sem_tabela,"
            " to_regprocedure('public.cadastro_descartar_ja_cadastrado(uuid, text)') IS NULL"
            " AS sem_funcao, to_regprocedure('public.cadastro_pares_ja_cadastrado()') IS NOT NULL"
            " AS com_lista, has_function_privilege('crm_app',"
            " 'public.cadastro_pares_ja_cadastrado()', 'EXECUTE') AS app",
        )
        assert set(antigo.values()) == {True}
    finally:
        sobe = _alembic("upgrade", "head")
        assert sobe.returncode == 0, sobe.stderr
    assert marcas(interno(equipe["gestor"])) == ["sondagem"]


@pytest.mark.parametrize("nova", [marcar_sondagem, marcar_execucao])
def test_marca_trocada_entre_a_leitura_e_o_clique_nao_descarta(
    par: str,
    equipe: dict[str, Pessoa],
    owner_engine: Engine,
    nova: Callable[[Engine, str], None],
) -> None:
    marcar_sondagem(owner_engine, par)
    cliente = interno(equipe["gestor"])
    vista = marca_vista(cliente, par)
    nova(owner_engine, par)
    resposta = cliente.post(url(par), json={"motivo": MOTIVO, "marca": vista})
    assert (resposta.status_code, resposta.json()) == (409, MUDOU)
    assert owner(owner_engine, "SELECT 1 FROM cadastro_marcas_descartadas") == []
    assert faltas(cliente, par) == ["ja_cadastrado"]


@pytest.mark.parametrize(("nova", "status"), [(marcar_sondagem, 409), (marcar_execucao, 204)])
def test_marca_gravada_entre_a_leitura_e_a_funcao_nunca_sai(
    par: str,
    equipe: dict[str, Pessoa],
    owner_engine: Engine,
    nova: Callable[[Engine, str], None],
    status: int,
) -> None:
    """Sondagem nova altera o par (40001, 409); execução nova tem outra chave e segue valendo."""
    marcar_sondagem(owner_engine, par)
    cliente = interno(equipe["gestor"])
    corpo = {"motivo": MOTIVO, "marca": marca_vista(cliente, par)}
    gravadas: list[None] = []

    def gravar(conn: Any, cursor: Any, sql: str, *_: Any) -> None:
        if "cadastro_descartar_ja_cadastrado" in sql and not gravadas:
            gravadas.append(None)
            nova(owner_engine, par)  # outra conexão, confirmada antes da função

    event.listen(get_engine(), "before_cursor_execute", gravar)
    try:
        resposta = cliente.post(url(par), json=corpo)
    finally:
        event.remove(get_engine(), "before_cursor_execute", gravar)
    assert gravadas and resposta.status_code == status, resposta.text
    if status == 409:
        assert resposta.json() == MUDOU
    assert faltas(cliente, par) == ["ja_cadastrado"]


def test_conexao_volta_ao_pool_no_isolamento_comum_e_sem_trava(
    par: str, equipe: dict[str, Pessoa], owner_engine: Engine
) -> None:
    marcar_sondagem(owner_engine, par)
    cliente = interno(equipe["gestor"])
    assert descartar(cliente, par, "abc").status_code == 422
    assert descartar(cliente, par).status_code == 204
    assert descartar(cliente, par).status_code == 409
    engine = get_engine()
    abertas = [engine.connect() for _ in range(engine.pool.checkedin())]  # type: ignore[attr-defined]
    try:
        assert abertas
        for conn in abertas:
            assert conn.execute(text("SHOW transaction_isolation")).scalar_one() == "read committed"
    finally:
        for conn in abertas:
            conn.close()
    assert (
        owner(
            owner_engine,
            "SELECT 1 FROM pg_locks l JOIN pg_database d ON d.oid = l.database"
            " WHERE d.datname = current_database() AND l.locktype = 'advisory'",
        )
        == []
    )


def sinais(cliente: Any, par: str) -> tuple[bool, bool, bool]:
    pedido = cliente.get("/cadastros/pares").json()["itens"][0]["pedido_id"]
    [linha] = [
        p for p in cliente.get(f"/cadastros/pedidos/{pedido}").json()["pares"] if p["id"] == par
    ]
    return (
        linha["marca_ja_cadastrado"] is not None,
        linha["sondagem_descartada"],
        linha["robo_sem_marca"],
    )


def test_pedido_informa_marca_e_descarte_so_a_quem_edita(
    par: str, equipe: dict[str, Pessoa], owner_engine: Engine
) -> None:
    marcar_sondagem(owner_engine, par)
    gestor = interno(equipe["gestor"])
    assert sinais(gestor, par) == (True, False, True)
    assert sinais(interno(equipe["administrativo"]), par) == (True, False, True)
    assert sinais(interno(equipe["comercial"]), par) == (False, False, False)
    assert descartar(gestor, par).status_code == 204
    assert sinais(gestor, par) == (False, True, True)
    marcar_execucao(owner_engine, par)
    assert sinais(gestor, par) == (True, True, False)
    marcar_sondagem(owner_engine, par)
    assert sinais(gestor, par) == (True, False, False)


def test_contador_em_revisao_nao_conta_marca_descartada(
    par: str, equipe: dict[str, Pessoa], owner_engine: Engine
) -> None:
    def em_revisao() -> int:
        dados = cliente.get("/cadastros/robo/envios").json()
        return int(dados["contadores"]["em_revisao"])

    def envio() -> None:
        marcar_execucao(owner_engine, par)
        owner(
            owner_engine,
            "INSERT INTO robo_execucoes (tenant_id, par_id, etapa, situacao, motivo, criado_em,"
            " concluido_em, previa_execucao_id, aprovada_por, aprovada_em, aprovada_hash)"
            " SELECT tenant_id, par_id, 'finalizar', situacao, motivo, clock_timestamp(),"
            " clock_timestamp(), id, :u, now(), sha256('ficticio')"
            " FROM robo_execucoes WHERE par_id = :p AND etapa <> 'finalizar'"
            " ORDER BY criado_em DESC LIMIT 1",
            p=par,
            u=equipe["gestor"].id,
        )

    cliente = interno(equipe["gestor"])
    envio()
    assert em_revisao() == 1
    assert descartar(cliente, par).status_code == 204
    assert em_revisao() == 0
    envio()
    assert em_revisao() == 1
