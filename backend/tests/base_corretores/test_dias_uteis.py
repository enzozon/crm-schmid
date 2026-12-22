from datetime import date

from app.base_corretores.dias_uteis import feriados, feriados_nacionais, proxima_visita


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


def test_feriados_de_vitoria() -> None:
    assert {date(2026, 4, 13), date(2026, 9, 8)} <= feriados(2026)  # Penha e aniversário
    assert date(2027, 4, 5) in feriados(2027)  # Páscoa 2027: 28/03


def test_ponto_facultativo_e_dia_util() -> None:
    assert date(2026, 2, 18) not in feriados(2026)  # Quarta de Cinzas
    assert date(2026, 10, 28) not in feriados(2026)
    assert date(2026, 12, 24) not in feriados(2026)


def test_feriados_nacionais_sem_os_locais() -> None:
    f = feriados_nacionais(2026)
    assert {date(2026, 2, 17), date(2026, 4, 3), date(2026, 6, 4), date(2026, 12, 25)} <= f
    # Penha, aniversário de Vitória e 23/05 (ES)
    assert feriados(2026) - f == {date(2026, 4, 13), date(2026, 9, 8), date(2026, 5, 23)}
