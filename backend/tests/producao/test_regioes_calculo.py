import re
from datetime import date
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from app.auth.deps import UsuarioAtual
from app.producao import consultas as q
from app.producao import indicadores as i
from app.producao import schemas as s
from app.producao.regioes.calculo import FiltrosRegioes, calcular_regioes
from tests import test_producao_db as d
from tests.test_carteira_db import inserir_corretor
from tests.test_producao_db import corretores as corretores
from tests.test_producao_db import equipe as equipe

DOC = re.compile(r"\d{3}\.?\d{3}\.?\d{3}-?\d{2}|\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}")


@pytest.fixture
def dados(
    owner_engine: Engine,
    app_engine: Engine,
    equipe: dict[str, d.Pessoa],
    corretores: dict[str, UUID],
) -> dict[str, d.Pessoa]:
    g = equipe["gestor"]
    with owner_engine.begin() as c:
        c.execute(
            text("UPDATE corretores SET cidade='Vitória/ES',uf='ES' WHERE tenant_id=:t"),
            {"t": g.tenant},
        )
        for n, nome in enumerate(["Gama", "Delta", "Omega", "Antigo", "Inativo", "Nunca"], 3):
            inserir_corretor(
                c,
                g.tenant,
                equipe["comercial_b"].id,
                str(n) + "00000001",
                nome=nome,
                cidade={4: "Rio", 7: "Colatina", 5: "Cidade " + d.DOC_X}.get(n, "Vitória"),
                uf="RJ" if n == 4 else "ES",
            )
    with app_engine.begin() as c:
        d.entrar(c, g)
        for ref, nome in [(date(2026, 8, 1), "Inativo"), (date(2025, 10, 1), "Antigo")]:
            p = d.nova_previa(c, referencia=ref)
            d.linhas_mapa(c, p, [nome])
            d.preparar(c, p)
            d.publicar(c, p)
        p = d.nova_previa(c)
        for periodo in ["mes", "ano"]:
            for produto in q.PRODUTOS:
                c.execute(
                    text("""INSERT INTO producao_grupo
    (tenant_id,importacao_id,produto,periodo,realizado)
    VALUES(app_current_tenant(),:p,:prod,:periodo,:v)"""),
                    dict(p=p, prod=produto, periodo=periodo, v=390),
                )
                for n, (nome, v, pct) in enumerate(
                    zip(
                        [*d.NOMES[:2], "Gama", "Delta", "Omega", d.NOMES[2]],
                        [110, 200, 50, 10, 20, 30],
                        [10, 100, None, -10, None, None],
                        strict=True,
                    ),
                    1,
                ):
                    c.execute(
                        text("""INSERT INTO producao_corretor(tenant_id,importacao_id,linha_origem,
     nome_origem,produto,periodo,realizado,pct_cresc_real,objetivo)
     VALUES(app_current_tenant(),:p,:n,:nome,:prod,:periodo,:v,:pct,:obj)"""),
                        dict(
                            p=p,
                            n=n,
                            nome=nome,
                            prod=produto,
                            periodo=periodo,
                            v=-v if produto == "demais_re" else v,
                            pct=pct,
                            obj=100 if pct else None,
                        ),
                    )
        d.preparar(c, p)
        d.publicar(c, p)
    return equipe


def calc(
    engine: Engine, pessoas: dict[str, d.Pessoa], papel: str = "gestor", **kw: Any
) -> s.RegioesProducao:
    p = pessoas[papel]
    with engine.begin() as c, Session(c) as db:
        d.entrar(c, p)
        return calcular_regioes(
            db, UsuarioAtual(p.id, p.tenant, "Teste", "", papel), FiltrosRegioes(**kw)
        )


def soma(r: s.RegioesProducao) -> float:
    f = r.faixas
    return (
        sum(a.realizado for a in r.regioes)
        + f.fora_es.realizado
        + f.sem_localizacao.sem_municipio
        + f.sem_localizacao.nao_vinculado
    )


@pytest.mark.parametrize("prod", [None, *q.PRODUTOS])
@pytest.mark.parametrize("periodo", ["mes", "ano"])
def test_invariante_gestao(
    app_engine: Engine,
    dados: dict[str, d.Pessoa],
    prod: s.ProdutoProducao | None,
    periodo: s.PeriodoProducao,
) -> None:
    r = calc(app_engine, dados, produto=prod, periodo=periodo)
    with app_engine.begin() as c, Session(c) as db:
        d.entrar(c, dados["gestor"])
        grupos = q.agrupar(q.pel(db, d.REF, periodo))
        principais = [row for g in grupos.values() for row in q.principais(g, prod)]
        assert soma(r) == q.soma(principais, "realizado")
        assert r.kpis.total == i.visao(db, periodo, d.REF, None, prod, None, "grupo").kpis.realizado
    if r.kpis.total:
        assert soma(r) + (r.faixas.diferenca_nao_discriminada or 0) == r.kpis.total.valor


def test_invariante_linhas(app_engine: Engine, dados: dict[str, d.Pessoa]) -> None:
    r = calc(app_engine, dados, produto="auto")
    assert soma(r) == 420
    assert r.faixas.fora_es.realizado == 10
    assert r.faixas.sem_localizacao.sem_municipio == 20
    assert r.faixas.sem_localizacao.nao_vinculado == 30
    assert r.faixas.sem_localizacao.n_corretores == 1


