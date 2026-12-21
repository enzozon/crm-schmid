"""Contrato do worker Zurich: preparação local não é envio homologado."""

import hashlib
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from bot_zurich.crm import dados_do_formulario
from bot_zurich.extracao import ExtratorAnthropic
from bot_zurich.modelos import Documento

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
    # boot: espera o Postgres como os outros robôs (#217)
    suhai = (raiz / "deploy/local/crm-robo-suhai.service").read_text()
    espera = [linha for linha in suhai.splitlines() if linha.startswith("ExecStartPre=")]
    assert len(espera) == 1 and espera[0] in unit.splitlines()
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


def test_extracao_pede_json_estruturado_e_ignora_blocos_sem_texto() -> None:
    pedidos: list[dict[str, Any]] = []
    resposta = SimpleNamespace(
        stop_reason="end_turn",
        content=[
            SimpleNamespace(type="thinking", thinking="..."),
            SimpleNamespace(
                type="text",
                text='{"campos":[{"campo":"conta","valor":"0012","trecho":"Conta 0012",'
                '"confianca":0.95}]}',
            ),
        ],
        usage=SimpleNamespace(input_tokens=10, output_tokens=5),
    )

    def create(**pedido: Any) -> Any:
        pedidos.append(pedido)
        return resposta

    cliente = SimpleNamespace(messages=SimpleNamespace(create=create))
    doc = Documento(
        id=uuid.uuid4(),
        tipo="comprovante_bancario",
        mime="application/pdf",
        conteudo=b"%PDF-ficticio",
        sha256="0" * 64,
        evidencias={},
    )
    extrator = ExtratorAnthropic(cliente, "modelo-ficticio")
    campos, tokens = extrator.extrair(doc)
    assert campos["conta"].valor == "0012"
    assert tokens == {"entrada": 10, "saida": 5}
    saida = pedidos[0]["output_config"]
    assert saida["effort"] == "low" and saida["format"]["type"] == "json_schema"
    esquema = saida["format"]["schema"]
    assert esquema["additionalProperties"] is False and esquema["required"] == ["campos"]
    assert "tools" not in pedidos[0]
    for motivo in ("refusal", "max_tokens"):
        resposta.stop_reason = motivo
        with pytest.raises(ValueError, match="extracao_incompleta"):
            extrator.extrair(doc)


def test_pedido_sem_resposta_nao_vira_valor_presumido() -> None:
    vazio: dict[str, Any] = {"producao_ano": None, "simples": None, "multicalculo": []}
    # dispensa judicial não é pergunta: é sempre "Não" (#355)
    assert dados_do_formulario(vazio) == {"dispensa_judicial": "Não"}
    # "não optante" não diz o regime; "Não" no multicálculo é resposta
    assert dados_do_formulario({"simples": False, "multicalculo": ["Não"]}) == {
        "utiliza_multicalculo": "Não",
        "dispensa_judicial": "Não",
    }


def test_tributacao_vem_do_regime_e_simples_antigo_vale_simples_nacional() -> None:
    # #368: a resposta manda; pedido antigo (simples=true, sem resposta) é Simples Nacional
    assert (
        dados_do_formulario({"regime_tributario": "Lucro Real", "simples": False})["tributacao"]
        == "Lucro Real"
    )
    assert dados_do_formulario({"simples": True})["tributacao"] == "Simples Nacional"


def test_snapshot_do_pacote_corresponde_ao_manifesto() -> None:
    pacote = Path(__file__).resolve().parents[2] / "bots/zurich"
    manifesto = json.loads((pacote / "origem.json").read_text(encoding="utf-8"))
    for arquivo, esperado in manifesto["sha256"].items():
        assert hashlib.sha256((pacote / arquivo).read_bytes()).hexdigest() == esperado, arquivo
    assert len(manifesto["revisao"]) == 40


@pytest.mark.skipif(sys.platform == "win32", reason="Deploy de produção executa Bash no Linux")
@pytest.mark.parametrize("script", ["deploy/local/atualizar.sh", "deploy/staging/crm-deploy"])
def test_release_inclui_pacote_e_aceita_commit_antigo_sem_zurich(
    script: str, tmp_path: Path
) -> None:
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
    # o staging recebe o front pronto no stdin; a produção local ignora os dois últimos
    (tmp_path / "index.html").touch()
    front = tmp_path / "www.tar.gz"
    subprocess.check_call(["tar", "-czf", str(front), "-C", str(tmp_path), "index.html"])
    soma = hashlib.sha256(front.read_bytes()).hexdigest()
    fonte = (raiz / script).read_text()
    funcao = fonte[fonte.index("prepara_release() {") : fonte.index("limpa_releases() {")]
    driver = tmp_path / "driver.sh"
    driver.write_text(
        "set -euo pipefail\ninfo() { :; }\nfalha() { exit 1; }\n"
        + funcao
        + '\nREPO="$1"; RELEASES="$2"; prepara_release "$3" "$4"\n'
    )
    for sha, espera in ((atual, "sim"), (antigo, "nao")):
        resultado = subprocess.run(
            ["bash", str(driver), str(repo / ".git"), str(tmp_path / "releases"), sha, soma],
            env={
                **os.environ,
                "PATH": str(binarios) + os.pathsep + os.environ["PATH"],
                "ESPERA_PACOTE": espera,
            },
            input=front.read_bytes(),
            capture_output=True,
        )
        assert resultado.returncode == 0, resultado.stderr.decode()
        assert (tmp_path / "releases" / sha / ".pronto").exists()
