"""Cruzamento com seguradora no banco (spec 011, regras 10–12). Só dados fictícios."""

import os
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from openpyxl import load_workbook
from sqlalchemy import Engine, text

from app import cli
from app.base_corretores.adapters import ADAPTERS
from app.base_corretores.cruzamento import cruzar
from app.base_corretores.matcher import RegistroFonte
from app.base_corretores.resolver_nome import resolver_registros
from tests.base_corretores.test_adapter_mapfre import FIXTURE as MAPFRE
from tests.base_corretores.test_importador_db import carregar, consultar
from tests.fixtures.base_corretores.gerar_planilha import ALFA, BETA, GAMA, ZETA

# ALFA: Mapfre cadastrado; ZETA: Mapfre nao_aprovado; GAMA: Mapfre nao_verificado
POR_CNPJ_ZETA = RegistroFonte("200", "ZETA NA SEGURADORA", ZETA, None, None)
POR_NOME_GAMA = RegistroFonte("300", "GAMA CORRETORA", None, None, None)
INEXISTENTE = RegistroFonte("400", "OMEGA FICTICIA XYZ", None, None, None)


def rodar(
    owner_engine: Engine, tenant: uuid.UUID, registros: list[RegistroFonte], parcial: bool
) -> Counter[str]:
    carregar(owner_engine, tenant)
    with owner_engine.begin() as conn:
        return cruzar(conn, tenant, "mapfre", registros, parcial, fonte="csv").contagem


def vinculo(owner_engine: Engine, doc: str) -> Any:
    return consultar(
        owner_engine,
        "SELECT v.* FROM vinculos_seguradora v JOIN corretores c ON c.id = v.corretor_id"
        " JOIN seguradoras s ON s.codigo = v.seguradora"
        " WHERE c.documento = :d AND s.nome = 'Mapfre'",
        d=doc,
    )[0]


def itens(owner_engine: Engine, tipo: str) -> list[Any]:
    return [
        r.payload
        for r in consultar(
            owner_engine,
            # só itens do cruzamento (os do importador não têm codigo nem motivo)
            "SELECT payload FROM fila_revisao WHERE tipo = CAST(:t AS tipo_revisao)"
            " AND (payload ? 'codigo' OR payload ? 'motivo') ORDER BY id",
            t=tipo,
        )
    ]


