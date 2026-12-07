"""Ciclo da revisão por xlsx (spec 011, regra 13 e tabela de efeitos). Só dados fictícios."""

import dataclasses
import json
import uuid
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from openpyxl import load_workbook
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

import tests.test_carteira_db as carteira
from app import cli
from app.auth.seguranca import hash_token
from app.base_corretores.adapters import FONTES
from app.base_corretores.cruzamento import cruzar
from app.base_corretores.importador import importar
from app.base_corretores.planilha import ler_planilha
from app.base_corretores.revisao import aplicar_revisao_xlsx, gerar_revisao_xlsx
from tests.base_corretores.test_cruzamento_db import POR_NOME_GAMA
from tests.base_corretores.test_importador_db import (
    CARGA,
    FIXTURE,
    carregar,
    consultar,
    corretor,
)
from tests.fixtures.base_corretores.gerar_planilha import ALFA, BETA, GAMA, ZETA
from tests.test_carteira_db import gerar_cnpj

Pessoa = carteira.Pessoa
NOVO = gerar_cnpj("778899000001")


@pytest.fixture
def gestor_p(owner_engine: Engine, tenant: uuid.UUID) -> Pessoa:
    return Pessoa(owner_engine, tenant, "gestora@exemplo.test", "gestor")


@pytest.fixture
def carga(owner_engine: Engine, tenant: uuid.UUID) -> None:
    carregar(owner_engine, tenant)


def item(owner_engine: Engine, tenant: uuid.UUID, tipo: str, doc: str | None, **p: Any) -> int:
    with owner_engine.begin() as conn:
        fila: int = conn.execute(
            text(
                "INSERT INTO fila_revisao (tenant_id, tipo, corretor_id, payload)"
                " SELECT :t, CAST(:tipo AS tipo_revisao),"
                " (SELECT id FROM corretores WHERE documento = :d), CAST(:p AS jsonb)"
                " RETURNING id"
            ),
            {"t": tenant, "tipo": tipo, "d": doc, "p": json.dumps(p)},
        ).scalar_one()
    return fila


def ids(owner_engine: Engine, tipo: str) -> list[int]:
    return [
        r.id
        for r in consultar(
            owner_engine,
            "SELECT id FROM fila_revisao WHERE tipo = CAST(:t AS tipo_revisao) ORDER BY id",
            t=tipo,
        )
    ]


def xlsx(owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path, decisoes: dict[int, str]) -> Path:
    """Gera a revisão pelo sistema e preenche DECISAO como o Enzo faria."""
    saida = tmp_path / "revisao.xlsx"
    with owner_engine.begin() as conn:
        gerar_revisao_xlsx(conn, tenant, saida)
    wb = load_workbook(saida)
    ws = wb["Revisao"]
    for linha in ws.iter_rows(min_row=2):
        if (fila_id := linha[0].value) in decisoes:
            assert isinstance(fila_id, int)
            linha[5].value = decisoes[fila_id]
    wb.save(saida)
    return saida


def aplicar(
    app_engine: Engine,
    pessoa: Pessoa,
    caminho: Path,
    erros: list[tuple[int, str]] | None = None,
    gestor_id: uuid.UUID | None = None,
) -> Counter[str]:
    with app_engine.connect() as conn:
        conn.execute(
            text("SELECT set_config('app.sessao', :s, false)"),
            {"s": hash_token(pessoa.token).hex()},
        )
        conn.commit()
        try:
            return aplicar_revisao_xlsx(conn, pessoa.tenant, gestor_id or pessoa.id, caminho, erros)
        finally:
            conn.rollback()
            conn.execute(text("SELECT set_config('app.sessao', '', false)"))
            conn.commit()


def decidir(
    owner_engine: Engine,
    app_engine: Engine,
    gestor: Pessoa,
    tmp_path: Path,
    decisoes: dict[int, str],
) -> tuple[Counter[str], list[tuple[int, str]]]:
    erros: list[tuple[int, str]] = []
    caminho = xlsx(owner_engine, gestor.tenant, tmp_path, decisoes)
    return aplicar(app_engine, gestor, caminho, erros), erros


def fila(owner_engine: Engine, fila_id: int) -> Any:
    return consultar(owner_engine, "SELECT * FROM fila_revisao WHERE id = :i", i=fila_id)[0]


