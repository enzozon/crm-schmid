# ruff: noqa: F811
"""PDF do Mapa contra o BI publicado (spec 066, parte 3). Só dados fictícios."""

from datetime import date
from io import BytesIO
from typing import Any

import httpx
import pytest
from openpyxl import Workbook
from reportlab.pdfgen.canvas import Canvas  # type: ignore[import-untyped]
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from app.producao import segunda_fonte_bradesco
from app.robos import avisos
from tests.test_metas_c1 import Time, time_a  # noqa: F401
from tests.test_metas_c5 import sql

CORTE = date(2026, 11, 30)  # último dia útil: mês passado incompleto fica fora
MES = "2026-11-01"
LONGO = "Corretora Ficticia Nome Comprido "  # passa de 32: os dois lados cortam
# nome -> (realizado, itens) por produto: auto, residencial, demais RE
Dados = list[tuple[str, list[tuple[str, int]]]]
BASE: Dados = [
    (LONGO + "Alfa", [("100.00", 2), ("50.00", 1), ("10.00", 1)]),
    ("Corretora Beta", [("200.00", 3), ("20.00", 1), ("5.00", 1)]),
]


def trocar(dados: Dados, corretora: int, produto: int, valor: str, itens: int) -> Dados:
    saida = [(nome, list(p)) for nome, p in dados]
    saida[corretora][1][produto] = (valor, itens)
    return saida


def _blocos(dados: Dados) -> list[tuple[str, list[tuple[str, int]]]]:
    """Grupo primeiro; cada bloco é o total seguido dos três produtos."""

    def soma(linhas: list[tuple[str, int]]) -> tuple[str, int]:
        return f"{sum(float(v) for v, _ in linhas):.2f}", sum(i for _, i in linhas)

    grupo = [soma([p[n] for _, p in dados]) for n in range(3)]
    return [(nome, [soma(p), *p]) for nome, p in [("Grupo 42", grupo), *dados]]


def pdf(dados: Dados = BASE, corte: date = CORTE, sobra: float = 0) -> bytes:
    arquivo = BytesIO()
    pagina = Canvas(arquivo, pagesize=(880, 650))
    pagina.setFont("Courier", 10)
    pagina.drawString(20, 620, "Mapa de Produção Comercial")
    pagina.drawString(20, 606, f"Atualizado até: {corte:%d/%m/%Y}")
    y = 560
    for indice, (nome, linhas) in enumerate(_blocos(dados)):
        for rotulo, (valor, itens) in zip(
            (nome, "Auto", "Residencial", "Demais RE"), linhas, strict=True
        ):
            total = float(valor) + (sobra if indice == 0 and rotulo == nome else 0)
            texto = f"{total:,.2f}".replace(",", " ").replace(".", ",").replace(" ", ".")
            pagina.drawString(20 if rotulo == nome else 26, y, rotulo)
            for coluna, celula in enumerate([texto, "0", "0", str(itens), "0", "0"] * 2):
                pagina.drawRightString(290 + 48 * coluna, y, celula)
            y -= 15
    pagina.save()
    return arquivo.getvalue()


def bi(dados: Dados = BASE, corte: date = CORTE, marca: str = "") -> bytes:
    livro = Workbook()
    aba = livro.create_sheet("Export")
    bloco = ["Realizado", "% Real Obj", "Itens"]
    aba.append(["Grupo ou  Assessoria", "IPSSOA", "DESC_SGMTO_PROD", *bloco, *bloco])
    for indice, (nome, linhas) in enumerate(_blocos(dados)):
        for produto, (valor, itens) in zip(
            ("Total", "Auto", "Residencial", "Demais RE"), linhas, strict=True
        ):
            corretor = "Total" if indice == 0 else nome[:32]
            colunas = [float(valor), 0, itens] * 2
            aba.append(["Grupo 42", corretor, produto, *colunas])
    aba.append([f"Filtros aplicados:\nAtualizado até: {corte:%d/%m/%Y}{marca}"])
    saida = BytesIO()
    livro.save(saida)
    return saida.getvalue()


def carregar(time: Time, nome: str, dados: bytes, quem: str = "gestor") -> dict[str, Any]:
    resp = time.cliente(quem).post("/producao/importacoes", files={"arquivo": (nome, dados)})
    assert resp.status_code == 201, resp.text
    corpo: dict[str, Any] = resp.json()
    return corpo


def publicar(time: Time, dados: bytes, quem: str = "gestor") -> None:
    previa = carregar(time, "bi.xlsx", dados, quem)
    substitui = previa["substitui"]
    resp = time.cliente(quem).post(
        f"/producao/importacoes/{previa['id']}/confirmar",
        json={
            "substitui_esperado": substitui["id"] if substitui else None,
            "forcar_motivo": "arquivo fictício de teste",
            "vinculos": [],
        },
    )
    assert resp.status_code == 200, resp.text


