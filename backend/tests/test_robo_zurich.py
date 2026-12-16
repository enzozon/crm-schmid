"""Contrato do worker Zurich: preparação local não é envio homologado."""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.robos import zurich
from app.robos.previa import previa_para


def test_registro_do_pacote_e_somente_preparo() -> None:
    assert zurich.SEGURADORA == "zurich"
    assert zurich.ENVIO_HOMOLOGADO is False
    assert callable(zurich.preparar_um)


def test_servico_nao_instala_por_padrao() -> None:
    raiz = Path(__file__).resolve().parents[2]
    unit = (raiz / "deploy/local/crm-robo-zurich.service").read_text()
    assert "app.robos.zurich" in unit
    assert "--habilitar-ia" in unit
    # Mesma propriedade dos serviços opcionais Suhai/Bradesco: não integrar ao instalador.
    instalador = (raiz / "deploy/local/instalar.sh").read_text()
    assert "crm-robo-zurich.service" not in instalador


def test_previa_documental_mascara_contatos_e_documentos_para_administrativo() -> None:
    campos = ["solicitante_telefone", "celular", "email", "socio_cpf", "socio_rg", "conta"]
    previa = [{"campo": campo, "valor": "11000000000"} for campo in campos]
    assert previa_para("gestor", previa) == previa
    mascarada = previa_para("administrativo", previa)
    assert mascarada is not None
    assert all(c["valor"] != "11000000000" for c in mascarada)


def test_snapshot_do_pacote_corresponde_ao_manifesto() -> None:
    pacote = Path(__file__).resolve().parents[2] / "bots/zurich"
    manifesto = json.loads((pacote / "origem.json").read_text(encoding="utf-8"))
    for arquivo, esperado in manifesto["sha256"].items():
        assert hashlib.sha256((pacote / arquivo).read_bytes()).hexdigest() == esperado, arquivo
    assert len(manifesto["revisao"]) == 40


@pytest.mark.skipif(sys.platform == "win32", reason="Deploy de produção executa Bash no Linux")
def test_release_inclui_pacote_e_aceita_commit_antigo_sem_zurich(tmp_path: Path) -> None:
    raiz = Path(__file__).resolve().parents[2]
    repo = tmp_path / "repo.git"
    repo.mkdir()

    def git(*args: str) -> str:
        return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()

    git("init")
    git("config", "user.name", "Teste fictício")
    git("config", "user.email", "teste@example.invalid")
    for nome in ("backend", "frontend"):
        (repo / nome).mkdir()
        (repo / nome / "arquivo.txt").write_text("sintético")
    git("add", ".")
    git("commit", "-m", "anterior")
    antigo = git("rev-parse", "HEAD")
    pacote = repo / "bots/zurich/src/bot_zurich"
    pacote.mkdir(parents=True)
    (pacote / "__init__.py").write_text("# sintético")
    git("add", ".")
    git("commit", "-m", "com pacote")
    atual = git("rev-parse", "HEAD")
    binarios = tmp_path / "bin"
    binarios.mkdir()
    # Exercita a função real de archive/build com executores externos substituídos.
    for nome, corpo in {
        "uv": 'if [ "$ESPERA_PACOTE" = sim ]; then '
        "test -f ../bots/zurich/src/bot_zurich/__init__.py; fi",
        "pnpm": "mkdir -p dist; touch dist/index.html",
    }.items():
        caminho = binarios / nome
        caminho.write_text("#!/bin/sh\nset -eu\n" + corpo + "\n")
        caminho.chmod(0o755)
    fonte = (raiz / "deploy/local/atualizar.sh").read_text()
    funcao = fonte[fonte.index("prepara_release() {") : fonte.index("limpa_releases() {")]
    driver = tmp_path / "driver.sh"
    driver.write_text(
        "set -euo pipefail\ninfo() { :; }\nfalha() { exit 1; }\n"
        + funcao
        + '\nREPO="$1"; RELEASES="$2"; prepara_release "$3"\n'
    )
    for sha, espera in ((atual, "sim"), (antigo, "nao")):
        resultado = subprocess.run(
            ["bash", str(driver), str(repo / ".git"), str(tmp_path / "releases"), sha],
            env={
                **os.environ,
                "PATH": str(binarios) + os.pathsep + os.environ["PATH"],
                "ESPERA_PACOTE": espera,
            },
            capture_output=True,
            text=True,
        )
        assert resultado.returncode == 0, resultado.stderr
        assert (tmp_path / "releases" / sha / ".pronto").exists()
