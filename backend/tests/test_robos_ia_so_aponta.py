"""Spec 048, regra 2: garantia de estrutura de que a IA só aponta.

O módulo que chama a IA não alcança o Playwright nem recebe página, elemento ou função, e nenhum
robô lê a indicação de volta. Os testes com código plantado provam que cada detector acusa.
"""

import ast
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
MODULO = "app.robos.diagnostico"
INDICACAO = ("elemento_provavel", "seletor_sugerido", "seletor_proposto", "ElementoProvavel")
# Quem escreve a indicação e quem a entrega para a tela. Nenhum deles abre página.
FORA_DOS_ROBOS = {"app/robos/diagnostico.py", "app/robos/saneador.py", "app/robos/rotas.py"}
TIPOS_DE_DADO = {
    "str", "int", "float", "bool", "bytes", "None", "object", "dict", "tuple", "list", "Decimal",
    "uuid", "UUID", "Literal", "Annotated", "Falha", "Diagnostico", "ElementoProvavel", "Causa",
    "TipoElemento", "Tabela", "Engine", "httpx", "Client", "BeforeValidator", "_cortar", "_seletor",
}  # fmt: skip


def _importados(modulo: str, raiz: Path) -> set[str]:
    """Tudo o que o arquivo importa, em qualquer ponto dele, inclusive dentro de função."""
    base = raiz / modulo.replace(".", "/")
    arquivo = base / "__init__.py" if base.is_dir() else base.with_suffix(".py")
    if not arquivo.exists():
        return set()
    nomes: set[str] = set()
    for no in ast.walk(ast.parse(arquivo.read_text(encoding="utf-8"))):
        if isinstance(no, ast.Import):
            nomes |= {a.name for a in no.names}
        elif isinstance(no, ast.ImportFrom):
            origem = no.module or ""
            if no.level:  # relativo: sobe a partir do pacote do módulo
                partes = modulo.split(".") if base.is_dir() else modulo.split(".")[:-1]
                acima = partes[: len(partes) - no.level + 1]
                origem = ".".join([*acima, *filter(None, [origem])])
            nomes |= {origem} | {f"{origem}.{a.name}" for a in no.names}
        elif isinstance(no, ast.Name | ast.Attribute | ast.alias):
            nome = getattr(no, "id", None) or getattr(no, "attr", None) or getattr(no, "name", "")
            if nome in ("import_module", "__import__", "importlib"):
                nomes.add("import dinâmico")  # esconderia o alvo da busca
    return nomes


def alcance(modulo: str, raiz: Path = BACKEND) -> set[str]:
    """O módulo e tudo o que ele importa, direta ou indiretamente, dentro de `app`."""
    fila, vistos = [modulo], set()
    while fila:
        atual = fila.pop()
        if atual in vistos:
            continue
        vistos.add(atual)
        if atual.startswith("app"):
            fila += _importados(atual, raiz)
            fila += [atual.rsplit(".", 1)[0]] if "." in atual else []
    return vistos


def proibidos(vistos: set[str]) -> set[str]:
    return {m for m in vistos if m.split(".")[0] == "playwright" or m == "import dinâmico"}


def leituras(fonte: str) -> list[int]:
    """Linhas que citam a indicação, menos a chave gravada com None pelos diagnósticos sem IA."""
    arvore = ast.parse(fonte)
    gravadas = {
        id(chave)
        for no in ast.walk(arvore)
        if isinstance(no, ast.Dict)
        for chave, valor in zip(no.keys, no.values, strict=True)
        if isinstance(valor, ast.Constant) and valor.value is None
    }
    linhas = []
    for no in ast.walk(arvore):
        if id(no) in gravadas:
            continue
        textos = [getattr(no, campo, None) for campo in ("id", "attr", "arg", "name", "value")]
        if any(isinstance(t, str) and any(i in t for i in INDICACAO) for t in textos):
            linhas.append(getattr(no, "lineno", 0))
    return linhas


def nao_dados(fonte: str) -> set[str]:
    """Tipos dos parâmetros e campos do módulo da IA que não são dado; '?' se faltar o tipo."""
    anotacoes: list[ast.expr | None] = []
    for no in ast.walk(ast.parse(fonte)):
        if isinstance(no, ast.FunctionDef | ast.AsyncFunctionDef):
            a = no.args
            todos = [*a.posonlyargs, *a.args, *a.kwonlyargs, *filter(None, [a.vararg, a.kwarg])]
            anotacoes += [p.annotation for p in todos if p.arg not in ("self", "cls")]
        elif isinstance(no, ast.ClassDef):
            anotacoes += [c.annotation for c in no.body if isinstance(c, ast.AnnAssign)]
    nomes = set()
    for anotacao in anotacoes:
        if anotacao is None:
            nomes.add("?")
            continue
        for no in ast.walk(anotacao):
            if isinstance(no, ast.Name):
                nomes.add(no.id)
            elif isinstance(no, ast.Attribute):
                nomes.add(no.attr)
            elif isinstance(no, ast.Constant) and isinstance(no.value, str):
                nomes.add(no.value)  # anotação entre aspas
    return nomes - TIPOS_DE_DADO


