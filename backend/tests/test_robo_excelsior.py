"""Spec 017i (F4a): robô Excelsior até a prévia.

Só a página FALSA local (tests/fixtures/excelsior_falsa), servida aqui em 127.0.0.1. Nunca o
site real. Só dados fictícios. Os testes marcados com `navegador` exigem Chromium
(rode `uv run playwright install chromium`).
"""

import json
import os
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeout
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError, ProgrammingError

from app.robos import excelsior as robo
from app.robos.historico import pasta_rodada
from app.robos.previa import (
    UrlRecusada,
    limpar_prints,
    mascarar,
    pasta_prints,
    pode_requisitar,
    previa_para,
    previa_sha256,
    rastreador,
    validar_url,
)
from tests.ia_falsa import IAFalsa
from tests.ia_falsa import ia_falsa as ia_falsa
from tests.test_producao_db import Pessoa
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import interno
from tests.test_publico_pedido import pedido
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites

FALSA = Path(__file__).parent / "fixtures" / "excelsior_falsa"
ASSESSORIA = "11444777000161"  # fictício, dígitos válidos
FIXOS = {
    "assessoria_documento": ASSESSORIA,
    "seguradoras_site": ["Porto", "Tokio Marine"],
    "especialidades": ["esp_res_51"],
    # campos do site novo (09/12) sem dado no CRM: decididos pelo usuário na config
    "contato_tipo": "comercial",
    "conheceu": "Indicação",
    "conheceu_detalhe": "Indicador Ficticio",
    "sem_rede_social": True,
}
BANCARIO = {
    "banco_codigo": "341",
    "agencia": "0001",
    "conta": "12345",
    "digito": "6",
}


# --- página falsa ---


class Falsa(ThreadingHTTPServer):
    cadastrados: set[str]
    nome_assessoria: str
    atraso_cartao: float  # segundos até cartao-cnpj da assessoria responder
    # segundos com "Aguardando consulta SUSEP" na etapa 2 já aberta (falha de 12/12)
    atraso_susep: float
    susep_numero: str  # o que a consulta SUSEP da etapa 2 devolve ("" = SUSEP não encontrada)
    avanca_sozinho: float  # com etapa1_manual: segundos até o site abrir a etapa 2 sem clique
    chamadas: list[str]
    # depois de "Finalizar" (017j): sucesso, timeout (responde tarde demais) ou erro
    cenario: str
    consultas_abortadas: int
    # SUSEP recusa o documento: o site não abre sessão nem vai para a etapa 2
    susep_invalida: bool
    # layout de 10/12: o site para na etapa 1 e só abre a 2 no "Próximo"
    etapa1_manual: bool | str  # True ou "desativado"
    rotulo_botao: str
    # 12/12: quantas consultas SUSEP da etapa 1 deixam a página travada (sem consulta no ar)
    travas: int
    cadastra_na_trava: bool  # a página travada recarrega e o existe-cnpj passa a dizer "sim"
    atraso_susep1: float  # segundos da consulta SUSEP da etapa 1 no ar (consulta lenta)
    # requisição do site que falha (api/quebrada): na página travada ou só nas outras
    quebra_na_trava: bool
    quebra_depois: bool
    quebrada_503: bool  # 503 em vez de conexão cortada


class Manipulador(SimpleHTTPRequestHandler):
    server: Falsa

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, directory=str(FALSA), **kwargs)

    def log_message(self, *args: Any) -> None:
        pass

    def do_GET(self) -> None:
        if self.server.cenario == "site_fora":
            self.send_error(503)
        elif self.path == "/index.html":
            html = (FALSA / "index.html").read_text()
            # Sondas da Falsa para contar cliques e simular falha de transporte.
            for sonda in ("quebrada", "proximo-manual"):
                html = html.replace(f'api("{sonda}")', f'fetch("api/{sonda}")')
            if self.server.cenario == "formulario_inesperado":
                html += """<script>
                  fetch('/api/formulario-novo', {method: 'POST', body: new FormData()})
                    .catch(() => {});
                </script>"""
            if self.server.cenario == "medicao_cloudflare":
                html += """<script>
                  const medicao = new XMLHttpRequest();
                  medicao.open('POST', '/cdn-cgi/rum');
                  medicao.setRequestHeader('Content-Type', 'application/json');
                  medicao.send('{}');
                </script>"""
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(html.encode())
        elif self.path in {"/api/quebrada", "/api/proximo-manual"}:
            rota = self.path.rsplit("/", 1)[-1]
            self.server.chamadas.append(rota)
            if rota == "proximo-manual":
                self.send_response(204)
                self.end_headers()
            elif self.server.quebrada_503:
                self.send_error(503)
            else:
                self.close_connection = True
        else:
            super().do_GET()

    def do_POST(self) -> None:
        rota, _, consulta = self.path.rsplit("/", 1)[-1].partition("?")
        self.server.chamadas.append(rota)
        if rota == "formulario-novo":
            self.send_error(400)
            return
        tamanho = int(self.headers.get("Content-Length") or 0)
        corpo = json.loads(self.rfile.read(tamanho) or b"{}")
        cnpj = corpo.get("cnpj", "")
        if rota == "existe-cnpj":
            if self.server.cenario == "consulta_cai" or self.server.consultas_abortadas > 0:
                if self.server.consultas_abortadas > 0:
                    self.server.consultas_abortadas -= 1
                self.close_connection = True  # sem resposta: o navegador vê net::ERR_*
                return
            if self.server.cenario == "consulta_503":
                self.send_error(503)
                return
        resposta: dict[str, Any] = {"ok": True}
        if rota == "existe-cnpj":
            resposta = {"exists": cnpj in self.server.cadastrados}
        elif rota == "cartao-cnpj":
            if cnpj == ASSESSORIA:
                self.server.chamadas.append("cartao-assessoria")
                time.sleep(self.server.atraso_cartao)
            nome = self.server.nome_assessoria if cnpj == ASSESSORIA else "Nome Ficticio Ltda"
            resposta = {"nome": nome}
        elif rota == "susep-cnpj" and consulta == "etapa=2":
            self.server.chamadas.append("susep-etapa2")
            time.sleep(self.server.atraso_susep)
            resposta = {"susep": self.server.susep_numero}
        elif rota == "susep-cnpj":
            time.sleep(self.server.atraso_susep1)
            travou = self.server.travas > 0
            if travou:
                self.server.travas -= 1
                if self.server.cadastra_na_trava:
                    self.server.cadastrados.add(cnpj)
            resposta = {
                "susep": "FICT-0001",
                "invalido": self.server.susep_invalida or travou,
                "quebra": self.server.quebra_na_trava if travou else self.server.quebra_depois,
                "manual": self.server.etapa1_manual,
                "rotulo": self.server.rotulo_botao,
                "avanca": self.server.avanca_sozinho,
            }
        elif rota == "submit":
            if self.server.cenario == "timeout":
                time.sleep(3)
            resposta = {"erro": "falhou"} if self.server.cenario == "erro" else {}
            if self.server.cenario != "erro":
                resposta["protocolo"] = "EXC-FICT-000123"
        dados = json.dumps(resposta).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(dados)))
        self.end_headers()
        self.wfile.write(dados)


@pytest.fixture
def falsa() -> Iterator[Falsa]:
    servidor = Falsa(("127.0.0.1", 0), Manipulador)
    servidor.cadastrados, servidor.nome_assessoria, servidor.chamadas = set(), "Assessoria F", []
    servidor.atraso_cartao = servidor.atraso_susep = servidor.avanca_sozinho = 0.0
    servidor.susep_numero = "FICT-0001"
    servidor.cenario = "sucesso"
    servidor.consultas_abortadas = 0
    servidor.susep_invalida = False
    servidor.etapa1_manual, servidor.rotulo_botao = False, ""
    servidor.travas, servidor.cadastra_na_trava, servidor.atraso_susep1 = 0, False, 0.0
    servidor.quebra_na_trava = servidor.quebra_depois = servidor.quebrada_503 = False
    fio = threading.Thread(target=servidor.serve_forever, daemon=True)
    fio.start()
    yield servidor
    servidor.shutdown()
    servidor.server_close()


@pytest.fixture(autouse=True)
def sem_espera(monkeypatch: pytest.MonkeyPatch) -> Path:
    """Novas tentativas sem esperar; artefatos de falha no CRM_RAIZ temporário (conftest)."""
    monkeypatch.setattr(robo, "ESPERAS_RETENTATIVA", (0.0, 0.0))
    return robo.pasta_falhas()


@pytest.fixture(scope="session")
def chromium() -> None:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        pw.chromium.launch(headless=True).close()