def instantaneo(owner_engine: Engine) -> list[Any]:
    return [
        sorted(consultar(owner_engine, f"SELECT * FROM {t}"), key=str)
        for t in (
            "fila_revisao", "corretores", "vinculos_seguradora", "aliases_seguradora",
            "contatos_corretor", "solicitacoes_inativacao",
        )
    ]  # fmt: skip


@pytest.mark.usefixtures("carga")
def test_xlsx_layout_e_texto_sem_formula(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    item(owner_engine, tenant, "divergencia_planilha", ALFA, campo="nome", planilha="=1+1",
         sistema="X")  # fmt: skip
    saida = tmp_path / "r.xlsx"
    with owner_engine.begin() as conn:
        total = gerar_revisao_xlsx(conn, tenant, saida)
    abertos = consultar(owner_engine, "SELECT count(*) FROM fila_revisao")[0][0]
    ws = load_workbook(saida)["Revisao"]
    assert total == abertos == ws.max_row - 1
    assert [c.value for c in ws[1]] == [
        "id", "tipo", "motivo", "resumo", "candidatos", "DECISAO", "observacao",
    ]  # fmt: skip
    assert all(c.font.bold for c in ws[1]) and ws.freeze_panes == "A2"
    validacao = ws.data_validations.dataValidation[0]
    assert "F2" in str(validacao.sqref) and "aprovar" in validacao.formula1
    resumos = [c for c in ws["D"][1:] if "=1+1" in str(c.value)]
    assert resumos and all(c.data_type == "s" for c in resumos)


@pytest.mark.usefixtures("carga")
def test_vazio_invalido_resolvido_por_e_reaplicar_nao_muda_nada(
    owner_engine: Engine, app_engine: Engine, tmp_path: Path, gestor_p: Pessoa
) -> None:
    sem_cnpj = ids(owner_engine, "sem_cnpj")[0]
    invalido = ids(owner_engine, "cnpj_invalido")[0]
    caminho = xlsx(
        owner_engine, gestor_p.tenant, tmp_path, {sem_cnpj: "ignorar", invalido: "talvez"}
    )
    erros: list[tuple[int, str]] = []
    c = aplicar(app_engine, gestor_p, caminho, erros)
    total = consultar(owner_engine, "SELECT count(*) FROM fila_revisao")[0][0]
    assert (c["aplicado"], c["erro"], c["ignorado_vazio"]) == (1, 1, total - 2)
    assert [codigo for _, codigo in erros] == ["decisao_invalida"]
    f = fila(owner_engine, sem_cnpj)
    assert (f.decisao, f.resolvido_por) == ("ignorar", gestor_p.id) and f.resolvido_em
    assert fila(owner_engine, invalido).resolvido_em is None
    antes = instantaneo(owner_engine)
    c = aplicar(app_engine, gestor_p, caminho)
    assert (c["aplicado"], c["ja_resolvido"]) == (0, 1)
    assert instantaneo(owner_engine) == antes


@pytest.mark.usefixtures("carga")
def test_nao_gestor_e_recusado_antes_do_arquivo(
    owner_engine: Engine, app_engine: Engine, tenant: uuid.UUID, gestor_p: Pessoa,
    capsys: pytest.CaptureFixture[str],
) -> None:  # fmt: skip
    adm = Pessoa(owner_engine, tenant, "adm@exemplo.test", "administrativo")
    inexistente = Path("nao-existe.xlsx")
    with pytest.raises(PermissionError):
        aplicar(app_engine, adm, inexistente)
    with pytest.raises(PermissionError):  # sessão de um, gestor_id de outro
        aplicar(app_engine, adm, inexistente, gestor_id=gestor_p.id)
    args = ["base-corretores", "aplicar-revisao", str(inexistente), "--tenant", str(tenant)]
    assert cli.main([*args, "--gestor", "adm@exemplo.test"]) == 2
    assert "Recusado" in capsys.readouterr().err
    assert consultar(owner_engine, "SELECT count(*) FROM sessoes WHERE usuario_id = :u",
                     u=gestor_p.id)[0][0] == 1  # fmt: skip


@pytest.mark.usefixtures("carga")
def test_sem_cnpj_trocar_importa_na_proxima_carga(
    owner_engine: Engine, app_engine: Engine, tenant: uuid.UUID, tmp_path: Path,
    gestor_p: Pessoa,
) -> None:  # fmt: skip
    sem_cnpj = ids(owner_engine, "sem_cnpj")[0]
    invalido = ids(owner_engine, "cnpj_invalido")[0]
    c, erros = decidir(owner_engine, app_engine, gestor_p, tmp_path,
                       {sem_cnpj: f"trocar:{NOVO[:2]}.{NOVO[2:]}", invalido: "nova"})  # fmt: skip
    assert c["aplicado:sem_cnpj"] == 1 and [e[1] for e in erros] == ["decisao_nao_se_aplica"]
    assert fila(owner_engine, sem_cnpj).decisao == f"trocar:{NOVO}"
    r = carregar(owner_engine, tenant)
    assert r.inseridos == 1 and corretor(owner_engine, NOVO).nome == "DELTA CORRETORA SEM CNPJ"
    assert carregar(owner_engine, tenant).inseridos == 0
    c, erros = decidir(owner_engine, app_engine, gestor_p, tmp_path, {invalido: "trocar:123"})
    assert [e[1] for e in erros] == ["cnpj_invalido"]


@pytest.mark.usefixtures("carga")
def test_duplicado_nova_troca_versao_na_carga_e_aprovar_mantem(
    owner_engine: Engine, app_engine: Engine, tenant: uuid.UUID, tmp_path: Path,
    gestor_p: Pessoa,
) -> None:  # fmt: skip
    dup = ids(owner_engine, "duplicado")[0]
    assert corretor(owner_engine, ALFA).nome.startswith("ALFA CORRETORA")
    c, _ = decidir(owner_engine, app_engine, gestor_p, tmp_path, {dup: "nova"})
    assert c["aplicado:duplicado"] == 1
    carregar(owner_engine, tenant)
    assert corretor(owner_engine, ALFA).nome == "ALFA REPETIDA CORRETORA"
    abertos = "SELECT count(*) FROM fila_revisao WHERE tipo = 'duplicado' AND decisao IS NULL"
    assert consultar(owner_engine, abertos)[0][0] == 0
    assert carregar(owner_engine, tenant).atualizados == 0


@pytest.mark.usefixtures("carga")
def test_match_nome_aprovar_cria_alias_e_vinculo_e_recusa_segundo_corretor(
    owner_engine: Engine, app_engine: Engine, tenant: uuid.UUID, tmp_path: Path,
    gestor_p: Pessoa,
) -> None:  # fmt: skip
    with owner_engine.begin() as conn:
        cruzar(conn, tenant, "mapfre", [POR_NOME_GAMA], True, fonte="csv")
    match = ids(owner_engine, "match_nome")[0]
    alfa = str(corretor(owner_engine, ALFA).id)
    outro = item(owner_engine, tenant, "match_nome", None, seguradora="Mapfre", codigo="300",
                 motivo="ficticio", pre_aprovar=False,
                 candidatos=[{"corretor_id": alfa, "score": 80}])  # fmt: skip
    sem_pre = item(owner_engine, tenant, "match_nome", None, seguradora="Mapfre", codigo="301",
                   pre_aprovar=False, candidatos=[{"corretor_id": alfa, "score": 80}])  # fmt: skip
    c, erros = decidir(owner_engine, app_engine, gestor_p, tmp_path,
                       {match: "aprovar", outro: "aprovar:1", sem_pre: "aprovar"})  # fmt: skip
    assert c["aplicado:match_nome"] == 1
    assert sorted(e[1] for e in erros) == ["codigo_de_outro_corretor", "sem_pre_marcado"]
    gama = corretor(owner_engine, GAMA).id
    alias = consultar(owner_engine, "SELECT * FROM aliases_seguradora WHERE codigo = '300'")[0]
    assert (alias.status_revisao, alias.corretor_id) == ("aprovado", gama)
    v = consultar(owner_engine, "SELECT * FROM vinculos_seguradora WHERE corretor_id = :c"
                  " AND seguradora = 'mapfre'", c=gama)[0]  # fmt: skip
    # decisão humana: vínculo manual (o cruzamento não o sobrescreve; diverge vai à revisão)
    assert (v.status_verificado, v.fonte, v.codigo_na_seguradora, v.verificado_por) == (
        "cadastrado", "manual", "300", gestor_p.id,
    )  # fmt: skip
    assert fila(owner_engine, outro).resolvido_em is None
    # ignorar não desfaz alias aprovado; nova só registra
    c, _ = decidir(owner_engine, app_engine, gestor_p, tmp_path,
                   {outro: "ignorar", sem_pre: "nova"})  # fmt: skip
    assert c["aplicado"] == 2
    alias = consultar(owner_engine, "SELECT * FROM aliases_seguradora WHERE codigo = '300'")[0]
    assert alias.status_revisao == "aprovado"


@pytest.mark.usefixtures("carga")
def test_funcao_de_vinculo_so_na_transacao_da_decisao(
    app_engine: Engine, owner_engine: Engine, tenant: uuid.UUID, gestor_p: Pessoa
) -> None:
    aberto = ids(owner_engine, "sem_cnpj")[0]
    sql = "SELECT revisao_gravar_vinculo(:f, :c)"
    for pessoa in (gestor_p, Pessoa(owner_engine, tenant, "c@exemplo.test", "comercial")):
        with pytest.raises(DBAPIError) as erro, app_engine.begin() as conn:
            carteira.contexto(conn, tenant, pessoa.token)
            conn.execute(text(sql), {"f": aberto, "c": corretor(owner_engine, ALFA).id})
        assert carteira.sqlstate(erro) == "42501"


@pytest.mark.usefixtures("carga")
def test_contato_receita_inativacao_susep(
    owner_engine: Engine, app_engine: Engine, tenant: uuid.UUID, tmp_path: Path,
    gestor_p: Pessoa,
) -> None:  # fmt: skip
    contato = ids(owner_engine, "contato_sem_corretor")[0]
    receita = item(owner_engine, tenant, "divergencia_receita", ALFA,
                   campos={"cidade": {"planilha": "Vitória", "receita": "VITORIA"}})  # fmt: skip
    mudou = item(owner_engine, tenant, "divergencia_receita", BETA,
                 campos={"cidade": {"planilha": "Outra", "receita": "SERRA"}})  # fmt: skip
    inativar = item(owner_engine, tenant, "inativar_receita", GAMA, situacao="BAIXADA")
    numero = item(owner_engine, tenant, "divergencia_susep", ALFA, motivo="numero",
                  oficial="999", planilha="123456")  # fmt: skip
    nao_achou = item(owner_engine, tenant, "divergencia_susep", BETA, motivo="nao_encontrada")
    faltando = ids(owner_engine, "susep_faltando")[0]
    c, erros = decidir(owner_engine, app_engine, gestor_p, tmp_path, {
        contato: f"trocar:{BETA}", receita: "aprovar", mudou: "aprovar", inativar: "aprovar",
        numero: "aprovar", nao_achou: "aprovar", faltando: "trocar:555",
    })  # fmt: skip
    assert [e[1] for e in erros] == ["valor_mudou"] and c["aplicado"] == 6
    beta = corretor(owner_engine, BETA)
    assert consultar(owner_engine, "SELECT nome FROM contatos_corretor WHERE corretor_id = :c",
                     c=beta.id)[0].nome == "Contato Fictício Dois"  # fmt: skip
    assert beta.cidade == "Serra" and beta.susep is None
    alfa = corretor(owner_engine, ALFA)
    assert (alfa.cidade, alfa.susep) == ("VITORIA", "999")
    gama = corretor(owner_engine, GAMA)
    s = consultar(owner_engine, "SELECT * FROM solicitacoes_inativacao")[0]
    assert (s.corretor_id, s.status, s.motivo, s.criado_por) == (
        gama.id, "pendente", "Receita: BAIXADA", gestor_p.id,
    )  # fmt: skip
    assert gama.etapa == "prospecto"
    sem_susep = fila(owner_engine, faltando).corretor_id
    assert consultar(owner_engine, "SELECT susep FROM corretores WHERE id = :c",
                     c=sem_susep)[0].susep == "555"  # fmt: skip


@pytest.mark.usefixtures("carga")
def test_status_planilha_e_fora_do_escopo(
    owner_engine: Engine, app_engine: Engine, tenant: uuid.UUID, tmp_path: Path,
    gestor_p: Pessoa,
) -> None:  # fmt: skip
    na_fonte = item(owner_engine, tenant, "divergencia_status", ZETA, seguradora="Mapfre",
                    motivo="cadastrado_na_fonte", codigo="200", status_planilha="nao_aprovado",
                    status_verificado="cadastrado")  # fmt: skip
    desconhecido = ids(owner_engine, "divergencia_status")[0]  # da carga: status ilegível
    ilegivel = ids(owner_engine, "divergencia_planilha")[0]
    atribuir = item(owner_engine, tenant, "atribuir_responsavel", ALFA)
    c, erros = decidir(owner_engine, app_engine, gestor_p, tmp_path, {
        na_fonte: "aprovar", desconhecido: "aprovar", ilegivel: "trocar:1", atribuir: "aprovar",
    })  # fmt: skip
    assert c["aplicado"] == 2
    assert sorted(e[1] for e in erros) == ["decisao_nao_se_aplica", "fora_do_escopo"]
    zeta = corretor(owner_engine, ZETA).id
    v = consultar(owner_engine, "SELECT * FROM vinculos_seguradora WHERE corretor_id = :c"
                  " AND seguradora = 'mapfre'", c=zeta)[0]  # fmt: skip
    assert (v.status_planilha, v.status_verificado, v.fonte, v.verificado_por) == (
        "nao_aprovado", "cadastrado", "csv", gestor_p.id,
    )  # fmt: skip
    zurich = consultar(owner_engine, "SELECT * FROM vinculos_seguradora WHERE corretor_id = :c"
                       " AND seguradora = 'zurich'", c=zeta)[0]  # fmt: skip
    assert zurich.status_verificado is None  # status desconhecido: informativo
    assert fila(owner_engine, atribuir).resolvido_em is None


@pytest.mark.usefixtures("carga")
def test_cli_gera_e_aplica_imprimindo_so_contagens(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path, gestor_p: Pessoa,
    capsys: pytest.CaptureFixture[str],
) -> None:  # fmt: skip
    saida = tmp_path / "rev.xlsx"
    base = ["base-corretores"]
    assert cli.main([*base, "gerar-revisao", "--tenant", str(tenant), "--saida", str(saida)]) == 0
    assert capsys.readouterr().out.startswith("Itens na revisão: ")
    wb = load_workbook(saida)
    wb["Revisao"].cell(2, 6).value = "ignorar"
    wb["Revisao"].cell(3, 6).value = "???"
    wb.save(saida)
    args = [*base, "aplicar-revisao", str(saida), "--tenant", str(tenant)]
    assert cli.main([*args, "--gestor", "GESTORA@exemplo.test"]) == 1  # linha 3 recusada
    saida_cli = capsys.readouterr().out
    assert "linha 3: decisao_invalida" in saida_cli and "'aplicado': 1" in saida_cli
    assert "CORRETORA" not in saida_cli
    assert "Aguardam a próxima importação: 0" in saida_cli
    assert consultar(owner_engine, "SELECT count(*) FROM sessoes WHERE usuario_id = :u",
                     u=gestor_p.id)[0][0] == 1  # só a do fixture; a do CLI foi apagada  # fmt: skip


def executar(owner_engine: Engine, sql: str, **p: Any) -> None:
    with owner_engine.begin() as conn:
        conn.execute(text(sql), p)


VINCULO = "SELECT * FROM vinculos_seguradora WHERE corretor_id = :c AND seguradora = 'mapfre'"


@pytest.mark.usefixtures("carga")
def test_match_nome_nao_sobrescreve_manual_e_manual_diverge_sim(
    owner_engine: Engine, app_engine: Engine, tenant: uuid.UUID, tmp_path: Path,
    gestor_p: Pessoa,
) -> None:  # fmt: skip
    gama, zeta = corretor(owner_engine, GAMA).id, corretor(owner_engine, ZETA).id
    executar(owner_engine, "UPDATE vinculos_seguradora SET fonte = 'manual',"
             " status_verificado = 'sem_cadastro' WHERE corretor_id IN (:g, :z)"
             " AND seguradora = 'mapfre'", g=gama, z=zeta)  # fmt: skip
    with owner_engine.begin() as conn:
        cruzar(conn, tenant, "mapfre", [POR_NOME_GAMA], True, fonte="csv")
    match = ids(owner_engine, "match_nome")[0]
    diverge = item(owner_engine, tenant, "divergencia_status", ZETA, seguradora="Mapfre",
                   motivo="manual_diverge", codigo="200", status_planilha="nao_aprovado",
                   status_manual="sem_cadastro", status_verificado="cadastrado")  # fmt: skip
    c, erros = decidir(owner_engine, app_engine, gestor_p, tmp_path,
                       {match: "aprovar", diverge: "aprovar"})  # fmt: skip
    assert c["aplicado"] == 2 and not erros
    v = consultar(owner_engine, VINCULO, c=gama)[0]
    assert (v.status_verificado, v.fonte, v.codigo_na_seguradora) == (
        "sem_cadastro", "manual", "300",
    )  # fmt: skip
    v = consultar(owner_engine, VINCULO, c=zeta)[0]
    assert (v.status_verificado, v.fonte, v.codigo_na_seguradora) == ("cadastrado", "csv", "200")


def resolver_e_chamar(
    app_engine: Engine, pessoa: Pessoa, fila_id: int, decisao: str, sql: str, **p: Any
) -> None:
    """Na mesma transação: resolve o item como o gestor e chama a função."""
    with app_engine.begin() as conn:
        carteira.contexto(conn, pessoa.tenant, pessoa.token)
        conn.execute(text("UPDATE fila_revisao SET decisao = :d, resolvido_por = :u,"
                          " resolvido_em = now() WHERE id = :f"),
                     {"d": decisao, "u": pessoa.id, "f": fila_id})  # fmt: skip
        conn.execute(text(sql), {"f": fila_id, **p})


@pytest.mark.usefixtures("carga")
def test_funcao_de_vinculo_deriva_tudo_do_item(
    app_engine: Engine, owner_engine: Engine, tenant: uuid.UUID, gestor_p: Pessoa
) -> None:
    """O chamador só diz o item e o corretor; o banco recusa corretor que a decisão não
    escolheu, item de outro tipo e decisão sem efeito no vínculo."""
    alfa, gama = corretor(owner_engine, ALFA).id, corretor(owner_engine, GAMA).id
    zeta = corretor(owner_engine, ZETA).id
    cands = [{"corretor_id": str(gama), "score": 90}]
    gravar = "SELECT revisao_gravar_vinculo(:f, :c)"
    status = {"seguradora": "Mapfre", "motivo": "cadastrado_na_fonte",
              "status_verificado": "cadastrado"}  # fmt: skip
    recusas: tuple[tuple[str, str | None, dict[str, Any], str, uuid.UUID], ...] = (
        ("match_nome", None, {"seguradora": "Mapfre", "codigo": "9", "candidatos": cands},
         "aprovar:1", alfa),  # fora dos candidatos
        ("match_nome", None, {"seguradora": "Mapfre", "codigo": "8", "candidatos": cands},
         "aprovar:2", gama),  # candidato inexistente
        ("match_nome", None, {"seguradora": "Mapfre", "codigo": "7", "candidatos": cands},
         "aprovar", gama),  # sem pré-marcado
        ("match_nome", None, {"seguradora": "Mapfre", "codigo": "6", "candidatos": cands},
         f"trocar:{BETA}", gama),  # trocar aponta outro corretor
        ("divergencia_status", ZETA, status, "aprovar", alfa),  # o corretor do item é Zeta
        ("divergencia_status", ZETA, {**status, "x": 1}, "ignorar", zeta),  # sem efeito
        ("divergencia_status", ZETA, {**status, "motivo": "cadastro_concluido"},
         "aprovar", zeta),
        ("divergencia_receita", ALFA, {"campos": {}}, "aprovar", alfa),  # outro tipo
    )  # fmt: skip
    for tipo, doc, payload, decisao, quem in recusas:
        fila_id = item(owner_engine, tenant, tipo, doc, **payload)
        with pytest.raises(DBAPIError) as erro:
            resolver_e_chamar(app_engine, gestor_p, fila_id, decisao, gravar, c=quem)
        assert carteira.sqlstate(erro) == "42501", (tipo, decisao)
    # aceitos: o candidato escolhido e o corretor do CNPJ informado em trocar
    for codigo, decisao, quem in (("5", "aprovar:1", gama), ("4", f"trocar:{ALFA}", alfa)):
        fila_id = item(owner_engine, tenant, "match_nome", None, seguradora="Mapfre",
                       codigo=codigo, candidatos=cands)  # fmt: skip
        resolver_e_chamar(app_engine, gestor_p, fila_id, decisao, gravar, c=quem)
    linhas = consultar(owner_engine, "SELECT corretor_id, fonte::text, status_verificado::text"
                       " FROM vinculos_seguradora WHERE seguradora = 'mapfre'"
                       " AND codigo_na_seguradora IN ('4', '5')"
                       " ORDER BY codigo_na_seguradora")  # fmt: skip
    assert [tuple(r) for r in linhas] == [(alfa, "manual", "cadastrado"),
                                          (gama, "manual", "cadastrado")]  # fmt: skip


def test_fontes_do_banco_batem_com_adapters() -> None:
    """revisao_gravar_vinculo (0008a) grava a fonte de divergencia_status com mapfre = csv e
    as demais portal: se FONTES mudar, atualizar a função."""
    assert FONTES == {"mapfre": "csv"}


def desfazer(app_engine: Engine, pessoa: Pessoa, fila_id: int) -> None:
    with app_engine.begin() as conn:
        carteira.contexto(conn, pessoa.tenant, pessoa.token)
        conn.execute(text("SELECT revisao_desfazer(:f)"), {"f": fila_id})


def sqlstate_desfazer(app_engine: Engine, pessoa: Pessoa, fila_id: int) -> str | None:
    with pytest.raises(DBAPIError) as erro:
        desfazer(app_engine, pessoa, fila_id)
    return carteira.sqlstate(erro)


@pytest.mark.usefixtures("carga")
def test_desfazer_match_nome_volta_alias_vinculo_e_reabre(
    owner_engine: Engine, app_engine: Engine, tenant: uuid.UUID, tmp_path: Path,
    gestor_p: Pessoa,
) -> None:  # fmt: skip
    with owner_engine.begin() as conn:
        cruzar(conn, tenant, "mapfre", [POR_NOME_GAMA], True, fonte="csv")
    match = ids(owner_engine, "match_nome")[0]
    antes = instantaneo(owner_engine)
    c, _ = decidir(owner_engine, app_engine, gestor_p, tmp_path, {match: "aprovar"})
    assert c["aplicado"] == 1 and instantaneo(owner_engine) != antes
    f = fila(owner_engine, match)
    assert f.antes is not None and f.depois is not None and f.antes != f.depois
    comercial = Pessoa(owner_engine, tenant, "c@exemplo.test", "comercial")
    assert sqlstate_desfazer(app_engine, comercial, match) == "42501"
    desfazer(app_engine, gestor_p, match)
    assert instantaneo(owner_engine) == antes  # alias, vínculo e item como antes da decisão
    c, _ = decidir(owner_engine, app_engine, gestor_p, tmp_path, {match: "aprovar"})
    assert c["aplicado"] == 1  # reaberto: decide de novo


@pytest.mark.usefixtures("carga")
def test_desfazer_campos_do_corretor_e_recusas(
    owner_engine: Engine, app_engine: Engine, tenant: uuid.UUID, tmp_path: Path,
    gestor_p: Pessoa,
) -> None:  # fmt: skip
    receita = item(owner_engine, tenant, "divergencia_receita", ALFA,
                   campos={"cidade": {"planilha": "Vitória", "receita": "VITORIA"}})  # fmt: skip
    faltando = ids(owner_engine, "susep_faltando")[0]
    sem_cnpj = ids(owner_engine, "sem_cnpj")[0]
    inativar = item(owner_engine, tenant, "inativar_receita", GAMA, situacao="BAIXADA")
    c, erros = decidir(owner_engine, app_engine, gestor_p, tmp_path, {
        receita: "aprovar", faltando: "trocar:555", sem_cnpj: "ignorar", inativar: "aprovar",
    })  # fmt: skip
    assert c["aplicado"] == 4 and not erros
    assert corretor(owner_engine, ALFA).cidade == "VITORIA"
    desfazer(app_engine, gestor_p, receita)
    assert corretor(owner_engine, ALFA).cidade == "Vitória"
    assert fila(owner_engine, receita).decisao is None
    # virou ativo depois: tirar a SUSEP violaria o CHECK; não desfaz (CR409, não 23514)
    sem_susep = fila(owner_engine, faltando).corretor_id
    executar(owner_engine, "UPDATE corretores SET etapa = 'ativo' WHERE id = :c", c=sem_susep)
    assert sqlstate_desfazer(app_engine, gestor_p, faltando) == "CR409"
    # SUSEP mudou depois da decisão: não desfaz
    executar(owner_engine, "UPDATE corretores SET susep = '556' WHERE id = :c", c=sem_susep)
    assert sqlstate_desfazer(app_engine, gestor_p, faltando) == "CR409"
    assert fila(owner_engine, faltando).decisao == "trocar:555"
    # tipos sem estado guardado: decisão final
    for final in (sem_cnpj, inativar):
        assert sqlstate_desfazer(app_engine, gestor_p, final) == "CR409"


@pytest.mark.usefixtures("carga")
def test_trocar_recusa_cnpj_ja_na_base_ou_em_outra_decisao(
    owner_engine: Engine, app_engine: Engine, tmp_path: Path, gestor_p: Pessoa
) -> None:
    sem_cnpj = ids(owner_engine, "sem_cnpj")[0]
    invalido = ids(owner_engine, "cnpj_invalido")[0]
    c, erros = decidir(owner_engine, app_engine, gestor_p, tmp_path, {sem_cnpj: f"trocar:{ALFA}"})
    assert [e[1] for e in erros] == ["cnpj_ja_na_base"]
    c, erros = decidir(owner_engine, app_engine, gestor_p, tmp_path,
                       {sem_cnpj: f"trocar:{NOVO}", invalido: f"trocar:{NOVO}"})  # fmt: skip
    assert c["aplicado"] == 1 and [e[1] for e in erros] == ["cnpj_ja_na_base"]


@pytest.mark.usefixtures("carga")
def test_linha_trocada_vai_para_o_fim_e_linha_real_tem_prioridade(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    sem_cnpj = ids(owner_engine, "sem_cnpj")[0]
    gestor = Pessoa(owner_engine, tenant, "g2@exemplo.test", "gestor")
    executar(owner_engine, "UPDATE fila_revisao SET decisao = :d, resolvido_por = :u,"
             " resolvido_em = now() WHERE id = :f", d=f"trocar:{NOVO}", u=gestor.id,
             f=sem_cnpj)  # fmt: skip
    linhas, contatos = ler_planilha(FIXTURE)
    beta = next(linha for linha in linhas if linha.documento.digitos == BETA)
    real = dataclasses.replace(
        beta, nome="REAL NOVO CORRETORA", documento=beta.documento._replace(digitos=NOVO)
    )
    with owner_engine.begin() as conn:
        importar(conn, tenant, [*linhas, real], contatos, CARGA)
    assert corretor(owner_engine, NOVO).nome == "REAL NOVO CORRETORA"
    dup = consultar(owner_engine, "SELECT 1 FROM fila_revisao WHERE tipo = 'duplicado'"
                    " AND payload->'outra'->>'nome' = 'DELTA CORRETORA SEM CNPJ'")  # fmt: skip
    assert len(dup) == 1


@pytest.mark.usefixtures("carga")
def test_payload_invalido_susep_e_inativacao_unica(
    owner_engine: Engine, app_engine: Engine, tenant: uuid.UUID, tmp_path: Path,
    gestor_p: Pessoa,
) -> None:  # fmt: skip
    quebrado = item(owner_engine, tenant, "divergencia_receita", ALFA)
    baixada = item(owner_engine, tenant, "inativar_receita", GAMA, situacao="BAIXADA")
    inapta = item(owner_engine, tenant, "inativar_receita", GAMA, situacao="INAPTA")
    curta = item(owner_engine, tenant, "divergencia_susep", ALFA, motivo="nao_encontrada")
    faltando = ids(owner_engine, "susep_faltando")[0]
    executar(owner_engine, "UPDATE corretores SET susep = '777' WHERE id = :c",
             c=fila(owner_engine, faltando).corretor_id)  # fmt: skip
    c, erros = decidir(owner_engine, app_engine, gestor_p, tmp_path, {
        quebrado: "aprovar", baixada: "aprovar", inapta: "aprovar", curta: "trocar:12",
        faltando: "trocar:555",
    })  # fmt: skip
    assert sorted(e[1] for e in erros) == ["payload_invalido", "susep_invalida", "valor_mudou"]
    assert c["aplicado"] == 2
    assert consultar(owner_engine, "SELECT count(*) FROM solicitacoes_inativacao")[0][0] == 1
