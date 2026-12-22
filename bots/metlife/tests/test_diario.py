from concurrent.futures import ProcessPoolExecutor
from uuid import UUID

import pytest

from metlife_bot.diario import Diario, OperacaoBloqueada


def reservar_no_processo(path):
    try:
        return Diario(path).reservar(UUID(int=1), UUID(int=2), "cadastro", "v1", "a" * 64).id
    except OperacaoBloqueada:
        return None


def test_apenas_um_processo_reserva(tmp_path):
    path = str(tmp_path / "diario.sqlite")
    Diario(path)
    with ProcessPoolExecutor(2) as executor:
        ids = list(executor.map(reservar_no_processo, [path, path]))
    assert len([i for i in ids if i]) == 1


def test_intencao_expirada_nao_reenvia_em_nova_versao(tmp_path):
    d = Diario(tmp_path / "diario.sqlite")
    op = d.reservar(UUID(int=1), UUID(int=2), "cadastro", "v1", "a" * 64, agora=10, lease=1)
    d.registrar_intencao(op.id, agora=10)
    with pytest.raises(OperacaoBloqueada):
        d.reservar(UUID(int=1), UUID(int=2), "cadastro", "v2", "b" * 64, agora=12)
    assert d.consultar(UUID(int=1), UUID(int=2)).situacao == "indeterminado"


def test_reserva_expirada_sem_intencao_pode_retornar(tmp_path):
    d = Diario(tmp_path / "diario.sqlite")
    op = d.reservar(UUID(int=1), UUID(int=2), "cadastro", "v1", "a" * 64, agora=10, lease=1)
    nova = d.reservar(UUID(int=1), UUID(int=2), "cadastro", "v2", "b" * 64, agora=12)
    assert op.id != nova.id
    with pytest.raises(OperacaoBloqueada):
        d.registrar_intencao(op.id, agora=12)


def test_protocolo_confirmado_bloqueia_qualquer_versao(tmp_path):
    d = Diario(tmp_path / "diario.sqlite")
    op = d.reservar(UUID(int=1), UUID(int=2), "cadastro", "v1", "a" * 64)
    d.registrar_intencao(op.id)
    d.confirmar(op.id, "2026.12.16000001")
    assert d.consultar(UUID(int=1), UUID(int=2)).protocolo == "2026.12.16000001"
    with pytest.raises(OperacaoBloqueada):
        d.reservar(UUID(int=1), UUID(int=2), "cadastro", "v2", "b" * 64)
