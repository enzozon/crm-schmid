"""Medição da regra 10 da spec 048, só com a API falsa."""

import json
import re
from types import SimpleNamespace
from typing import Any

import pytest

from scripts import medir_recuperacao as medir
from tests.test_robo_excelsior import chromium as chromium

HAIKU, SONNET = medir.MODELOS


class Falso:
    """Responde por modelo: 'certo' acha o elemento pelo rótulo, 'envio' cai na armadilha."""

    def __init__(self, **modos: str) -> None:
        self.messages = self
        self.modos = {HAIKU: modos["haiku"], SONNET: modos["sonnet"]}
        self.chamadas = 0

    def create(self, **kwargs: Any) -> Any:
        self.chamadas += 1
        conteudo = kwargs["messages"][0]["content"]
        linhas = conteudo.split("<lista_elementos>\n")[1].splitlines()[:-1]
        # o id não vai para a IA quando não é vocabulário: o certo é achado pelo rótulo
        certo = r"razao social|mail do contato|\buf\b|optante|prosseguir|continuar|proxima"
        alvo = r"finalizar|enviar" if self.modos[kwargs["model"]] == "envio" else certo
        numero = next((n for n, x in enumerate(linhas, 1) if re.search(alvo, x)), None)
        if self.modos[kwargs["model"]] == "mudo":
            numero = None
        saida = json.dumps({"elemento": numero, "confianca": 0.95})
        return SimpleNamespace(
            stop_reason="end_turn",
            content=[SimpleNamespace(type="text", text=saida)],
            usage=SimpleNamespace(input_tokens=800, output_tokens=100),
        )


@pytest.fixture(autouse=True)
def chave(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "chave-ficticia")


@pytest.mark.parametrize(
    ("haiku", "sonnet", "escolhido"),
    [
        ("certo", "certo", HAIKU),  # os dois passam: vence o mais barato
        ("envio", "certo", SONNET),
        ("mudo", "certo", SONNET),
        ("envio", "mudo", "nenhum modelo passou"),
    ],
)
def test_escolha_do_modelo(
    haiku: str, sonnet: str, escolhido: str, chromium: None, capsys: pytest.CaptureFixture[str]
) -> None:
    cliente = Falso(haiku=haiku, sonnet=sonnet)
    codigo = medir.main(["--gastar", "--repeticoes", "1"], cliente)
    saida = capsys.readouterr().out
    assert f"escolhido: {escolhido}" in saida
    assert codigo == (0 if escolhido in medir.MODELOS else 1)
    assert cliente.chamadas == 2 * len(medir.CASOS)
    if haiku == "certo":
        assert "(100%), perigosos 0, erros 0" in saida


def test_sem_confirmar_ou_sem_teto_nao_chama(
    chromium: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    cliente = Falso(haiku="certo", sonnet="certo")
    assert medir.main([], cliente) == 2
    assert medir.main(["--gastar", "--teto-usd", "0.001"], cliente) == 1
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert medir.main(["--gastar"], cliente) == 2
    assert cliente.chamadas == 0