def _fontes() -> Iterator[Path]:
    yield from (BACKEND / "app").rglob("*.py")
    bots = BACKEND.parent / "bots"
    yield from (p for p in bots.rglob("*.py") if ".venv" not in p.parts)


def test_modulo_da_ia_nao_alcanca_o_playwright() -> None:
    vistos = alcance(MODULO)
    assert {"app.robos.gasto_ia", "app.robos.avisos", "app.robos.vocabulario"} <= vistos
    assert proibidos(vistos) == set()
    codigo = f"import sys, {MODULO}; print([m for m in sys.modules if m.startswith('playwright')])"
    saida = subprocess.run(
        [sys.executable, "-c", codigo], cwd=BACKEND, capture_output=True, text=True, check=True
    )
    assert saida.stdout.strip() == "[]"


def test_modulo_da_ia_so_recebe_dados() -> None:
    fonte = (BACKEND / "app/robos/diagnostico.py").read_text(encoding="utf-8")
    assert nao_dados(fonte) == set()


def test_nenhum_robo_le_a_indicacao() -> None:
    lidos = {}
    for arquivo in _fontes():
        nome = arquivo.relative_to(BACKEND.parent).as_posix().removeprefix("backend/")
        if nome not in FORA_DOS_ROBOS and (linhas := leituras(arquivo.read_text("utf-8"))):
            lidos[nome] = linhas
    assert lidos == {}
    assert all((BACKEND / nome).exists() for nome in FORA_DOS_ROBOS)


# --- os detectores acusam quando a regra é quebrada ---


@pytest.mark.parametrize(
    "codigo",
    [
        "from playwright.sync_api import Page",
        "import playwright",
        "def f():\n    from playwright import sync_api",
        "from app.robos import robo",
        "from . import robo",
        "from .robo import x",
        "def f():\n    import app.robos.robo",
        "import importlib\nimportlib.import_module('playwright')",
        "__import__('playwright')",
    ],
)
def test_acusa_playwright_no_modulo_da_ia(codigo: str, tmp_path: Path) -> None:
    pasta = tmp_path / "app" / "robos"
    pasta.mkdir(parents=True)
    (pasta / "robo.py").write_text("def g():\n    from playwright.sync_api import Page\n")
    (pasta / "diagnostico.py").write_text("import json\n")
    assert proibidos(alcance(MODULO, tmp_path)) == set()
    (pasta / "diagnostico.py").write_text(codigo)
    assert proibidos(alcance(MODULO, tmp_path))


@pytest.mark.parametrize(
    "codigo",
    [
        "x = d['elemento_provavel']",
        "x = d.get('seletor_sugerido')",
        "page.click(diag.elemento_provavel.nome)",
        "page.click(diag.seletor_proposto)",
        "s.execute(text(\"SELECT diagnostico->>'seletor_sugerido' FROM robo_execucoes\"))",
        "x = getattr(d, 'elemento_provavel')",
        "match d:\n    case {'elemento_provavel': e}:\n        page.click(e)",
        "d = {'seletor_sugerido': outro}",
        "from app.robos.diagnostico import ElementoProvavel",
        "f(elemento_provavel=1)",
    ],
)
def test_acusa_robo_que_le_a_indicacao(codigo: str) -> None:
    assert leituras(codigo)
    assert leituras('d = {"seletor_sugerido": None, "causa": "outro"}') == []


@pytest.mark.parametrize(
    "codigo",
    [
        "def f(page: Page) -> None: ...",
        "def f(alvo: 'Locator | None') -> None: ...",
        "def f(alvo: sync_api.ElementHandle) -> None: ...",
        "def f(clicar: Callable[[str], None]) -> None: ...",
        "def f(qualquer: Any) -> None: ...",
        "def f(page) -> None: ...",
        "class Falha:\n    page: Page",
    ],
)
def test_acusa_pagina_ou_funcao_no_modulo_da_ia(codigo: str) -> None:
    assert nao_dados(codigo)
