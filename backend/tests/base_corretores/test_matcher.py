from uuid import UUID, uuid4

from app.base_corretores.matcher import CorretorBase, RegistroFonte, casar

ID1, ID2 = uuid4(), uuid4()
C1 = "11222333000181"


def reg(
    codigo: str = "1",
    nome: str = "ZZZ QQQ",
    cnpj: str | None = None,
    truncado_em: int | None = None,
) -> RegistroFonte:
    return RegistroFonte(codigo, nome, cnpj, None, truncado_em)


def cb(i: UUID, nome: str, doc: str = "00000000000000") -> CorretorBase:
    return CorretorBase(i, doc, nome)


BASE = [cb(ID1, "ALFA CORRETORA DE SEGUROS LTDA", C1)]
LONGO = "ABREU ADMINISTRADORA E CORRETORA DE SEGUROS LTDA"


def test_cnpj_auto() -> None:
    r = casar([reg(cnpj=C1)], BASE, {})[0]
    assert (r.metodo, r.corretor_id, r.status) == ("cnpj", ID1, "auto")


def test_alias_auto() -> None:
    assert casar([reg(codigo="116549")], BASE, {"116549": ID1})[0].status == "auto"
    inferido = RegistroFonte("116549", "OUTRA", "11444777000161", None, None, origem_cnpj="unica")
    assert casar([inferido], BASE, {"116549": ID1})[0].status == "auto"
    divergente = reg(codigo="116549", cnpj="11444777000161")
    r = casar([divergente], BASE, {"116549": ID1})[0]
    assert (r.metodo, r.status, r.corretor_id) == ("alias", "pendente", None)


def test_nome_nunca_auto() -> None:
    r = casar([reg(nome="ABREU ADMINISTRADORA E CORRETO", truncado_em=30)], [cb(ID1, LONGO)], {})[0]
    assert (r.metodo, r.status, r.pre_aprovar, r.corretor_id) == ("nome", "pendente", True, None)


def test_dois_candidatos_nao_pre_aprova() -> None:
    base = [cb(ID1, LONGO), cb(ID2, "ABREU ADMINISTRADORA E CORRETORA EIRELI")]
    r = casar([reg(nome="ABREU ADMINISTRADORA E CORRETO", truncado_em=30)], base, {})[0]
    assert (r.pre_aprovar, len(r.candidatos)) == (False, 2)


def test_abaixo_de_75() -> None:
    assert casar([reg(nome="ZZZ QQQ")], BASE, {})[0].status == "nao_encontrada"


def test_top3() -> None:
    base = [cb(uuid4(), f"ALFA CORRETORA DE SEGUROS {x} LTDA") for x in "ABCDE"]
    r = casar([reg(nome="ALFA CORRETORA DE SEGUROS B LTDA")], base, {})[0]
    scores = [c.score for c in r.candidatos]
    assert len(scores) == 3 and scores == sorted(scores, reverse=True)


def test_prefixo_respeita_limite_de_palavra() -> None:
    base = [cb(ID1, "ABREU ADMINISTRADORA EXPRESS LTDA")]
    r = casar([reg(nome="ABREU ADMINISTRADORA E", truncado_em=30)], base, {})[0]
    assert all(c.score < 100 for c in r.candidatos)


def test_pre_aprova_unico_forte_com_fraco() -> None:
    base = [cb(ID1, LONGO), cb(ID2, "ABREU ADMINISTRADORA DE BENS LTDA")]
    r = casar([reg(nome="ABREU ADMINISTRADORA E CORRETO", truncado_em=30)], base, {})[0]
    assert (len(r.candidatos), r.pre_aprovar) == (2, True)


def test_pre_aprova_score_entre_92_e_99() -> None:
    base = [cb(ID1, "ALFA CORRETORA DE SEGUROS LTDA")]
    r = casar([reg(nome="ALFA CORRETORA DE SEGUROS LTDS")], base, {})[0]
    assert 92 <= r.candidatos[0].score < 100 and r.pre_aprovar


def test_dois_fortes_nao_pre_aprova() -> None:
    base = [cb(ID1, "ALFA CORRETORA DE SEGUROS LTDA"), cb(ID2, "ALFA CORRETORA DE SEGUROS LTDB")]
    r = casar([reg(nome="ALFA CORRETORA DE SEGUROS LTDC")], base, {})[0]
    assert sum(c.score >= 92 for c in r.candidatos) == 2 and not r.pre_aprovar
