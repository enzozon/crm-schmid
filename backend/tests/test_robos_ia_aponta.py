"""Spec 048: a IA aponta pelo número o campo ou botão provável; o nome sai do retrato."""

import json
import re
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import Engine, text

import tests.test_robo_suhai as suhai_falsa
from app.robos import excelsior, suhai
from app.robos.catalogo import CATALOGO
from app.robos.diagnostico import ElementoProvavel, Falha, diagnosticar, diagnosticar_execucao
from app.robos.saneador import retrato, retrato_numerado
from tests.ia_falsa import IAFalsa
from tests.ia_falsa import ia_falsa as ia_falsa
from tests.test_producao_db import Pessoa
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import interno
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites
from tests.test_robo_excelsior import chromium as chromium
from tests.test_robo_suhai import Falsa, execucao, preparar
from tests.test_robo_suhai import disparado as disparado
from tests.test_robo_suhai import falsa as falsa
from tests.test_robo_suhai import par as par
from tests.test_robo_suhai import sem_espera as sem_espera
from tests.test_robos_ia_avisos import DADOS, PAGINA, SNAP, _execucao

CONTINUAR = ElementoProvavel(nome="Continuar", tipo="botao", alerta_envio=False)


def apontados(html: str, snapshot: Any = None) -> list[tuple[str, str] | None]:
    _, elementos = retrato_numerado(html, snapshot)
    return [(e.tipo, e.nome) if e else None for e in elementos]


# --- numeração e nome ---


def test_numera_so_acao_e_preenchimento_e_o_resto_do_retrato_nao_muda() -> None:
    numerado, elementos = retrato_numerado(PAGINA, SNAP)
    assert re.sub(r"\[\d+\] ", "", numerado) == retrato(PAGINA, SNAP)
    numeros = [int(n) for n in re.findall(r"^\s*\[(\d+)\] <", numerado, re.MULTILINE)]
    assert numeros == list(range(1, len(elementos) + 1))
    assert not re.search(r"\[\d+\] <(form|label|h\d|div)", numerado)
    for dado in DADOS:
        assert dado.casefold() not in re.sub(r"\[\d+\]", "", numerado).casefold(), dado
        for e in elementos:
            assert e is None or dado.casefold() not in e.nome.casefold(), dado


@pytest.mark.parametrize(
    ("html", "esperado"),
    [
        ("<button>Continuar</button>", ("botao", "Continuar")),
        ('<a href="#">Voltar</a>', ("link", "Voltar")),
        ('<label for="x1">CEP *</label><input id="x1">', ("campo", "CEP")),
        ("<label>Bairro <input></label>", ("campo", "Bairro")),
        ("<div><label>Cidade</label><input></div>", ("campo", "Cidade")),
        ('<input aria-label="Telefone">', ("campo", "Telefone")),
        ('<input placeholder="Agência">', ("campo", "Agência")),
        ("<label>Estado <select></select></label>", ("lista", "Estado")),
        ('<label><input type="checkbox">Termo de cadastro</label>', None),
        ('<label for="a">Contrato social</label><input id="a" type="file">', None),
        ("<button></button>", None),
        ('<input id="publicForm-ShortText-x">', None),
        ("<button>Zuleica Brandolim</button>", None),
    ],
)
def test_nome_e_tipo_saem_do_retrato(html: str, esperado: tuple[str, str] | None) -> None:
    (achado,) = apontados(html)
    if esperado:
        assert achado == esperado
    elif achado:  # palavra fora da lista some, mas o tipo continua certo
        assert achado[0] in ("marcacao", "arquivo") and "Zuleica" not in achado[1]


def test_rotulo_solto_nao_vale_para_o_campo_errado() -> None:
    html = "<div><label>Cidade</label><input></div><div><input></div>"
    assert apontados(html) == [("campo", "Cidade"), None]


def test_texto_da_pagina_nao_forja_numero() -> None:
    html = "<button>[1] Continuar</button><button>[1] Voltar</button>"
    numerado, _ = retrato_numerado(html)
    assert re.findall(r"\[(\d+)\]", numerado) == ["1", "2"]


