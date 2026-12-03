"""Q14/Q27/Q31: aplicar-regras fecha a fila já resolvida, preenche vazios e promove a ativo."""

import uuid
from typing import Any

from sqlalchemy import Engine, text

from app import cli
from app.base_corretores.importador import inserir_revisao
from app.base_corretores.regras import CHAVES, aplicar_regras
from tests.base_corretores.test_importador_db import carregar, consultar, corretor
from tests.conftest import criar_inquilino
from tests.fixtures.base_corretores.gerar_planilha import ALFA, BETA, GAMA, ZETA

ZEROS = dict.fromkeys(CHAVES, 0)


def regras(owner_engine: Engine, tenant: uuid.UUID) -> dict[str, int]:
    with owner_engine.begin() as conn:
        return dict(aplicar_regras(conn, tenant))


def sql(owner_engine: Engine, q: str, **p: Any) -> None:
    with owner_engine.begin() as conn:
        conn.execute(text(q), p)


def abrir(
    owner_engine: Engine, tenant: uuid.UUID, tipo: str, doc: str, payload: dict[str, Any]
) -> None:
    c = corretor(owner_engine, doc).id
    with owner_engine.begin() as conn:
        assert inserir_revisao(conn, tenant, tipo, c, payload)


def decisoes(owner_engine: Engine, tipo: str) -> list[tuple[str, str | None]]:
    return [
        (r.payload.get("motivo", ""), r.decisao)
        for r in consultar(
            owner_engine,
            "SELECT payload, decisao FROM fila_revisao WHERE tipo = CAST(:t AS tipo_revisao)"
            " AND payload ? 'motivo' ORDER BY id",  # sem motivo: itens do importador
            t=tipo,
        )
    ]


def verificar(owner_engine: Engine, doc: str, status: str | None) -> None:
    sql(
        owner_engine,
        "UPDATE vinculos_seguradora SET status_verificado = CAST(:s AS status_vinculo)"
        " WHERE seguradora = 'mapfre' AND corretor_id = :c",
        s=status,
        c=corretor(owner_engine, doc).id,
    )


def test_fecha_susep_faltando(owner_engine: Engine, tenant: uuid.UUID) -> None:
    carregar(owner_engine, tenant)
    assert regras(owner_engine, tenant) == {**ZEROS, "fechado_susep_faltando": 1}
    (item,) = consultar(owner_engine, "SELECT * FROM fila_revisao WHERE tipo = 'susep_faltando'")
    sistema = consultar(owner_engine, "SELECT id FROM usuarios WHERE nome = 'Importação planilha'")
    assert item.decisao == "fechado_regra_q31" and item.resolvido_por == sistema[0].id
    assert item.resolvido_em is not None
    assert regras(owner_engine, tenant) == ZEROS


