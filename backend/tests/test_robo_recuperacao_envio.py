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
    '<button type="button" onclick="proximaEtapa()" title="Próxima etapa">Avançar</button>',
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
    # rótulos que divergem
    '<button type="button" aria-label="Dar de acordo">Continuar</button>',
    '<button type="button" title="Pagar">Continuar</button>',
    '<b id="r">Dar de acordo</b><button type="button" aria-labelledby="r">Continuar</button>',
    '<b id="r" hidden>Assinar</b><button type="button" aria-describedby="r">Continuar</button>',
    '<label for="x">Pagar</label><button type="button" id="x">Continuar</button>',
    # finalidade desconhecida
    '<button type="button" onclick="processar()">Continuar</button>',
    '<button type="button" onclick="avancar();outra()">Continuar</button>',
    '<button type="button" onmousedown="avancar()">Continuar</button>',
    '<button type="button" data-action="processar">Continuar</button>',
    '<button type="button" hx-post="/etapa">Continuar</button>',
    # avançar vale como aceite
    '<button type="button" data-testid="concordo">Continuar</button>',
)


def _recusado(pagina: Page, html: str) -> bool:
    pagina.set_content(html)
    [candidato] = rec.coletar(pagina, "avancar", None)
    dados = rec._ler(candidato.handle)
    assert dados is not None
    aceito, motivo = rec.validar(
        pagina,
        rec.Alvo("empresa", "#btnProximo", "avancar"),
        [candidato],
        rec.Indicacao(elemento=1, confianca=1),
        None,
        rec._contexto(pagina),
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


def test_avancar_que_vale_como_aceite_para_a_etapa(navegador: Page) -> None:
    navegador.set_content(
        '<button type="button">Avançar</button>'
        "<p>Ao avançar, você declara que concorda com os termos de uso.</p>"
    )
    assert rec.etapa_bloqueada(navegador, "avancar")
    assert not rec.etapa_bloqueada(navegador, "texto")


SIMPLES = ("optante pelo Simples Nacional", "optante pelo Simples Nacional sim")
OPCAO = '<label><input type="{}" {}> {}</label>'


def _motivo(pagina: Page, html: str, alvo: rec.Alvo) -> str:
    pagina.set_content(html)
    candidatos = rec.coletar(pagina, alvo.tipo, None)
    indicacao = rec.Indicacao(elemento=1, confianca=1)
    return rec.validar(pagina, alvo, candidatos, indicacao, None, rec._contexto(pagina))[1]


@pytest.mark.parametrize(
    ("html", "motivo"),
    [
        (OPCAO.format("checkbox", "", "Empresa optante pelo Simples Nacional"), ""),
        (
            "<fieldset><legend>Optante pelo Simples Nacional</legend>"
            + OPCAO.format("radio", "", "Sim")
            + OPCAO.format("radio", "", "Não")
            + "</fieldset>",
            "",
        ),
        (OPCAO.format("checkbox", "", "Confirmo o envio"), "botao_de_envio"),
        (OPCAO.format("checkbox", "", "Concordo com os termos"), "consentimento"),
        (OPCAO.format("checkbox", "", "Li e estou ciente"), "consentimento"),
        (OPCAO.format("checkbox", 'id="aceiteTermo"', "Optante Simples Nacional"), "consentimento"),
        (
            "<fieldset><legend>Aceita a política?</legend>"
            + OPCAO.format("radio", "", "Sim")
            + "</fieldset>",
            "consentimento",
        ),
        (OPCAO.format("checkbox", "", "Receber novidades"), "marcacao_nao_prevista"),
        (OPCAO.format("checkbox", "", "Não optante Simples Nacional"), "marcacao_nao_prevista"),
        (OPCAO.format("radio", "", "Sim"), "marcacao_nao_prevista"),  # sim para qual pergunta?
        (OPCAO.format("checkbox", "", ""), "marcacao_nao_prevista"),
        (
            OPCAO.format("checkbox", 'onchange="processar()"', "Optante Simples Nacional"),
            "marcacao_nao_prevista",
        ),
    ],
)
def test_marcacao_so_a_prevista(html: str, motivo: str, navegador: Page) -> None:
    assert _motivo(navegador, html, rec.Alvo("empresa", "#s", "marcacao", SIMPLES)) == motivo


def test_marcacao_sem_alternativa_prevista_e_recusada(navegador: Page) -> None:
    html = OPCAO.format("checkbox", "", "Optante pelo Simples Nacional")
    alvo = rec.Alvo("empresa", "#s", "marcacao")
    assert _motivo(navegador, html, alvo) == "marcacao_nao_prevista"


@pytest.mark.parametrize(
    ("html", "motivo"),
    [
        ("<label>Digite ACEITO <input></label>", "consentimento"),
        ('<label>Telefone <input onchange="this.form.submit()"></label>', "botao_de_envio"),
        ('<label>Telefone <input onchange="formatar(this)"></label>', ""),
    ],
)
def test_campo_que_aceita_ou_envia_ao_preencher(html: str, motivo: str, navegador: Page) -> None:
    assert _motivo(navegador, html, rec.Alvo("contato", "#t", "texto")) == motivo


def _importados(modulo: str, raiz: Path = BACKEND) -> set[str]:
    """Módulos app.* importados em qualquer ponto do arquivo, inclusive dentro de função."""
    base = raiz / modulo.replace(".", "/")
    arquivo = base / "__init__.py" if base.is_dir() else base.with_suffix(".py")
    if not arquivo.exists():
        return set()
    nomes: set[str] = set()
    for no in ast.walk(ast.parse(arquivo.read_text())):
        if isinstance(no, ast.Import):
            nomes |= {a.name for a in no.names}
        elif isinstance(no, ast.ImportFrom):
            origem = no.module or ""
            if no.level:  # relativo: sobe a partir do pacote do módulo
                partes = modulo.split(".") if base.is_dir() else modulo.split(".")[:-1]
                acima = partes[: len(partes) - no.level + 1]
                origem = ".".join([*acima, *filter(None, [origem])])
            nomes |= {origem} | {f"{origem}.{a.name}" for a in no.names}
    return {n for n in nomes if n.startswith("app.")}


@pytest.mark.parametrize(
    ("arquivo", "codigo"),
    [
        ("robos/envio.py", "from . import recuperacao"),
        ("robos/envio.py", "from .recuperacao import procurar"),
        ("robos/envio.py", "def f():\n    from ..robos import recuperacao as r"),
        ("robos/envio/__init__.py", "from ..recuperacao import procurar"),
        ("robos/envio.py", "from app.robos.recuperacao import procurar"),
        ("robos/envio.py", "import app.robos.recuperacao"),
    ],
)
def test_detector_ve_todo_tipo_de_import(arquivo: str, codigo: str, tmp_path: Path) -> None:
    caminho = tmp_path / "app" / arquivo
    caminho.parent.mkdir(parents=True)
    caminho.write_text(codigo)
    assert RECUPERACAO in _importados("app.robos.envio", tmp_path)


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
