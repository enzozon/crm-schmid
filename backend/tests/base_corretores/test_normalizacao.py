from random import Random

from app.base_corretores.normalizacao import (
    Documento,
    normalizar_documento,
    normalizar_nome,
    separar_grupo,
)
from tests.test_carteira_db import gerar_cnpj, gerar_cpf

CNPJ_ZERO = gerar_cnpj("001234560001")
CPF_VALIDO = gerar_cpf("123456789")


def _achar_ambiguo() -> str:
    # 11 dígitos válidos como CPF e, com zfill(14), também como CNPJ.
    rng = Random(0)
    while True:
        cpf = gerar_cpf(f"{rng.randrange(10**9):09d}")
        if gerar_cnpj(cpf.zfill(14)[:12]) == cpf.zfill(14):
            return cpf


AMBIGUO = _achar_ambiguo()


def test_float_com_zeros_perdidos() -> None:
    assert normalizar_documento(float(int(CNPJ_ZERO))) == Documento("pj", CNPJ_ZERO, None)


def test_cnpj_formatado() -> None:
    c = CNPJ_ZERO
    texto = f"{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}"
    assert normalizar_documento(texto) == Documento("pj", c, None)


def test_cpf_valido_11_digitos() -> None:
    assert normalizar_documento(CPF_VALIDO) == Documento("pf", CPF_VALIDO, None)


def test_valido_nos_dois() -> None:
    assert normalizar_documento(AMBIGUO) == Documento(None, None, "ambiguo")


def test_vazio() -> None:
    assert normalizar_documento(None).motivo == "sem_documento"
    assert normalizar_documento("  ").motivo == "sem_documento"
    assert normalizar_documento(float("nan")).motivo == "sem_documento"


def test_invalido() -> None:
    assert normalizar_documento("11111111111111").motivo == "invalido"
    assert normalizar_documento("123456789012345").motivo == "invalido"


def test_abreviacoes() -> None:
    assert (
        normalizar_nome("MR2 COR SEGUROS CONS PREV LTD")
        == "MR2 CORRETORA SEGUROS CONSULTORIA PREV LTDA"
    )


def test_admr_e_e_comercial() -> None:
    assert (
        normalizar_nome("Arte-Forte Corretora & Admr de")
        == "ARTE FORTE CORRETORA E ADMINISTRADORA DE"
    )


def test_acentos() -> None:
    assert normalizar_nome("  Seguros  Ação, São José ") == "SEGUROS ACAO SAO JOSE"


def test_grupo() -> None:
    assert separar_grupo("XPTO CORRETORA LTDA (GRUPO A12) \n") == ("XPTO CORRETORA LTDA", "A12")


def test_sem_grupo() -> None:
    assert separar_grupo("XPTO LTDA \n") == ("XPTO LTDA", None)


def test_cpf_com_zero_a_esquerda_perdido() -> None:
    cpf = gerar_cpf("012345678")
    assert normalizar_documento(float(int(cpf))) == Documento("pf", cpf, None)


def test_ambiguo_com_10_digitos() -> None:
    rng = Random(0)
    for _ in range(2_000_000):
        s = str(rng.randrange(10**9, 10**10))
        if gerar_cpf(s.zfill(11)[:9]) == s.zfill(11) and gerar_cnpj(s.zfill(14)[:12]) == s.zfill(
            14
        ):
            assert normalizar_documento(s) == Documento(None, None, "ambiguo")
            return
    raise AssertionError("sem exemplo")


def test_nao_finito_e_bool_invalidos() -> None:
    for v in (float("inf"), float("-inf"), True, False):
        assert normalizar_documento(v) == Documento(None, None, "invalido")