def test_comercial_ve_so_carteira(app_engine: Engine, dados: dict[str, d.Pessoa]) -> None:
    r = calc(app_engine, dados, "comercial")
    assert [a.id for a in r.responsaveis] == [dados["comercial"].id]
    assert soma(r) == 110 and len(r.corretores) == 1
    assert r.faixas.diferenca_nao_discriminada is None
    r = calc(app_engine, dados, "comercial", responsavel_id=dados["comercial_b"].id)
    assert not (r.corretores or r.responsaveis or r.regioes or r.kpis.corretores_ativos)


def test_grupo_sem_realizado(
    app_engine: Engine, dados: dict[str, d.Pessoa], monkeypatch: pytest.MonkeyPatch
) -> None:
    # O banco atual exige realizado no grupo. Simula a resposta nula prevista no contrato.
    monkeypatch.setattr(q, "grupo", lambda *args: {"realizado": None, "pct_cresc_real": None})
    r = calc(app_engine, dados, produto="residencial")
    assert r.kpis.total is None and r.faixas.diferenca_nao_discriminada is None


def test_responsavel_sem_diferenca(app_engine: Engine, dados: dict[str, d.Pessoa]) -> None:
    r = calc(app_engine, dados, responsavel_id=dados["comercial"].id)
    assert (
        r.kpis.total and r.kpis.total.valor == 110 and r.faixas.diferenca_nao_discriminada is None
    )


def test_crescimento_parcial(app_engine: Engine, dados: dict[str, d.Pessoa]) -> None:
    a = calc(app_engine, dados, produto="auto").regioes[0]
    assert a.cresc == pytest.approx(55)
    assert a.cobertura_cresc.model_dump() == dict(com_base=2, total=3)


def test_crescimento_base_nao_positiva(app_engine: Engine, dados: dict[str, d.Pessoa]) -> None:
    assert all(a.cresc is None for a in calc(app_engine, dados, produto="demais_re").regioes)


def test_sem_producao_12_meses(app_engine: Engine, dados: dict[str, d.Pessoa]) -> None:
    assert [a.nome for a in calc(app_engine, dados).corretores if a.alerta == "sem_producao"] == [
        "Inativo"
    ]


def test_nomes_protegidos(
    app_engine: Engine, dados: dict[str, d.Pessoa], owner_engine: Engine
) -> None:
    with owner_engine.begin() as c:
        c.execute(text("UPDATE corretores SET anonimizado_em=now() WHERE nome='Gama'"))
    nomes = [a.nome for a in calc(app_engine, dados).corretores]
    assert "Corretor anonimizado" in nomes and "Produção não vinculada" in nomes


def test_sem_documento_no_json(app_engine: Engine, dados: dict[str, d.Pessoa]) -> None:
    # Um UUID aleatório pode terminar em 12 algarismos.
    payload = calc(app_engine, dados).model_dump_json()
    assert not DOC.search(re.sub(r'"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"', '""', payload))


def test_codigo_regiao_estavel(app_engine: Engine, dados: dict[str, d.Pessoa]) -> None:
    assert calc(app_engine, dados).regioes[0].codigo == "metropolitana"
    assert "cachoeiro-de-itapemirim" in {
        a.codigo for a in calc(app_engine, dados, divisao="intermediaria").regioes
    }


def test_jitter_deterministico(app_engine: Engine, dados: dict[str, d.Pessoa]) -> None:
    a, b = [calc(app_engine, dados).regioes[0].top[0] for _ in range(2)]
    assert (
        a == b
        and a.lat
        and a.lng
        and abs(a.lat + 20.278718) < 0.02
        and abs(a.lng + 40.297431) < 0.02
    )


def test_total_sem_objetivo_parcial() -> None:
    from app.producao.regioes.calculo import linha, regiao

    entrada = linha(
        None,
        [
            dict(produto="auto", realizado=100, objetivo=80),
            dict(produto="residencial", realizado=50, objetivo=None),
        ],
        {},
    )
    assert entrada.item.realizado == 150
    assert entrada.item.objetivo is entrada.item.pct_real_obj is None
    area = regiao("Teste", [entrada])
    assert area.objetivo is area.pct_real_obj is None
    assert area.objetivo_cobertura == 0


def test_cor_independe_do_papel(app_engine: Engine, dados: dict[str, d.Pessoa]) -> None:
    gestor = calc(app_engine, dados)
    for papel in ("comercial", "comercial_b"):
        comercial = calc(app_engine, dados, papel)
        esperado = next(r for r in gestor.responsaveis if r.id == dados[papel].id)
        assert comercial.responsaveis == [esperado]


def test_contraste_paleta() -> None:
    from app.producao.regioes.calculo import CORES

    def luminancia(cor: str) -> float:
        canais = [int(cor[n : n + 2], 16) / 255 for n in (1, 3, 5)]
        r, g, b = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in canais]
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    assert len(set(CORES)) == 8
    for cor in CORES:
        for fundo in ("#232933", "#FFFFFF"):
            a, b = sorted([luminancia(cor), luminancia(fundo)])
            assert (b + 0.05) / (a + 0.05) >= 3, cor


def test_cobertura_parcial_aparece_com_producao_negativa() -> None:
    """100 com objetivo e -20 sem: a cobertura fica abaixo de 1 e a tela avisa que é parcial."""
    from app.producao.regioes.calculo import Linha, linha, regiao

    def entrada(realizado: int, objetivo: int | None) -> Linha:
        return linha(
            None,
            [dict(produto="auto", realizado=realizado, objetivo=objetivo, pct_cresc_real=None)],
            {},
        )

    parcial = regiao("Teste", [entrada(100, 100), entrada(-20, None)])
    assert parcial.objetivo_cobertura == 0.833333
    assert regiao("Teste", [entrada(100, 100), entrada(-20, 10)]).objetivo_cobertura == 1
