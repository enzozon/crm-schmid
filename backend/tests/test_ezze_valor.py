"""Classificação de ramo e cálculo de prêmio líquido da Ezze (spec 060)."""

from decimal import Decimal

import pytest

from app.ezze.valor import ClassificacaoRamo, classificar_ramo, liquido_endosso


@pytest.mark.parametrize(
    ("ramo", "esperado"),
    [
        # transporte
        ("RCTR-C", "transporte"),
        ("R.C.T.R.-C", "transporte"),
        ("R.C.T.R. - C", "transporte"),
        ("RC-DC", "transporte"),
        ("R.C. Trans. Desvio de Carga - RC-DC", "transporte"),
        ("RCF-DC", "transporte"),
        ("RCTA-C", "transporte"),
        ("RCTF-C", "transporte"),
        ("RCA-C", "transporte"),
        ("RCTR-VI", "transporte"),
        ("Transporte Nacional", "transporte"),
        ("Transporte Internacional", "transporte"),
        ("Transportes", "transporte"),
        ("transporte de cargas", "transporte"),
        # a_parte (pessoas e habitacional)
        ("Vida", "a_parte"),
        ("VIDA EM GRUPO", "a_parte"),
        ("Vida Individual", "a_parte"),
        ("Acidentes Pessoais", "a_parte"),
        ("Acidente Pessoal Coletivo", "a_parte"),
        ("Prestamista", "a_parte"),
        ("Seguro Prestamista", "a_parte"),
        ("Habitacional", "a_parte"),
        ("Compreensivo Habitacional", "a_parte"),
        ("Seguro de Pessoas", "a_parte"),
        # sem_iof (rural e garantia)
        ("Rural", "sem_iof"),
        ("Seguro Rural", "sem_iof"),
        ("Garantia", "sem_iof"),
        ("Seguro Garantia", "sem_iof"),
        ("GARANTIA SETOR PÚBLICO", "sem_iof"),
        ("Garantía Judicial", "sem_iof"),
        # com_iof (demais, desconhecido e falsos positivos por pedaço de palavra)
        ("ATIVIDADES", "com_iof"),
        ("Responsabilidade Civil Atividades Gerais", "com_iof"),
        ("Dívida Ativa", "com_iof"),
        ("Transmissão de Energia", "com_iof"),
        ("Responsabilidade Civil Geral", "com_iof"),
        ("RC Profissional", "com_iof"),
        ("Patrimonial", "com_iof"),
        ("Compreensivo Empresarial", "com_iof"),
        ("Fiança Locatícia", "com_iof"),
        ("Ramo Desconhecido", "com_iof"),
        ("", "com_iof"),
    ],
)
def test_classificar_ramo(ramo: str, esperado: ClassificacaoRamo) -> None:
    assert classificar_ramo(ramo) == esperado


def test_liquido_endosso_com_e_sem_iof_e_arredondamento() -> None:
    # 10738 / 1.0738 == 10000 exato
    assert liquido_endosso(10738, "com_iof") == 10000
    assert liquido_endosso(-10738, "com_iof") == -10000
    assert liquido_endosso(0, "com_iof") == 0

    # meio para longe do zero, também no negativo (50 / 1.0738 = 46.5636...)
    assert liquido_endosso(50, "com_iof") == 47
    assert liquido_endosso(-50, "com_iof") == -47

    # arredondar por endosso vs somar antes dá outro centavo:
    # 1000 / 1.0738 = 931.272... -> 931; 2 * 931 = 1862 != round(2000 / 1.0738) = 1863
    soma_por_endosso = liquido_endosso(1000, "com_iof") + liquido_endosso(1000, "com_iof")
    soma_antes = int((Decimal(2000) / Decimal("1.0738")).quantize(Decimal(1)))
    assert soma_por_endosso == 1862
    assert soma_antes == 1863

    # rural e garantia ficam iguais ao valor
    assert liquido_endosso(10738, "sem_iof") == 10738
    assert liquido_endosso(-5000, "sem_iof") == -5000

    # transporte e à parte não calculam líquido
    assert liquido_endosso(10738, "transporte") == 0
    assert liquido_endosso(10738, "a_parte") == 0
