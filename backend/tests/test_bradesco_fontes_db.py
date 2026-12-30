"""Spec 067, parte 4. Comparação e permissões com dados fictícios."""

import subprocess
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app.auth.deps import nome_cookie
from app.producao import bradesco_consulta, bradesco_fontes
from app.producao import schemas as s
from tests.conftest import criar_inquilino, criar_sessao, criar_usuario
from tests.producao.test_consulta_expressa_html import SEGURADO, bloco, pagina
from tests.test_bradesco_consulta_gravar import nov
from tests.test_carteira_db import contexto, inserir_corretor
from tests.test_suhai_producao_rls import inserir, sqlstate

ROTA = "/producao/bradesco/fontes"
MES = date(2026, 11, 1)
FIM = date(2026, 11, 30)
APOLICE = "99889977"
FUNCAO = "SELECT * FROM bradesco_fontes_premio(DATE '2026-11-01')"


@pytest.fixture(autouse=True)
def relogio(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bradesco_fontes, "hoje", lambda: date(2026, 12, 30))
    monkeypatch.setattr(bradesco_consulta, "_agora", lambda: datetime(2026, 12, 30, 12, tzinfo=UTC))


def autenticar(cliente: TestClient, engine: Engine, tenant: UUID, usuario: UUID) -> None:
    cliente.cookies.set(nome_cookie(), criar_sessao(engine, tenant, usuario))


def corretor_ficticio(engine: Engine, tenant: UUID) -> UUID:
    responsavel = criar_usuario(
        engine, tenant, "responsavel@exemplo.test", "comercial", codigo_comercial="teste"
    )
    with engine.begin() as conn:
        return inserir_corretor(conn, tenant, responsavel, "100000001")


def importar(
    engine: Engine,
    tenant: UUID,
    gestor: UUID,
    fonte: str,
    ref: date,
    situacao: str = "ativo",
) -> UUID:
    with engine.begin() as conn:
        id_: UUID = conn.execute(
            text("""
                INSERT INTO importacoes_producao
                    (tenant_id, importado_por, fonte, referencia, situacao,
                     confirmado_em, arquivo_nome)
                VALUES (:t, :u, :f, :r, :s, now(), 'Ficticio')
                RETURNING id
            """),
            dict(t=tenant, u=gestor, f=fonte, r=ref, s=situacao),
        ).scalar_one()
    return id_


def parcela(
    engine: Engine,
    tenant: UUID,
    imp: UUID,
    linha: int,
    nome: str,
    valor: str,
    corretor: UUID | None = None,
) -> None:
    inserir(
        engine,
        "premio_aceito_parcelas",
        dict(
            tenant_id=tenant,
            importacao_id=imp,
            linha_origem=linha,
            competencia=MES,
            corretor_id=corretor,
            nome_corretor=nome,
            premio=valor,
            apolice=APOLICE,
            segurado_nome=SEGURADO,
        ),
    )


def mapa_linha(
    engine: Engine,
    tenant: UUID,
    imp: UUID,
    linha: int,
    nome: str,
    valor: str,
    corretor: UUID | None = None,
) -> None:
    inserir(
        engine,
        "producao_corretor",
        dict(
            tenant_id=tenant,
            importacao_id=imp,
            linha_origem=linha,
            corretor_id=corretor,
            nome_origem=nome,
            realizado=valor,
            periodo="mes",
            produto="total",
        ),
    )


def consulta(
    engine: Engine,
    tenant: UUID,
    de: date = MES,
    ate: date = FIM,
    cenario: bool = False,
) -> None:
    nomes = [
        bloco(
            nov(APOLICE, "R$ 100,00"),
            nov(APOLICE, "R$ 30,00", Item="1"),
            nov("20", "R$ 9,00", Endosso="1"),
            codigo="111",
        )
    ]
    if cenario:
        nomes.extend(
            [
                bloco(
                    nov("21", "R$ 15,00", Item="1"), nov("21", "R$ 20,00", Item="2"), codigo="222"
                ).replace("Corretora Teste", "Pelo Nome"),
                bloco(nov("22", "R$ 25,00"), codigo="333").replace("Corretora Teste", "De Fora"),
                bloco(nov("23", "R$ 17,00"), codigo="444").replace(
                    "Corretora Teste", "Chave Duplicada"
                ),
            ]
        )
    with engine.begin() as conn:
        bradesco_consulta.gravar(conn, tenant, pagina(*nomes), de, ate, ["0333"])