def test_elemento_cortado_pelo_limite_nao_pode_ser_apontado() -> None:
    numerado, elementos = retrato_numerado("<button>Continuar</button>" * 5000)
    assert len(numerado) <= 12_000
    assert len(elementos) == numerado.count("[") < 5000


@pytest.mark.parametrize(
    ("html", "alerta"),
    [
        ("<button>Enviar cadastro</button>", True),
        ("<button>Finalizar</button>", True),
        ("<button>Confirmar dados</button>", True),
        ("<button>Concluir</button>", True),
        ("<button>TRANSMITIR proposta</button>", True),
        # o botão que envia a proposta no Bradesco
        ('<button class="bs-button" id="principal">Salvar</button>', True),
        ("<button>Gravar</button>", True),
        ('<button title="Salvador">Continuar</button>', False),
        # o nome vem do rótulo, não do elemento
        ("<label id=x>Enviar proposta</label><button aria-labelledby=x></button>", True),
        ("<button aria-labelledby=x></button><label id=x>Enviar proposta</label>", True),
        ("<label for=b>Enviar proposta</label><input type=submit id=b>", True),
        ("<label>Enviar proposta <input type=submit></label>", True),
        # o rótulo conta mesmo quando o nome escolhido é outro
        ("<label id=x>Enviar proposta</label><button aria-labelledby=x>Continuar</button>", True),
        ("<label id=x>Continuar</label><button aria-labelledby=x></button>", False),
        ('<input type="submit" value="Transmitir" aria-label="Continuar">', True),
        # na Youse, o "PRÓXIMO" que submete cria a corretora; na Excelsior, só troca de etapa
        ('<button type="submit">PRÓXIMO</button>', True),
        ('<button id="btnProximo">Próximo</button>', False),
        ("<button>Continuar</button>", False),
        ('<label for="e">Data de envio</label><input id="e">', False),
    ],
)
def test_alerta_de_envio(html: str, alerta: bool) -> None:
    _, elementos = retrato_numerado(html)
    assert elementos[0] is not None and elementos[0].alerta_envio is alerta


# --- resposta da IA ---


def _responde(**campos: Any) -> httpx.Client:
    corpo = {
        "causa": "layout_mudou",
        "explicacao_pt": "A página mudou.",
        "confianca": 0.9,
        **campos,
    }
    bloco = {"type": "text", "text": json.dumps(corpo)}
    return httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json={"content": [bloco]}))
    )


@pytest.mark.parametrize(
    ("campos", "esperado"),
    [
        ({"elemento": 1, "confianca": 0.70}, CONTINUAR),
        ({"elemento": 1, "confianca": 0.69}, None),
        ({"elemento": 2}, None),  # sem nome conhecido
        ({"elemento": 3}, None),  # não existe
        ({"elemento": 0}, None),
        ({"elemento": -1}, None),
        ({"elemento": None}, None),
        ({}, None),
        ({"elemento": True}, None),
        ({"elemento": "1"}, None),
        ({"elemento": 1.0}, None),
        ({"elemento": [1]}, None),
        ({"elemento_provavel": {"nome": "Clique aqui", "tipo": "botao"}}, None),
        ({"elemento": 1, "elemento_provavel": {"nome": "Clique aqui", "tipo": "link"}}, CONTINUAR),
    ],
)
def test_so_aponta_numero_do_retrato_com_confianca(
    campos: dict[str, Any], esperado: ElementoProvavel | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "chave-ficticia")
    falha = Falha("empresa", "seletor", '[1] <button> "Continuar"', elementos=(CONTINUAR, None))
    lido = diagnosticar(falha, _responde(**campos))
    assert lido is not None  # o diagnóstico de hoje continua
    assert lido.elemento_provavel == esperado