def tela(time: Time) -> dict[str, Any]:
    resp = time.cliente("gestor").get(f"/producao/conferencia/bradesco?mes={MES}")
    assert resp.status_code == 200, resp.text
    corpo: dict[str, Any] = resp.json()
    return corpo


def gravadas(engine: Engine, time: Time) -> list[Any]:
    return sql(
        engine,
        "SELECT * FROM conferencia_segunda_fonte WHERE tenant_id = :t"
        " ORDER BY item_tipo, item, medida",
        t=time.tenant,
    )


def producao(engine: Engine, time: Time) -> list[Any]:
    """A Produção publicada: cabeçalhos e linhas."""
    return sql(
        engine,
        "SELECT i.id, i.situacao::text, c.linha_origem, c.periodo::text, c.produto::text,"
        " c.realizado, c.itens FROM importacoes_producao i"
        " JOIN producao_corretor c ON c.importacao_id = i.id"
        " WHERE i.tenant_id = :t AND i.situacao = 'ativo' ORDER BY 1, 3, 4, 5",
        t=time.tenant,
    )


def test_pdf_igual_confere_sem_publicar(time_a: Time, owner_engine: Engine) -> None:
    publicar(time_a, bi())
    antes, tela_antes = producao(owner_engine, time_a), tela(time_a)
    previa = carregar(time_a, "mapa.pdf", pdf())

    assert segunda_fonte_bradesco.NAO_GRAVADA not in previa["avisos"]
    assert producao(owner_engine, time_a) == antes
    linhas = gravadas(owner_engine, time_a)
    assert {li.situacao for li in linhas} == {"confere"}
    # 2 corretoras x 4 produtos x 2 medidas, mais o total do grupo
    assert len(linhas) == 18
    depois = tela(time_a)
    assert depois["segunda_fonte"]["situacao"] == "confere"
    assert depois["crm"] == tela_antes["crm"]
    assert depois["diferencas"] == []


@pytest.mark.parametrize(
    ("valor", "itens", "medida", "crm", "fonte"),
    [("101.00", 2, "producao", 10000, 10100), ("100.00", 3, "itens", 2, 3)],
)
def test_um_real_ou_um_item_aparece_na_corretora(
    time_a: Time, owner_engine: Engine, valor: str, itens: int, medida: str, crm: int, fonte: int
) -> None:
    publicar(time_a, bi())
    carregar(time_a, "mapa.pdf", pdf(trocar(BASE, 0, 0, valor, itens)))

    achadas = [
        d
        for d in tela(time_a)["diferencas"]
        if d["corretora"] and d["corretora"].endswith("· auto") and d["medida"] == medida
    ]
    assert [(d["crm"], d["segunda_fonte"]) for d in achadas] == [(crm, fonte)]
    assert achadas[0]["corretora"].startswith(LONGO[:32].strip().upper())
    assert tela(time_a)["estado"] == "nao_bate"


def test_duas_alteracoes_que_se_anulam(time_a: Time) -> None:
    publicar(time_a, bi())
    carregar(time_a, "mapa.pdf", pdf(trocar(trocar(BASE, 0, 0, "101.00", 2), 1, 0, "199.00", 3)))

    item = tela(time_a)
    assert (item["estado"], item["motivo"], item["falta"]) == (
        "nao_bate",
        "itens_se_compensam",
        None,
    )


def test_corte_diferente_nao_compara(time_a: Time, owner_engine: Engine) -> None:
    publicar(time_a, bi())
    carregar(time_a, "mapa.pdf", pdf(trocar(BASE, 0, 0, "101.00", 2), corte=date(2026, 11, 27)))

    assert {li.motivo for li in gravadas(owner_engine, time_a)} == {"primeira_fonte_ausente"}
    item = tela(time_a)
    assert item["segunda_fonte"]["motivo"] == "corte_diferente"
    assert item["diferencas"] == []


def test_nova_coleta_compara_de_novo(time_a: Time, owner_engine: Engine) -> None:
    carregar(time_a, "mapa.pdf", pdf())  # antes de existir BI
    assert {(li.situacao, li.valor_crm) for li in gravadas(owner_engine, time_a)} == {
        ("sem_prova", None)
    }

    publicar(time_a, bi(trocar(BASE, 0, 0, "101.00", 2)))
    primeira = gravadas(owner_engine, time_a)
    assert "sem_explicacao" in {li.situacao for li in primeira}

    publicar(time_a, bi(marca=" "))  # reprocessado no mesmo corte, agora igual
    segunda = gravadas(owner_engine, time_a)
    assert {li.situacao for li in segunda} == {"confere"}
    assert segunda[0].lida_em == primeira[0].lida_em
    assert segunda[0].base != primeira[0].base


