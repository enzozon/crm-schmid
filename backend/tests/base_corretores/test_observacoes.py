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


def test_data_futura_volta_um_ano() -> None:
    assert quebrar_observacoes("20/12 - X", None, CARGA)[0].em == date(2025, 12, 20)


def test_usa_ano_da_ultima_visita() -> None:
    assert quebrar_observacoes("05/03 - X", date(2025, 6, 1), CARGA)[0].em == date(2025, 3, 5)


def test_ordem_decrescente_volta_um_ano() -> None:
    r = quebrar_observacoes("20/03 - A / 10/01 - B / 20/12 - C", None, CARGA)
    assert [t.em for t in r] == [date(2026, 3, 20), date(2026, 1, 10), date(2025, 12, 20)]
