from datetime import date

from app.base_corretores.observacoes import TrechoInteracao, quebrar_observacoes

CARGA = date(2026, 12, 1)


def test_duas_datas_sem_ano() -> None:
    r = quebrar_observacoes("01/07 - A / 27/10 - B", None, CARGA)
    assert [(t.em, t.texto, t.ano_inferido) for t in r] == [
        (date(2026, 7, 1), "01/07 - A", True),
        (date(2026, 10, 27), "27/10 - B", True),
    ]


def test_data_com_ano() -> None:
    assert quebrar_observacoes("16/01/26: X", None, CARGA)[0].em == date(2026, 1, 16)


def test_sem_data() -> None:
    assert quebrar_observacoes("RENAN >> Numero incorreto", None, CARGA) == [
        TrechoInteracao(CARGA, "RENAN >> Numero incorreto", False)
    ]


def test_data_impossivel_vira_texto() -> None:
    assert len(quebrar_observacoes("31/02 - X", None, CARGA)) == 1


def test_longo_divide() -> None:
    assert all(len(t.texto) <= 2000 for t in quebrar_observacoes("x" * 4500, None, CARGA))


def test_texto_preservado() -> None:
    s = "01/07 - A / 27/10 - B"
    assert " / ".join(t.texto for t in quebrar_observacoes(s, None, CARGA)) == s


def test_vazio() -> None:
    assert quebrar_observacoes(None, None, CARGA) == []
    assert quebrar_observacoes("  ", None, CARGA) == []


def _datas(texto: str, ultima: date | None = None) -> list[tuple[date, bool]]:
    return [(t.em, t.ano_inferido) for t in quebrar_observacoes(texto, ultima, CARGA)]


def test_dezembro_depois_janeiro() -> None:
    assert _datas("15/12 - A / 10/01 - B") == [
        (date(2025, 12, 15), True),
        (date(2026, 1, 10), True),
    ]


def test_ascendente_anos_em_ordem() -> None:
    r = _datas("01/07 - A / 27/10 - B / 15/12 - C")
    assert [d for d, _ in r] == [date(2025, 7, 1), date(2025, 10, 27), date(2025, 12, 15)]


def test_voltas_de_ano_encadeadas() -> None:
    r = _datas("20/03 - A / 10/01 - B / 20/12 - C")
    assert [d for d, _ in r] == [date(2024, 3, 20), date(2025, 1, 10), date(2025, 12, 20)]


def test_ultima_visita_e_teto() -> None:
    assert _datas("20/12 - X", date(2025, 6, 1)) == [(date(2024, 12, 20), True)]


def test_ano_explicito_ancora() -> None:
    assert _datas("10/05 - A / 16/01/26: B") == [
        (date(2025, 5, 10), True),
        (date(2026, 1, 16), False),
    ]