def test_nome_repetido_fica_sem_prova_e_o_total_segue(time_a: Time, owner_engine: Engine) -> None:
    # Iguais nos primeiros 32 caracteres: a chave é uma só.
    dados: Dados = [(LONGO + "Alfa", BASE[0][1]), (LONGO + "Beta", BASE[1][1])]
    publicar(time_a, bi(dados))
    carregar(time_a, "mapa.pdf", pdf(dados))
    publicar(time_a, bi(dados, marca=" "))  # a ambiguidade do PDF sobrevive à recomparação

    linhas = gravadas(owner_engine, time_a)
    assert {(li.situacao, li.motivo) for li in linhas if li.item_tipo == "corretora"} == {
        ("sem_prova", "nome_ambiguo")
    }
    assert {li.situacao for li in linhas if li.item_tipo == "mes"} == {"confere"}


def test_corretora_so_de_um_lado_e_diferenca(time_a: Time, owner_engine: Engine) -> None:
    publicar(time_a, bi())
    so_pdf: Dados = [*BASE, ("Corretora Gama", [("0.00", 0), ("0.00", 0), ("0.00", 0)])]
    carregar(time_a, "mapa.pdf", pdf(so_pdf))

    gama = [li for li in gravadas(owner_engine, time_a) if "GAMA" in li.item]
    assert gama and {(li.situacao, li.valor_crm) for li in gama} == {("sem_explicacao", None)}


def test_leitura_parcial_e_recusada(time_a: Time, owner_engine: Engine) -> None:
    publicar(time_a, bi())
    previa = carregar(time_a, "mapa.pdf", pdf(sobra=500))  # soma das corretoras não fecha

    assert segunda_fonte_bradesco.NAO_GRAVADA in previa["avisos"]
    assert gravadas(owner_engine, time_a) == []
    assert tela(time_a)["segunda_fonte"]["motivo"] == "segunda_fonte_ausente"


def test_acumulado_do_ano_so_avisa(time_a: Time, owner_engine: Engine) -> None:
    livro = bi()
    publicar(time_a, livro)
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE producao_corretor SET realizado = realizado + 7"
                " WHERE tenant_id = :t AND periodo = 'ano' AND produto = 'auto'"
            ),
            {"t": time_a.tenant},
        )
    previa = carregar(time_a, "mapa.pdf", pdf())

    assert any(a.startswith("Acumulado do ano") for a in previa["avisos"])
    assert {li.situacao for li in gravadas(owner_engine, time_a)} == {"confere"}


def test_falha_na_comparacao_nao_derruba_a_carga(
    time_a: Time, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    carregar(time_a, "mapa.pdf", pdf())
    guardado = gravadas(owner_engine, time_a)

    def quebra(db: Session, **_: object) -> None:
        db.execute(text("SELECT 1/0"))  # erro de banco: sem savepoint, abortaria a transação

    monkeypatch.setattr("app.producao.segunda_fonte.gravar", quebra)
    publicar(time_a, bi())  # a publicação do BI segue
    previa = carregar(time_a, "mapa.pdf", pdf())

    assert segunda_fonte_bradesco.NAO_GRAVADA in previa["avisos"]
    assert producao(owner_engine, time_a)
    assert gravadas(owner_engine, time_a) == guardado


# Duas corretoras com a mesma chave cortada em 32; zeradas, não mexem no total do grupo.
ZERO = [("0.00", 0), ("0.00", 0), ("0.00", 0)]
OUTRO_LONGO = "Outra Corretora Ficticia Extensa "
REPETIDAS: Dados = [(OUTRO_LONGO + "Um", ZERO), (OUTRO_LONGO + "Dois", ZERO)]


def da_chave_repetida(engine: Engine, time: Time) -> set[tuple[str, str | None]]:
    return {
        (li.situacao, li.motivo) for li in gravadas(engine, time) if li.item.startswith("OUTRA")
    }


def test_ambiguidade_so_do_pdf_sobrevive_a_duas_recomparacoes(
    time_a: Time, owner_engine: Engine
) -> None:
    carregar(time_a, "mapa.pdf", pdf([*BASE, *REPETIDAS]))
    for marca in ("", " "):
        publicar(time_a, bi(marca=marca))  # o BI não tem a chave
        assert da_chave_repetida(owner_engine, time_a) == {("sem_prova", "nome_ambiguo")}


def test_ambiguidade_so_do_bi_nao_passa_para_o_pdf(time_a: Time, owner_engine: Engine) -> None:
    carregar(time_a, "mapa.pdf", pdf())  # o PDF não tem a chave
    publicar(time_a, bi([*BASE, *REPETIDAS]))
    publicar(time_a, bi([*BASE, *REPETIDAS], marca=" "))
    assert da_chave_repetida(owner_engine, time_a) == {("sem_prova", "nome_ambiguo")}

    publicar(time_a, bi([*BASE, REPETIDAS[0]], marca="  "))  # BI corrigido: só no BI
    assert da_chave_repetida(owner_engine, time_a) == {("sem_explicacao", "diferente")}


def test_bi_publicado_pelo_administrativo_compara_de_novo(
    time_a: Time, owner_engine: Engine
) -> None:
    carregar(time_a, "mapa.pdf", pdf())
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE usuarios SET papel = 'administrativo' WHERE id = :u"),
            {"u": time_a.ids["davi"]},
        )
    publicar(time_a, bi(), "davi")

    assert {li.situacao for li in gravadas(owner_engine, time_a)} == {"confere"}


