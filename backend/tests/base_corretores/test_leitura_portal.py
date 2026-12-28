"""Leitura automática dos portais (spec 043, entrega 1): regras de criação, revisão, freio e
saída. Só dados fictícios."""

import hashlib
import threading
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

import pytest
from sqlalchemy import Engine, text

from app.base_corretores import leitura_portal as lp
from app.base_corretores.importador import _Carga
from app.base_corretores.matcher import CorretorBase, RegistroFonte
from app.base_corretores.receita import DadosReceita
from app.base_corretores.susep import RegistroSusep
from tests.test_carteira_db import gerar_cnpj, gerar_cpf

DIA = datetime(2026, 12, 1, 10, tzinfo=UTC)
NOVA = gerar_cnpj("111222330001")
OUTRA = gerar_cnpj("444555660001")
CPF = gerar_cpf("123456789")


def reg(
    codigo: str,
    nome: str,
    cnpj: str | None = None,
    status: str | None = "Ativo",
    cpf: str | None = None,
) -> RegistroFonte:
    return RegistroFonte(codigo, nome, cnpj, status, None, cpf=cpf)


class Falsas:
    def __init__(
        self,
        receita: dict[str, DadosReceita | None] | None = None,
        susep: dict[str, RegistroSusep | None | Literal["falha"]] | None = None,
    ) -> None:
        self.r, self.s = receita or {}, susep or {}
        self.chamadas = 0

    def receita(self, cnpj: str) -> DadosReceita | None:
        self.chamadas += 1
        return self.r.get(cnpj, DadosReceita("FICTICIA LTDA", None, None, None, None, "ATIVA"))

    def susep(self, documento: str) -> RegistroSusep | None | Literal["falha"]:
        return self.s.get(documento, RegistroSusep("100200300", documento, "X", "ATIVO", True, ""))


def sql(engine: Engine, consulta: str, **p: Any) -> list[Any]:
    with engine.begin() as conn:
        resultado = conn.execute(text(consulta), p)
        return list(resultado.all()) if resultado.returns_rows else []


def corretor(
    engine: Engine,
    tenant: uuid.UUID,
    nome: str,
    documento: str | None,
    *,
    anonimizado: bool = False,
) -> uuid.UUID:
    with engine.begin() as conn:
        carga = _Carga(conn, tenant, date.today())
        hash_ = hashlib.sha256((documento or "").encode()).hexdigest() if anonimizado else None
        cid: uuid.UUID = conn.execute(
            text(
                "INSERT INTO corretores (tenant_id, tipo, nome, documento, documento_hash,"
                " anonimizado_em, responsavel_id) VALUES (:t, CAST(:tipo AS tipo_pessoa), :n,"
                " :d, :h, CASE WHEN :a THEN now() END, :r) RETURNING id"
            ),
            {
                "t": tenant,
                "tipo": "pf" if documento and len(documento) == 11 else "pj",
                "n": nome,
                "d": None if anonimizado else documento,
                "h": hash_ if documento and len(documento) == 14 else None,
                "a": anonimizado,
                "r": carga.a_distribuir,
            },
        ).scalar_one()
        return cid


def ler(
    engine: Engine,
    tenant: uuid.UUID,
    registros: list[RegistroFonte],
    seguradora: str = "ezze",
    consultas: Falsas | None = None,
    em: datetime = DIA,
    **kw: Any,
) -> Any:
    return lp.aplicar(engine, tenant, seguradora, registros, consultas or Falsas(), em, **kw)


def itens(engine: Engine, tipo: str = "novo_no_portal") -> list[Any]:
    return [
        r[0]
        for r in sql(
            engine,
            "SELECT payload FROM fila_revisao WHERE tipo = CAST(:t AS tipo_revisao) ORDER BY id",
            t=tipo,
        )
    ]


# --- puras ---


# Medida do limiar só com nomes fictícios (ajuste 2): mesmos nomes com sufixos genéricos
# diferentes dão 100; nomes distintos que só dividem palavras genéricas ficam abaixo de 60.
# O valor padrão (85) fica entre os dois grupos; o orquestrador mede na base real.
PARECIDOS = [
    ("Alfa Corretora de Seguros Ltda", "ALFA CORRETAGEM DE SEGUROS ME"),
    ("Beta Prime Seguros", "Beta Prime Corretora de Seguros Eireli"),
    ("Gama & Filhos Adm e Corretora", "GAMA E FILHOS ADMINISTRADORA DE SEGUROS"),
    ("Delta Consultoria em Seguros", "Delta Cons. Seguros Ltda"),
]
DISTINTOS = [
    ("Alfa Corretora de Seguros Ltda", "Omega Corretora de Seguros Ltda"),
    ("Sigma Seguros", "Kappa Seguros"),
    ("Lambda Assessoria", "Theta Assessoria e Seguros"),
    ("Ipsilon Prime Corretora", "Zeta Max Corretora"),
]


def _nota(a: str, b: str) -> float:
    candidatos = lp.parecidos(a, [(uuid.uuid4(), lp.chave_nome(b))])
    return candidatos[0].score if candidatos else 0.0


def test_limiar_separa_nomes_ficticios() -> None:
    from rapidfuzz import fuzz

    def bruta(a: str, b: str) -> float:
        return float(fuzz.token_set_ratio(lp.chave_nome(a), lp.chave_nome(b)))

    assert min(bruta(a, b) for a, b in PARECIDOS) >= 95
    assert max(bruta(a, b) for a, b in DISTINTOS) < 60
    assert all(_nota(a, b) >= lp.LIMIAR_NOME for a, b in PARECIDOS)
    assert all(_nota(a, b) == 0.0 for a, b in DISTINTOS)


