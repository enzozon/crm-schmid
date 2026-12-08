"""Spec 017g, regra 10: os uploads entram num backup cifrado (age) próprio e voltam idênticos.

Diretórios temporários e documentos fictícios; chave age gerada aqui e descartada. Pula sem
age/mise (o CI não tem as ferramentas do deploy local).
"""

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

DEPLOY = Path(__file__).resolve().parents[2] / "deploy" / "local"


def _caminho_com_age() -> str | None:
    """PATH com o age fixado no mise.toml do deploy local (o shim fora dali não resolve)."""
    if not shutil.which("mise") or not shutil.which("tar"):
        return None
    r = subprocess.run(
        ["mise", "-C", str(DEPLOY), "bin-paths"], capture_output=True, text=True, check=False
    )
    caminho = ":".join(r.stdout.split()) + ":" + os.environ.get("PATH", "")
    ok = r.returncode == 0 and shutil.which("age-keygen", path=caminho) is not None
    return caminho if ok else None


PATH_AGE = _caminho_com_age()
pytestmark = pytest.mark.skipif(PATH_AGE is None, reason="sem age/mise/tar")


def _rodar(*args: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, env=env, capture_output=True, text=True, timeout=60, check=False)


def test_backup_dos_uploads_cifrado_e_restaurado_igual(tmp_path: Path) -> None:
    raiz = tmp_path / "raiz"
    originais: dict[str, bytes] = {}
    for tenant in (uuid.uuid4(), uuid.uuid4()):
        pasta = raiz / "uploads" / str(tenant)
        pasta.mkdir(parents=True, mode=0o700)
        quarentena = pasta / ".quarentena"
        quarentena.mkdir()
        (quarentena / "parcial").write_bytes(b"upload ficticio em andamento")
        for i in range(2):
            nome = f"{tenant}/{uuid.uuid4()}"
            originais[nome] = b"%PDF-1.4\n% documento ficticio " + os.urandom(64) + bytes([i])
            (raiz / "uploads" / nome).write_bytes(originais[nome])
    assert PATH_AGE is not None
    base = dict(os.environ, PATH=PATH_AGE)
    chave = tmp_path / "chave.key"
    assert _rodar("age-keygen", "-o", str(chave), env=base).returncode == 0
    publica = tmp_path / "chave.pub"
    publica.write_text(_rodar("age-keygen", "-y", str(chave), env=base).stdout, encoding="utf-8")
    env = dict(base, CRM_RAIZ=str(raiz), CRM_AGE_PUB=str(publica))
    destino = tmp_path / "backup" / "2026-12-08.uploads.tar.age"

    feito = _rodar(
        "bash",
        "-c",
        f'. "{DEPLOY}/comum.sh"; uploads_cifrados "$1"',
        "teste",
        str(destino),
        env=env,
    )
    assert feito.returncode == 0, feito.stderr
    cifrado = destino.read_bytes()
    assert cifrado.startswith(b"age-encryption.org/v1")
    assert all(conteudo not in cifrado for conteudo in originais.values())

    restaurado = tmp_path / "restaurado"
    volta = _rodar(
        str(DEPLOY / "restaurar.sh"),
        "--uploads",
        str(destino),
        str(chave),
        str(restaurado),
        env=env,
    )
    assert volta.returncode == 0, volta.stderr
    for nome, conteudo in originais.items():
        assert (restaurado / "uploads" / nome).read_bytes() == conteudo
    assert sum(1 for p in restaurado.rglob("*") if p.is_file()) == len(originais)
    # nunca por cima de um diretório existente
    de_novo = _rodar(
        str(DEPLOY / "restaurar.sh"),
        "--uploads",
        str(destino),
        str(chave),
        str(restaurado),
        env=env,
    )
    assert de_novo.returncode != 0
