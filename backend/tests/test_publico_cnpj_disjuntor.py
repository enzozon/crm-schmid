"""Disjuntor da SUSEP na busca de CNPJ (só mocks; nada sai para a rede)."""

import json
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from app.base_corretores import susep
from app.publico import cnpj as c

# a real: o conftest troca c.situacao_susep por uma falsa em todos os testes
SITUACAO_REAL = c.situacao_susep
CNPJ = "11222333000181"  # fictício
UUID_FICTICIO = "00000000-0000-4000-8000-000000000001"  # corretorId: interno, não é o número
RESPOSTA = {
    "retorno": {
        "totalRegistros": 1,
        "registros": [
            {
                "corretorId": UUID_FICTICIO,
                "cpfCnpj": CNPJ,
                "protocolo": "900000001",
                "nome": "FICTICIO",
                "situacao": "ATIVO",
            }
        ],
    }
}


@pytest.fixture(autouse=True)
def isolado(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    monkeypatch.setattr(c, "CACHE_SUSEP", tmp_path)
    monkeypatch.setattr(c, "_receita", lambda _c, _l: ("ok", {"razao_social": "F"}))
    c._cache.clear()
    c._susep_falhas, c._susep_aberto_ate, c._susep_sonda = 0, 0.0, False
    yield
    c._cache.clear()
    c._susep_falhas, c._susep_aberto_ate, c._susep_sonda = 0, 0.0, False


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
    assert (saida.receita, saida.razao_social, saida.susep) == ("ok", "F", "falha")
    assert len(chamadas) == c.FALHAS_PARA_ABRIR
    validade, _, sem_susep = c._cache[CNPJ]
    assert sem_susep
    assert validade <= time.monotonic() + c.TTL_SEM_SUSEP

    # pausa vencida (meio-aberto): uma falha reabre na hora
    c._susep_aberto_ate = time.monotonic() - 1
    assert not c._susep_aberta()
    saida = c.consultar(CNPJ)
    assert saida is not None and saida.susep == "falha"
    assert len(chamadas) == c.FALHAS_PARA_ABRIR + 1 and c._susep_aberta()

    # pausa vencida e a SUSEP voltou: sucesso fecha
    c._susep_aberto_ate = time.monotonic() - 1
    resposta[0] = RESPOSTA
    saida = c.consultar(CNPJ)
    assert saida is not None and (saida.susep, saida.susep_codigo) == ("ok", "900000001")
    assert c._susep_falhas == 0 and not c._susep_aberta()


def test_meio_aberto_so_uma_sonda(monkeypatch: pytest.MonkeyPatch) -> None:
    c._susep_falhas, c._susep_aberto_ate = c.FALHAS_PARA_ABRIR, time.monotonic() - 1
    chamadas: list[int] = []
    entrou, soltar = threading.Event(), threading.Event()

    def buscar(*_a: object) -> object:
        chamadas.append(1)
        entrou.set()
        soltar.wait(5)
        return RESPOSTA

    monkeypatch.setattr(susep, "_buscar", buscar)
    saidas: list[c.CnpjSaida | None] = []
    t1 = threading.Thread(target=lambda: saidas.append(c.consultar(CNPJ)))
    t1.start()
    assert entrou.wait(5)
    t2 = threading.Thread(target=lambda: saidas.append(c.consultar(CNPJ)))
    t2.start()
    t2.join(5)  # a segunda não espera a sonda: sai como falha sem consultar
    soltar.set()
    t1.join(5)
    assert len(chamadas) == 1
    assert sorted(s.susep for s in saidas if s) == ["falha", "ok"]
    assert c._susep_falhas == 0 and not c._susep_sonda


def test_excecao_na_susep_conta_falha_e_sobe(monkeypatch: pytest.MonkeyPatch) -> None:
    def explode(*_a: object) -> object:
        raise RuntimeError("x")

    monkeypatch.setattr(susep, "_buscar", explode)
    with pytest.raises(RuntimeError):
        c._susep(CNPJ, time.monotonic() + 5)
    assert c._susep_falhas == 1


def test_receita_com_falha_nao_grava_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(c, "_receita", lambda _c, _l: ("falha", None))
    monkeypatch.setattr(susep, "_buscar", lambda *_a: RESPOSTA)
    saida = c.consultar(CNPJ)
    assert saida is not None and (saida.receita, saida.susep) == ("falha", "ok")
    assert CNPJ not in c._cache


def test_envio_usa_cache_e_disjuntor(monkeypatch: pytest.MonkeyPatch) -> None:
    chamadas: list[int] = []
    resposta: list[object] = [None]

    def buscar(*_a: object) -> object:
        chamadas.append(1)
        if isinstance(resposta[0], Exception):
            raise resposta[0]
        return resposta[0]

    monkeypatch.setattr(susep, "_buscar", buscar)
    # falha (e exceção inesperada) = indisponível; conta para o disjuntor
    assert SITUACAO_REAL(CNPJ) == "indisponivel"
    resposta[0] = RuntimeError(CNPJ)
    assert SITUACAO_REAL(CNPJ) == "indisponivel"
    resposta[0] = None
    assert SITUACAO_REAL(CNPJ) == "indisponivel"
    assert c._susep_aberta() and len(chamadas) == c.FALHAS_PARA_ABRIR
    assert SITUACAO_REAL(CNPJ) == "indisponivel"  # aberto: nem consulta
    assert len(chamadas) == c.FALHAS_PARA_ABRIR

    # o que a busca do CNPJ gravou no cache serve ao envio, sem nova consulta
    c._susep_falhas = 0
    resposta[0] = RESPOSTA
    saida = c.consultar(CNPJ)
    assert saida is not None and saida.susep_situacao == "ATIVO"
    antes = len(chamadas)
    resposta[0] = RuntimeError("não devia consultar")
    assert SITUACAO_REAL(CNPJ) == ("900000001", "ATIVO")
    assert len(chamadas) == antes

    # ausente também fica no cache
    c._gravar_cache(CNPJ, None)
    assert SITUACAO_REAL(CNPJ) is None


def test_cache_em_disco_vence(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    assert c.CACHE_SUSEP == tmp_path  # nada em ~/.cache
    agora = [1_000_000.0]
    monkeypatch.setattr(time, "time", lambda: agora[0])
    c._gravar_cache(CNPJ, ("900000001", "ATIVO"))
    assert json.loads(c._arquivo_cache(CNPJ).read_text())["ts"] == agora[0]
    agora[0] += c.TTL_SUSEP
    assert c._ler_cache(CNPJ) == ("900000001", "ATIVO")
    agora[0] += 1
    assert c._ler_cache(CNPJ) == "falha"  # vencido: consulta de novo

    c._gravar_cache(CNPJ, None)
    agora[0] += c.TTL_SUSEP_AUSENTE
    assert c._ler_cache(CNPJ) is None
    agora[0] += 1
    assert c._ler_cache(CNPJ) == "falha"

    # formato antigo (UUID em "codigo"), mesmo dentro da validade: miss
    c._arquivo_cache(CNPJ).write_text(
        json.dumps({"codigo": UUID_FICTICIO, "situacao": "ATIVO", "ts": agora[0]})
    )
    assert c._ler_cache(CNPJ) == "falha"
    # número ausente na SUSEP também é resposta válida
    c._gravar_cache(CNPJ, (None, "ATIVO"))
    assert c._ler_cache(CNPJ) == (None, "ATIVO")
    # sem a chave "numero" (formato antigo): miss; "numero": null (sem protocolo): hit
    c._arquivo_cache(CNPJ).write_text(json.dumps({"situacao": "ATIVO", "ts": agora[0]}))
    assert c._ler_cache(CNPJ) == "falha"

    # formato antigo, sem ts: miss
    c._arquivo_cache(CNPJ).write_text(json.dumps({"codigo": "123456", "situacao": "ATIVO"}))
    assert c._ler_cache(CNPJ) == "falha"
    c._arquivo_cache(CNPJ).write_text(json.dumps({"ausente": True}))
    assert c._ler_cache(CNPJ) == "falha"
