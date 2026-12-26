"""Gravador da produção da Suhai (spec 061, parte 4): PostgreSQL com RLS, sem navegador.

Só dado fictício.
"""

import json
import os
from datetime import UTC, datetime
from typing import Any

import pytest

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from app.suhai_producao import gravar as gravador
from app.suhai_producao.gravar import Falha, PacoteCanario, PacoteColeta, PacoteFalha

A, B, C = "990001", "990002", "990003"
CNPJ, CPF, PF = "11222333000181", "52998224725", "pf-0123456789ab"
NOV, DEZ = "2026-11", "2026-12"
RESERVADOS = (A, B, C, CNPJ, CPF, PF, "pf-")
Total = tuple[str, str, str, int, int]  # mês, documento, código, quantidade, centavos


@pytest.fixture(autouse=True)
def relogio(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gravador, "_agora", lambda: datetime(2027, 1, 31, tzinfo=UTC))


def em(dia: int = 28, hora: int = 11) -> str:
    return datetime(2026, 12, dia, hora, 20, tzinfo=UTC).isoformat()


def pacote(*totais: Total, quando: str = "", **mudar: Any) -> dict[str, Any]:
    """Coleta em que a soma por Status fecha com a soma por Corretor."""
    meses = mudar.get("meses", [NOV, DEZ])
    return {
        "versao": 1,
        "tipo": "coleta",
        "coletada_em": quando or em(),
        "meses": meses,
        "falha": None,
        "totais": [
            {"mes": m, "documento": d, "codigo": c, "quantidade": q, "valor_centavos": v}
            for m, d, c, q, v in totais
        ],
        "status": [
            {
                "mes": m,
                "documento": d,
                "quantidade": sum(t[3] for t in totais if t[:2] == (m, d)),
                "valor_centavos": sum(t[4] for t in totais if t[:2] == (m, d)),
            }
            for m in meses
            for d in ("apolice", "endosso")
        ],
        "corretores": [{"codigo": A, "cnpj": CNPJ}, {"codigo": B, "pf": PF}, {"codigo": C}],
    } | mudar


def sem_corpo(**mudar: Any) -> dict[str, Any]:
    return {"versao": 1, "tipo": "coleta", "coletada_em": em(), "meses": [NOV, DEZ]} | mudar


def falhou(codigo: Any = "erro_portal", **mudar: Any) -> dict[str, Any]:
    return sem_corpo(falha=codigo, **mudar)


def canario(**mudar: Any) -> dict[str, Any]:
    return sem_corpo(
        **{"tipo": "canario", "meses": [NOV], "falha": None, "contagens": {"corretoras": 3}} | mudar
    )


BASE: tuple[Total, ...] = (
    (NOV, "apolice", A, 3, 30_001),
    (NOV, "apolice", B, 2, 20_002),
    (NOV, "endosso", A, -1, -5_000),
    (DEZ, "apolice", A, 1, 10_000),
)


def abrir(conteudo: Any) -> Any:
    return gravador._abrir(json.dumps(conteudo).encode())


# --- pacote ---


def test_os_tres_pacotes_sao_aceitos() -> None:
    assert isinstance(abrir(pacote(*BASE)).pacote, PacoteColeta)
    assert isinstance(abrir(canario()).pacote, PacoteCanario)
    assert isinstance(abrir(falhou()).pacote, PacoteFalha)


@pytest.mark.parametrize(
    "dados",
    [
        b"",
        b"\xff\xfe",
        b"[]",
        b'{"versao": 1',
        b"[" * 200_000,
        json.dumps(sem_corpo(coletada_em=None)).encode(),
        json.dumps(sem_corpo(coletada_em="2026-12-28T08:20:00")).encode(),  # sem fuso
        json.dumps(sem_corpo(coletada_em="0001-01-01T00:00:00+00:00")).encode(),
        json.dumps(sem_corpo(coletada_em="1970-01-01T00:00:00+00:00")).encode(),
        json.dumps(sem_corpo(coletada_em="2027-02-01T00:00:00+00:00")).encode(),  # futuro
        json.dumps(pacote(*BASE)).replace("{", '{"versao": 1, ', 1).encode(),  # chave repetida
    ],
)
def test_ilegivel_ou_sem_data_confiavel(dados: bytes) -> None:
    with pytest.raises(Falha, match="^pacote_ilegivel$"):
        gravador._abrir(dados)


def _linha(campo: str, indice: int = 0, **mudar: Any) -> dict[str, Any]:
    p = pacote(*BASE)
    p[campo][indice] |= mudar
    return p


INVALIDOS = {
    "versao": pacote(*BASE, versao=2),
    "tipo": pacote(*BASE, tipo="outro"),
    "tipo_lista": pacote(*BASE, tipo=[]),
    "campo_a_mais": pacote(*BASE, nome="Corretora Inventada"),
    "sem_corpo": sem_corpo(falha=None),
    "sem_falha": {k: v for k, v in pacote(*BASE).items() if k != "falha"},
    "falha_com_corpo": pacote(*BASE, falha="erro_portal"),
    "falha_que_nao_e_texto": falhou(7),
    "sem_meses": pacote(meses=[]),
    "mes_repetido": pacote(meses=[NOV, NOV]),
    "meses_com_buraco": pacote(meses=["2026-10", DEZ]),
    "mes_futuro": pacote(meses=[DEZ, "2027-01"]),
    "mes_ilegivel": pacote(meses=["2026-13"]),
    "codigo_repetido": pacote(*BASE, BASE[0]),
    "total_de_mes_nao_pedido": pacote(*BASE, ("2026-10", "apolice", A, 0, 0)),
    "codigo_com_letra": _linha("totais", codigo=PF),
    "cpf_no_campo_a_mais": _linha("totais", cpf=CPF),
    "documento": _linha("totais", documento="proposta"),
    "quantidade_texto": _linha("totais", quantidade="3"),
    "quantidade_grande": _linha("totais", quantidade=2**31),
    "valor_fracionado": _linha("totais", valor_centavos=30001.0),
    "valor_grande": _linha("totais", valor_centavos=2**63),
    "status_repetido": _linha("status", mes=DEZ),
    "status_faltando": pacote(*BASE, status=pacote(*BASE)["status"][:-1]),
    "cpf_no_cnpj": _linha("corretores", cnpj=CPF),
    "cnpj_invalido": _linha("corretores", cnpj="11222333000180"),
    "cpf_no_pf": _linha("corretores", 1, pf=CPF),
    "cnpj_e_pf": _linha("corretores", pf=PF),
    "corretor_repetido": _linha("corretores", 1, codigo=A),
    "canario_com_totais": canario(totais=[]),
    "canario_com_codigo": canario(contagens={A: 1}),
    "canario_com_cpf": canario(contagens={"corretoras": int(CPF)}),
}


@pytest.mark.parametrize("nome", INVALIDOS)
def test_campos_fechados(nome: str) -> None:
    recebido = abrir(INVALIDOS[nome])
    assert recebido.pacote is None
    assert recebido.tipo == ("canario" if nome.startswith("canario") else "coleta")


def test_erro_do_modelo_nao_repete_documento() -> None:
    for modelo, conteudo in (
        (PacoteColeta, _linha("corretores", cnpj=CPF)),
        (PacoteColeta, _linha("corretores", 1, pf=CPF)),
        (PacoteColeta, _linha("corretores", pf=PF)),
    ):
        with pytest.raises(ValueError) as erro:
            modelo.model_validate_json(json.dumps(conteudo))
        assert not any(r in str(erro.value) for r in RESERVADOS if r != "pf-")