def test_chave_sem_palavras_genericas() -> None:
    assert lp.chave_nome("Alfa Corretora de Seguros Ltda") == "ALFA"
    assert lp.chave_nome("Corretora de Seguros") == "CORRETORA DE SEGUROS"  # nada sobra: tudo


def _base(**kw: Any) -> lp.Base:
    padrao: dict[str, Any] = dict(
        corretores=[],
        documentos=frozenset(),
        hashes=frozenset(),
        raizes=frozenset(),
        nomes=[],
        aprovados={},
        itens=frozenset(),
    )
    return lp.Base(**(padrao | kw))


def test_triar_zurich_nunca_cria_e_status_e_filial() -> None:
    assert lp.triar([reg("1", "Omicron", NOVA)], "zurich", _base())[0].motivo == "sem_documento"
    assert lp.triar([reg("1", "Omicron", None)], "ezze", _base())[0].motivo == "sem_documento"
    inativo = reg("1", "Omicron", NOVA, status="Inativo")
    assert lp.triar([inativo], "ezze", _base())[0].motivo == "status"
    filial = _base(raizes=frozenset({NOVA[:8]}))
    assert lp.triar([reg("1", "Omicron", NOVA)], "ezze", filial)[0].motivo == "filial"
    # sem coluna de status (Justos): estar na lista = cadastrado
    assert lp.triar([reg("1", "Omicron", NOVA, status=None)], "justos", _base())[0].motivo is None


def test_frear_acima_de_dez() -> None:
    avs = [lp.Avaliacao(reg(str(i), "X", None), f"{i:014d}", None) for i in range(11)]
    freadas, freou = lp.frear(avs)
    assert freou and {a.motivo for a in freadas} == {"freio"}
    assert lp.frear(avs[:10]) == (avs[:10], False)


# --- banco ---


def test_cnpj_novo_ativo_cria_uma_vez(owner_engine: Engine, tenant: uuid.UUID) -> None:
    c = ler(owner_engine, tenant, [reg("E1", "Omicron Corretora", NOVA)])
    assert c["novos"] == 1 and c["revisao"] == 0
    (linha,) = sql(
        owner_engine,
        "SELECT c.etapa::text, c.origem::text, u.nome, c.susep, v.status_verificado::text,"
        " v.fonte::text, v.codigo_na_seguradora FROM corretores c"
        " JOIN usuarios u ON u.id = c.responsavel_id"
        " JOIN vinculos_seguradora v ON v.corretor_id = c.id AND v.seguradora = 'ezze'"
        " WHERE c.documento = :d",
        d=NOVA,
    )
    assert tuple(linha) == (
        "ativo", "portal", "A distribuir", "100200300", "cadastrado", "portal", "E1",
    )  # fmt: skip
    again = ler(owner_engine, tenant, [reg("E1", "Omicron Corretora", NOVA)], em=DIA + timedelta(1))
    assert again["novos"] == 0 and again["auto"] == 1
    assert (
        sql(owner_engine, "SELECT count(*) FROM corretores WHERE documento = :d", d=NOVA)[0][0] == 1
    )


def test_anonimizado_nunca_renasce(owner_engine: Engine, tenant: uuid.UUID) -> None:
    corretor(owner_engine, tenant, "Anonimizado", NOVA, anonimizado=True)
    c = ler(owner_engine, tenant, [reg("E1", "Omicron", NOVA)])
    assert c["novos"] == 0 and c["revisao"] == 0 and itens(owner_engine) == []


def test_pf_nova_cria_e_pf_anonimizada_nao(owner_engine: Engine, tenant: uuid.UUID) -> None:
    codigo = lp.pf_codigo(CPF)
    c = ler(owner_engine, tenant, [reg(codigo, "Pessoa Ficticia", cpf=CPF)])
    assert c["novos"] == 1
    assert sql(owner_engine, "SELECT tipo::text FROM corretores WHERE documento = :d", d=CPF) == [
        ("pf",)
    ]
    outro = gerar_cpf("987654321")
    anon = corretor(owner_engine, tenant, "Anonimizada", None, anonimizado=True)
    sql(
        owner_engine,
        "INSERT INTO aliases_seguradora (tenant_id, seguradora, codigo, corretor_id,"
        " status_revisao) VALUES (:t, 'suhai', :c, :a, 'aprovado')",
        t=tenant,
        c=lp.pf_codigo(outro),
        a=anon,
    )
    c = ler(
        owner_engine,
        tenant,
        [
            reg(codigo, "Pessoa Ficticia", cpf=CPF),
            reg(lp.pf_codigo(outro), "Outra Pessoa", cpf=outro),
        ],
    )
    assert c["novos"] == 0 and c["revisao"] == 0


def test_nome_parecido_vai_a_revisao(owner_engine: Engine, tenant: uuid.UUID) -> None:
    existente = corretor(owner_engine, tenant, "Omicron Corretora de Seguros Ltda", OUTRA)
    # o cruzar já pega este (match_nome) e nada é criado
    c = ler(owner_engine, tenant, [reg("E8", "OMICRON CORRETAGEM DE SEGUROS ME", NOVA)])
    assert c["novos"] == 0 and c["pendente"] == 1 and itens(owner_engine) == []
    # sem as palavras genéricas sobra "OMICRON": o cruzar não pega, a regra nova pega
    outro = gerar_cnpj("777888990001")
    c = ler(owner_engine, tenant, [reg("E9", "Omicron Servicos e Negocios", outro)])
    assert c["novos"] == 0 and c["nao_encontrada"] == 1
    (item,) = itens(owner_engine)
    assert item["motivo"] == "nome_parecido"
    assert item["candidatos"][0]["corretor_id"] == str(existente)
    assert item["documento"] == outro and item["seguradora"] == "Ezze"