def url_da(falsa: Falsa) -> str:
    return f"http://127.0.0.1:{falsa.server_address[1]}/index.html"


def rodar_navegador(owner_engine: Engine, falsa: Falsa) -> str | None:
    return robo.processar_um(owner_engine, robo.preencher_no_navegador(url_da(falsa), "test"))


# --- dados ---


def _owner(owner_engine: Engine, sql: str, **params: Any) -> Any:
    with owner_engine.begin() as conn:
        return conn.execute(text(sql), params)


@pytest.fixture
def par(portal: TestClient, tenant: uuid.UUID, owner_engine: Engine) -> str:
    resposta = portal.post(
        "/publico/pedidos",
        json=pedido(seguradoras=("excelsior",), bancario=BANCARIO, contato_nome="Fulano F"),
    )
    assert resposta.status_code == 201, resposta.text
    # pedido legado: a API não aceita mais PIX (#265), mas pedidos antigos ainda o têm
    _owner(
        owner_engine,
        "UPDATE pedido_dados_bancarios SET pix_tipo = 'email', pix_chave = 'pix@exemplo.com'",
    )
    _owner(
        owner_engine,
        "UPDATE seguradora_config SET valores_fixos = CAST(:f AS jsonb), versao = versao + 1"
        " WHERE seguradora = 'excelsior'",
        f=json.dumps(FIXOS),
    )
    _owner(owner_engine, "UPDATE pedido_seguradoras SET status = 'pronto_para_envio'")
    return str(
        _owner(
            owner_engine, "SELECT id FROM pedido_seguradoras WHERE seguradora = 'excelsior'"
        ).scalar_one()
    )


@pytest.fixture
def disparado(par: str, equipe: dict[str, Pessoa]) -> str:
    resposta = interno(equipe["gestor"]).post(f"/cadastros/pares/{par}/robo")
    assert resposta.status_code == 201, resposta.text
    return par


def execucao(owner_engine: Engine) -> Any:
    with owner_engine.connect() as conn:
        return (
            conn.execute(text("SELECT * FROM robo_execucoes ORDER BY criado_em DESC LIMIT 1"))
            .mappings()
            .one()
        )


def falso(snap: dict[str, Any]) -> list[dict[str, Any]]:
    return [{"etapa": 1, "campo": "cnpj", "valor": snap["pedido"]["cnpj"]}]


def _auditoria(owner_engine: Engine, acao: str) -> int:
    return int(
        _owner(
            owner_engine, "SELECT count(*) FROM auditoria_cadastro WHERE acao = :a", a=acao
        ).scalar_one()
    )


