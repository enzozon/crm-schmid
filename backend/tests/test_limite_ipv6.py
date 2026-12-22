"""S12: limites por IP agrupam IPv6 por /64 no login, no convite, no 2FA e no portal público."""

import uuid

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.auth import mfa, seguranca
from app.ip import grupo_ip
from app.publico.seguranca import Limite, exigir
from app.settings import get_settings
from tests.conftest import criar_usuario
from tests.test_auth_api import ambiente as ambiente

A, MESMA_FAIXA, OUTRA_FAIXA = "2001:db8:1:2::1", "2001:db8:1:2:ffff::9", "2001:db8:1:3::1"


@pytest.mark.parametrize(
    ("ip", "esperado"),
    [
        (A, "2001:db8:1:2::/64"),
        (MESMA_FAIXA, "2001:db8:1:2::/64"),
        (OUTRA_FAIXA, "2001:db8:1:3::/64"),
        ("fe80::1%eth0", "fe80::/64"),
        ("203.0.113.7", "203.0.113.7"),
        ("::ffff:203.0.113.7", "203.0.113.7"),
        ("testclient", "testclient"),
        ("*", "*"),
        ("", ""),
    ],
)
def test_grupo_ip(ip: str, esperado: str) -> None:
    assert grupo_ip(ip) == esperado


def test_portal_soma_a_faixa_64() -> None:
    limite = Limite(1, 60.0)
    exigir(limite, A)
    exigir(limite, OUTRA_FAIXA)
    with pytest.raises(HTTPException) as erro:
        exigir(limite, MESMA_FAIXA)
    assert erro.value.status_code == 429


@pytest.mark.parametrize("chave", [seguranca.chave_convite, mfa.chave_ip])
def test_convite_e_2fa_somam_a_faixa_64(chave: object) -> None:
    assert callable(chave)
    assert chave(A) == chave(MESMA_FAIXA) != chave(OUTRA_FAIXA)


def test_login_soma_a_faixa_64(
    cliente: TestClient,
    tenant: uuid.UUID,
    owner_engine: Engine,
    ambiente: pytest.MonkeyPatch,
) -> None:
    criar_usuario(owner_engine, tenant, "alvo@exemplo.test")
    ambiente.setenv("TRUSTED_PROXY", "testclient")
    get_settings.cache_clear()
    errado = {"email": "alvo@exemplo.test", "senha": "senha-errada-1234"}
    status = [
        cliente.post(
            "/auth/login", json=errado, headers={"X-Forwarded-For": f"2001:db8:1:2::{n}"}
        ).status_code
        for n in range(1, 7)
    ]
    assert status == [401] * 5 + [429]
    with owner_engine.connect() as conn:
        ips = conn.execute(text("SELECT DISTINCT ip FROM login_tentativas")).scalars().all()
    assert ips == ["2001:db8:1:2::/64"]
