"""Spec 048, regra 6: a recuperação nunca aponta botão de envio nem chega ao caminho de envio."""

import ast
from pathlib import Path

import pytest
from playwright.sync_api import Page

from app.robos import recuperacao as rec
from tests.test_robo_recuperacao import navegador as navegador

BACKEND = Path(__file__).resolve().parents[1]
RECUPERACAO = "app.robos.recuperacao"
# Quem clica em enviar, manda e-mail ou grava no portal da seguradora.
ENVIO = ("finalizar", "transporte", "mapfre_email", "metlife_executor")

ACEITOS = (
    '<button type="button">Avançar</button>',
    '<button type="button" id="btnProximo" class="btn btn-primary">Próximo ›</button>',
    "<button>Continuar</button>",  # fora de formulário o tipo padrão não envia nada
    '<form><button type="button">Ir para a próxima etapa</button></form>',
    '<form action="/gravar"><input type="button" value="Prosseguir"></form>',
    '<a href="#" role="button">Continuar</a>',
    '<div role="button">Avançar</div>',
)
RECUSADOS = (
    # pelo texto
    '<button type="button">Enviar</button>',
    '<button type="button">Finalizar cadastro</button>',
    '<button type="button">CONFIRMAR</button>',
    '<button type="button">Concluir</button>',
    '<button type="button">Submit</button>',
    '<button type="button">Continuar e enviar</button>',
    '<button type="button">Avançar<span style="display:none"> e finalizar</span></button>',
    # na dúvida
    '<button type="button">Ok</button>',
    '<button type="button">Salvar</button>',
    '<button type="button">Ir para</button>',
    '<button type="button">Continuar para pagamento</button>',
    '<button type="button">Avançar 发送</button>',
    '<button type="button"><img alt="Avançar"></button>',
    # pelo tipo
    '<button type="submit">Avançar</button>',
    "<form><button>Avançar</button></form>",
    '<form id="f"></form><button form="f">Avançar</button>',
    '<form><input type="submit" value="Avançar"></form>',
    '<input type="image" alt="Avançar" value="Avançar">',
    '<button type="reset">Avançar</button>',
    '<a href="/finalizado">Avançar</a>',
    '<a href="javascript:mandar()">Avançar</a>',
    # pelos atributos
    '<button type="button" id="btnFinalizar">Avançar</button>',
    '<button type="button" class="btn-send">Avançar</button>',
    '<button type="button" onclick="enviarProposta()">Avançar</button>',
    '<button type="button" aria-label="Confirmar envio">Avançar</button>',
    '<button type="button">Avançar<i title="Transmitir"></i></button>',
)


def _recusado(pagina: Page, html: str) -> bool:
    pagina.set_content(html)
    [candidato] = rec.coletar(pagina, "avancar", None)
    dados = rec._ler(candidato.handle)
    assert dados is not None
    aceito, motivo = rec.validar(
        [candidato], rec.Indicacao(elemento=1, confianca=1), "avancar", None
    )
    assert (aceito is None) is rec.recusa_envio(dados)
    assert motivo in ("", "botao_de_envio")
    return aceito is None


@pytest.mark.parametrize("html", ACEITOS)
def test_botao_que_so_avanca(html: str, navegador: Page) -> None:
    assert not _recusado(navegador, html)


@pytest.mark.parametrize("html", RECUSADOS)
def test_botao_de_envio_ou_duvidoso(html: str, navegador: Page) -> None:
    assert _recusado(navegador, html)


def test_marcacao_que_confirma_o_envio(navegador: Page) -> None:
    navegador.set_content('<label><input type="checkbox"> Confirmo o envio</label>')
    [candidato] = rec.coletar(navegador, "marcacao", None)
    indicacao = rec.Indicacao(elemento=1, confianca=1)
    assert rec.validar([candidato], indicacao, "marcacao", None)[1] == "botao_de_envio"


def _importados(modulo: str) -> set[str]:
    """Módulos app.* importados em qualquer ponto do arquivo, inclusive dentro de função."""
    base = BACKEND / modulo.replace(".", "/")
    arquivo = base / "__init__.py" if base.is_dir() else base.with_suffix(".py")
    if not arquivo.exists():
        return set()
    nomes: set[str] = set()
    for no in ast.walk(ast.parse(arquivo.read_text())):
        if isinstance(no, ast.Import):
            nomes |= {a.name for a in no.names}
        elif isinstance(no, ast.ImportFrom) and no.module:
            nomes |= {no.module} | {f"{no.module}.{a.name}" for a in no.names}
    return {n for n in nomes if n.startswith("app.")}


def test_caminho_de_envio_nao_importa_a_recuperacao() -> None:
    fila = [f"app.robos.{m}" for m in ENVIO]
    assert all((BACKEND / f"{m.replace('.', '/')}.py").exists() for m in fila)
    vistos: set[str] = set()
    while fila:
        modulo = fila.pop()
        if modulo not in vistos:
            vistos.add(modulo)
            fila += _importados(modulo)
    assert "app.robos.excelsior" in vistos  # a busca segue os imports
    assert RECUPERACAO not in vistos


def test_bots_nao_citam_a_recuperacao() -> None:
    bots = BACKEND.parent / "bots"
    arquivos = [p for p in bots.rglob("*.py") if ".venv" not in p.parts]
    assert arquivos
    assert [p for p in arquivos if "robos.recuperacao" in p.read_text(errors="replace")] == []
