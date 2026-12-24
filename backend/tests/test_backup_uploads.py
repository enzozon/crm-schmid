"""Spec 017g, regra 10: os uploads entram num backup cifrado (age) próprio e voltam idênticos.

Diretórios temporários e documentos fictícios; chave age gerada aqui e descartada. Pula sem
age/mise (o CI não tem as ferramentas do deploy local).
"""

import hashlib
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


def _ambiente(tmp_path: Path, raiz: Path) -> tuple[dict[str, str], Path]:
    """Ambiente dos scripts com um par de chaves age descartável; devolve também a privada."""
    assert PATH_AGE is not None
    base = dict(os.environ, PATH=PATH_AGE)
    chave = tmp_path / "chave.key"
    assert _rodar("age-keygen", "-o", str(chave), env=base).returncode == 0
    publica = tmp_path / "chave.pub"
    publica.write_text(_rodar("age-keygen", "-y", str(chave), env=base).stdout, encoding="utf-8")
    return dict(base, CRM_RAIZ=str(raiz), CRM_AGE_PUB=str(publica)), chave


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
    env, chave = _ambiente(tmp_path, raiz)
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


def test_backup_das_provas_cifrado_conferido_e_restaurado_igual(tmp_path: Path) -> None:
    """Spec 053: o tar das provas da Justos volta igual, e prova alterada é recusada."""
    raiz = tmp_path / "raiz"
    pasta = raiz / "justos-prova" / str(uuid.uuid4())
    pasta.mkdir(parents=True, mode=0o700)
    conteudo = b'{"linhas":[],"mes":"2026-01"}'
    prova = pasta / f"{hashlib.sha256(conteudo).hexdigest()}.json"
    prova.write_bytes(conteudo)
    prova.chmod(0o600)
    (pasta / ".x.parcial").write_bytes(b"pela metade")
    env, chave = _ambiente(tmp_path, raiz)

    def guardar(nome: str) -> Path:
        destino = tmp_path / "backup" / nome
        cmd = f'. "{DEPLOY}/comum.sh"; provas_cifradas "$1"'
        feito = _rodar("bash", "-c", cmd, "teste", str(destino), env=env)
        assert feito.returncode == 0, feito.stderr
        return destino

    def restaurar(arquivo: Path, destino: Path) -> subprocess.CompletedProcess[str]:
        script = str(DEPLOY / "restaurar.sh")
        return _rodar(script, "--provas", str(arquivo), str(chave), str(destino), env=env)

    cifrado = guardar("2026-12-24.provas.tar.age")
    assert cifrado.read_bytes().startswith(b"age-encryption.org/v1")
    assert conteudo not in cifrado.read_bytes()
    volta = restaurar(cifrado, tmp_path / "restaurado")
    assert volta.returncode == 0 and "1 arquivos conferidos" in volta.stdout, volta.stderr
    [igual] = [p for p in (tmp_path / "restaurado").rglob("*") if p.is_file()]
    assert igual.relative_to(tmp_path / "restaurado") == prova.relative_to(raiz)
    assert igual.read_bytes() == conteudo
    assert igual.stat().st_mode & 0o777 == 0o600
    assert igual.parent.stat().st_mode & 0o777 == 0o700
    assert restaurar(cifrado, tmp_path / "restaurado").returncode != 0

    prova.write_bytes(b"alterada")
    recusa = restaurar(guardar("2026-12-25.provas.tar.age"), tmp_path / "alterado")
    assert recusa.returncode != 0 and "prova alterada" in recusa.stderr


FALSOS = {
    "mise": 'dirname "$0"',
    "pg_isready": "exit 0",
    "psql": "echo 1",
    "pg_dump": "echo dump ficticio",
    "wslpath": 'echo "$2"',
    # o "Google Drive" é uma pasta temporária
    "powershell.exe": 'cp "$ORIGEM" "$DESTINO/"',
    # só no tar das provas: a pasta mudou durante a leitura
    "tar": '/usr/bin/tar "$@" || exit\n'
    '[[ -z "${TAR_MUDOU:-}" || "$*" != *"-cf - justos-prova"* ]] || exit 1',
}