def test_onze_novos_freiam(owner_engine: Engine, tenant: uuid.UUID) -> None:
    nomes = "Alfa Beta Gama Delta Epsilon Zeta Eta Theta Iota Kappa Lambda".split()
    regs = [
        reg(f"E{i}", f"{n} Ficticia", gerar_cnpj(f"5{i:02d}000000001")) for i, n in enumerate(nomes)
    ]
    c = ler(owner_engine, tenant, regs)
    assert c["freio"] == 1 and c["novos"] == 0 and c["revisao"] == 11
    assert {i["motivo"] for i in itens(owner_engine)} == {"freio"}
    # ajuste 7: quem foi à revisão pelo freio nunca é criado depois
    c = ler(owner_engine, tenant, regs[:1], em=DIA + timedelta(1))
    assert c["novos"] == 0 and c["revisao"] == 0


def test_susep_inativa_e_receita_fora(owner_engine: Engine, tenant: uuid.UUID) -> None:
    inativa = RegistroSusep("1", NOVA, "X", "CANCELADO", True, "")
    c = ler(
        owner_engine, tenant, [reg("E1", "Omicron", NOVA)], consultas=Falsas(susep={NOVA: inativa})
    )
    assert c["novos"] == 0 and [i["motivo"] for i in itens(owner_engine)] == ["susep"]
    c = ler(
        owner_engine, tenant, [reg("E2", "Ypsilon", OUTRA)], consultas=Falsas(receita={OUTRA: None})
    )
    assert (c["novos"], c["revisao"], c["indisponivel"]) == (0, 0, 1)


def test_mesma_raiz_vai_a_revisao(owner_engine: Engine, tenant: uuid.UUID) -> None:
    corretor(owner_engine, tenant, "Matriz Ficticia", gerar_cnpj("111222330002"))
    c = ler(owner_engine, tenant, [reg("E1", "Omicron", NOVA)])
    assert c["novos"] == 0 and [i["motivo"] for i in itens(owner_engine)] == ["filial"]


def test_item_descartado_nao_reabre(owner_engine: Engine, tenant: uuid.UUID) -> None:
    sem_status = reg("E1", "Omicron", NOVA, status="Pendente")
    assert ler(owner_engine, tenant, [sem_status])["revisao"] == 1
    sql(
        owner_engine,
        "UPDATE fila_revisao SET decisao = 'ignorar', resolvido_em = now(),"
        " resolvido_por = (SELECT id FROM usuarios LIMIT 1)",
    )
    c = ler(owner_engine, tenant, [reg("E1", "Omicron Novo Nome", NOVA)], em=DIA + timedelta(1))
    assert c["novos"] == 0 and c["revisao"] == 0 and len(itens(owner_engine)) == 1


def test_mesmo_cnpj_dois_portais_e_dois_codigos(owner_engine: Engine, tenant: uuid.UUID) -> None:
    c = ler(owner_engine, tenant, [reg("E1", "Omicron", NOVA), reg("E2", "Omicron", NOVA)])
    assert c["novos"] == 1
    c = ler(owner_engine, tenant, [reg("S1", "Omicron", NOVA)], seguradora="suhai")
    assert c["novos"] == 0 and c["auto"] == 1
    linhas = sql(
        owner_engine,
        "SELECT v.seguradora FROM vinculos_seguradora v JOIN corretores c ON c.id = v.corretor_id"
        " WHERE c.documento = :d ORDER BY 1",
        d=NOVA,
    )
    assert [r[0] for r in linhas] == ["ezze", "suhai"]
    alias = sql(
        owner_engine, "SELECT codigo FROM aliases_seguradora WHERE seguradora = 'ezze' ORDER BY 1"
    )
    assert [r[0] for r in alias] == ["E1", "E2"]


def test_zurich_nunca_cria(owner_engine: Engine, tenant: uuid.UUID) -> None:
    c = ler(owner_engine, tenant, [reg("Z1", "Omicron", None, status=None)], seguradora="zurich")
    assert c["novos"] == 0 and [i["motivo"] for i in itens(owner_engine)] == ["sem_documento"]


def test_ensaio_nao_grava(owner_engine: Engine, tenant: uuid.UUID) -> None:
    c = ler(owner_engine, tenant, [reg("E1", "Omicron", NOVA)], dry_run=True)
    assert c["novos"] == 1
    assert sql(owner_engine, "SELECT count(*) FROM corretores")[0][0] == 0