def test_centavos_so_no_nome_repetido_nao_mascara_diferenca_de_dez_centavos(
    time_a: Time, owner_engine: Engine
) -> None:
    repetidas_com_centavos: Dados = [
        (OUTRO_LONGO + "Um", [("10.40", 0), ("0.00", 0), ("0.00", 0)]),
        (OUTRO_LONGO + "Dois", [("20.60", 0), ("0.00", 0), ("0.00", 0)]),
    ]
    dados_pdf: Dados = [*BASE, *repetidas_com_centavos]
    dados_bi: Dados = [*trocar(BASE, 0, 0, "100.10", 2), *repetidas_com_centavos]

    def conferir_diferenca() -> None:
        linhas = gravadas(owner_engine, time_a)
        por_chave = {(li.item_tipo, li.item, li.medida): li for li in linhas}
        prefixo = LONGO[:32].strip().upper()
        for chave in (
            ("mes", MES, "producao"),
            ("corretora", f"{prefixo} · auto", "producao"),
            ("corretora", f"{prefixo} · total", "producao"),
        ):
            li = por_chave[chave]
            assert (li.situacao, li.motivo, li.precisao_reais) == (
                "sem_explicacao",
                "diferente",
                False,
            )
            assert li.valor_crm - li.valor_fonte == 10
        assert tela(time_a)["estado"] == "nao_bate"

    publicar(time_a, bi(dados_bi))
    carregar(time_a, "mapa.pdf", pdf(dados_pdf))
    conferir_diferenca()

    for marca in (" ", "  "):
        publicar(time_a, bi(dados_bi, marca=marca))
        conferir_diferenca()


def test_lado_marca_centavos_em_bloco_sobrescrito() -> None:
    from decimal import Decimal

    lado = segunda_fonte_bradesco._lado(
        [(Decimal("10.00"), 1)],
        [
            (1, "Corretora Sobrescrita", "auto", Decimal("10.40"), 1),
            (1, "Corretora Sobrescrita", "auto", Decimal("20.00"), 1),
        ],
    )
    assert not lado.so_reais()


@pytest.mark.parametrize(
    ("dados_pdf", "dados_bi"),
    [
        (BASE, trocar(BASE, 0, 0, "100.10", 2)),
        (trocar(BASE, 0, 0, "100.10", 2), BASE),
    ],
)
def test_reais_inteiros_de_um_lado_so_continuam_arredondando(
    time_a: Time, owner_engine: Engine, dados_pdf: Dados, dados_bi: Dados
) -> None:
    publicar(time_a, bi(dados_bi))
    carregar(time_a, "mapa.pdf", pdf(dados_pdf))

    for marca in ("", " "):
        if marca:
            publicar(time_a, bi(dados_bi, marca=marca))
        linhas = gravadas(owner_engine, time_a)
        assert {li.situacao for li in linhas} == {"confere"}
        assert any(li.precisao_reais for li in linhas)
        atual = tela(time_a)
        assert atual["segunda_fonte"]["situacao"] == "confere"
        assert atual["segunda_fonte"]["precisao_reais"] is True
        assert atual["diferencas"] == []


def test_aviso_usa_a_base_bradesco_da_tela(
    time_a: Time, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "token-ficticio")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")
    cliente = httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200)))
    publicar(time_a, bi())
    carregar(time_a, "mapa.pdf", pdf(trocar(BASE, 0, 0, "101.00", 2)))

    avisos.verificar(owner_engine, cliente)
    with Session(owner_engine) as db:
        assert (
            db.execute(
                text(
                    "SELECT count(*) FROM robo_avisos"
                    " WHERE tenant_id = :t AND motivo = 'conferencia_sem_explicacao'"
                ),
                {"t": time_a.tenant},
            ).scalar_one()
            == 1
        )