def test_divergencia_status_so_quando_portal_confirmou(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    carregar(owner_engine, tenant)
    verificar(owner_engine, ALFA, "cadastrado")
    verificar(owner_engine, ZETA, "nao_aprovado")
    base = {"seguradora": "Mapfre", "status_planilha": "nao_aprovado"}
    abrir(
        owner_engine, tenant, "divergencia_status", ALFA, {**base, "motivo": "cadastrado_na_fonte"}
    )
    abrir(owner_engine, tenant, "divergencia_status", ALFA, {**base, "motivo": "ausente_na_fonte"})
    abrir(
        owner_engine, tenant, "divergencia_status", ALFA, {**base, "motivo": "status_desconhecido"}
    )
    abrir(
        owner_engine, tenant, "divergencia_status", ZETA, {**base, "motivo": "cadastrado_na_fonte"}
    )
    assert regras(owner_engine, tenant)["fechado_divergencia_status"] == 1
    assert decisoes(owner_engine, "divergencia_status") == [
        ("cadastrado_na_fonte", "fechado_regra_q27"),
        ("ausente_na_fonte", None),
        ("status_desconhecido", None),
        ("cadastrado_na_fonte", None),  # vínculo atual não é positivo
    ]
    assert regras(owner_engine, tenant)["fechado_divergencia_status"] == 0


def test_divergencia_susep(owner_engine: Engine, tenant: uuid.UUID) -> None:
    carregar(owner_engine, tenant)
    sql(
        owner_engine,
        "UPDATE corretores SET susep_situacao = 'ATIVO',"
        " susep_consultada_em = now() WHERE documento = :d",
        d=ALFA,
    )
    sql(
        owner_engine,
        "UPDATE corretores SET susep_situacao = 'SUSPENSO',"
        " susep_consultada_em = now() WHERE documento = :d",
        d=ZETA,
    )
    for doc, motivo in ((ALFA, "numero"), (ALFA, "situacao"), (ZETA, "situacao"), (GAMA, "x")):
        abrir(owner_engine, tenant, "divergencia_susep", doc, {"motivo": motivo})
    assert regras(owner_engine, tenant)["fechado_divergencia_susep"] == 1
    assert decisoes(owner_engine, "divergencia_susep") == [
        ("numero", None),
        ("situacao", "fechado_regra_q31"),
        ("situacao", None),  # SUSEP suspensa
        ("x", None),  # nunca consultada
    ]


def test_preenche_so_vazios_de_receita_ativa(owner_engine: Engine, tenant: uuid.UUID) -> None:
    carregar(owner_engine, tenant)
    receita = "municipio_receita = 'SERRA', bairro_receita = 'CENTRO', uf_receita = 'ES'"
    sql(
        owner_engine,
        f"UPDATE corretores SET {receita}, situacao_receita = 'ATIVA',"
        " cidade = '  ', bairro = NULL, uf = NULL WHERE documento = :d",
        d=ALFA,
    )
    sql(
        owner_engine,
        f"UPDATE corretores SET {receita}, situacao_receita = 'BAIXADA',"
        " cidade = NULL WHERE documento = :d",
        d=GAMA,
    )
    sql(
        owner_engine,
        f"UPDATE corretores SET {receita}, situacao_receita = 'ATIVA',"
        " cidade = 'Vila Velha', bairro = 'Manual', uf = 'ES' WHERE documento = :d",
        d=ZETA,
    )
    assert regras(owner_engine, tenant) == {
        **ZEROS, "fechado_susep_faltando": 1,
        "cidade_preenchida": 1, "bairro_preenchido": 1, "uf_preenchida": 1,
    }  # fmt: skip
    alfa = corretor(owner_engine, ALFA)
    assert (alfa.cidade, alfa.bairro, alfa.uf) == ("SERRA", "CENTRO", "ES")
    assert corretor(owner_engine, GAMA).cidade is None  # Receita não ATIVA
    zeta = corretor(owner_engine, ZETA)
    assert (zeta.cidade, zeta.bairro) == ("Vila Velha", "Manual")  # preenchido: intocado
    fontes = consultar(
        owner_engine,
        "SELECT campo, fonte FROM procedencia_campos WHERE corretor_id = :c"
        " AND campo IN ('cidade', 'bairro', 'uf')",
        c=alfa.id,
    )
    assert {tuple(f) for f in fontes} == {
        ("cidade", "receita"),
        ("bairro", "receita"),
        ("uf", "receita"),
    }
    assert regras(owner_engine, tenant) == ZEROS


def test_etapa_prospecto_vira_ativo(owner_engine: Engine, tenant: uuid.UUID) -> None:
    carregar(owner_engine, tenant)
    # Q31: SUSEP ativa no cadastro oficial basta, mesmo sem número na planilha
    consulta = "susep = NULL, susep_situacao = 'Ativo', susep_consultada_em = now()"
    for doc in (GAMA, BETA, ZETA):
        verificar(owner_engine, doc, "cadastrado")
    sql(owner_engine, f"UPDATE corretores SET {consulta} WHERE documento = :d", d=GAMA)
    sql(
        owner_engine,
        "UPDATE corretores SET susep_situacao = 'SUSPENSO',"
        " susep_consultada_em = now() WHERE documento IN (:b, :a)",
        b=BETA,
        a=ALFA,
    )
    # ZETA: vínculo confirmado mas SUSEP nunca consultada
    assert regras(owner_engine, tenant) == {**ZEROS, "fechado_susep_faltando": 1, "etapa_ativo": 1}
    etapas = {c: corretor(owner_engine, c).etapa for c in (GAMA, BETA, ZETA, ALFA)}
    assert etapas == {GAMA: "ativo", BETA: "prospecto", ZETA: "prospecto", ALFA: "ativo"}
    assert regras(owner_engine, tenant) == ZEROS


def test_em_processo_nao_promove(owner_engine: Engine, tenant: uuid.UUID) -> None:
    carregar(owner_engine, tenant)
    verificar(owner_engine, GAMA, "em_processo")
    sql(
        owner_engine,
        "UPDATE corretores SET susep_situacao = 'ATIVO', susep_consultada_em = now()"
        " WHERE documento = :d",
        d=GAMA,
    )
    assert regras(owner_engine, tenant)["etapa_ativo"] == 0
    assert corretor(owner_engine, GAMA).etapa == "prospecto"


def test_anonimizado_e_ignorado(owner_engine: Engine, tenant: uuid.UUID) -> None:
    carregar(owner_engine, tenant)
    beta = corretor(owner_engine, BETA).id
    sql(owner_engine, "UPDATE corretores SET etapa = 'perdido' WHERE id = :c", c=beta)
    sql(
        owner_engine,
        "UPDATE corretores SET fim_parceria_em = current_date - 800 WHERE id = :c",
        c=beta,
    )
    sql(owner_engine, "SELECT corretores_anonimizar_vencidos()")
    assert regras(owner_engine, tenant) == {**ZEROS, "fechado_susep_faltando": 1}
    antes = consultar(
        owner_engine, "SELECT cidade, etapa::text AS e FROM corretores WHERE id = :c", c=beta
    )[0]
    assert (antes.cidade, antes.e) == (None, "perdido")


def test_cli_imprime_contagem(owner_engine: Engine, tenant: uuid.UUID, capsys: Any) -> None:
    carregar(owner_engine, tenant)
    assert cli.main(["base-corretores", "aplicar-regras", "--tenant", str(tenant)]) == 0
    assert "'fechado_susep_faltando': 1" in capsys.readouterr().out


def test_reimportar_apos_preencher_nao_gera_divergencia(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    carregar(owner_engine, tenant)
    sql(
        owner_engine,
        "UPDATE corretores SET situacao_receita = 'ATIVA', municipio_receita = 'SERRA',"
        " bairro_receita = 'CENTRO', uf_receita = 'ES'",
    )
    feito = regras(owner_engine, tenant)
    assert feito["cidade_preenchida"] + feito["bairro_preenchido"] + feito["uf_preenchida"] > 0
    antes = consultar(owner_engine, "SELECT count(*) AS n FROM fila_revisao")[0].n
    campos = consultar(owner_engine, "SELECT id, cidade, bairro, uf FROM corretores ORDER BY id")
    carregar(owner_engine, tenant)
    assert consultar(owner_engine, "SELECT count(*) AS n FROM fila_revisao")[0].n == antes
    depois = consultar(owner_engine, "SELECT id, cidade, bairro, uf FROM corretores ORDER BY id")
    assert depois == campos


def test_outro_inquilino_e_item_resolvido_intocados(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    carregar(owner_engine, tenant)
    # item já decidido por humano: nem decisao nem resolvido_em mudam
    gestor = consultar(owner_engine, "SELECT id FROM usuarios LIMIT 1")[0].id
    sql(
        owner_engine,
        "UPDATE fila_revisao SET decisao = 'aprovar', resolvido_por = :u, resolvido_em = now()"
        " WHERE tipo = 'susep_faltando'",
        u=gestor,
    )
    outro = criar_inquilino(owner_engine, "Outra")
    carregar(owner_engine, outro)
    sql(
        owner_engine,
        "UPDATE corretores SET situacao_receita = 'ATIVA', municipio_receita = 'SERRA'"
        " WHERE tenant_id = :o",
        o=outro,
    )
    assert regras(owner_engine, tenant) == ZEROS  # nada no inquilino, item humano intacto
    humanos = consultar(
        owner_engine, "SELECT decisao FROM fila_revisao WHERE tipo = 'susep_faltando'"
    )
    assert sorted(r.decisao or "" for r in humanos) == ["", "aprovar"]
    aberto = consultar(
        owner_engine,
        "SELECT count(*) AS n FROM fila_revisao WHERE tenant_id = :o AND decisao IS NULL",
        o=outro,
    )[0].n
    assert aberto > 0  # fila do outro inquilino segue aberta
    after = consultar(
        owner_engine,
        "SELECT count(*) FILTER (WHERE cidade IS NULL) AS vazias,"
        " count(*) FILTER (WHERE etapa = 'prospecto') AS pros FROM corretores"
        " WHERE tenant_id = :o",
        o=outro,
    )[0]
    assert after.vazias > 0 and after.pros > 0  # nada preenchido nem promovido lá
