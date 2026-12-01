from datetime import date

from app.base_corretores.dias_uteis import feriados, proxima_visita


def test_proxima_visita_pula_fim_de_semana_e_feriado() -> None:
    assert proxima_visita(date(2026, 12, 23), 2) == date(2026, 12, 28)  # 25/12 feriado


def test_proxima_visita_sem_dados() -> None:
    assert proxima_visita(None, 5) is None
    assert proxima_visita(date(2026, 1, 5), None) is None
    assert proxima_visita(date(2026, 1, 5), 0) is None


def test_feriados_moveis_2026() -> None:
    f = feriados(2026)
    assert {date(2026, 2, 16), date(2026, 2, 17), date(2026, 4, 3), date(2026, 6, 4)} <= f
    assert date(2026, 5, 23) in f