@pytest.mark.parametrize(
    ("sem_leitura", "esperado"),
    [
        (False, ["so_consulta", "negativa", "so_mapa", "positiva", "fora"]),
        (True, ["so_mapa", "positiva", "negativa", "so_consulta", "fora"]),
    ],
)
def test_ordem_das_corretoras(sem_leitura: bool, esperado: list[str]) -> None:
    def linha(
        nome: str, consulta: str | None, mapa: str | None, fora: bool = False
    ) -> s.CorretoraFontesBradesco:
        return s.CorretoraFontesBradesco(
            nome=nome,
            fora=fora,
            consulta=None if sem_leitura or consulta is None else Decimal(consulta),
            mapa=None if mapa is None else Decimal(mapa),
            premio_aceito=None,
            dif_mapa=None,
            dif_premio_aceito=None,
        )

    linhas = [
        linha("fora", "0.00", "999.00", fora=True),
        linha("positiva", "10.00", "30.00"),
        linha("so_mapa", None, "40.00"),
        linha("negativa", "60.00", "10.00"),
        linha("so_consulta", "90.00", None),
    ]
    bradesco_fontes._ordenar(linhas, sem_leitura)
    assert [r.nome for r in linhas] == esperado


def test_rota_comparavel(
    cliente: TestClient, owner_engine: Engine, tenant: UUID, gestor: UUID
) -> None:
    vinculo = corretor_ficticio(owner_engine, tenant)
    inserir(
        owner_engine,
        "vinculos_seguradora",
        dict(
            tenant_id=tenant,
            corretor_id=vinculo,
            seguradora="bradesco",
            codigo_na_seguradora="000111",
            fonte="manual",
        ),
    )
    consulta(owner_engine, tenant)
    consulta(owner_engine, tenant, cenario=True)
    mapa = importar(owner_engine, tenant, gestor, "mapa_pdf", FIM)
    bi = importar(owner_engine, tenant, gestor, "bi_xlsx", FIM)
    for imp, valor in ((mapa, "160.00"), (bi, "800.00")):
        inserir(
            owner_engine,
            "producao_grupo",
            dict(
                tenant_id=tenant,
                importacao_id=imp,
                realizado=valor,
                periodo="mes",
                produto="total",
            ),
        )
    mapa_linha(owner_engine, tenant, bi, 0, "No BI", "800.00", vinculo)
    mapa_linha(owner_engine, tenant, mapa, 0, "No Mapa", "120.00", vinculo)
    mapa_linha(owner_engine, tenant, mapa, 1, "Pélo Nome", "42.00")
    mapa_linha(owner_engine, tenant, mapa, 2, "De Fora", "11.00")
    mapa_linha(owner_engine, tenant, mapa, 3, "Chave Duplicada", "2.00")
    mapa_linha(owner_engine, tenant, mapa, 4, "Cháve Duplicada", "-2.00")
    premio = importar(owner_engine, tenant, gestor, "premio_aceito_xls", MES)
    for linha, nome, valor, corretor in [
        (0, "No Premio", "30.00", vinculo),
        (1, "No Premio", "40.00", vinculo),
        (2, "Pelo Nome", "0.00", None),
        (3, "De Fora", "8.00", None),
        (4, "Só no Prêmio", "9.00", None),
    ]:
        parcela(owner_engine, tenant, premio, linha, nome, valor, corretor)
    antigo = importar(owner_engine, tenant, gestor, "premio_aceito_xls", MES, "substituido")
    parcela(owner_engine, tenant, antigo, 0, "Substituído", "1000.00")

    autenticar(cliente, owner_engine, tenant, gestor)
    resposta = cliente.get(ROTA)
    assert resposta.status_code == 200, resposta.text
    assert APOLICE not in resposta.text and SEGURADO not in resposta.text
    dados = resposta.json()
    assert dados["mes"] == str(MES)
    assert dados["meses"] == [{"mes": str(MES), "consulta": "inteiro"}]
    resumo = dados["consulta"]
    assert datetime.fromisoformat(resumo.pop("lida_em")) == datetime(2026, 12, 30, 12, tzinfo=UTC)
    assert resumo == {
        "situacao": "inteiro",
        "lida_de": str(MES),
        "lida_ate": str(FIM),
        "total": "152.00",
        "soma_crua": "216.00",
        "frota": "30.00",
        "endosso": "9.00",
        "corretoras_fora": "25.00",
        "frotas_sem_item_0": 1,
    }
    assert dados["mapa"] == {"origem": "mapa_pdf", "corte": str(FIM), "total": "160.00"}
    assert dados["premio_aceito"] == {"competencia": str(MES), "total": "87.00"}
    assert dados["sem_diferenca_mapa"] is None
    assert dados["sem_diferenca_premio_aceito"] is None
    nomes = [c["nome"] for c in dados["corretoras"]]
    assert nomes == [
        "Corretora Teste",
        "Chave Duplicada",
        "Pelo Nome",
        "Chave Duplicada",
        "Cháve Duplicada",
        "Só no Prêmio",
        "De Fora",
    ]
    por_nome = {c["nome"]: c for c in dados["corretoras"]}
    assert por_nome["Corretora Teste"] == {
        "nome": "Corretora Teste",
        "fora": False,
        "consulta": "100.00",
        "mapa": "120.00",
        "premio_aceito": "70.00",
        "dif_mapa": "20.00",
        "dif_premio_aceito": "-30.00",
    }
    assert por_nome["Pelo Nome"]["dif_mapa"] == "7.00"
    assert por_nome["Pelo Nome"]["dif_premio_aceito"] == "-35.00"
    assert por_nome["Pelo Nome"]["premio_aceito"] == "0.00"
    assert por_nome["De Fora"]["fora"] is True
    assert por_nome["De Fora"]["dif_mapa"] is None
    assert por_nome["De Fora"]["dif_premio_aceito"] is None
    assert por_nome["Só no Prêmio"]["consulta"] is None
    assert por_nome["Só no Prêmio"]["mapa"] is None
    duplicadas = [c for c in dados["corretoras"] if "Duplicada" in c["nome"]]
    assert len(duplicadas) == 3
    assert sum(c["consulta"] is not None for c in duplicadas) == 1
    assert all(c["dif_mapa"] is None for c in duplicadas)


