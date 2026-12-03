"""Estado do vínculo (Q28) e alerta SUSEP (Q31): tabelas puras."""

from datetime import UTC, datetime

import pytest

from app.base_corretores.estado import (
    estado_vinculo,
    mascarar_documento,
    regra_vinculo,
    susep_alerta,
)

# (status_planilha, status_verificado, tem_fonte, esperado)
ESTADOS = [
    ("sem_cadastro", "cadastrado", True, "confirmado"),
    ("nao_verificado", "filial", False, "confirmado"),
    ("nao_verificado", "produtor", True, "confirmado"),
    ("nao_verificado", "em_processo", True, "confirmado"),
    ("cadastrado", None, True, "nao_achado_portal"),
    ("filial", None, True, "nao_achado_portal"),
    ("cadastrado", None, False, "so_planilha"),
    ("produtor", None, False, "so_planilha"),
    ("outra_assessoria", None, True, "outra_assessoria"),
    ("outra_assessoria", None, False, "outra_assessoria"),
    ("nao_tem_interesse", None, False, "so_planilha"),
    ("nao_aprovado", None, False, "so_planilha"),
    ("nao_tem_interesse", None, True, "sem_cadastro"),
    ("sem_cadastro", None, False, "sem_cadastro"),
    ("sem_cadastro", None, True, "sem_cadastro"),
    ("nao_verificado", None, False, "sem_cadastro"),
    ("nao_verificado", None, True, "sem_cadastro"),
]


@pytest.mark.parametrize(("planilha", "verificado", "fonte", "esperado"), ESTADOS)
def test_estado_vinculo(planilha: str, verificado: str | None, fonte: bool, esperado: str) -> None:
    assert estado_vinculo(planilha, verificado, fonte) == esperado


AGORA = datetime(2026, 12, 1, tzinfo=UTC)


@pytest.mark.parametrize(
    ("situacao", "consultada", "esperado"),
    [
        ("ATIVO", AGORA, None),
        ("ativa", AGORA, None),
        ("SUSPENSO", AGORA, "suspensa"),
        (None, AGORA, "nao_encontrada"),
        (None, None, None),
        ("SUSPENSO", None, None),
    ],
)
def test_susep_alerta(
    situacao: str | None, consultada: datetime | None, esperado: str | None
) -> None:
    assert susep_alerta(situacao, consultada) == esperado


REGRAS = {
    "confirmado": "Q28.1 confirmado pela fonte",
    "nao_achado_portal": "Q28.2 planilha diz cadastrado, fonte não tem",
    "outra_assessoria": "Q28.3 outra assessoria (planilha)",
    "so_planilha": "Q28.4 seguradora sem fonte: vale a planilha",
    "sem_cadastro": "Q28.5 sem cadastro",
}


@pytest.mark.parametrize(("planilha", "verificado", "fonte", "esperado"), ESTADOS)
def test_regra_vinculo(planilha: str, verificado: str | None, fonte: bool, esperado: str) -> None:
    assert regra_vinculo(planilha, verificado, fonte) == (esperado, REGRAS[esperado])


# Q37: a fonte disse explicitamente que não há cadastro (nao_verificado = sem status)
FONTE_NEGATIVA = [
    ("cadastrado", "sem_cadastro", True, "sem_cadastro", "Q28.1b fonte diz sem cadastro"),
    ("em_processo", "sem_cadastro", True, "sem_cadastro", "Q28.1b fonte diz sem cadastro"),
    ("cadastrado", "nao_aprovado", False, "sem_cadastro", "Q28.1b fonte diz sem cadastro"),
    ("filial", "nao_tem_interesse", True, "sem_cadastro", "Q28.1b fonte diz sem cadastro"),
    ("cadastrado", "outra_assessoria", True, "outra_assessoria", "Q28.3 outra assessoria (fonte)"),
    ("cadastrado", "nao_verificado", True, "nao_achado_portal", REGRAS["nao_achado_portal"]),
]


@pytest.mark.parametrize(("planilha", "verificado", "fonte", "estado", "regra"), FONTE_NEGATIVA)
def test_fonte_negativa_q37(
    planilha: str, verificado: str, fonte: bool, estado: str, regra: str
) -> None:
    assert regra_vinculo(planilha, verificado, fonte) == (estado, regra)


@pytest.mark.parametrize(
    ("doc", "esperado"),
    [
        ("12345678000190", "12345678000190"),
        ("12.345.678/0001-90", "12345678000190"),
        ("12345678901", "***.456.789-**"),
        ("123.456.789-01", "***.456.789-**"),
        ("123", "***"),
        (None, None),
    ],
)
def test_mascarar_documento(doc: str | None, esperado: str | None) -> None:
    assert mascarar_documento(doc) == esperado
