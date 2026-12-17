from concurrent.futures import ProcessPoolExecutor

import pytest

from metlife_bot.diario import Diario, OperacaoBloqueada
from metlife_bot.diario_envios import DiarioEnvios
from metlife_bot.modelos import SnapshotMetlife


def reservar_processo(args):
    path, raw = args
    try:
        return (
            DiarioEnvios(Diario(path))
            .reservar(SnapshotMetlife.model_validate_json(raw), "a" * 64)
            .id
        )
    except OperacaoBloqueada:
        return None


def test_so_um_processo_pode_reservar_upload(pronto):
    s, _, _, _, _, diario = pronto
    envios = DiarioEnvios(diario)
    with ProcessPoolExecutor(2) as pool:
        ids = list(pool.map(reservar_processo, [(diario.path, s.model_dump_json())] * 2))
    assert len([i for i in ids if i]) == 1
    assert envios.consultar(s.tenant_id, s.par_id).situacao == "reservado"


def test_intencao_expirada_impede_outro_lote(pronto):
    s, m, _, _, _, diario = pronto
    envios = DiarioEnvios(diario)
    op = envios.reservar(s, "a" * 64, agora=10, lease=1)
    envios.registrar_intencao(op.id, s, m, agora=10)
    with pytest.raises(OperacaoBloqueada):
        envios.reservar(s, "b" * 64, agora=12)
    assert envios.consultar(s.tenant_id, s.par_id).situacao == "indeterminado"


def test_worker_atrasado_nao_muda_nova_reserva(pronto):
    s, m, _, _, _, diario = pronto
    envios = DiarioEnvios(diario)
    antigo = envios.reservar(s, "a" * 64, agora=10, lease=1)
    novo = envios.reservar(s, "b" * 64, agora=12)
    envios.falhar(antigo.id)
    with pytest.raises(OperacaoBloqueada):
        envios.registrar_intencao(antigo.id, s, m, agora=12)
    envios.registrar_intencao(novo.id, s, m, agora=12)
    assert envios.consultar(s.tenant_id, s.par_id).situacao == "intencao"