@pytest.mark.parametrize(
    ("leitura", "corte", "tem_premio", "situacao", "motivo_mapa", "motivo_premio"),
    [
        ("parcial", FIM, True, "parcial", "periodo_diferente", "periodo_diferente"),
        ("inteira", date(2026, 11, 27), True, "inteiro", "periodo_diferente", None),
        (
            "incompleta",
            date(2026, 11, 27),
            True,
            "inteiro",
            "periodo_diferente",
            "periodo_diferente",
        ),
        (None, FIM, True, "sem_leitura", "sem_consulta", "sem_consulta"),
        ("inteira", None, True, "inteiro", "sem_fonte", None),
        ("inteira", FIM, False, "inteiro", None, "sem_fonte"),
        (None, None, False, "sem_leitura", "sem_consulta", "sem_consulta"),
    ],
)
def test_rota_disponibilidade(
    cliente: TestClient,
    owner_engine: Engine,
    tenant: UUID,
    gestor: UUID,
    leitura: str | None,
    corte: date | None,
    tem_premio: bool,
    situacao: str,
    motivo_mapa: str | None,
    motivo_premio: str | None,
) -> None:
    if leitura:
        consulta(
            owner_engine,
            tenant,
            de=date(2026, 11, 10) if leitura == "parcial" else MES,
            ate=date(2026, 11, 27) if leitura == "incompleta" else FIM,
        )
    if corte:
        bi = importar(owner_engine, tenant, gestor, "bi_xlsx", corte)
        mapa_linha(owner_engine, tenant, bi, 0, "Corretora Teste", "101.00")
    if tem_premio:
        imp = importar(owner_engine, tenant, gestor, "premio_aceito_xls", MES)
        parcela(owner_engine, tenant, imp, 0, "Corretora Teste", "102.00")

    autenticar(cliente, owner_engine, tenant, gestor)
    resposta = cliente.get(ROTA, params={"mes": str(MES)})
    assert resposta.status_code == 200, resposta.text
    dados = resposta.json()
    assert dados["consulta"]["situacao"] == situacao
    assert dados["sem_diferenca_mapa"] == motivo_mapa
    assert dados["sem_diferenca_premio_aceito"] == motivo_premio
    assert dados["mapa"]["total"] == ("101.00" if corte else None)
    assert dados["mapa"]["origem"] == ("bi_xlsx" if corte else None)
    assert dados["premio_aceito"]["total"] == ("102.00" if tem_premio else None)
    if leitura or corte or tem_premio:
        [corretora] = dados["corretoras"]
        assert corretora["dif_mapa"] == (None if motivo_mapa else "1.00")
        assert corretora["dif_premio_aceito"] == (None if motivo_premio else "2.00")
    else:
        assert dados["corretoras"] == dados["meses"] == []


@pytest.mark.parametrize("papel", [None, "administrativo", "comercial", "corretor"])
def test_rota_so_gestor(
    cliente: TestClient,
    owner_engine: Engine,
    tenant: UUID,
    papel: str | None,
) -> None:
    if papel:
        corretor = corretor_ficticio(owner_engine, tenant) if papel == "corretor" else None
        usuario = criar_usuario(
            owner_engine, tenant, f"{papel}@exemplo.test", papel, corretor_id=corretor
        )
        autenticar(cliente, owner_engine, tenant, usuario)
    assert cliente.get(ROTA).status_code == (403 if papel else 401)