@pytest.mark.parametrize("caso", ["ok", "ilegivel", "mudou", "drive_fora"])
def test_backup_de_ponta_a_ponta(tmp_path: Path, caso: str) -> None:
    """Falha das provas não segura o dump: ele vai para o Google Drive e o erro sai no fim."""
    raiz, scripts, bins, drive = (tmp_path / n for n in ("raiz", "scripts", "bin", "drive"))
    pasta = raiz / "justos-prova" / str(uuid.uuid4())
    python = raiz / "current" / "backend" / ".venv" / "bin" / "python"
    for p in (pasta, raiz / "uploads", raiz / "backup", scripts, bins, python.parent):
        p.mkdir(parents=True)
    if caso != "drive_fora":
        drive.mkdir()
    conteudo = b'{"linhas":[]}'
    prova = pasta / f"{hashlib.sha256(conteudo).hexdigest()}.json"
    prova.write_bytes(conteudo)
    antigas = [raiz / "backup" / f"2020-01-0{d}.provas.tar.age" for d in range(1, 8)]
    for a in antigas:
        a.write_bytes(b"x")
    for nome, corpo in FALSOS.items():
        (bins / nome).write_text(f"#!/usr/bin/env bash\n{corpo}\n")
        (bins / nome).chmod(0o700)
    python.write_text('#!/usr/bin/env bash\necho "$*" >> "$CRM_RAIZ/historico"\n')
    python.chmod(0o700)
    # cópia dos scripts sem nenhum caminho real: Postgres, PowerShell e segredos são falsos
    comum = (DEPLOY / "comum.sh").read_text()
    for real, falso in (
        ("PGBIN=/usr/lib/postgresql/16/bin", f"PGBIN={bins}"),
        (
            "POWERSHELL=/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe",
            f"POWERSHELL={bins / 'powershell.exe'}",
        ),
    ):
        assert comum.count(f"readonly {real}\n") == 1
        comum = comum.replace(real, falso)
    (scripts / "comum.sh").write_text(comum)
    shutil.copy(DEPLOY / "backup.sh", scripts)
    assert "powershell.exe" not in (scripts / "backup.sh").read_text()
    destino = tmp_path / "destino-windows"
    destino.write_text(f"{drive}\n")
    env, chave = _ambiente(tmp_path, raiz)
    env |= {
        "HOME": str(tmp_path), "PATH": f"{bins}:{env['PATH']}",
        "MISE": str(bins / "mise"), "CRM_BANCO": "crm_ficticio",
        "CRM_ENV_MIGRACAO": str(tmp_path / "ausente"), "CRM_BACKUP_DESTINO_WIN": str(destino),
        "MIGRATION_DATABASE_URL": "postgresql:///crm_ficticio",
    }  # fmt: skip
    if caso == "mudou":
        env["TAR_MUDOU"] = "1"
    if caso == "ilegivel":
        prova.chmod(0)

    r = _rodar("bash", str(scripts / "backup.sh"), env=env)

    [dump] = (raiz / "backup").glob("*.dump.age")
    assert len(list((raiz / "backup").glob("*.uploads.tar.age"))) == 1
    assert not list((raiz / "backup").glob("*.parcial"))
    novas = set((raiz / "backup").glob("*.provas.tar.age")) - set(antigas)
    historico = (raiz / "historico").read_text()
    if caso != "drive_fora":
        assert [a.name for a in drive.iterdir()] == [dump.name], r.stderr
        assert (drive / dump.name).read_bytes() == dump.read_bytes()
    if caso == "ilegivel":
        assert r.returncode != 0 and "provas da Justos" in r.stderr
        assert "robo-bater backup erro" in historico
        assert not novas and all(a.exists() for a in antigas)  # sem cópia nova, nada sai
        return
    if caso == "drive_fora":
        assert r.returncode != 0 and "Google Drive falhou" in r.stderr
        assert "robo-bater backup erro" in historico
    else:
        assert r.returncode == 0, r.stderr
        assert "robo-bater backup ok" in historico
    [nova] = novas
    assert not antigas[0].exists() and antigas[1].exists()  # guarda 7
    volta = _rodar(
        str(DEPLOY / "restaurar.sh"), "--provas", str(nova), str(chave), str(tmp_path / "volta"),
        env=env,
    )  # fmt: skip
    assert volta.returncode == 0 and "1 arquivos conferidos" in volta.stdout, volta.stderr