def test_saida_na_terceira_leitura_em_dias_diferentes(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    ler(owner_engine, tenant, [reg("E1", "Omicron", NOVA)])
    presentes = [
        reg(str(i), nome, gerar_cnpj(f"4445550{i}0001"))
        for i, nome in enumerate(("Alfa", "Beta", "Gama"))
    ]
    ler(owner_engine, tenant, [reg("E1", "Omicron", NOVA), *presentes])
    outro = presentes
    for dia in (0.65, 0.68, 1):  # mesma data conta uma vez
        assert ler(owner_engine, tenant, outro, em=DIA + timedelta(dia))["saidas"] == 0
    assert itens(owner_engine, "saiu_do_portal") == []
    assert ler(owner_engine, tenant, outro, em=DIA + timedelta(2))["saidas"] == 1
    (item,) = itens(owner_engine, "saiu_do_portal")
    assert item["codigo"] == "E1" and item["desde"] == "2026-12-03"
    (v,) = sql(
        owner_engine,
        "SELECT status_verificado::text FROM vinculos_seguradora WHERE codigo_na_seguradora = 'E1'",
    )
    assert v[0] == "cadastrado"  # o vínculo não muda sozinho
    # reaparecer zera a contagem
    ler(owner_engine, tenant, [reg("E1", "Omicron", NOVA), *presentes], em=DIA + timedelta(1.5))
    assert sql(owner_engine, "SELECT contagem FROM ausencias_portal") == [(3,)]
    ler(owner_engine, tenant, [reg("E1", "Omicron", NOVA), *presentes], em=DIA + timedelta(4))
    assert sql(owner_engine, "SELECT acao FROM auditoria_revisao WHERE tipo='saiu_do_portal'") == [
        ("lote",)
    ]
    assert sql(owner_engine, "SELECT count(*) FROM ausencias_portal")[0][0] == 0


def test_duas_leituras_simultaneas_criam_um(owner_engine: Engine, tenant: uuid.UUID) -> None:
    erros: list[BaseException] = []

    def rodar() -> None:
        try:
            ler(owner_engine, tenant, [reg("E1", "Omicron", NOVA)])
        except BaseException as e:  # noqa: BLE001
            erros.append(e)

    fios = [threading.Thread(target=rodar) for _ in range(2)]
    for f in fios:
        f.start()
    for f in fios:
        f.join()
    assert not erros
    assert (
        sql(owner_engine, "SELECT count(*) FROM corretores WHERE documento = :d", d=NOVA)[0][0] == 1
    )


@pytest.mark.parametrize("seguradora", lp.SEGURADORAS)
def test_seguradoras_existem(owner_engine: Engine, seguradora: str) -> None:
    assert sql(owner_engine, "SELECT 1 FROM seguradoras WHERE codigo = :s", s=seguradora)


@pytest.mark.parametrize("conflito", ["codigo", "raiz", "zurich_codigo"])
def test_duas_identidades_no_lote(owner_engine: Engine, tenant: uuid.UUID, conflito: str) -> None:
    if conflito == "zurich_codigo":
        c = ler(
            owner_engine,
            tenant,
            [reg("Z1", "Alfa", None, status=None), reg("Z1", "Omega", None, status=None)],
            seguradora="zurich",
        )
    else:
        doc = OUTRA if conflito == "codigo" else gerar_cnpj("111222330002")
        codigo = "A" if conflito == "codigo" else "B"
        c = ler(owner_engine, tenant, [reg("A", "X", NOVA), reg(codigo, "W", doc)])
    assert (c["novos"], c["revisao"]) == (0, 2)
    assert sql(owner_engine, "SELECT count(*) FROM corretores") == [(0,)]
    assert (
        sql(owner_engine, "SELECT codigo FROM aliases_seguradora WHERE corretor_id IS NOT NULL")
        == []
    )
    if conflito != "raiz":
        assert sql(owner_engine, "SELECT codigo FROM aliases_seguradora") == []


def test_alias_com_documento_diferente(owner_engine: Engine, tenant: uuid.UUID) -> None:
    ler(owner_engine, tenant, [reg("E1", "X", NOVA)])
    sql(owner_engine, "UPDATE aliases_seguradora SET status_revisao='aprovado'")
    c = ler(owner_engine, tenant, [reg("E1", "W", OUTRA, status="Inativo")], em=DIA + timedelta(1))
    assert (c["auto"], c["revisao"]) == (0, 1)
    assert sql(owner_engine, "SELECT verificado_em FROM vinculos_seguradora") == [(DIA,)]
    assert [i["motivo"] for i in itens(owner_engine)] == ["documento_diverge"]


def test_conflito_na_lista_nao_conta_como_ausencia(owner_engine: Engine, tenant: uuid.UUID) -> None:
    ler(owner_engine, tenant, [reg("E1", "X", NOVA)])
    sql(owner_engine, "UPDATE aliases_seguradora SET status_revisao='aprovado'")
    for dia in range(1, 5):
        ler(owner_engine, tenant, [reg("E1", "W", OUTRA)], em=DIA + timedelta(dia))
    assert not sql(owner_engine, "SELECT 1 FROM ausencias_portal")
    assert not sql(owner_engine, "SELECT 1 FROM fila_revisao WHERE tipo = 'saiu_do_portal'")


def test_nome_parecido_em_aberto_nao_conta_como_ausencia(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    presentes = [
        reg(str(i), nome, gerar_cnpj(f"4445550{i}0001"))
        for i, nome in enumerate(("Alfa", "Beta", "Gama"))
    ]
    ler(owner_engine, tenant, [reg("E1", "Omicron Corretora de Seguros Ltda", NOVA), *presentes])
    outro = reg("E9", "Omicron Servicos e Negocios", gerar_cnpj("777888990001"))
    for dia in range(1, 5):
        ler(owner_engine, tenant, [outro, *presentes], em=DIA + timedelta(dia))
    (item,) = itens(owner_engine)
    assert item["motivo"] == "nome_parecido"
    assert not sql(owner_engine, "SELECT 1 FROM ausencias_portal")
    assert itens(owner_engine, "saiu_do_portal") == []


def test_troca_de_conta_pausa(owner_engine: Engine, tenant: uuid.UUID) -> None:
    ler(owner_engine, tenant, [reg("E1", "X", NOVA)])
    # vínculos sem_cadastro/outra_assessoria/planilha não derrubam a composição dos ativos
    for i, (fonte, sv) in enumerate(
        [("planilha", None), ("portal", "outra_assessoria"), ("portal", "sem_cadastro")]
    ):
        cid = corretor(owner_engine, tenant, f"Fora {i}", gerar_cnpj(f"8887770{i}0001"))
        sql(
            owner_engine,
            "INSERT INTO vinculos_seguradora (tenant_id, corretor_id, seguradora, status_planilha,"
            " status_verificado, fonte) VALUES (:t, :c, 'ezze', 'sem_cadastro',"
            " CAST(:sv AS status_vinculo), CAST(:f AS fonte_vinculo))",
            t=tenant,
            c=cid,
            sv=sv,
            f=fonte,
        )
    assert ler(owner_engine, tenant, [reg("E1", "X", NOVA)], em=DIA + timedelta(0.5))["auto"] == 1
    with pytest.raises(ValueError, match="conta_ou_lista_diferente"):
        ler(owner_engine, tenant, [reg("E2", "W", OUTRA)], em=DIA + timedelta(1))
    assert sql(owner_engine, "SELECT documento FROM corretores WHERE origem = 'portal'") == [
        (NOVA,)
    ]
    assert not sql(owner_engine, "SELECT 1 FROM ausencias_portal")


def test_pf_anonima_sem_marcador(owner_engine: Engine, tenant: uuid.UUID) -> None:
    corretor(owner_engine, tenant, "Anonimizada", CPF, anonimizado=True)
    novo = gerar_cpf("987654321")
    susep_chamadas = 0

    class SemSusep(Falsas):
        def susep(self, documento: str) -> RegistroSusep | None | Literal["falha"]:
            nonlocal susep_chamadas
            susep_chamadas += 1
            return super().susep(documento)

    c = ler(
        owner_engine,
        tenant,
        [reg(lp.pf_codigo(novo), "W", cpf=novo)],
        consultas=SemSusep(),
    )
    assert (c["novos"], c["revisao"], susep_chamadas) == (0, 1, 0)
    assert [i["motivo"] for i in itens(owner_engine)] == ["pf_sem_prova"]


def test_leitura_antiga_nao_rebaixa_data_status_nem_ausencia(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    novo_em = DIA + timedelta(2)
    ler(owner_engine, tenant, [reg("E1", "Omicron", NOVA), reg("E2", "Ypsilon", OUTRA)], em=novo_em)
    antiga = ler(
        owner_engine,
        tenant,
        [reg("E1", "Omicron", NOVA, status="Inativo")],
        em=DIA + timedelta(1),
    )
    assert antiga == {"lista_mais_antiga": 1}
    assert not sql(owner_engine, "SELECT 1 FROM ausencias_portal")
    assert sql(
        owner_engine,
        "SELECT status_verificado::text, verificado_em FROM vinculos_seguradora"
        " WHERE codigo_na_seguradora = 'E1'",
    ) == [("cadastrado", novo_em)]
    # _criar direto com lista_em anterior também preserva vínculo mais novo
    with owner_engine.begin() as conn:
        carga = _Carga(conn, tenant, date.today())
        av = lp.Avaliacao(
            reg("E0", "Omicron", NOVA),
            NOVA,
            None,
            susep=RegistroSusep("100200300", NOVA, "X", "ATIVO", True, ""),
        )
        assert not lp._criar(conn, carga, "ezze", [av], DIA)
    assert sql(
        owner_engine,
        "SELECT codigo_na_seguradora, verificado_em FROM vinculos_seguradora"
        " WHERE codigo_na_seguradora = 'E1'",
    ) == [("E1", novo_em)]


# --- MAPFRE: só o nome, cortado em 30 ---


def _mapfre(nome: str) -> RegistroFonte:
    return reg("nome-" + hashlib.sha256(nome.encode()).hexdigest()[:12], nome, status=None)


def test_mapfre_cortado_unico_casa_e_mantem_o_codigo(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    cid = corretor(owner_engine, tenant, "Omicron Ficticia Corretora de Seguros Ltda", NOVA)
    sql(
        owner_engine,
        "INSERT INTO vinculos_seguradora (tenant_id, corretor_id, seguradora, status_verificado,"
        " codigo_na_seguradora, fonte) VALUES (:t, :c, 'mapfre', 'cadastrado', '123', 'csv')",
        t=tenant,
        c=cid,
    )
    c = ler(owner_engine, tenant, [_mapfre("OMICRON FICTICIA CORRETORA DE ")], "mapfre")
    assert c["auto"] == 1 and c["novos"] == 0 and c["revisao"] == 0
    (linha,) = sql(
        owner_engine,
        "SELECT codigo_na_seguradora, fonte::text FROM vinculos_seguradora WHERE corretor_id = :c",
        c=cid,
    )
    assert tuple(linha) == ("123", "portal")


def test_mapfre_ambiguo_e_desconhecido_vao_a_revisao(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    corretor(owner_engine, tenant, "Sigma Ficticia Corretora de Seguros", NOVA)
    corretor(owner_engine, tenant, "Sigma Ficticia Corretora de Saude", "11222333000181")
    lista = [_mapfre("SIGMA FICTICIA CORRETORA DE SE"), _mapfre("Zeta Inventada")]
    c = ler(owner_engine, tenant, lista, "mapfre")
    assert c["auto"] == 0 and c["novos"] == 0 and c["saidas"] == 0
    assert c["match_nome"] == 1 and c["revisao"] == 1
    assert [i["motivo"] for i in itens(owner_engine)] == ["sem_documento"]
    assert sql(owner_engine, "SELECT count(*) FROM vinculos_seguradora")[0][0] == 0


def test_resolver_cortados_fonte_unica_alias_cnpj_cpf_e_so_nome_igual() -> None:
    cid_pj, cid_pf = uuid.uuid4(), uuid.uuid4()
    base = _base(
        corretores=[
            CorretorBase(cid_pj, NOVA, "Alfa Ficticia Ltda"),
            CorretorBase(cid_pf, CPF, "Pessoa Ficticia"),
        ],
        aliases_nome={
            "BETA ESTRELA CORRETORA": frozenset({cid_pj}),
            "SIGMA PESSOA CORRETORA": frozenset({cid_pf}),
        },
    )
    regs = [
        _mapfre("Beta Estrela Corretora"),
        _mapfre("Sigma Pessoa Corretora"),
        _mapfre("Beta Estrela"),  # prefixo/semelhança não casa por alias
    ]
    lidos, cands = lp.resolver_cortados(regs, base)
    assert (lidos[0].cnpj, lidos[0].cpf, lidos[0].origem_cnpj) == (NOVA, None, "fonte_unica_alias")
    assert (lidos[1].cnpj, lidos[1].cpf, lidos[1].origem_cnpj) == (None, CPF, "fonte_unica_alias")
    assert (lidos[2].cnpj, lidos[2].cpf, lidos[2].origem_cnpj) == (None, None, None)
    assert cands == {cid_pj, cid_pf}


@pytest.mark.parametrize("status_alias", ["aprovado", "auto"])
def test_mapfre_nome_ja_ligado_casa_e_fecha_match_nome(
    owner_engine: Engine, tenant: uuid.UUID, status_alias: str
) -> None:
    ligada = corretor(owner_engine, tenant, "Alfa Ficticia Corretora Ltda", NOVA)
    sugerida = corretor(owner_engine, tenant, "Beta Estrela Corretora de Seguros Ltda", OUTRA)
    sql(
        owner_engine,
        "INSERT INTO vinculos_seguradora (tenant_id, corretor_id, seguradora, status_planilha,"
        " status_verificado, codigo_na_seguradora, fonte) VALUES (:t, :c, 'mapfre',"
        " 'cadastrado', 'cadastrado', '123', 'csv')",
        t=tenant,
        c=ligada,
    )
    sql(
        owner_engine,
        "INSERT INTO aliases_seguradora (tenant_id, seguradora, codigo, nome_na_seguradora,"
        " corretor_id, confianca, status_revisao) VALUES (:t, 'mapfre', '123',"
        " 'BETA ESTRELA CORRETORA', :c, 100, CAST(:st AS status_alias))",
        t=tenant,
        c=ligada,
        st=status_alias,
    )
    m = _mapfre("BETA ESTRELA CORRETORA")
    sql(
        owner_engine,
        "INSERT INTO aliases_seguradora (tenant_id, seguradora, codigo, nome_na_seguradora,"
        " confianca, status_revisao) VALUES (:t, 'mapfre', :cod, :n, 100, 'pendente')",
        t=tenant,
        cod=m.codigo,
        n=m.nome,
    )
    sql(
        owner_engine,
        "INSERT INTO fila_revisao (tenant_id, tipo, payload) VALUES (:t, 'match_nome',"
        " CAST(:p AS jsonb))",
        t=tenant,
        p=(
            '{"seguradora":"Mapfre","codigo":"'
            + m.codigo
            + '","nome_na_seguradora":"BETA ESTRELA CORRETORA","pre_aprovar":true,'
            + '"candidatos":[{"corretor_id":"'
            + str(sugerida)
            + '","score":100.0}]}'
        ),
    )

    c = ler(owner_engine, tenant, [m], "mapfre")
    assert c["auto"] == 1 and c["match_nome"] == 0 and c["novos"] == 0 and c["revisao"] == 0
    assert sql(
        owner_engine,
        "SELECT corretor_id, codigo_na_seguradora FROM vinculos_seguradora"
        " WHERE seguradora = 'mapfre'",
    ) == [(ligada, "123")]
    assert sql(
        owner_engine,
        "SELECT corretor_id, nome_na_seguradora, status_revisao::text, confianca"
        " FROM aliases_seguradora WHERE seguradora = 'mapfre' AND codigo = '123'",
    ) == [(ligada, "BETA ESTRELA CORRETORA", status_alias, 100)]
    assert sql(
        owner_engine,
        "SELECT corretor_id, status_revisao::text, confianca FROM aliases_seguradora"
        " WHERE seguradora = 'mapfre' AND codigo = :cod",
        cod=m.codigo,
    ) == [(ligada, "auto", 95)]
    assert sql(
        owner_engine,
        "SELECT decisao, corretor_id, resolvido_em IS NOT NULL FROM fila_revisao"
        " WHERE tipo = 'match_nome'",
    ) == [("fechado_por_cnpj", ligada, True)]

    c2 = ler(owner_engine, tenant, [m], "mapfre", em=DIA + timedelta(1))
    assert c2["auto"] == 1 and c2["match_nome"] == 0 and c2["novos"] == 0 and c2["revisao"] == 0
    assert sql(owner_engine, "SELECT count(*) FROM fila_revisao")[0][0] == 1


def test_mapfre_nome_ligado_a_duas_corretoras_vai_a_revisao(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    c1 = corretor(owner_engine, tenant, "Alfa Um Ficticia", NOVA)
    c2 = corretor(owner_engine, tenant, "Alfa Dois Ficticia", OUTRA)
    for idx, cid in enumerate((c1, c2), start=10):
        sql(
            owner_engine,
            "INSERT INTO aliases_seguradora (tenant_id, seguradora, codigo, nome_na_seguradora,"
            " corretor_id, confianca, status_revisao) VALUES (:t, 'mapfre', :cod,"
            " 'NOME COMPARTILHADO FICTICIO', :c, 100, 'aprovado')",
            t=tenant,
            cod=str(idx),
            c=cid,
        )
    c = ler(owner_engine, tenant, [_mapfre("NOME COMPARTILHADO FICTICIO")], "mapfre")
    assert c["auto"] == 0 and c["novos"] == 0 and c["revisao"] == 1
    assert sql(owner_engine, "SELECT count(*) FROM vinculos_seguradora")[0][0] == 0


def test_mapfre_alias_pendente_rejeitado_ou_anonimizado_nao_casa(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    c1 = corretor(owner_engine, tenant, "Zebra Seguros", NOVA)
    c2 = corretor(owner_engine, tenant, "Tigre Seguros", OUTRA)
    c3 = corretor(
        owner_engine, tenant, "Leao Seguros", gerar_cnpj("777888990001"), anonimizado=True
    )
    for cod, nome, cid, status in (
        ("101", "GAMA ALIAS CORRETORA", c1, "pendente"),
        ("102", "DELTA ALIAS CORRETORA", c2, "rejeitado"),
        ("103", "EPSILON ALIAS CORRETORA", c3, "aprovado"),
    ):
        sql(
            owner_engine,
            "INSERT INTO aliases_seguradora (tenant_id, seguradora, codigo, nome_na_seguradora,"
            " corretor_id, confianca, status_revisao) VALUES (:t, 'mapfre', :cod, :n, :c, 100,"
            " CAST(:st AS status_alias))",
            t=tenant,
            cod=cod,
            n=nome,
            c=cid,
            st=status,
        )
    lista = [
        _mapfre("GAMA ALIAS CORRETORA"),
        _mapfre("DELTA ALIAS CORRETORA"),
        _mapfre("EPSILON ALIAS CORRETORA"),
    ]
    c = ler(owner_engine, tenant, lista, "mapfre")
    assert c["auto"] == 0 and c["novos"] == 0 and c["revisao"] == 3
    assert sql(owner_engine, "SELECT count(*) FROM vinculos_seguradora")[0][0] == 0


def test_mapfre_codigo_gerado_rejeitado_continua_rejeitado(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    ligada = corretor(owner_engine, tenant, "Alfa Ficticia", NOVA)
    sql(
        owner_engine,
        "INSERT INTO aliases_seguradora (tenant_id, seguradora, codigo, nome_na_seguradora,"
        " corretor_id, confianca, status_revisao) VALUES (:t, 'mapfre', '123',"
        " 'ZETA ESTRELA CORRETORA', :c, 100, 'aprovado')",
        t=tenant,
        c=ligada,
    )
    m = _mapfre("ZETA ESTRELA CORRETORA")
    sql(
        owner_engine,
        "INSERT INTO aliases_seguradora (tenant_id, seguradora, codigo, nome_na_seguradora,"
        " status_revisao) VALUES (:t, 'mapfre', :cod, :n, 'rejeitado')",
        t=tenant,
        cod=m.codigo,
        n=m.nome,
    )
    c = ler(owner_engine, tenant, [m], "mapfre")
    assert c["auto"] == 0 and c["novos"] == 0
    assert sql(
        owner_engine,
        "SELECT corretor_id, status_revisao::text FROM aliases_seguradora"
        " WHERE seguradora = 'mapfre' AND codigo = :cod",
        cod=m.codigo,
    ) == [(None, "rejeitado")]
    assert sql(owner_engine, "SELECT count(*) FROM vinculos_seguradora")[0][0] == 0


def test_mapfre_truncado_com_alias_e_outro_candidato_vai_a_revisao(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    norte = corretor(owner_engine, tenant, "Alfa Beta Gama Delta Corretora Seguro Norte", NOVA)
    corretor(owner_engine, tenant, "Alfa Beta Gama Delta Corretora Seguro Sul", OUTRA)
    sql(
        owner_engine,
        "INSERT INTO aliases_seguradora (tenant_id, seguradora, codigo, nome_na_seguradora,"
        " corretor_id, confianca, status_revisao) VALUES (:t, 'mapfre', '123',"
        " 'ALFA BETA GAMA DELTA CORRETORA', :c, 100, 'aprovado')",
        t=tenant,
        c=norte,
    )
    c = ler(owner_engine, tenant, [_mapfre("ALFA BETA GAMA DELTA CORRETORA")], "mapfre")
    assert c["auto"] == 0 and c["match_nome"] == 1 and c["novos"] == 0
    assert sql(owner_engine, "SELECT count(*) FROM vinculos_seguradora")[0][0] == 0


def test_mapfre_alias_inclui_candidatos_na_composicao(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    c1 = corretor(owner_engine, tenant, "Alfa Beta Gama Delta Ltda", NOVA)
    c2 = corretor(owner_engine, tenant, "Alfa Gama Estrela Corretora Ltda", OUTRA)
    c3 = corretor(owner_engine, tenant, "Omega Ficticia Ltda", gerar_cnpj("777888990001"))
    for idx, cid in enumerate((c1, c2, c3), start=101):
        sql(
            owner_engine,
            "INSERT INTO vinculos_seguradora (tenant_id, corretor_id, seguradora,"
            " status_verificado, codigo_na_seguradora, fonte) VALUES (:t, :c, 'mapfre',"
            " 'cadastrado', :cod, 'csv')",
            t=tenant,
            c=cid,
            cod=str(idx),
        )
    sql(
        owner_engine,
        "INSERT INTO aliases_seguradora (tenant_id, seguradora, codigo, nome_na_seguradora,"
        " corretor_id, confianca, status_revisao) VALUES (:t, 'mapfre', '101',"
        " 'ALFA GAMA ESTRELA', :c, 100, 'aprovado')",
        t=tenant,
        c=c1,
    )
    c = ler(
        owner_engine,
        tenant,
        [_mapfre("ALFA GAMA ESTRELA"), _mapfre("OMEGA FICTICIA LTDA")],
        "mapfre",
    )
    assert c["auto"] == 2 and c["novos"] == 0 and c["revisao"] == 0


def test_mapfre_match_nome_decidido_nova_nao_usa_atalho(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    ligada = corretor(owner_engine, tenant, "Alfa Ficticia Corretora Ltda", NOVA)
    sugerida = corretor(owner_engine, tenant, "Beta Estrela Corretora de Seguros Ltda", OUTRA)
    sql(
        owner_engine,
        "INSERT INTO aliases_seguradora (tenant_id, seguradora, codigo, nome_na_seguradora,"
        " corretor_id, confianca, status_revisao) VALUES (:t, 'mapfre', '123',"
        " 'BETA ESTRELA CORRETORA', :c, 100, 'aprovado')",
        t=tenant,
        c=ligada,
    )
    m = _mapfre("BETA ESTRELA CORRETORA")
    sql(
        owner_engine,
        "INSERT INTO aliases_seguradora (tenant_id, seguradora, codigo, nome_na_seguradora,"
        " confianca, status_revisao) VALUES (:t, 'mapfre', :cod, :n, 100, 'pendente')",
        t=tenant,
        cod=m.codigo,
        n=m.nome,
    )
    sql(
        owner_engine,
        "INSERT INTO fila_revisao (tenant_id, tipo, payload, decisao, resolvido_em,"
        " resolvido_por) VALUES (:t, 'match_nome', CAST(:p AS jsonb), 'nova', now(),"
        " (SELECT id FROM usuarios LIMIT 1))",
        t=tenant,
        p=(
            '{"seguradora":"Mapfre","codigo":"'
            + m.codigo
            + '","nome_na_seguradora":"BETA ESTRELA CORRETORA","pre_aprovar":true,'
            + '"candidatos":[{"corretor_id":"'
            + str(sugerida)
            + '","score":100.0}]}'
        ),
    )

    c = ler(owner_engine, tenant, [m], "mapfre")
    assert c["auto"] == 0 and c["novos"] == 0 and c["revisao"] == 0
    assert sql(owner_engine, "SELECT count(*) FROM vinculos_seguradora")[0][0] == 0
    assert sql(
        owner_engine,
        "SELECT corretor_id, status_revisao::text FROM aliases_seguradora"
        " WHERE seguradora = 'mapfre' AND codigo = :cod",
        cod=m.codigo,
    ) == [(None, "pendente")]
    assert sql(owner_engine, "SELECT decisao FROM fila_revisao WHERE tipo = 'match_nome'") == [
        ("nova",)
    ]


def test_mapfre_alias_sem_documento_ou_duplo_nao_cai_no_prefixo(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    sem_doc = uuid.uuid4()
    outra_id = uuid.uuid4()
    base = _base(
        corretores=[CorretorBase(outra_id, NOVA, "Delta Ficticia Corretora de Seguros Ltda")],
        aliases_nome={"DELTA FICTICIA CORRETORA": frozenset({sem_doc})},
    )
    (lido,), _ = lp.resolver_cortados([_mapfre("DELTA FICTICIA CORRETORA")], base)
    assert (lido.cnpj, lido.cpf, lido.origem_cnpj) == (None, None, None)

    c1 = corretor(owner_engine, tenant, "Zeta Um Ficticia", OUTRA)
    c2 = corretor(owner_engine, tenant, "Zeta Dois Ficticia", gerar_cnpj("777888990001"))
    corretor(owner_engine, tenant, "Zeta Estrela Corretora Ltda", gerar_cnpj("888999000001"))
    for idx, cid in enumerate((c1, c2), start=11):
        sql(
            owner_engine,
            "INSERT INTO aliases_seguradora (tenant_id, seguradora, codigo, nome_na_seguradora,"
            " corretor_id, confianca, status_revisao) VALUES (:t, 'mapfre', :cod,"
            " 'ZETA ESTRELA CORRETORA', :c, 100, 'aprovado')",
            t=tenant,
            cod=str(idx),
            c=cid,
        )

    c = ler(owner_engine, tenant, [_mapfre("ZETA ESTRELA CORRETORA")], "mapfre")
    assert c["auto"] == 0 and c["match_nome"] == 1 and c["novos"] == 0
    assert sql(owner_engine, "SELECT count(*) FROM vinculos_seguradora")[0][0] == 0


def test_mapfre_alias_nome_gerado_nao_vale_como_prova(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    ligada = corretor(owner_engine, tenant, "Alfa Ficticia Ltda", NOVA)
    sql(
        owner_engine,
        "INSERT INTO aliases_seguradora (tenant_id, seguradora, codigo, nome_na_seguradora,"
        " corretor_id, confianca, status_revisao) VALUES (:t, 'mapfre', 'nome-000000000000',"
        " 'BETA ESTRELA CORRETORA', :c, 100, 'aprovado')",
        t=tenant,
        c=ligada,
    )
    c = ler(owner_engine, tenant, [_mapfre("BETA ESTRELA CORRETORA")], "mapfre")
    assert c["auto"] == 0 and c["novos"] == 0 and c["revisao"] == 1
    assert sql(owner_engine, "SELECT count(*) FROM vinculos_seguradora")[0][0] == 0


def test_mapfre_alias_de_outra_seguradora_nao_vale(owner_engine: Engine, tenant: uuid.UUID) -> None:
    ligada = corretor(owner_engine, tenant, "Alfa Ficticia Ltda", NOVA)
    sql(
        owner_engine,
        "INSERT INTO aliases_seguradora (tenant_id, seguradora, codigo, nome_na_seguradora,"
        " corretor_id, confianca, status_revisao) VALUES (:t, 'ezze', '123',"
        " 'BETA ESTRELA CORRETORA', :c, 100, 'aprovado')",
        t=tenant,
        c=ligada,
    )
    c = ler(owner_engine, tenant, [_mapfre("BETA ESTRELA CORRETORA")], "mapfre")
    assert c["auto"] == 0 and c["novos"] == 0 and c["revisao"] == 1
    assert sql(owner_engine, "SELECT count(*) FROM vinculos_seguradora")[0][0] == 0