def test_auto_grava_verificado_e_nome_nunca_cria_vinculo(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    alfa = RegistroFonte("100", "ALFA NA SEGURADORA", ALFA, None, None)
    c = rodar(owner_engine, tenant, [alfa, POR_NOME_GAMA, INEXISTENTE], parcial=True)
    assert (c["auto"], c["pendente"], c["nao_encontrada"], c["registros"]) == (1, 1, 1, 3)
    v = vinculo(owner_engine, ALFA)
    assert (v.status_verificado, v.fonte, v.codigo_na_seguradora) == ("cadastrado", "csv", "100")
    assert v.verificado_em is not None and v.verificado_por is not None
    g = vinculo(owner_engine, GAMA)
    assert (g.status_verificado, g.codigo_na_seguradora, g.fonte) == (None, None, "planilha")
    aliases = {
        a.codigo: a
        for a in consultar(owner_engine, "SELECT * FROM aliases_seguradora ORDER BY codigo")
    }
    assert aliases["100"].status_revisao == "auto" and aliases["100"].corretor_id is not None
    for codigo in ("300", "400"):
        assert aliases[codigo].status_revisao == "pendente"
        assert aliases[codigo].corretor_id is None
    assert aliases["300"].confianca == 100
    match = itens(owner_engine, "match_nome")
    assert len(match) == 1 and match[0]["codigo"] == "300" and match[0]["pre_aprovar"]
    assert match[0]["candidatos"][0]["score"] == 100
    # reexecução: sem item novo nem alias duplicado
    with owner_engine.begin() as conn:
        cruzar(conn, tenant, "mapfre", [alfa, POR_NOME_GAMA, INEXISTENTE], True, fonte="csv")
    assert len(itens(owner_engine, "match_nome")) == 1
    assert len(consultar(owner_engine, "SELECT 1 FROM aliases_seguradora")) == 3


def test_parcial_ausente_vai_para_conferir_sem_revisao(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    c = rodar(owner_engine, tenant, [POR_CNPJ_ZETA], parcial=True)
    assert c["conferir_no_portal"] == 1
    payloads = itens(owner_engine, "divergencia_status")
    assert [p["motivo"] for p in payloads] == ["cadastrado_na_fonte"]  # ZETA nao_aprovado
    assert payloads[0]["status_planilha"] == "nao_aprovado"


def test_completa_ausente_gera_divergencia(owner_engine: Engine, tenant: uuid.UUID) -> None:
    c = rodar(owner_engine, tenant, [POR_CNPJ_ZETA], parcial=False)
    assert c["divergencia_status"] == 2 and c["conferir_no_portal"] == 0
    motivos = sorted(p["motivo"] for p in itens(owner_engine, "divergencia_status"))
    assert motivos == ["ausente_na_fonte", "cadastrado_na_fonte"]


def test_candidato_por_nome_nao_vira_ausente(owner_engine: Engine, tenant: uuid.UUID) -> None:
    por_nome_alfa = RegistroFonte("300", "ALFA CORRETORA DE SEGUROS LTDA", None, None, None)
    c = rodar(owner_engine, tenant, [por_nome_alfa], parcial=False)
    assert c["match_nome"] == 1
    alfa = consultar(owner_engine, "SELECT id FROM corretores WHERE documento = :d", d=ALFA)[0].id
    assert [
        p for p in itens(owner_engine, "divergencia_status") if p["motivo"] == "ausente_na_fonte"
    ] == []
    assert str(alfa) in {
        x["corretor_id"] for p in itens(owner_engine, "match_nome") for x in p["candidatos"]
    }


def test_seguradora_desconhecida(owner_engine: Engine, tenant: uuid.UUID) -> None:
    carregar(owner_engine, tenant)
    with pytest.raises(ValueError), owner_engine.begin() as conn:
        cruzar(conn, tenant, "Inexistente", [], True)


def test_cli_recusa_seguradora_sem_adapter(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        cli.main(["base-corretores", "cruzar", "metlife", "x.csv", "--tenant", str(uuid.uuid4())])
    assert "invalid choice" in capsys.readouterr().err


def test_cli_mapfre_sempre_parcial_imprime_so_counter(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    carregar(owner_engine, tenant)
    saida = tmp_path / "cruz.xlsx"
    argv = ["base-corretores", "cruzar", "mapfre", str(MAPFRE), "--tenant", str(tenant)]
    argv.append("--sem-resolver")
    assert cli.main([*argv, "--saida", str(saida)]) == 0  # sem --parcial: Mapfre é parcial (Q19)
    impresso = capsys.readouterr().out
    assert (
        "'registros': 3" in impresso and "conferir_no_portal" not in impresso
    )  # candidato por nome não é ausente
    assert "ZETA" not in impresso and "32185" not in impresso
    assert "Conferir no portal" in load_workbook(saida).sheetnames
    rel = tmp_path / "conf.xlsx"
    argv = ["base-corretores", "relatorio", "conferencia", "--tenant", str(tenant)]
    assert cli.main([*argv, "--saida", str(rel)]) == 0 and rel.exists()


def test_cli_zurich_sem_cnpj_nunca_gera_ausente_na_fonte(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    carregar(owner_engine, tenant)
    lista = tmp_path / "zurich.csv"  # nenhum nome bate com a planilha fictícia
    lista.write_text(
        "codigo;nome;cnpj;status_no_portal;data_coleta\n900;OMEGA FICTICIA XYZ;;;2026-12-01\n",
        encoding="utf-8-sig",
    )
    argv = [
        "base-corretores",
        "cruzar",
        "zurich",
        str(lista),
        "--tenant",
        str(tenant),
        "--sem-resolver",
    ]
    assert cli.main(argv) == 0  # sem --parcial: Zurich é parcial (sem CNPJ na fonte)
    assert "'divergencia_status'" not in capsys.readouterr().out
    motivos = [p["motivo"] for p in itens(owner_engine, "divergencia_status")]
    assert "ausente_na_fonte" not in motivos


def executar(owner_engine: Engine, tenant: uuid.UUID, sql: str, **p: Any) -> None:
    with owner_engine.begin() as conn:
        conn.execute(text(sql), p)


def test_auto_fecha_match_nome_aberto(owner_engine: Engine, tenant: uuid.UUID) -> None:
    rodar(owner_engine, tenant, [POR_NOME_GAMA], parcial=True)
    with owner_engine.begin() as conn:
        gama = RegistroFonte("300", "GAMA CORRETORA", GAMA, None, None)
        assert cruzar(conn, tenant, "mapfre", [gama], True, fonte="csv").contagem["auto"] == 1
    item = consultar(owner_engine, "SELECT * FROM fila_revisao WHERE tipo = 'match_nome'")
    assert len(item) == 1 and item[0].decisao == "fechado_por_cnpj"
    assert item[0].resolvido_por is not None and item[0].resolvido_em is not None


def test_codigo_ambiguo_cria_vinculos_mas_nao_liga_alias(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    regs = [
        RegistroFonte("600", "ALFA X", ALFA, None, None),
        RegistroFonte("600", "ZETA X", ZETA, None, None),
    ]
    c = rodar(owner_engine, tenant, regs, parcial=True)
    assert c["codigo_ambiguo"] == 1
    for doc in (ALFA, ZETA):
        v = vinculo(owner_engine, doc)
        assert (v.status_verificado, v.codigo_na_seguradora) == ("cadastrado", "600")
    alias = consultar(owner_engine, "SELECT * FROM aliases_seguradora WHERE codigo = '600'")[0]
    assert (alias.status_revisao, alias.corretor_id) == ("pendente", None)
    match = itens(owner_engine, "match_nome")
    assert [m["motivo"] for m in match] == ["codigo_ambiguo"]
    assert len(match[0]["candidatos"]) == 2


def test_status_no_portal_desconhecido_e_rotulo_do_status(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    regs = [
        RegistroFonte("100", "ALFA X", ALFA, "Status Esquisito", None),
        RegistroFonte("200", "ZETA X", ZETA, "Em processo", None),
    ]
    rodar(owner_engine, tenant, regs, parcial=True)
    assert vinculo(owner_engine, ALFA).status_verificado == "nao_verificado"
    assert vinculo(owner_engine, ZETA).status_verificado == "em_processo"
    motivos = sorted(p["motivo"] for p in itens(owner_engine, "divergencia_status"))
    assert motivos == ["em_processo_na_fonte", "status_desconhecido"]


def test_vinculo_manual_nao_e_sobrescrito(owner_engine: Engine, tenant: uuid.UUID) -> None:
    carregar(owner_engine, tenant)
    executar(
        owner_engine, tenant,
        "UPDATE vinculos_seguradora v SET fonte = 'manual', status_verificado = 'sem_cadastro'"
        " FROM corretores c, seguradoras s WHERE c.id = v.corretor_id AND s.codigo = v.seguradora"
        " AND c.documento = :d AND s.nome = 'Mapfre'",
        d=ALFA,
    )  # fmt: skip
    with owner_engine.begin() as conn:
        alfa = RegistroFonte("100", "ALFA X", ALFA, None, None)
        cruzar(conn, tenant, "mapfre", [alfa], True, fonte="csv")
    v = vinculo(owner_engine, ALFA)
    assert (v.fonte, v.status_verificado, v.codigo_na_seguradora) == (
        "manual",
        "sem_cadastro",
        None,
    )
    assert [p["motivo"] for p in itens(owner_engine, "divergencia_status")] == ["manual_diverge"]


def _marcar_manual(owner_engine: Engine, tenant: uuid.UUID, status: str) -> None:
    """Marcação manual de ontem na Mapfre da ALFA."""
    executar(
        owner_engine, tenant,
        "UPDATE vinculos_seguradora v SET fonte = 'manual',"
        " status_verificado = CAST(:v AS status_vinculo), verificado_em = now() - interval '1 day'"
        " FROM corretores c WHERE c.id = v.corretor_id AND v.seguradora = 'mapfre'"
        " AND c.documento = :d",
        d=ALFA, v=status,
    )  # fmt: skip


def test_lista_nova_vence_manual_sem_cadastro_e_audita(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    """Spec 033, regra 7 (D5): fecha também o manual_diverge que já estava aberto."""
    carregar(owner_engine, tenant)
    _marcar_manual(owner_engine, tenant, "sem_cadastro")
    regs = [RegistroFonte("100", "ALFA X", ALFA, None, None)]
    antiga = datetime.now(UTC) - timedelta(days=2)
    with owner_engine.begin() as conn:  # lista mais velha que a marcação: revisão
        velha = cruzar(conn, tenant, "mapfre", regs, True, "csv", lista_em=antiga)
    assert velha.contagem["manual_substituido"] == 0
    v = vinculo(owner_engine, ALFA)
    assert (v.fonte, v.status_verificado) == ("manual", "sem_cadastro")

    with owner_engine.begin() as conn:
        nova = cruzar(conn, tenant, "mapfre", regs, True, "csv")
    assert nova.contagem["manual_substituido"] == 1
    v = vinculo(owner_engine, ALFA)
    assert (v.fonte, v.status_verificado, v.codigo_na_seguradora) == ("csv", "cadastrado", "100")
    with owner_engine.connect() as conn:
        fila = conn.execute(
            text(
                "SELECT f.id, f.decisao, f.payload FROM fila_revisao f"
                " WHERE f.tenant_id = :t AND f.payload->>'motivo' = 'manual_diverge' ORDER BY f.id"
            ),
            {"t": tenant},
        ).all()
        auditados = conn.execute(
            text(
                "SELECT fila_id, acao, decisao FROM auditoria_revisao"
                " WHERE tenant_id = :t ORDER BY fila_id"
            ),
            {"t": tenant},
        ).all()
    assert [(f.decisao, f.payload["decisao_lote"]) for f in fila] == [("aprovar", "D5")] * 2
    assert (fila[1].payload["status_manual"], fila[1].payload["status_verificado"]) == (
        "sem_cadastro",
        "cadastrado",
    )
    assert fila[1].payload["manual_em"]
    assert [tuple(a) for a in auditados] == [(f.id, "lote", "aprovar") for f in fila]

    with owner_engine.begin() as conn:
        assert cruzar(conn, tenant, "mapfre", regs, True, "csv").contagem["manual_substituido"] == 0


def _cruzar_em(owner_engine: Engine, tenant: uuid.UUID, status: str, em: datetime) -> Counter[str]:
    with owner_engine.begin() as conn:
        regs = [RegistroFonte("100", "ALFA X", ALFA, status, None)]
        return cruzar(conn, tenant, "mapfre", regs, True, "csv", lista_em=em).contagem


def test_lista_mais_velha_nao_rebaixa_verificacao_mais_nova(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    carregar(owner_engine, tenant)
    dia = datetime(2026, 12, 10, 12, tzinfo=UTC)
    assert vinculo(owner_engine, ALFA).verificado_em is None  # sem data: a lista grava
    _cruzar_em(owner_engine, tenant, "Em processo", dia)
    velha = _cruzar_em(owner_engine, tenant, "Cadastrado", dia - timedelta(days=150))
    assert (velha["lista_mais_antiga"], velha["divergencia_status"]) == (1, 0)
    v = vinculo(owner_engine, ALFA)
    assert (v.status_verificado, v.verificado_em) == ("em_processo", dia)
    assert itens(owner_engine, "divergencia_status") == []


def test_lista_mais_nova_ou_da_mesma_data_atualiza(owner_engine: Engine, tenant: uuid.UUID) -> None:
    carregar(owner_engine, tenant)
    dia = datetime(2026, 12, 10, 12, tzinfo=UTC)
    _cruzar_em(owner_engine, tenant, "Em processo", dia)
    igual = _cruzar_em(owner_engine, tenant, "Cadastrado", dia)
    assert igual["lista_mais_antiga"] == 0
    assert vinculo(owner_engine, ALFA).status_verificado == "cadastrado"
    nova = _cruzar_em(owner_engine, tenant, "Em processo", dia + timedelta(days=1))
    assert nova["lista_mais_antiga"] == 0
    v = vinculo(owner_engine, ALFA)
    assert (v.status_verificado, v.verificado_em) == ("em_processo", dia + timedelta(days=1))


@pytest.mark.parametrize("parcial", [False, True])
def test_ausente_de_lista_mais_velha_nao_vira_divergencia(
    owner_engine: Engine, tenant: uuid.UUID, parcial: bool
) -> None:
    carregar(owner_engine, tenant)
    dia = datetime(2026, 12, 10, 12, tzinfo=UTC)
    _cruzar_em(owner_engine, tenant, "Cadastrado", dia)
    for em, ausentes in [(dia - timedelta(days=150), 0), (dia + timedelta(days=1), 1)]:
        with owner_engine.begin() as conn:
            c = cruzar(conn, tenant, "mapfre", [], parcial, "csv", lista_em=em).contagem
        assert c["ausentes"] == ausentes
        motivos = [p["motivo"] for p in itens(owner_engine, "divergencia_status")]
        assert motivos == ["ausente_na_fonte"] * (ausentes if not parcial else 0)


def test_nova_rodada_igual_nao_muda_nada(owner_engine: Engine, tenant: uuid.UUID) -> None:
    carregar(owner_engine, tenant)
    dia = datetime(2026, 12, 10, 12, tzinfo=UTC)
    _cruzar_em(owner_engine, tenant, "Cadastrado", dia)
    antes = vinculo(owner_engine, ALFA)
    c = _cruzar_em(owner_engine, tenant, "Cadastrado", dia)
    assert c["lista_mais_antiga"] == 0 and c["divergencia_status"] == 0
    depois = vinculo(owner_engine, ALFA)
    assert (depois.status_verificado, depois.verificado_em) == (
        antes.status_verificado,
        antes.verificado_em,
    )


def test_cli_data_lista_vale_no_lugar_da_do_arquivo(
    owner_engine: Engine,
    tenant: uuid.UUID,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    carregar(owner_engine, tenant)
    lista = tmp_path / "youse.csv"
    lista.write_text(
        f"codigo;nome;cnpj;status_no_portal\n100;ALFA X;{ALFA};Cadastrado\n", encoding="utf-8"
    )
    argv = ["base-corretores", "cruzar", "youse", str(lista), "--tenant", str(tenant)]
    argv += ["--data-lista", "2026-07-01", "--saida", str(tmp_path / "cruz.xlsx")]
    assert cli.main(argv) == 0
    assert "data da lista: 2026-07-01 23:59 UTC" in capsys.readouterr().out
    v = consultar(
        owner_engine,
        "SELECT v.verificado_em FROM vinculos_seguradora v JOIN corretores c"
        " ON c.id = v.corretor_id WHERE c.documento = :d AND v.seguradora = 'youse'",
        d=ALFA,
    )[0]
    assert v.verificado_em == datetime(2026, 7, 1, 23, 59, 59, tzinfo=UTC)


def test_cli_data_lista_de_hoje_nao_passa_de_agora_e_futura_e_recusada(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    carregar(owner_engine, tenant)
    lista = tmp_path / "youse.csv"
    lista.write_text(
        f"codigo;nome;cnpj;status_no_portal\n100;ALFA X;{ALFA};Cadastrado\n", encoding="utf-8"
    )
    argv = ["base-corretores", "cruzar", "youse", str(lista), "--tenant", str(tenant)]
    argv += ["--saida", str(tmp_path / "cruz.xlsx"), "--data-lista"]
    hoje = datetime.now(UTC).date()
    assert cli.main([*argv, str(hoje + timedelta(days=2))]) == 2
    assert "não pode ser futura" in capsys.readouterr().err
    sql = (
        "SELECT verificado_em FROM vinculos_seguradora"
        " WHERE seguradora = 'youse' AND fonte <> 'planilha'"
    )
    assert consultar(owner_engine, sql) == []
    assert cli.main([*argv, str(hoje)]) == 0
    (v,) = consultar(owner_engine, sql)
    assert v.verificado_em <= datetime.now(UTC)


@pytest.mark.parametrize("por_alias", [False, True])
def test_d5_com_cnpj_deduzido_pelo_nome_so_vale_com_alias_aprovado(
    owner_engine: Engine, tenant: uuid.UUID, por_alias: bool
) -> None:
    carregar(owner_engine, tenant)
    _marcar_manual(owner_engine, tenant, "sem_cadastro")
    if por_alias:
        executar(
            owner_engine, tenant,
            "INSERT INTO aliases_seguradora (tenant_id, seguradora, codigo, corretor_id,"
            " status_revisao) SELECT tenant_id, 'mapfre', '100', id, 'aprovado' FROM corretores"
            " WHERE documento = :d",
            d=ALFA,
        )  # fmt: skip
    regs = [RegistroFonte("100", "ALFA X", ALFA, None, None, origem_cnpj="susep")]
    with owner_engine.begin() as conn:
        contagem = cruzar(conn, tenant, "mapfre", regs, True, "csv").contagem
    assert contagem["manual_substituido"] == int(por_alias)
    v = vinculo(owner_engine, ALFA)
    assert (v.fonte, v.status_verificado) == (
        ("csv", "cadastrado") if por_alias else ("manual", "sem_cadastro")
    )
    assert [p["motivo"] for p in itens(owner_engine, "divergencia_status")] == ["manual_diverge"]


@pytest.mark.parametrize("status", [(None, "Inativo"), ("Inativo", None)])
def test_d5_nao_vale_com_cnpj_repetido_em_status_diferentes(
    owner_engine: Engine, tenant: uuid.UUID, status: tuple[str | None, str | None]
) -> None:
    carregar(owner_engine, tenant)
    _marcar_manual(owner_engine, tenant, "sem_cadastro")
    regs = [RegistroFonte(f"10{i}", "ALFA X", ALFA, s, None) for i, s in enumerate(status)]
    with owner_engine.begin() as conn:
        contagem = cruzar(conn, tenant, "mapfre", regs, True, "csv").contagem
    assert contagem["manual_substituido"] == 0
    v = vinculo(owner_engine, ALFA)
    assert (v.fonte, v.status_verificado) == ("manual", "sem_cadastro")
    abertos = consultar(
        owner_engine,
        "SELECT 1 FROM fila_revisao WHERE payload->>'motivo' = 'manual_diverge'"
        " AND decisao IS NULL",
    )
    assert len(abertos) == 1


@pytest.mark.parametrize("manual", [False, True])
def test_cli_data_do_arquivo_vira_verificado_em(
    owner_engine: Engine,
    tenant: uuid.UUID,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    manual: bool,
) -> None:
    carregar(owner_engine, tenant)
    lista = tmp_path / "youse.csv"
    lista.write_text(
        f"codigo;nome;cnpj;status_no_portal\n100;ALFA X;{ALFA};Cadastrado\n", encoding="utf-8"
    )
    quando = datetime(2026, 2, 3, 12, 30, tzinfo=UTC)
    os.utime(lista, (quando.timestamp(), quando.timestamp()))
    if manual:
        executar(
            owner_engine, tenant,
            "UPDATE vinculos_seguradora v SET fonte = 'manual', status_verificado = 'sem_cadastro',"
            " verificado_em = '2026-01-01Z' FROM corretores c WHERE c.id = v.corretor_id"
            " AND c.documento = :d AND v.seguradora = 'youse'",
            d=ALFA,
        )  # fmt: skip
    argv = ["base-corretores", "cruzar", "youse", str(lista), "--tenant", str(tenant)]
    assert cli.main([*argv, "--saida", str(tmp_path / "cruz.xlsx")]) == 0
    saida = capsys.readouterr().out
    assert "data da lista: 2026-02-03 12:30 UTC" in saida
    assert ("'manual_substituido': 1" in saida) is manual
    assert [
        (v.status_verificado, v.verificado_em)
        for v in consultar(
            owner_engine,
            "SELECT v.status_verificado, v.verificado_em FROM vinculos_seguradora v"
            " JOIN corretores c ON c.id = v.corretor_id"
            " WHERE c.documento = :d AND v.seguradora = 'youse'",
            d=ALFA,
        )
    ] == [("cadastrado", quando)]


@pytest.mark.parametrize(
    ("manual", "no_portal"), [("nao_tem_interesse", None), ("sem_cadastro", "Em processo")]
)
def test_manual_continua_valendo_fora_da_d5(
    owner_engine: Engine, tenant: uuid.UUID, manual: str, no_portal: str | None
) -> None:
    carregar(owner_engine, tenant)
    _marcar_manual(owner_engine, tenant, manual)
    with owner_engine.begin() as conn:
        regs = [RegistroFonte("100", "ALFA X", ALFA, no_portal, None)]
        contagem = cruzar(conn, tenant, "mapfre", regs, True, "csv").contagem
    assert contagem["manual_substituido"] == 0
    v = vinculo(owner_engine, ALFA)
    assert (v.fonte, v.status_verificado) == ("manual", manual)
    assert [p["motivo"] for p in itens(owner_engine, "divergencia_status")] == ["manual_diverge"]


def test_alias_aprovado_de_anonimizado_vai_para_revisao(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    carregar(owner_engine, tenant)
    beta = consultar(owner_engine, "SELECT id FROM corretores WHERE documento = :d", d=BETA)[0].id
    executar(
        owner_engine, tenant,
        "INSERT INTO aliases_seguradora (tenant_id, seguradora, codigo, corretor_id,"
        " status_revisao) VALUES (:t, 'mapfre', '500', :c, 'aprovado')",
        t=tenant, c=beta,
    )  # fmt: skip
    # como em test_corretor_anonimizado_nao_volta: etapa antes, depois o fim da parceria
    executar(owner_engine, tenant, "UPDATE corretores SET etapa = 'perdido' WHERE id = :c", c=beta)
    executar(
        owner_engine, tenant,
        "UPDATE corretores SET fim_parceria_em = current_date - 800 WHERE id = :c", c=beta,
    )  # fmt: skip
    with owner_engine.begin() as conn:
        assert conn.execute(text("SELECT corretores_anonimizar_vencidos()")).scalar_one() == 1
    with owner_engine.begin() as conn:
        reg = RegistroFonte("500", "OMEGA FICTICIA XYZ", None, None, None)
        c = cruzar(conn, tenant, "mapfre", [reg], True, fonte="csv").contagem
    assert c["auto"] == 0
    assert [m["motivo"] for m in itens(owner_engine, "match_nome")] == ["alias_anonimizado"]


def test_cli_aceita_youse(owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path) -> None:
    carregar(owner_engine, tenant)
    youse = Path(__file__).parent.parent / "fixtures" / "base_corretores" / "youse_ficticio.csv"
    argv = ["base-corretores", "cruzar", "youse", str(youse), "--tenant", str(tenant)]
    assert cli.main([*argv, "--saida", str(tmp_path / "c.xlsx")]) == 0


NOME_CORTADO = "ALFA CORRETORA DE SEGUROS LTDA"  # 30 caracteres: nome cortado da Mapfre


def _sus(*docs: str) -> Any:
    return lambda termo: [
        {"cpfCnpj": d, "nome": "ALFA CORRETORA DE SEGUROS LTDA", "situacao": "Ativo"} for d in docs
    ]


def resolvido(
    owner_engine: Engine, tenant: uuid.UUID, *docs: str, base: bool = True
) -> tuple[list[RegistroFonte], dict[str, dict[str, Any]], Counter[str]]:
    extras: dict[str, dict[str, Any]] = {}
    regs, origens = resolver_registros(
        [RegistroFonte("100", NOME_CORTADO, None, None, 30)],
        [(ALFA, NOME_CORTADO)] if base else [],
        _sus(*docs),
        extras,
        intervalo=0,
    )
    return regs, extras, origens


def test_mapfre_nome_resolvido_cria_vinculo_confirmado(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    carregar(owner_engine, tenant)
    regs, extras, origens = resolvido(owner_engine, tenant, ALFA)
    assert origens == {"base+susep": 1}
    with owner_engine.begin() as conn:
        c = cruzar(conn, tenant, "mapfre", regs, True, fonte="csv", extras=extras).contagem
    assert (c["auto"], c["match_nome"]) == (1, 0)
    v = vinculo(owner_engine, ALFA)
    assert (v.status_verificado, v.fonte, v.codigo_na_seguradora) == ("cadastrado", "csv", "100")
    alias = consultar(owner_engine, "SELECT * FROM aliases_seguradora WHERE codigo = '100'")[0]
    assert (alias.status_revisao, alias.confianca) == ("auto", 100)
    assert itens(owner_engine, "match_nome") == []


def test_fonte_unica_grava_alias_com_confianca_95(owner_engine: Engine, tenant: uuid.UUID) -> None:
    carregar(owner_engine, tenant)
    regs, origens = resolver_registros(
        [RegistroFonte("100", NOME_CORTADO, None, None, 30)],
        [(ALFA, NOME_CORTADO)],
        lambda t: [],
        intervalo=0,
    )
    assert origens == {"fonte_unica_base": 1}
    with owner_engine.begin() as conn:
        cruzar(conn, tenant, "mapfre", regs, True, fonte="csv")
    alias = consultar(owner_engine, "SELECT * FROM aliases_seguradora WHERE codigo = '100'")[0]
    assert (alias.status_revisao, alias.confianca) == ("auto", 95)


def test_nome_resolvido_fecha_match_nome_antigo(owner_engine: Engine, tenant: uuid.UUID) -> None:
    rodar(owner_engine, tenant, [RegistroFonte("100", NOME_CORTADO, None, None, 30)], parcial=True)
    assert [i["codigo"] for i in itens(owner_engine, "match_nome")] == ["100"]
    regs, extras, _ = resolvido(owner_engine, tenant, ALFA)
    with owner_engine.begin() as conn:
        cruzar(conn, tenant, "mapfre", regs, True, fonte="csv", extras=extras)
    item = consultar(owner_engine, "SELECT * FROM fila_revisao WHERE tipo = 'match_nome'")
    assert len(item) == 1 and item[0].decisao == "fechado_por_cnpj"


def test_homonimo_fica_na_fila_com_candidatos_susep(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    carregar(owner_engine, tenant)
    regs, extras, origens = resolvido(owner_engine, tenant, ALFA, BETA, base=False)
    assert origens == {"fila": 1} and regs[0].cnpj is None
    with owner_engine.begin() as conn:
        cruzar(conn, tenant, "mapfre", regs, True, fonte="csv", extras=extras)
    (payload,) = itens(owner_engine, "match_nome")
    assert {c["cnpj"] for c in payload["candidatos_susep"]} == {ALFA, BETA}
    assert vinculo(owner_engine, ALFA).status_verificado is None


def test_alias_aprovado_vence_cnpj_inferido(owner_engine: Engine, tenant: uuid.UUID) -> None:
    carregar(owner_engine, tenant)
    executar(
        owner_engine,
        tenant,
        "INSERT INTO aliases_seguradora (tenant_id, seguradora, codigo, corretor_id,"
        " status_revisao) SELECT :t, 'mapfre', '100', id, 'aprovado' FROM corretores"
        " WHERE tenant_id = :t AND documento = :d",
        t=tenant,
        d=ALFA,
    )
    inferido = RegistroFonte("100", NOME_CORTADO, BETA, None, 30, "base+susep")
    with owner_engine.begin() as conn:
        c = cruzar(conn, tenant, "mapfre", [inferido], True, fonte="csv").contagem
    assert c["auto"] == 1
    assert vinculo(owner_engine, ALFA).codigo_na_seguradora == "100"
    assert vinculo(owner_engine, BETA).codigo_na_seguradora is None


def test_fonte_unica_susep_fora_da_base_vira_possivel_nova(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    carregar(owner_engine, tenant)
    novo = "44444444000191"
    extras: dict[str, dict[str, Any]] = {}
    nome = "NOVISSIMA CORRETORA DE SEGUROS"
    regs, origens = resolver_registros(
        [RegistroFonte("700", nome, None, None, 30)],
        [],
        lambda t: [{"cpfCnpj": novo, "nome": nome + " LTDA", "situacao": "Ativo"}],
        extras,
        intervalo=0,
    )
    assert origens == {"fonte_unica_susep": 1}
    with owner_engine.begin() as conn:
        cruzar(conn, tenant, "mapfre", regs, True, fonte="csv", extras=extras)
    (payload,) = [p for p in itens(owner_engine, "match_nome") if p["codigo"] == "700"]
    assert payload["cnpj_resolvido"] == novo and payload["origem_cnpj"] == "fonte_unica_susep"
    assert payload["candidatos_susep"][0]["situacao"] == "Ativo"


def test_cli_excelsior_consolidada(owner_engine: Engine, tenant: uuid.UUID) -> None:
    carregar(owner_engine, tenant)
    arq = (
        Path(__file__).parent.parent / "fixtures" / "base_corretores" / "consolidada_ficticia.xlsx"
    )
    with owner_engine.begin() as conn:
        c = cruzar(conn, tenant, "excelsior", ADAPTERS["excelsior"](arq), False).contagem
    assert c["auto"] == 1  # só a linha com CNPJ documentado (ALFA)
    v = consultar(
        owner_engine,
        "SELECT v.* FROM vinculos_seguradora v JOIN corretores c ON c.id = v.corretor_id"
        " WHERE v.seguradora = 'excelsior' AND c.documento = :d",
        d=ALFA,
    )
    assert v[0].status_verificado == "cadastrado"
    # GAMA entrou só por nome (observação): sem vínculo verificado, item com a sugestão
    assert not consultar(
        owner_engine,
        "SELECT 1 FROM vinculos_seguradora v JOIN corretores c ON c.id = v.corretor_id"
        " WHERE v.seguradora = 'excelsior' AND c.documento = :d"
        " AND v.status_verificado IS NOT NULL",
        d=GAMA,
    )
    gama = [p for p in itens(owner_engine, "match_nome") if p.get("cnpj_sugerido") == GAMA]
    assert len(gama) == 1 and gama[0]["observacao"].startswith("Foi localizado")


def test_cli_resolve_qualquer_seguradora_menos_observacao_e_pf(
    owner_engine: Engine, tenant: uuid.UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    carregar(owner_engine, tenant)
    termos: list[str] = []

    def fake(t: str, http: Any) -> list[Any]:
        termos.append(t)
        return []

    monkeypatch.setattr("app.cli.buscar_susep_nome", fake)
    arq = (
        Path(__file__).parent.parent / "fixtures" / "base_corretores" / "consolidada_ficticia.xlsx"
    )
    argv = ["base-corretores", "cruzar", "pottencial", str(arq), "--tenant", str(tenant)]
    assert cli.main(argv) == 0
    assert termos and all("LAMBDA" in t.upper() for t in termos)  # nem o PF
    termos.clear()
    argv[2:4] = ["excelsior", str(arq)]
    assert cli.main(argv) == 0
    assert termos == []  # GAMA (observação) e IOTA (Não confirmado) só vão à revisão