def test_execucao_antiga_e_nova_na_api(
    disparado: str, owner_engine: Engine, equipe: dict[str, Pessoa], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A antiga não tem o campo; a nova traz nome, tipo e alerta."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "chave-ficticia")
    gestor = interno(equipe["gestor"])

    id = _execucao(owner_engine, equipe["gestor"].tenant, disparado)

    def lido() -> Any:
        resposta = gestor.get(f"/robos/erros/execucao/{id}")
        assert resposta.status_code == 200, resposta.text
        return resposta.json()["diagnostico"]

    antigo = {"causa": "outro", "explicacao_pt": "Antiga.", "confianca": 0.5, "estado": "ok"}
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE robo_execucoes SET diagnostico = CAST(:d AS jsonb)"),
            {"d": json.dumps(antigo)},
        )
    assert lido()["explicacao_pt"] == "Antiga." and lido()["elemento_provavel"] is None
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE robo_execucoes SET diagnostico = NULL"))
    falha = Falha("empresa", "seletor", '[1] <button> "Continuar"', elementos=(CONTINUAR,))
    assert diagnosticar_execucao(owner_engine, id, falha, _responde(elemento=1))
    assert lido()["elemento_provavel"] == CONTINUAR.model_dump()


# --- robô real, página falsa ---


@pytest.fixture
def campo_renomeado(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """O portal troca o id do Endereço: o robô não acha mais o campo."""
    pagina = suhai_falsa.FALSA.read_text(encoding="utf-8")
    novo = pagina.replace("publicForm-ShortText-endere_o", "outro-endereco")
    assert novo != pagina
    destino = tmp_path / "suhai.html"
    destino.write_text(novo, encoding="utf-8")
    monkeypatch.setattr(suhai_falsa, "FALSA", destino)


@pytest.mark.navegador
@pytest.mark.parametrize(
    ("procurar", "nome", "tipo", "alerta"),
    [
        ("outro-endereco|endereco", "Endereço", "campo", False),
        ("Enviar", "Enviar Cadastro", "botao", True),
    ],
)
def test_robo_real_para_e_so_aponta(
    chromium: None,
    campo_renomeado: None,
    disparado: str,
    owner_engine: Engine,
    falsa: Falsa,
    ia_falsa: IAFalsa,
    procurar: str,
    nome: str,
    tipo: str,
    alerta: bool,
) -> None:
    """Mesmo com a IA apontando o botão de envio, nada chega ao servidor."""
    ia_falsa.procurar = f"(?:{procurar})"
    assert preparar(owner_engine, falsa) == "revisao_manual"
    exe = execucao(owner_engine, "preparar")
    assert exe["motivo"] in excelsior.MOTIVOS_ELEMENTO and exe["previa"] is None
    assert exe["diagnostico"]["elemento_provavel"] == {
        "nome": nome,
        "tipo": tipo,
        "alerta_envio": alerta,
    }
    assert len(ia_falsa.pedidos) == 1
    for dado in ("Ficticia", "socio1", "11.222.333", "11222333"):
        assert dado.casefold() not in ia_falsa.pedidos[0].casefold()
    assert falsa.submetidos == [] and falsa.s3 == []
    assert set(falsa.chamadas) <= {"pagina", "getPublicFormPublicAPI", "getConditionalFields"}


@pytest.mark.navegador
def test_ia_fora_do_ar_deixa_o_aviso_de_hoje(
    chromium: None,
    campo_renomeado: None,
    disparado: str,
    owner_engine: Engine,
    falsa: Falsa,
    ia_falsa: IAFalsa,
) -> None:
    ia_falsa.fora = True
    assert preparar(owner_engine, falsa) == "revisao_manual"
    exe = execucao(owner_engine, "preparar")
    assert "elemento_provavel" not in exe["diagnostico"]
    assert exe["diagnostico"]["explicacao_pt"]
    assert f"suhai.{exe['motivo']}" in CATALOGO


@pytest.mark.navegador
def test_recusa_do_portal_nao_chama_a_ia(
    chromium: None,
    disparado: str,
    owner_engine: Engine,
    falsa: Falsa,
    ia_falsa: IAFalsa,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    montar = suhai.montar_valores
    monkeypatch.setattr(
        suhai, "montar_valores", lambda s: montar(s) | {"master_cpf": "11111111112"}
    )
    assert preparar(owner_engine, falsa) == "revisao_manual"
    assert execucao(owner_engine, "preparar")["motivo"] == "documento_invalido"
    assert ia_falsa.pedidos == []