@pytest.mark.navegador
def test_ia_aponta_o_botao_de_envio_e_nada_e_gravado(
    chromium: None,
    disparado: str,
    owner_engine: Engine,
    falsa: Falsa,
    ia_falsa: IAFalsa,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pagina = (FALSA / "index.html").read_text()
    novo = pagina.replace('id="logradouro" name="logradouro"', 'id="outro"').replace(
        "</form>", '<button type="button" id="enviarFalso">Enviar</button></form>', 1
    )
    assert novo != pagina
    (tmp_path / "index.html").write_text(novo)
    monkeypatch.setitem(globals(), "FALSA", tmp_path)
    ia_falsa.procurar = "Enviar"
    assert rodar_navegador(owner_engine, falsa) == "revisao_manual"
    exe = execucao(owner_engine)
    assert exe["diagnostico"]["elemento_provavel"] == {
        "nome": "Enviar",
        "tipo": "botao",
        "alerta_envio": True,
    }
    assert len(ia_falsa.pedidos) == 1 and "submit" not in falsa.chamadas


# --- contra a página falsa ---


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
def test_fluxo_feliz_para_antes_de_finalizar(
    disparado: str,
    falsa: Falsa,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    batidas: list[str],
) -> None:
    # a página falsa traz o parágrafo fixo "Atualize seus dados." do site novo: não é modo atualizar
    assert rodar_navegador(owner_engine, falsa) == "previa_pronta"
    # R16: uma batida por passo do preparo
    passos = execucao(owner_engine)["tempos"][0]["passos"]
    assert batidas == ["excelsior"] * len(passos) and len(passos) > 3
    assert "submit" not in falsa.chamadas  # nunca clica em "Finalizar"
    linha = execucao(owner_engine)
    campos = {c["campo"]: c["valor"] for c in linha["previa"]}
    assert campos["cnpj"] == pedido()["cnpj"]
    assert campos["assessoria_nome"] == "Assessoria F"
    assert campos["banco_codigo"] == "341" and campos["banco"].startswith("341 — ")
    assert campos["pix_tipo"] == "email" and campos["pix_chave"] == "pix@exemplo.com"
    assert campos["aliquota_iss"] == "2" and campos["simples"] == "sim"
    assert campos["seguradoras_site"] == ["Porto", "Tokio Marine"]
    assert campos["especialidades"] == ["esp_res_51"] and campos["termos"] is True
    assert campos["uf"] == "ES" and campos["contato_tipo"] == "comercial"
    assert campos["razao_social"] and campos["whatsapp"] == pedido()["whatsapp"]
    # razão social e SUSEP vêm do site (somente leitura): o robô não sobrescreve
    assert campos["razao_social"] == "Nome Ficticio Ltda" and campos["susep"] == "FICT-0001"
    assert campos["conheceu"] == ["Indicação"] and campos["sem_rede_social"] is True
    assert campos["redes_sociais"] == [] and campos["outras_seguradoras"] == ""
    dados = _owner(
        owner_engine,
        "SELECT robo_dados_sha256(:t, :p)",
        t=linha["tenant_id"],
        p=linha["par_id"],
    ).scalar_one()
    assert bytes(linha["dados_sha256"]) == bytes(dados)
    assert bytes(linha["previa_sha256"]) == previa_sha256(bytes(dados), linha["previa"])
    restante = linha["expira_em"] - datetime.now(UTC)
    assert timedelta(hours=23) < restante <= timedelta(hours=24)
    # spec 024: um print por etapa preenchida e o da tela final, antes de "Finalizar"
    assert linha["prints"] == ["documento", "empresa", "fiscal_bancario", "final"]
    pasta = pasta_prints(linha["id"])
    assert sorted(a.name for a in pasta.iterdir()) == ["1.png", "2.png", "3.png", "4.png"]
    assert all((pasta / f"{n}.png").read_bytes().startswith(PNG_MAGICO) for n in range(1, 5))
    assert pasta.stat().st_mode & 0o777 == 0o700
    # calibração: tempo de cada passo, em ms, da única tentativa
    (tentativa,) = linha["tempos"]
    assert tentativa["tentativa"] == 1 and tentativa["motivo"] is None
    assert [t["passo"] for t in tentativa["passos"]] == [
        "abrir", "documento", "empresa", "assessoria", "seguradoras", "avancar_etapa3",
        "fiscal_bancario", "especialidades", "previa",
    ]  # fmt: skip
    assert all(isinstance(t["ms"], int) and t["ms"] >= 0 for t in tentativa["passos"])

    gestor = interno(equipe["gestor"]).get(f"/cadastros/pares/{disparado}/previa")
    assert gestor.status_code == 200, gestor.text
    corpo = gestor.json()
    assert corpo["situacao"] == "previa_pronta"
    assert not corpo["invalidada"] and not corpo["expirada"]
    pix = {c["campo"]: c["valor"] for c in corpo["previa"]}["pix_chave"]
    assert pix == "pix@exemplo.com"
    adm = interno(equipe["administrativo"]).get(f"/cadastros/pares/{disparado}/previa").json()
    mascarados = {c["campo"]: c["valor"] for c in adm["previa"]}
    assert mascarados["pix_chave"] == "p•••@exemplo.com" and mascarados["conta"] == "•••45"
    assert mascarados["cnpj"] == pedido()["cnpj"]
    assert _auditoria(owner_engine, "ler_previa") == 2


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
def test_cnpj_ja_cadastrado_para_sem_preencher(
    disparado: str, falsa: Falsa, owner_engine: Engine
) -> None:
    falsa.cadastrados.add(pedido()["cnpj"])
    assert rodar_navegador(owner_engine, falsa) == "ja_cadastrado"
    linha = execucao(owner_engine)
    assert linha["motivo"] == "ja_cadastrado" and linha["previa"] is None
    assert "cartao-cnpj" not in falsa.chamadas and "submit" not in falsa.chamadas


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
def test_nome_da_assessoria_lento_com_carregando_passa(
    disparado: str, falsa: Falsa, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    # escala 1:20 de "o nome chega depois de 20 s": a espera simples (1 s) não bastaria
    monkeypatch.setattr(robo, "ESPERA_NOME_MS", 1000)
    falsa.atraso_cartao = 2.0
    assert rodar_navegador(owner_engine, falsa) == "previa_pronta"
    assert falsa.chamadas.count("cartao-assessoria") == 1  # sem redigitação


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
def test_nome_da_assessoria_nunca_chega_redigita_uma_vez(
    disparado: str, falsa: Falsa, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(robo, "ESPERA_NOME_MS", 1000)
    # prazo total folgado: o aria-busy alheio ao lado do campo (página falsa) não pode segurar
    monkeypatch.setattr(robo, "ESPERA_NOME_TOTAL_MS", 60_000)
    falsa.nome_assessoria = ""
    inicio = time.monotonic()
    assert rodar_navegador(owner_engine, falsa) == "revisao_manual"
    assert time.monotonic() - inicio < 30
    assert execucao(owner_engine)["motivo"] == "assessoria_nome_vazio"
    # digitou + 1 redigitação, em cada uma das 3 tentativas (consulta lenta é transitória)
    assert falsa.chamadas.count("cartao-assessoria") == 6


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
def test_nome_da_assessoria_respeita_o_prazo_total(
    disparado: str, falsa: Falsa, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(robo, "ESPERA_NOME_MS", 1000)
    monkeypatch.setattr(robo, "ESPERA_NOME_TOTAL_MS", 2500)
    # spinner aceso o tempo todo: sem o prazo, o nome chegaria em 6 s e o preparo passaria
    falsa.atraso_cartao = 6.0
    assert rodar_navegador(owner_engine, falsa) == "revisao_manual"
    assert execucao(owner_engine)["motivo"] == "assessoria_nome_vazio"
    assert falsa.chamadas.count("cartao-assessoria") == 3  # consulta no ar: só 1 por tentativa


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
def test_nome_da_assessoria_vazio_vai_para_revisao(
    disparado: str, falsa: Falsa, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(robo, "ESPERA_NOME_MS", 1500)  # a página falsa responde na hora
    falsa.nome_assessoria = ""
    assert rodar_navegador(owner_engine, falsa) == "revisao_manual"
    linha = execucao(owner_engine)
    assert linha["motivo"] == "assessoria_nome_vazio" and linha["previa"] is None


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
def test_susep_aguardando_consulta_espera_e_passa(
    disparado: str, falsa: Falsa, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 12/12: etapa 2 ativa com "Aguardando consulta SUSEP"; o robô espera em vez de desistir
    falsa.atraso_susep = 4.0
    assert rodar_navegador(owner_engine, falsa) == "previa_pronta"
    campos = {c["campo"]: c["valor"] for c in execucao(owner_engine)["previa"]}
    assert campos["susep"] == "FICT-0001"
    assert falsa.chamadas.count("susep-etapa2") == 1  # passou de primeira


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
def test_susep_aguardando_alem_do_teto_tem_motivo_proprio_e_prints(
    disparado: str,
    falsa: Falsa,
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    equipe: dict[str, Pessoa],
) -> None:
    monkeypatch.setattr(robo, "ESPERA_SUSEP_MS", 1000)
    falsa.atraso_susep = 3.0
    assert rodar_navegador(owner_engine, falsa) == "revisao_manual"
    linha = execucao(owner_engine)
    assert linha["motivo"] == "susep_consulta_lenta"
    assert falsa.chamadas.count("susep-etapa2") == 3  # transitória: 3 tentativas
    assert [t["tentativa"] for t in linha["tempos"]] == [1, 2, 3]
    assert {t["motivo"] for t in linha["tempos"]} == {"susep_consulta_lenta"}
    # parou no passo "documento", que inclui a espera da SUSEP (teto de 1 s no teste)
    assert all(t["passos"][-1]["passo"] == "documento" for t in linha["tempos"])
    assert all(t["passos"][-1]["ms"] >= 1000 for t in linha["tempos"])
    assert "submit" not in falsa.chamadas
    # na falha: os prints já tirados mais o da tela no momento da falha
    assert linha["prints"] == ["documento", "falha"]
    pasta = pasta_prints(linha["id"])
    assert sorted(a.name for a in pasta.iterdir()) == ["1.png", "2.png"]
    resposta = interno(equipe["gestor"]).get(f"/robos/execucoes/{linha['id']}/prints/2")
    assert resposta.status_code == 200 and resposta.content.startswith(PNG_MAGICO)


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
def test_susep_consultada_e_vazia_tem_motivo_proprio_sem_repetir(
    disparado: str, falsa: Falsa, owner_engine: Engine
) -> None:
    # o placeholder "Aguardando consulta SUSEP" fica no campo: não conta como consulta no ar
    falsa.susep_numero = ""
    assert rodar_navegador(owner_engine, falsa) == "revisao_manual"
    linha = execucao(owner_engine)
    assert linha["motivo"] == "susep_vazia"
    assert falsa.chamadas.count("susep-etapa2") == 1  # dado, não lentidão: sem nova tentativa
    assert linha["prints"] == ["documento", "falha"]


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
def test_proximo_nao_e_clicado_se_o_site_avancou_sozinho(
    disparado: str, falsa: Falsa, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    from playwright.sync_api import Locator

    monkeypatch.setattr(robo, "ESPERA_GRACA_MS", 300)
    falsa.etapa1_manual, falsa.avanca_sozinho = True, 1.0
    ler_rotulo = Locator.inner_text

    def site_avanca_durante_a_leitura(self: Locator, **kwargs: Any) -> str:
        # entre ler o rótulo e clicar, o site abre a etapa 2 sozinho (corrida determinística)
        rotulo = ler_rotulo(self, **kwargs)
        self.page.wait_for_selector("#step2", state="visible")
        return rotulo

    monkeypatch.setattr(Locator, "inner_text", site_avanca_durante_a_leitura)
    assert rodar_navegador(owner_engine, falsa) == "previa_pronta"
    assert "proximo-manual" not in falsa.chamadas  # nenhum clique no "Próximo" da etapa 1


def _clique_no_proximo_da_timeout(
    monkeypatch: pytest.MonkeyPatch, durante: Callable[[Any], None]
) -> list[float]:
    """Todo clique no "Próximo" da etapa 1 estoura o prazo; devolve os prazos pedidos."""
    from playwright.sync_api import Locator

    clicar = Locator.click
    prazos: list[float] = []

    def clique(self: Locator, **kwargs: Any) -> None:
        if "#btnProximo" not in repr(self):
            return clicar(self, **kwargs)
        prazos.append(kwargs["timeout"])
        durante(self.page)
        self.page.wait_for_timeout(kwargs["timeout"])
        raise PlaywrightTimeout("clique no Próximo")

    monkeypatch.setattr(Locator, "click", clique)
    return prazos


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
def test_clique_no_proximo_com_timeout_e_etapa2_aberta_segue(
    disparado: str, falsa: Falsa, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(robo, "ESPERA_GRACA_MS", 300)
    monkeypatch.setattr(robo, "CLIQUE_PROXIMO_MS", 300)
    falsa.etapa1_manual, falsa.avanca_sozinho = True, 1.0
    prazos = _clique_no_proximo_da_timeout(
        monkeypatch, lambda page: page.wait_for_selector("#step2", state="visible")
    )
    assert rodar_navegador(owner_engine, falsa) == "previa_pronta"
    assert prazos == [300]
    assert "proximo-manual" not in falsa.chamadas


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
def test_clique_no_proximo_com_timeout_sem_etapa2_vai_para_revisao(
    disparado: str, falsa: Falsa, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(robo, "ESPERA_GRACA_MS", 300)
    monkeypatch.setattr(robo, "CLIQUE_PROXIMO_MS", 300)
    monkeypatch.setattr(robo, "ESPERA_ETAPA2_MS", 2000)
    falsa.etapa1_manual = True
    prazos = _clique_no_proximo_da_timeout(monkeypatch, lambda _page: None)
    assert rodar_navegador(owner_engine, falsa) == "revisao_manual"
    assert execucao(owner_engine)["motivo"] == "proximo_nao_clicou"
    assert len(prazos) > 1 and max(prazos) <= 300  # várias tentativas curtas, nunca o prazo todo


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
def test_etapa1_com_proximo_manual_avanca(
    disparado: str, falsa: Falsa, owner_engine: Engine
) -> None:
    falsa.etapa1_manual = True
    assert rodar_navegador(owner_engine, falsa) == "previa_pronta"
    assert "submit" not in falsa.chamadas
    assert falsa.chamadas.count("proximo-manual") == 1  # exatamente um clique, no montarEtapa2


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
def test_etapa1_proximo_desativado_vai_para_revisao(
    disparado: str, falsa: Falsa, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(robo, "TIMEOUT_MS", 1500)
    monkeypatch.setattr(robo, "ESPERA_ETAPA2_MS", 1500)
    falsa.etapa1_manual = "desativado"
    assert rodar_navegador(owner_engine, falsa) == "revisao_manual"
    assert execucao(owner_engine)["motivo"] == "segunda_etapa_nao_abriu"
    assert "proximo-manual" not in falsa.chamadas


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
def test_etapa1_botao_com_outro_texto_nao_clica(
    disparado: str, falsa: Falsa, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(robo, "ESPERA_GRACA_MS", 500)
    falsa.etapa1_manual = True
    falsa.rotulo_botao = "Confirmar envio"
    assert rodar_navegador(owner_engine, falsa) == "revisao_manual"
    assert execucao(owner_engine)["motivo"] == "botao_inesperado"
    assert "proximo-manual" not in falsa.chamadas and "submit" not in falsa.chamadas


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
def test_sem_etapa2_automatica_vai_para_revisao(
    disparado: str, falsa: Falsa, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(robo, "TIMEOUT_MS", 1500)
    monkeypatch.setattr(robo, "ESPERA_ETAPA2_MS", 1500)
    falsa.susep_invalida = True
    assert rodar_navegador(owner_engine, falsa) == "revisao_manual"
    assert execucao(owner_engine)["motivo"] == "segunda_etapa_nao_abriu"
    # transitória: a preparação inteira foi refeita 3 vezes
    assert falsa.chamadas.count("existe-cnpj") >= 3


def _passos(tentativa: dict[str, Any]) -> list[str]:
    return [t["passo"] for t in tentativa["passos"]]


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
def test_etapa1_travada_sem_consulta_recarrega_e_passa(
    disparado: str,
    falsa: Falsa,
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    sem_espera: Path,
) -> None:
    # 12/12: sem consulta no ar e sem etapa 2, o robô não espera o teto (120 s) para recarregar
    monkeypatch.setattr(robo, "ESPERA_TRAVADA_MS", 1000)
    falsa.travas = 1
    inicio = time.monotonic()
    assert rodar_navegador(owner_engine, falsa) == "previa_pronta"
    assert time.monotonic() - inicio < 30
    assert falsa.chamadas.count("existe-cnpj") == 2  # documento redigitado depois da recarga
    linha = execucao(owner_engine)
    (tentativa,) = linha["tempos"]
    assert _passos(tentativa)[:5] == ["abrir", "documento", "recarregar", "documento", "empresa"]
    # o print da recarga fica só no disco; os do banco são os de sempre
    assert linha["prints"] == ["documento", "empresa", "fiscal_bancario", "final"]
    pasta = sem_espera / str(linha["id"])
    assert (pasta / "tentativa-1-recarga.png").read_bytes().startswith(PNG_MAGICO)
    assert "submit" not in falsa.chamadas


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
def test_etapa1_com_consulta_lenta_no_ar_nao_recarrega(
    disparado: str, falsa: Falsa, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(robo, "ESPERA_TRAVADA_MS", 1000)
    falsa.atraso_susep1 = 6.0  # consulta no ar 6x o tempo de travada
    assert rodar_navegador(owner_engine, falsa) == "previa_pronta"
    assert falsa.chamadas.count("existe-cnpj") == 1
    (tentativa,) = execucao(owner_engine)["tempos"]
    assert "recarregar" not in _passos(tentativa)


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
def test_etapa1_travada_de_novo_apos_a_recarga_refaz_a_preparacao(
    disparado: str,
    falsa: Falsa,
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    sem_espera: Path,
) -> None:
    monkeypatch.setattr(robo, "ESPERA_TRAVADA_MS", 1000)
    falsa.travas = 2  # trava antes e depois da recarga; a 2ª tentativa passa
    assert rodar_navegador(owner_engine, falsa) == "previa_pronta"
    linha = execucao(owner_engine)
    primeira, segunda = linha["tempos"]
    assert primeira["motivo"] == "segunda_etapa_nao_abriu"
    assert _passos(primeira).count("recarregar") == 1  # no máximo 1 recarga por tentativa
    assert "recarregar" not in _passos(segunda) and segunda["motivo"] is None
    assert falsa.chamadas.count("existe-cnpj") == 3
    # falha da tentativa refeita: print só no disco, com o número da tentativa
    pasta = sem_espera / str(linha["id"])
    assert sorted(a.name for a in pasta.glob("tentativa-*")) == [
        "tentativa-1-falha.png",
        "tentativa-1-recarga.png",
    ]


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
def test_etapa1_travada_sempre_vai_para_revisao(
    disparado: str, falsa: Falsa, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(robo, "ESPERA_TRAVADA_MS", 1000)
    falsa.travas = 99
    assert rodar_navegador(owner_engine, falsa) == "revisao_manual"
    linha = execucao(owner_engine)
    assert linha["motivo"] == "segunda_etapa_nao_abriu"
    assert [_passos(t).count("recarregar") for t in linha["tempos"]] == [1, 1, 1]
    assert falsa.chamadas.count("existe-cnpj") == 6


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
def test_etapa1_travada_sem_tempo_no_teto_nao_recarrega(
    disparado: str, falsa: Falsa, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    # trava percebida em ~4 s; sobram ~2 s, menos que travar (1 s) + graça (3 s): desiste já
    monkeypatch.setattr(robo, "ESPERA_TRAVADA_MS", 1000)
    monkeypatch.setattr(robo, "ESPERA_ETAPA2_MS", 6000)
    falsa.travas = 99
    assert rodar_navegador(owner_engine, falsa) == "revisao_manual"
    linha = execucao(owner_engine)
    assert linha["motivo"] == "segunda_etapa_nao_abriu"
    assert all("recarregar" not in _passos(t) for t in linha["tempos"])
    assert falsa.chamadas.count("existe-cnpj") == 3  # 1 por tentativa


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
def test_etapa1_falha_de_rede_da_pagina_travada_nao_conta_apos_a_recarga(
    disparado: str, falsa: Falsa, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(robo, "ESPERA_TRAVADA_MS", 1000)
    falsa.travas, falsa.quebra_na_trava = 1, True
    assert rodar_navegador(owner_engine, falsa) == "previa_pronta"
    assert "quebrada" in falsa.chamadas
    (tentativa,) = execucao(owner_engine)["tempos"]
    assert "recarregar" in _passos(tentativa)


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
def test_etapa1_5xx_da_pagina_recarregada_e_site_fora(
    disparado: str, falsa: Falsa, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(robo, "ESPERA_TRAVADA_MS", 1000)
    falsa.travas, falsa.quebra_depois, falsa.quebrada_503 = 1, True, True
    assert rodar_navegador(owner_engine, falsa) == "revisao_manual"
    linha = execucao(owner_engine)
    assert linha["motivo"] == "site_fora"
    assert "recarregar" in _passos(linha["tempos"][0])


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
def test_sem_recarregar_o_vigia_nao_reabre_a_pagina(
    falsa: Falsa, monkeypatch: pytest.MonkeyPatch
) -> None:
    from playwright.sync_api import sync_playwright

    monkeypatch.setattr(robo, "ESPERA_TRAVADA_MS", 1000)
    monkeypatch.setattr(robo, "ESPERA_ETAPA2_MS", 6000)
    falsa.travas = 99
    snap = {"pedido": {"cnpj": pedido()["cnpj"]}, "config": {"valores_fixos": FIXOS}}
    with sync_playwright() as pw:
        navegador = pw.chromium.launch(headless=True)
        try:
            page = navegador.new_page()
            navegacoes: list[str] = []
            page.on("framenavigated", lambda f: navegacoes.append(f.url))
            page.goto(url_da(falsa))
            inicio = time.monotonic()
            with pytest.raises(robo.Parada, match="segunda_etapa_nao_abriu"):
                robo.preencher_pagina(page, snap)
            assert time.monotonic() - inicio >= 5.5  # esperou o teto, não reagiu à trava
        finally:
            navegador.close()
    assert len(navegacoes) == 1 and falsa.chamadas.count("existe-cnpj") == 1


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
def test_etapa1_recarga_reconfere_o_modo(
    disparado: str, falsa: Falsa, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(robo, "ESPERA_TRAVADA_MS", 1000)
    falsa.travas, falsa.cadastra_na_trava = 1, True
    assert rodar_navegador(owner_engine, falsa) == "ja_cadastrado"
    assert execucao(owner_engine)["motivo"] == "ja_cadastrado"
    assert falsa.chamadas.count("existe-cnpj") == 2 and "submit" not in falsa.chamadas


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
def test_especialidade_ausente_classifica_seletor(
    disparado: str, falsa: Falsa, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(robo, "TIMEOUT_MS", 1500)
    _owner(
        owner_engine,
        "UPDATE seguradora_config SET valores_fixos = CAST(:f AS jsonb)",
        f=json.dumps(FIXOS | {"especialidades": ["esp_res_99"]}),
    )
    assert rodar_navegador(owner_engine, falsa) == "revisao_manual"
    assert execucao(owner_engine)["motivo"] == "seletor"


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
@pytest.mark.parametrize("cenario", ["timeout", "site_fora"])
def test_falhas_tecnicas_no_preparo(
    disparado: str,
    falsa: Falsa,
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    cenario: str,
    sem_espera: Path,
) -> None:
    falsa.cenario = cenario
    monkeypatch.setattr(robo, "TIMEOUT_MS", 1500)
    url = url_da(falsa) + "?cenario=" + cenario
    assert (
        robo.processar_um(owner_engine, robo.preencher_no_navegador(url, "test"))
        == "revisao_manual"
    )
    linha = execucao(owner_engine)
    assert linha["motivo"] == cenario
    # falha final: trace + screenshot em <pasta>/<execucao_id>/, só para o dono
    pasta = sem_espera / str(linha["id"])
    assert (pasta / "trace.zip").is_file() and (pasta / "tela.png").is_file()
    assert pasta.stat().st_mode & 0o777 == 0o700


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
def test_erro_de_rede_na_consulta_do_documento_e_site_fora(
    disparado: str, falsa: Falsa, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(robo, "TENTATIVAS_CONSULTA", 1)
    monkeypatch.setattr(robo, "ESPERA_ETAPA2_MS", 1500)
    falsa.cenario = "consulta_cai"
    assert rodar_navegador(owner_engine, falsa) == "revisao_manual"
    assert execucao(owner_engine)["motivo"] == "site_fora"  # não modo_incerto


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
def test_preparo_barra_post_desconhecido_sem_repetir(
    disparado: str, falsa: Falsa, owner_engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    falsa.cenario = "formulario_inesperado"
    assert rodar_navegador(owner_engine, falsa) == "revisao_manual"
    linha = execucao(owner_engine)
    assert linha["motivo"] == "tela"
    assert caplog.text.count("preparo barrou requisição de formulário inesperada") == 1
    assert len(linha["tempos"]) == 1
    assert "formulario-novo" not in falsa.chamadas and "submit" not in falsa.chamadas


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
def test_medicao_do_cloudflare_nao_derruba_o_preparo(
    disparado: str, falsa: Falsa, owner_engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    falsa.cenario = "medicao_cloudflare"
    assert rodar_navegador(owner_engine, falsa) == "previa_pronta"
    assert "formulário inesperada" not in caplog.text
    assert not [c for c in falsa.chamadas if "rum" in c]


# mensagens no formato do Playwright, só para o classificador (nenhuma sai da API)
ERROS_DE_PAGINA = {
    "seletor": PlaywrightTimeout(
        'Timeout 1500ms exceeded.\nCall log:\n  - waiting for locator("#btnNovo")\n'
    ),
    "timeout": PlaywrightTimeout(
        'Timeout 1500ms exceeded.\nCall log:\n  - waiting for locator("#btnProximo")\n'
        '  - locator resolved to <button id="btnProximo" disabled>\n'
    ),
    "site_fora": PlaywrightError("net::ERR_CONNECTION_REFUSED at http://127.0.0.1/"),
    "tela": PlaywrightError("Error: Element is not an <input>, <textarea> or <select> element"),
}


@pytest.mark.parametrize("codigo", list(ERROS_DE_PAGINA))
def test_processar_um_classifica_erro_de_pagina(
    disparado: str, owner_engine: Engine, codigo: str
) -> None:
    def quebra(_: dict[str, Any]) -> list[dict[str, Any]]:
        raise ERROS_DE_PAGINA[codigo]

    assert robo.processar_um(owner_engine, quebra) == "revisao_manual"
    assert execucao(owner_engine)["motivo"] == codigo


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
def test_outras_seguradoras_preenche_o_texto(
    disparado: str, falsa: Falsa, owner_engine: Engine
) -> None:
    _owner(
        owner_engine,
        "UPDATE seguradora_config SET valores_fixos = CAST(:f AS jsonb)",
        f=json.dumps(FIXOS | {"seguradoras_site": ["Outros"], "outras_seguradoras": "Fict"}),
    )
    assert rodar_navegador(owner_engine, falsa) == "previa_pronta"
    campos = {c["campo"]: c["valor"] for c in execucao(owner_engine)["previa"]}
    assert campos["seguradoras_site"] == ["Outros"] and campos["outras_seguradoras"] == "Fict"


# --- campos novos do site sem dado no CRM: nunca inventados ---


@pytest.mark.parametrize(
    ("mudanca", "codigo"),
    [
        ({"contato_tipo": None}, "contato_tipo_ausente"),
        ({"contato_tipo": "outro"}, "contato_tipo_ausente"),
        ({"conheceu": None}, "conheceu_ausente"),
        ({"conheceu": "Indicação", "conheceu_detalhe": None}, "conheceu_detalhe_ausente"),
        ({"sem_rede_social": None}, "rede_social_ausente"),
        ({"seguradoras_site": []}, "seguradoras_site_ausente"),
        ({"seguradoras_site": ["Outros"]}, "outras_seguradoras_ausente"),
        ({"especialidades": []}, "especialidades_ausente"),
    ],
)
def test_campo_novo_sem_valor_fixo_vai_para_revisao(
    disparado: str, owner_engine: Engine, mudanca: dict[str, Any], codigo: str
) -> None:
    fixos = {k: v for k, v in (FIXOS | mudanca).items() if v is not None}
    _owner(
        owner_engine,
        "UPDATE seguradora_config SET valores_fixos = CAST(:f AS jsonb)",
        f=json.dumps(fixos),
    )
    assert robo.processar_um(owner_engine, falso) == "revisao_manual"
    linha = execucao(owner_engine)
    assert linha["motivo"] == codigo and linha["previa"] is None
    if codigo in {
        "especialidades_ausente",
        "outras_seguradoras_ausente",
        "seguradoras_site_ausente",
    }:
        assert [c["campo"] for c in linha["diagnostico"]["campos"]] == [
            codigo.removesuffix("_ausente")
        ]


def test_sem_telefone_nem_whatsapp_vai_para_revisao(
    disparado: str, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.robos.mapfre.fotografar_html", lambda _: b"print local")
    _owner(owner_engine, "UPDATE pedidos_cadastro SET telefone = NULL, whatsapp = NULL")
    assert robo.processar_um(owner_engine, falso) == "revisao_manual"
    linha = execucao(owner_engine)
    assert linha["motivo"] == "telefone_ausente"
    assert [campo["rotulo"] for campo in linha["diagnostico"]["campos"]] == ["Telefone", "WhatsApp"]
    rodada = _owner(
        owner_engine, "SELECT id, prints FROM robo_rodadas WHERE robo='excelsior'"
    ).one()
    assert rodada.prints == ["1.png"]
    assert (pasta_rodada("excelsior", rodada.id) / "1.png").is_file()


# --- fila, lease e guarda de URL (sem navegador) ---


def test_lease_concorrente(disparado: str, owner_engine: Engine) -> None:
    donos = [uuid.uuid4() for _ in range(4)]
    pegos: list[Any] = []
    fios = [
        threading.Thread(target=lambda d=d: pegos.append(robo.reivindicar(owner_engine, d)))
        for d in donos
    ]
    for f in fios:
        f.start()
    for f in fios:
        f.join()
    [primeiro] = [p for p in pegos if p is not None]
    dono_a = donos[pegos.index(primeiro)]
    assert robo.processar_um(owner_engine, falso) is None  # travada por A
    _owner(owner_engine, "UPDATE robo_execucoes SET trava_ate = now() - interval '1 second'")
    assert robo.processar_um(owner_engine, falso) == "previa_pronta"  # B assume a lease vencida
    assert not robo.concluir(owner_engine, primeiro, dono_a, "revisao_manual", "tela")  # A perdeu
    linha = execucao(owner_engine)
    assert linha["situacao"] == "previa_pronta" and linha["tentativas"] == 2


def test_tentativas_esgotadas_viram_erro(disparado: str, owner_engine: Engine) -> None:
    for _ in range(robo.MAX_TENTATIVAS):
        assert robo.reivindicar(owner_engine, uuid.uuid4()) is not None
        _owner(owner_engine, "UPDATE robo_execucoes SET trava_ate = now() - interval '1 second'")
    assert robo.reivindicar(owner_engine, uuid.uuid4()) is None
    linha = execucao(owner_engine)
    assert (linha["situacao"], linha["motivo"]) == ("erro", "tentativas")


@pytest.mark.parametrize("app_env", ["development", "test", "staging"])
def test_url_real_recusada_fora_de_producao(app_env: str) -> None:
    for url in ("https://cadastro.excelsior.example/", "http://10.0.0.5/", "file:///tmp/x"):
        with pytest.raises(UrlRecusada):
            validar_url(url, app_env)
        with pytest.raises(UrlRecusada):
            robo.preencher_no_navegador(url, app_env)
    assert not pode_requisitar("https://brasilapi.com.br/api/cnpj/v1/0", app_env)
    assert validar_url("http://127.0.0.1:9/index.html", app_env)
    assert pode_requisitar("http://localhost:9/api/existe-cnpj", app_env)


def test_producao_so_https() -> None:
    assert validar_url("https://cadastro.excelsior.example/", "production")
    with pytest.raises(UrlRecusada):
        validar_url("http://cadastro.excelsior.example/", "production")


def test_main_recusa_url_real(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EXCELSIOR_URL", "https://cadastro.excelsior.example/")
    monkeypatch.setenv("APP_ENV", "development")
    from app.settings import get_settings

    get_settings.cache_clear()
    try:
        assert robo.main(["--uma-vez"]) == 2
    finally:
        get_settings.cache_clear()


# --- prévia: expiração, invalidação, imutabilidade ---


@pytest.fixture
def pronta(disparado: str, owner_engine: Engine) -> str:
    assert robo.processar_um(owner_engine, falso) == "previa_pronta"
    return disparado


def _ler(pessoa: Pessoa, par: str) -> dict[str, Any]:
    resposta = interno(pessoa).get(f"/cadastros/pares/{par}/previa")
    assert resposta.status_code == 200, resposta.text
    return dict(resposta.json())


def test_previa_expira_em_24h(pronta: str, owner_engine: Engine, equipe: dict[str, Pessoa]) -> None:
    assert not _ler(equipe["gestor"], pronta)["expirada"]
    with owner_engine.begin() as conn:
        conn.execute(text("ALTER TABLE robo_execucoes DISABLE TRIGGER robo_previa_imutavel"))
        conn.execute(text("UPDATE robo_execucoes SET expira_em = now() - interval '1 minute'"))
        conn.execute(text("ALTER TABLE robo_execucoes ENABLE TRIGGER robo_previa_imutavel"))
    assert _ler(equipe["gestor"], pronta)["expirada"]


@pytest.mark.parametrize(
    "mudanca",
    [
        "UPDATE pedidos_cadastro SET cidade = 'Outra Cidade Ficticia'",
        "UPDATE pedido_dados_bancarios SET conta = '99999'",
        "UPDATE seguradora_config SET versao = versao + 1",
        "UPDATE pedido_aceites SET seguradoras_ciencia = '{}'",
    ],
)
def test_mudanca_nos_dados_invalida(
    pronta: str, owner_engine: Engine, equipe: dict[str, Pessoa], mudanca: str
) -> None:
    assert not _ler(equipe["gestor"], pronta)["invalidada"]
    _owner(owner_engine, mudanca)
    assert _ler(equipe["administrativo"], pronta)["invalidada"]


def test_previa_e_hash_sao_imutaveis(pronta: str, owner_engine: Engine) -> None:
    with pytest.raises(DBAPIError) as erro:
        _owner(owner_engine, "UPDATE robo_execucoes SET previa = '[]'")
    assert getattr(erro.value.orig, "sqlstate", None) == "55000"


# --- disparo: bloqueios, ACL e RLS ---


@pytest.mark.parametrize(
    ("preparo", "codigo"),
    [
        ("UPDATE pedido_seguradoras SET status = 'em_analise'", "status_invalido"),
        ("DELETE FROM pedido_aceites", "sem_aceite"),
        ("UPDATE pedido_aceites SET seguradoras_ciencia = '{bradesco}'", "sem_aceite"),
    ],
)
def test_disparo_recusado(
    par: str, owner_engine: Engine, equipe: dict[str, Pessoa], preparo: str, codigo: str
) -> None:
    _owner(owner_engine, preparo)
    resposta = interno(equipe["gestor"]).post(f"/cadastros/pares/{par}/robo")
    assert (resposta.status_code, resposta.json()) == (409, {"detail": codigo})
    assert _auditoria(owner_engine, "disparar_robo") == 0


def test_disparo_duplicado_e_outra_seguradora(
    disparado: str, portal: TestClient, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    adm = interno(equipe["administrativo"])
    assert adm.post(f"/cadastros/pares/{disparado}/robo").json() == {"detail": "ja_na_fila"}
    # seguradora sem robô (o Bradesco ganhou robô de cadastro na spec 028)
    _owner(
        owner_engine,
        "INSERT INTO seguradora_config (tenant_id, seguradora, requisitos)"
        " SELECT tenant_id, 'axa', '{\"campos\": [], \"documentos\": []}' FROM seguradora_config"
        " WHERE seguradora = 'excelsior'",
    )
    novo = portal.post("/publico/pedidos", json=pedido(cnpj="11444777000161", seguradoras=("axa",)))
    assert novo.status_code == 201, novo.text
    sem_robo = _owner(
        owner_engine, "SELECT id FROM pedido_seguradoras WHERE seguradora = 'axa'"
    ).scalar_one()
    _owner(owner_engine, "UPDATE pedido_seguradoras SET status = 'pronto_para_envio'")
    resposta = adm.post(f"/cadastros/pares/{sem_robo}/robo")
    assert resposta.json() == {"detail": "robo_indisponivel"}
    assert _auditoria(owner_engine, "disparar_robo") == 1


def test_importado_sem_aceite_fica_bloqueado_no_worker(
    disparado: str, owner_engine: Engine
) -> None:
    _owner(owner_engine, "DELETE FROM pedido_aceites")
    assert robo.processar_um(owner_engine, falso) == "bloqueado"
    assert execucao(owner_engine)["motivo"] == "sem_aceite"


def test_par_que_saiu_de_pronto_fica_bloqueado(disparado: str, owner_engine: Engine) -> None:
    _owner(owner_engine, "UPDATE pedido_seguradoras SET status = 'em_analise'")
    assert robo.processar_um(owner_engine, falso) == "bloqueado"
    assert execucao(owner_engine)["motivo"] == "status_invalido"


def test_comercial_recebe_403(pronta: str, equipe: dict[str, Pessoa]) -> None:
    comercial = interno(equipe["comercial"])
    assert comercial.post(f"/cadastros/pares/{pronta}/robo").status_code == 403
    assert comercial.get(f"/cadastros/pares/{pronta}/previa").status_code == 403


def test_rls_isola_tenant_e_app_so_por_funcao(
    pronta: str, equipe: dict[str, Pessoa], app_engine: Engine
) -> None:
    outro = interno(equipe["gestor_t2"])
    assert outro.post(f"/cadastros/pares/{pronta}/robo").status_code == 404
    assert outro.get(f"/cadastros/pares/{pronta}/previa").status_code == 404
    for sql in (
        "SELECT 1 FROM robo_execucoes",
        f"SELECT robo_snapshot(gen_random_uuid(), '{pronta}')",
        f"SELECT robo_dados_sha256(gen_random_uuid(), '{pronta}')",
    ):
        with app_engine.connect() as conn, pytest.raises(ProgrammingError):
            conn.execute(text(sql))


def test_sem_execucao_devolve_null(par: str, equipe: dict[str, Pessoa]) -> None:
    resposta = interno(equipe["gestor"]).get(f"/cadastros/pares/{par}/previa")
    assert resposta.status_code == 200 and resposta.json() is None


def test_mascara() -> None:
    assert mascarar("pix@exemplo.com") == "p•••@exemplo.com"
    assert mascarar("27900000000") == "•••00" and mascarar("6") == "•••"
    previa = [{"etapa": 2, "campo": "conta", "valor": "12345"}]
    assert previa_para("gestor", previa) == previa
    assert previa_para("administrativo", previa) == [
        {"etapa": 2, "campo": "conta", "valor": "•••45"}
    ]


# --- robustez (t207): sem navegador ---


def test_rastreadores_de_outro_host_sao_bloqueados() -> None:
    site = "cadastro.excelsior.example"
    for url in (
        "https://www.google-analytics.com/g/collect?v=2",
        "https://www.googletagmanager.com/gtag/js?id=G-X",
        "https://ad.doubleclick.net/x",
        "https://www.google.com/rmkt/collect/1",
        "https://www.google.com.br/pagead/1p-user-list/1",
        "https://z.clarity.ms/collect",
        "https://bat.bing.com/action/0",
    ):
        assert rastreador(url, site), url
    for url in (
        f"https://{site}/cdn-cgi/rum",  # mesmo host: nunca bloquear
        f"https://{site}/api/existe-cnpj",
        "https://www.google.com/recaptcha/api.js",
        "https://cdn.jsdelivr.net/npm/x.js",
        "https://notbing.com/x",
    ):
        assert not rastreador(url, site), url


def _falhar(motivos: list[str]) -> Any:
    tentativas: list[int] = []

    def tentar(n: int) -> list[dict[str, Any]]:
        tentativas.append(n)
        if motivos:
            raise robo.Parada("revisao_manual", motivos.pop(0))
        return [{"ok": True}]

    return tentar, tentativas


def test_retentativa_refaz_so_falha_transitoria() -> None:
    esperas: list[float] = []
    tentar, tentativas = _falhar(["site_fora", "timeout"])
    assert robo.com_retentativas(tentar, (10.0, 30.0), esperas.append) == [{"ok": True}]
    assert tentativas == [1, 2, 3] and esperas == [10.0, 30.0]

    tentar, tentativas = _falhar(["segunda_etapa_nao_abriu"] * 3)
    with pytest.raises(robo.Parada, match="segunda_etapa_nao_abriu"):
        robo.com_retentativas(tentar, (10.0, 30.0), esperas.append)
    assert tentativas == [1, 2, 3]

    # consultas lentas do site também são refeitas (11/12 e 12/12)
    tentar, tentativas = _falhar(["susep_consulta_lenta", "assessoria_nome_vazio"])
    assert robo.com_retentativas(tentar, (0.0, 0.0), esperas.append) == [{"ok": True}]
    assert tentativas == [1, 2, 3]

    tentar, tentativas = _falhar(["segunda_etapa_incompleta", "timeout"])
    with pytest.raises(robo.Parada, match="segunda_etapa_incompleta"):
        robo.com_retentativas(tentar, (10.0, 30.0), esperas.append)
    assert tentativas == [1]


def test_erro_de_rede_do_playwright_e_transitorio() -> None:
    chamadas: list[int] = []

    def tentar(n: int) -> list[dict[str, Any]]:
        chamadas.append(n)
        if n == 1:
            raise PlaywrightError("net::ERR_NETWORK_CHANGED at /api/existe-cnpj")
        return []

    assert robo.com_retentativas(tentar, (0.0, 0.0), lambda _: None) == []
    assert chamadas == [1, 2]


def test_pasta_de_falhas_700_e_retencao(tmp_path: Path) -> None:
    base = tmp_path / "robo-falhas"
    agora = time.time()
    velha = base / "velha"
    velha.mkdir(parents=True)
    trinta_um_dias = agora - 31 * 24 * 3600
    os.utime(velha, (trinta_um_dias, trinta_um_dias))
    recente = base / "recente"
    recente.mkdir()
    vinte_nove_dias = agora - 29 * 24 * 3600
    os.utime(recente, (vinte_nove_dias, vinte_nove_dias))
    pasta = robo.pasta_da_falha(base, "exec-1")
    assert pasta == base / "exec-1" and pasta.is_dir()
    assert pasta.stat().st_mode & 0o777 == 0o700 and base.stat().st_mode & 0o777 == 0o700
    assert not velha.exists() and recente.exists()


def test_consulta_de_leitura_so_para_consultas_de_cnpj_do_proprio_site() -> None:
    from app.robos.excelsior import consulta_de_leitura

    site = "excelsior.exemplo"
    assert consulta_de_leitura("https://excelsior.exemplo/cadastrocorretor/api/existe-cnpj", site)
    assert consulta_de_leitura("https://excelsior.exemplo/cadastrocorretor/api/susep-cnpj", site)
    assert not consulta_de_leitura("https://outro.exemplo/cadastrocorretor/api/existe-cnpj", site)
    assert not consulta_de_leitura("https://excelsior.exemplo/cadastrocorretor/api/cadastro", site)
    assert not consulta_de_leitura("https://excelsior.exemplo/cadastrocorretor/api/finalizar", site)


# --- prints da prévia (spec 024) ---

PNG_MAGICO = b"\x89PNG\r\n\x1a\n"


def falso_com_prints(snap: dict[str, Any]) -> list[dict[str, Any]]:
    robo.guardar_print("documento", PNG_MAGICO + b"etapa-1-ficticia")
    robo.guardar_print("final", PNG_MAGICO + b"final-ficticia")
    return falso(snap)


@pytest.fixture
def com_prints(disparado: str, owner_engine: Engine) -> uuid.UUID:
    assert robo.processar_um(owner_engine, falso_com_prints) == "previa_pronta"
    return uuid.UUID(str(execucao(owner_engine)["id"]))


def test_prints_para_os_internos_do_tenant(
    com_prints: uuid.UUID, disparado: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    assert execucao(owner_engine)["prints"] == ["documento", "final"]
    gestor = interno(equipe["gestor"])
    assert _ler(equipe["gestor"], disparado)["prints"] == ["documento", "final"]
    resposta = gestor.get(f"/robos/execucoes/{com_prints}/prints/2")
    assert resposta.status_code == 200, resposta.text
    assert resposta.content == PNG_MAGICO + b"final-ficticia"
    assert resposta.headers["content-type"] == "image/png"
    assert resposta.headers["cache-control"] == "no-store"
    # #370: administrativo e comercial também veem; cada abertura fica registrada
    assert _ler(equipe["administrativo"], disparado)["prints"] == ["documento", "final"]
    for papel in ("administrativo", "comercial"):
        resposta = interno(equipe[papel]).get(f"/robos/execucoes/{com_prints}/prints/1")
        assert resposta.status_code == 200
    with owner_engine.connect() as conn:
        lidos = conn.execute(
            text(
                "SELECT usuario_id, par_id::text, seguradora, print_de, print_n"
                " FROM auditoria_cadastro WHERE acao = 'ver_print_previa' ORDER BY id"
            )
        ).all()
    assert [tuple(r) for r in lidos] == [
        (equipe[papel].id, disparado, "excelsior", com_prints, n)
        for papel, n in (("gestor", 2), ("administrativo", 1), ("comercial", 1))
    ]
    outro = interno(equipe["gestor_t2"])
    assert outro.get(f"/robos/execucoes/{com_prints}/prints/1").status_code == 404
    assert gestor.get(f"/robos/execucoes/{uuid.uuid4()}/prints/1").status_code == 404
    assert gestor.get(f"/robos/execucoes/{com_prints}/prints/3").status_code == 404
    for caminho in ("prints/0", "prints/11", "prints/x", "prints/..%2F1"):
        assert gestor.get(f"/robos/execucoes/{com_prints}/{caminho}").status_code in {404, 422}
    assert gestor.get("/robos/execucoes/..%2F..%2Fetc/prints/1").status_code in {404, 422}


def test_prints_somem_com_a_previa_expirada_ou_substituida(
    com_prints: uuid.UUID, disparado: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    gestor = interno(equipe["gestor"])
    url = f"/robos/execucoes/{com_prints}/prints/1"
    assert gestor.get(url).status_code == 200
    with owner_engine.begin() as conn:
        conn.execute(text("ALTER TABLE robo_execucoes DISABLE TRIGGER robo_previa_imutavel"))
        conn.execute(text("UPDATE robo_execucoes SET expira_em = now() - interval '1 minute'"))
        conn.execute(text("ALTER TABLE robo_execucoes ENABLE TRIGGER robo_previa_imutavel"))
    assert gestor.get(url).status_code == 404
    # nova preparação do mesmo par: os prints da anterior não valem mais
    assert gestor.post(f"/cadastros/pares/{disparado}/robo").status_code == 201
    assert gestor.get(url).status_code == 404


def test_bloqueado_mantem_os_prints_parciais(disparado: str, owner_engine: Engine) -> None:
    def para_no_meio(snap: dict[str, Any]) -> list[dict[str, Any]]:
        robo.guardar_print("documento", PNG_MAGICO)
        raise robo.Parada("bloqueado", "status_invalido")

    assert robo.processar_um(owner_engine, para_no_meio) == "bloqueado"
    linha = execucao(owner_engine)
    assert linha["prints"] == ["documento"]
    assert (pasta_prints(linha["id"]) / "1.png").read_bytes() == PNG_MAGICO


def test_prints_da_previa_vao_ao_historico(com_prints: uuid.UUID, owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        rodada = conn.execute(
            text(
                "SELECT id, prints FROM robo_rodadas WHERE robo = 'excelsior'"
                " ORDER BY terminada_em DESC, id DESC LIMIT 1"
            )
        ).one()
    assert rodada.prints[:2] == ["1.png", "2.png"]
    pasta = pasta_rodada("excelsior", rodada.id)
    assert (pasta / "1.png").read_bytes() == PNG_MAGICO + b"etapa-1-ficticia"
    assert (pasta / "2.png").read_bytes() == PNG_MAGICO + b"final-ficticia"


def test_lease_perdida_durante_foto_da_parada(
    disparado: str, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    dono = uuid.uuid4()
    item = robo.reivindicar(owner_engine, dono)
    assert item is not None

    def fotografar(*_args: Any) -> bytes:
        _owner(owner_engine, "UPDATE robo_execucoes SET trava_ate = now() - interval '1 second'")
        assert robo.reivindicar(owner_engine, uuid.uuid4()) == item
        return PNG_MAGICO

    monkeypatch.setattr("app.robos.historico.fotografar_rodada", fotografar)
    assert not robo.concluir(owner_engine, item, dono, "bloqueado", "status_invalido")
    linha = execucao(owner_engine)
    assert linha["situacao"] == "rodando" and linha["prints"] is None
    assert not pasta_prints(item.id).exists()


@pytest.mark.parametrize("situacao", ["revisao_manual", "bloqueado", "ja_cadastrado"])
def test_falha_guarda_os_prints_por_24h_para_os_internos(
    disparado: str, owner_engine: Engine, equipe: dict[str, Pessoa], situacao: str
) -> None:
    def para_no_meio(snap: dict[str, Any]) -> list[dict[str, Any]]:
        robo.guardar_print("documento", PNG_MAGICO + b"etapa-1-ficticia")
        robo.guardar_print("falha", PNG_MAGICO + b"falha-ficticia")
        raise robo.Parada(situacao, "segunda_etapa_incompleta")

    assert robo.processar_um(owner_engine, para_no_meio) == situacao
    linha = execucao(owner_engine)
    assert linha["prints"] == ["documento", "falha"] and linha["expira_em"] is None
    assert _ler(equipe["gestor"], disparado)["prints"] == ["documento", "falha"]
    assert _ler(equipe["administrativo"], disparado)["prints"] == ["documento", "falha"]
    gestor = interno(equipe["gestor"])
    url = f"/robos/execucoes/{linha['id']}/prints/2"
    resposta = gestor.get(url)
    assert resposta.status_code == 200 and resposta.content == PNG_MAGICO + b"falha-ficticia"
    assert interno(equipe["comercial"]).get(url).status_code == 200
    assert interno(equipe["gestor_t2"]).get(url).status_code == 404
    _owner(owner_engine, "UPDATE robo_execucoes SET concluido_em = now() - interval '25 hours'")
    assert gestor.get(url).status_code == 404
    assert _ler(equipe["gestor"], disparado)["prints"] is None


def test_revisao_manual_traz_o_diagnostico(
    disparado: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    def para(_: dict[str, Any]) -> list[dict[str, Any]]:
        raise robo.Parada("revisao_manual", "susep_consulta_lenta")

    assert robo.processar_um(owner_engine, para) == "revisao_manual"
    diagnostico = {
        "causa": "lentidao",
        "explicacao_pt": "O campo SUSEP ainda mostrava a consulta em andamento.",
        "seletor_sugerido": None,
        "confianca": 0.4,
    }
    _owner(
        owner_engine,
        "UPDATE robo_execucoes SET diagnostico = CAST(:d AS jsonb)",
        d=json.dumps(diagnostico),
    )
    for papel in ("gestor", "administrativo"):
        corpo = _ler(equipe[papel], disparado)
        assert corpo["motivo"] == "susep_consulta_lenta"
        assert corpo["diagnostico"]["explicacao_pt"] == diagnostico["explicacao_pt"]


def test_estado_do_robo_nunca_vai_para_o_home(tmp_path: Path) -> None:
    """CRM_RAIZ do conftest: prints, falhas e uploads ficam no tmp_path de cada teste."""
    from app.publico.documentos import raiz_uploads

    for caminho in (pasta_prints(uuid.uuid4()), robo.pasta_falhas(), Path(raiz_uploads())):
        assert caminho.is_relative_to(tmp_path), caminho
        assert not caminho.is_relative_to(Path.home() / ".local/state/crm")


def test_cronometro_mede_cada_passo_ate_o_seguinte(monkeypatch: pytest.MonkeyPatch) -> None:
    relogio = iter([10.0, 10.25])
    monkeypatch.setattr(time, "monotonic", lambda: next(relogio))
    passos = robo.Cronometro()
    passos.append("abrir")
    passos.append("documento")
    assert passos == ["abrir", "documento"]
    assert passos.tempos_ms(11.5) == [
        {"passo": "abrir", "ms": 250},
        {"passo": "documento", "ms": 1250},
    ]


class RotaFalsa:
    """Só o que repassar_consulta usa de playwright Route."""

    def __init__(self, falhas: int) -> None:
        self.falhas, self.abortada, self.entregue = falhas, False, False
        self.timeouts: list[float] = []

    def fetch(self, timeout: float, max_redirects: int) -> "RotaFalsa":
        assert max_redirects == 0
        self.timeouts.append(timeout)
        if len(self.timeouts) <= self.falhas:
            raise PlaywrightError("net::ERR_NETWORK_CHANGED")
        return self

    status = 200

    def fulfill(self, response: "RotaFalsa") -> None:
        self.entregue = True

    def abort(self) -> None:
        self.abortada = True


def test_consulta_repassada_espera_a_consulta_lenta(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(time, "sleep", lambda _s: None)  # sem servidor da página falsa aqui
    rota = RotaFalsa(falhas=1)
    robo.repassar_consulta(rota)  # type: ignore[arg-type]
    assert rota.entregue and not rota.abortada
    # nunca o padrão de 30 s do route.fetch: a consulta SUSEP passa disso (12/12)
    assert all(30_000 < t <= robo.ESPERA_CONSULTA_MS for t in rota.timeouts)
    assert len(rota.timeouts) == 2

    rota = RotaFalsa(falhas=99)
    robo.repassar_consulta(rota)  # type: ignore[arg-type]
    assert rota.abortada and len(rota.timeouts) == robo.TENTATIVAS_CONSULTA

    monkeypatch.setattr(robo, "ESPERA_CONSULTA_MS", 1000)  # prazo gasto: não refaz
    rota = RotaFalsa(falhas=99)
    robo.repassar_consulta(rota)  # type: ignore[arg-type]
    assert rota.abortada and len(rota.timeouts) == 1


def test_limpar_prints_apaga_so_os_de_mais_de_24h(tmp_path: Path) -> None:
    velha, recente = pasta_prints(uuid.uuid4()), pasta_prints(uuid.uuid4())
    for pasta in (velha, recente):
        pasta.mkdir(parents=True)
        (pasta / "1.png").write_bytes(PNG_MAGICO)
    vinte_cinco_horas = time.time() - 25 * 3600
    os.utime(velha, (vinte_cinco_horas, vinte_cinco_horas))
    assert limpar_prints() == 1
    assert not velha.exists() and recente.exists()


def _historico(owner_engine: Engine) -> list[tuple[str, list[str]]]:
    with owner_engine.connect() as conn:
        linhas = conn.execute(
            text(
                "SELECT resumo, prints FROM robo_rodadas WHERE robo = 'excelsior'"
                " ORDER BY terminada_em"
            )
        ).all()
    return [(r.resumo, r.prints) for r in linhas]


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
def test_historico_da_previa_guarda_as_etapas_e_a_tela_final(
    disparado: str, falsa: Falsa, owner_engine: Engine
) -> None:
    assert rodar_navegador(owner_engine, falsa) == "previa_pronta"
    assert _historico(owner_engine) == [
        ("prévia: 1 par, previa_pronta", [f"{n}.png" for n in range(1, 6)])
    ]
    with owner_engine.connect() as conn:
        rodada = conn.execute(text("SELECT id FROM robo_rodadas")).scalar_one()
    pasta, previa = pasta_rodada("excelsior", rodada), pasta_prints(execucao(owner_engine)["id"])
    for n in range(1, 5):
        assert (pasta / f"{n}.png").read_bytes() == (previa / f"{n}.png").read_bytes()
    assert (pasta / "5.png").read_bytes().startswith(PNG_MAGICO)


def test_erro_inesperado_conclui_preparo(
    disparado: str, owner_engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    def quebra(_: dict[str, Any]) -> list[dict[str, Any]]:
        raise RuntimeError("mensagem fictícia reservada")

    assert robo.processar_um(owner_engine, quebra) == "revisao_manual"
    linha = execucao(owner_engine)
    assert (linha["motivo"], linha["trava_dono"]) == ("tela", None)
    assert "RuntimeError" in caplog.text
    assert "mensagem fictícia reservada" not in caplog.text
