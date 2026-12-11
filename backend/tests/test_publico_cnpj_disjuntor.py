"""Disjuntor da SUSEP na busca de CNPJ (só mocks; nada sai para a rede)."""

import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from app.base_corretores import susep
from app.publico import cnpj as c

CNPJ = "11222333000181"  # fictício
RESPOSTA = {
    "retorno": {
        "totalRegistros": 1,
        "registros": [
            {"corretorId": "123456", "cpfCnpj": CNPJ, "nome": "FICTICIO", "situacao": "ATIVO"}
        ],
    }
}


@pytest.fixture(autouse=True)
def isolado(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    monkeypatch.setattr(c, "CACHE_SUSEP", tmp_path)
    monkeypatch.setattr(c, "_receita", lambda _c, _l: ("ok", {"razao_social": "F"}))
    c._cache.clear()
    c._susep_falhas, c._susep_aberto_ate = 0, 0.0
    yield
    c._cache.clear()
    c._susep_falhas, c._susep_aberto_ate = 0, 0.0


def test_abre_pula_e_fecha(monkeypatch: pytest.MonkeyPatch) -> None:
    chamadas: list[int] = []
    resposta: list[object] = [None]

    def buscar(*_a: object) -> object:
        chamadas.append(1)
        return resposta[0]

    monkeypatch.setattr(susep, "_buscar", buscar)
    for _ in range(c.FALHAS_PARA_ABRIR):
        saida = c.consultar(CNPJ)
        assert saida is not None and saida.susep == "falha"
    assert len(chamadas) == c.FALHAS_PARA_ABRIR
    assert c._susep_aberta()

    # aberto: pula a SUSEP, segue 200 com a Receita e cacheia pouco tempo
    saida = c.consultar(CNPJ)
    assert saida is not None
    assert (saida.receita, saida.razao_social, saida.susep) == ("ok", "F", "indisponivel")
    assert len(chamadas) == c.FALHAS_PARA_ABRIR
    validade, _ = c._cache[CNPJ]
    assert validade <= time.monotonic() + c.TTL_SEM_SUSEP

    # pausa vencida (meio-aberto): uma falha reabre na hora
    c._susep_aberto_ate = time.monotonic() - 1
    c._cache.clear()
    assert not c._susep_aberta()
    saida = c.consultar(CNPJ)
    assert saida is not None and saida.susep == "falha"
    assert len(chamadas) == c.FALHAS_PARA_ABRIR + 1 and c._susep_aberta()

    # pausa vencida e a SUSEP voltou: sucesso fecha
    c._susep_aberto_ate = time.monotonic() - 1
    c._cache.clear()
    resposta[0] = RESPOSTA
    saida = c.consultar(CNPJ)
    assert saida is not None and (saida.susep, saida.susep_codigo) == ("ok", "123456")
    assert c._susep_falhas == 0 and not c._susep_aberta()