@pytest.mark.parametrize(
    "mes", ["2026-11-02", "2026-13-01", "2027-01-01", "0000-01-01", "2026-11-01T00:00:00", ""]
)
def test_rota_mes_invalido(
    cliente: TestClient,
    owner_engine: Engine,
    tenant: UUID,
    gestor: UUID,
    mes: str,
) -> None:
    autenticar(cliente, owner_engine, tenant, gestor)
    assert cliente.get(ROTA, params={"mes": mes}).status_code == 422


def test_rota_e_funcao_isolam_tenant(
    cliente: TestClient,
    owner_engine: Engine,
    app_engine: Engine,
    tenant: UUID,
    gestor: UUID,
) -> None:
    outro = criar_inquilino(owner_engine, "Outra assessoria fictícia")
    usuario = criar_usuario(owner_engine, outro, "outro@exemplo.test", "gestor")
    consulta(owner_engine, outro)
    mapa = importar(owner_engine, outro, usuario, "mapa_pdf", FIM)
    mapa_linha(owner_engine, outro, mapa, 0, "Exclusivo do Outro", "51.00")
    imp = importar(owner_engine, outro, usuario, "premio_aceito_xls", MES)
    parcela(owner_engine, outro, imp, 0, "Exclusivo do Outro", "7.00")

    autenticar(cliente, owner_engine, tenant, gestor)
    resposta = cliente.get(ROTA)
    assert resposta.status_code == 200
    dados = resposta.json()
    assert dados["meses"] == dados["corretoras"] == []
    assert all(dados[fonte]["total"] is None for fonte in ("consulta", "mapa", "premio_aceito"))
    with app_engine.begin() as conn:
        contexto(conn, tenant, criar_sessao(owner_engine, tenant, gestor))
        assert conn.execute(text(FUNCAO)).all() == []
    with app_engine.begin() as conn:
        contexto(conn, outro, criar_sessao(owner_engine, outro, usuario))
        assert [tuple(r) for r in conn.execute(text(FUNCAO))] == [
            (None, "Exclusivo do Outro", "EXCLUSIVO DO OUTRO", Decimal("7.00"))
        ]


def test_funcao_exige_gestor_e_parcelas_sem_select(
    owner_engine: Engine,
    app_engine: Engine,
    tenant: UUID,
    gestor: UUID,
) -> None:
    comercial = criar_usuario(owner_engine, tenant, "comercial@exemplo.test", "comercial")
    token = criar_sessao(owner_engine, tenant, comercial)
    for sessao in (None, token):
        with pytest.raises(DBAPIError) as erro, app_engine.begin() as conn:
            contexto(conn, tenant, sessao)
            conn.execute(text(FUNCAO))
        assert sqlstate(erro) == "42501"

    administrativo = criar_usuario(owner_engine, tenant, "adm@exemplo.test", "administrativo")
    corretor = criar_usuario(
        owner_engine,
        tenant,
        "corretor@exemplo.test",
        "corretor",
        corretor_id=corretor_ficticio(owner_engine, tenant),
    )
    for usuario in (administrativo, corretor):
        token = criar_sessao(owner_engine, tenant, usuario)
        with pytest.raises(DBAPIError) as erro, app_engine.begin() as conn:
            contexto(conn, tenant, token)
            conn.execute(text(FUNCAO))
        assert sqlstate(erro) == "42501"
    with owner_engine.connect() as conn:
        for papel in ("crm_auth", "crm_publico", "crm_robo"):
            assert not conn.scalar(
                text("SELECT has_function_privilege(:p, :f, 'EXECUTE')"),
                dict(p=papel, f="public.bradesco_fontes_premio(date)"),
            ), papel

    token = criar_sessao(owner_engine, tenant, gestor)
    with pytest.raises(DBAPIError) as erro, app_engine.begin() as conn:
        contexto(conn, tenant, token)
        conn.execute(text("SELECT 1 FROM premio_aceito_parcelas"))
    assert sqlstate(erro) == "42501"


def test_migracao_sobe_desce_e_sobe(owner_engine: Engine) -> None:
    def existe() -> bool:
        with owner_engine.connect() as conn:
            return bool(
                conn.scalar(
                    text(
                        "SELECT to_regprocedure('public.bradesco_fontes_premio(date)') IS NOT NULL"
                    )
                )
            )

    def migrar(acao: str, revisao: str) -> None:
        resultado = subprocess.run(["alembic", acao, revisao], capture_output=True, text=True)
        assert resultado.returncode == 0, resultado.stderr

    migrar("upgrade", "0133")
    assert existe()
    try:
        migrar("downgrade", "0131")
        assert not existe()
    finally:
        migrar("upgrade", "0133")
    assert existe()
