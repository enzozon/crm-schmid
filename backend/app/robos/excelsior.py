"""uv run python -m app.robos.excelsior [--uma-vez] [--intervalo S]  (spec 017i, F4a)

Worker do robô Excelsior, em processo separado da API (abordagem C). Fala com a fila só pelas
funções robo_svc_* (spec 057), igual como crm_owner ou crm_robo (app.robos.conexao). Para cada
execução 'preparar' na fila:
1. reivindica com lease (trava_dono/trava_ate; FOR UPDATE SKIP LOCKED); lease vencida volta
   para a fila, até MAX_TENTATIVAS;
2. lê o snapshot do banco (robo_svc_snapshot) e o hash dele; par fora de pronto_para_envio ou sem
   aceite com a Ciência da Excelsior fica 'bloqueado';
3. abre Chromium headless próprio, sem sessão, em EXCELSIOR_URL (fora de APP_ENV=production só
   a página falsa local; toda requisição para fora do loopback é abortada);
4. confere o modo "cadastro novo" (existe-cnpj = não, sem o título "Atualize seus dados";
   o botão "Sair" aparece em todo documento validado e não indica o modo);
   CNPJ já existente para sem preencher (D2) e qualquer dúvida vai para revisão manual;
5. preenche as 3 etapas do site novo (09/12) e PARA antes de "Finalizar" (o clique é de
   app.robos.finalizar, que este mesmo processo roda para as execuções 'finalizar'
   confirmadas pelo gestor);
6. grava a prévia (campos lidos de volta da página) e o hash imutável; expira em 24 h.
   Grava também o tempo de cada passo, em ms e por tentativa (robo_execucoes.tempos), para
   calibrar as esperas com o site real.
   Tira um print da página inteira de cada etapa preenchida e da tela final, antes de "Finalizar"
   (spec 024), em $CRM_RAIZ/robo-prints/<execução>/<n>.png; só os nomes vão para o banco.
   Na falha final (revisão manual) guarda os prints já tirados e o da tela no momento da
   falha ("falha"), para o gestor ver o porquê; valem 24 h, como os da prévia.

O site faz consultas lentas (existe-cnpj, cartao-cnpj, susep-cnpj): o robô espera o estado
final de cada uma (campo preenchido, "Aguardando consulta…" sumir), com teto, em vez de checar
uma vez. Na etapa 1 um vigia recarrega a página travada (sem consulta no ar, sem etapa 2 nem
"Próximo" por ESPERA_TRAVADA_MS) e redigita o documento, no máximo RECARGAS_ETAPA2 vezes por
tentativa; o print da recarga e o da falha de cada tentativa ficam só no disco (robo-falhas).

O log leva só ids e situação: nunca dados do pedido.
"""

import argparse
import json
import logging
import os
import re
import shutil
import sys
import time
import uuid
from collections.abc import Callable, Iterable
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

from playwright.sync_api import BrowserContext, Locator, Page, Request, Route, sync_playwright
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeout
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.robos import batimento, configurar_logs, historico
from app.robos.batimento import codigo_sql, sem_acesso
from app.robos.campos import CampoComErro, descrever, diagnostico_campos, ler_campos
from app.robos.catalogo import CATALOGO
from app.robos.conexao import abrir_engine
from app.robos.diagnostico import Falha, diagnosticar_execucao
from app.robos.previa import (
    UrlRecusada,
    caminho_print,
    caminhos_prints,
    limpar_prints,
    pasta_prints,
    pode_requisitar,
    previa_sha256,
    raiz_estado,
    rastreador,
    validar_url,
)
from app.robos.saneador import retrato, retrato_numerado, seletor_do_erro, seletores_fixos
from app.settings import get_settings

log = logging.getLogger(__name__)

# finalizar refaz as 3 etapas (até ~10 min com o site lento) antes da intenção de clique
LEASE_SEGUNDOS = 900
# 3 tentativas (até ~10 min cada no pior caso) + esperas de 10 s e 30 s; preparo duplicado não envia
LEASE_PREPARAR_SEGUNDOS = 2400
MAX_TENTATIVAS = 3  # o mesmo limite de robo_svc_reivindicar
TIMEOUT_MS = 15_000  # ações locais na página (preencher, clicar): não dependem de consulta externa
ESPERA_PAGINA_MS = 60_000  # carregar a página do site
# Cada consulta externa do site (existe-cnpj, cartao-cnpj, susep-cnpj), repassada pelo Playwright:
# o route.fetch corta em 30 s por padrão e o site ficava preso em "Aguardando consulta SUSEP".
ESPERA_CONSULTA_MS = 90_000
ESPERA_NOME_MS = 45_000  # cartao-cnpj chegou a passar de 15 s em produção (11/12)
ESPERA_NOME_TOTAL_MS = 120_000  # teto de todo o passo (1ª espera + redigitação), mesmo com spinner
# existe-cnpj leva de 1 a 8 s; depois cartao-cnpj, outro existe-cnpj e susep-cnpj, e só então
# o site vai sozinho para a etapa 2. Espera por condição concreta, nunca por "networkidle"
# (Clarity e GA mandam /collect sem parar e a rede nunca fica ociosa).
ESPERA_ETAPA2_MS = 120_000
# 12/12: a etapa 1 ficou 120 s parada sem consulta no ar e passou na tentativa seguinte (normal:
# 11 a 17 s). Sem consulta, etapa 2, "Próximo" nem SUSEP "Aguardando" por esse tempo = travada.
ESPERA_TRAVADA_MS = 15_000
RECARGAS_ETAPA2 = 1  # recargas da página travada por tentativa; travou de novo = desiste
VIGIA_MS = 1_000  # de quanto em quanto o vigia confere se a página travou
ESPERA_GRACA_MS = 3_000  # quanto esperar o avanço automático antes de clicar em "Próximo"
CLIQUE_PROXIMO_MS = 3_000  # cada tentativa de clique no "Próximo" da etapa 1
# etapa 2 aberta, o campo SUSEP mostra "Aguardando consulta SUSEP" até a consulta voltar (12/12)
ESPERA_SUSEP_MS = 120_000
ESPERA_PROXIMO_MS = 30_000  # a validação do site pode segurar "Próximo" por alguns segundos
ESPERA_ETAPA3_MS = 30_000
# preparar não envia nada: falha transitória refaz a preparação inteira (nunca o finalizar).
# As consultas lentas do site também: às vezes a mesma preparação passa minutos depois (11/12).
ESPERAS_RETENTATIVA = (10.0, 30.0)
MOTIVOS_TRANSITORIOS = frozenset(
    {
        "timeout",
        "site_fora",
        "segunda_etapa_nao_abriu",
        "susep_consulta_lenta",
        "assessoria_nome_vazio",
    }
)
RETENCAO_FALHAS_SEGUNDOS = 30 * 24 * 3600
ESPECIALIDADE = re.compile(r"^esp_[a-z]+_\d+$")
CONTATO = '[name="contatos[1][{}]"]'
# Site novo (09/12): etapa 1 só o documento; a 2 tem empresa, endereço, contatos, assessoria e
# "informações comerciais"; a 3, dados fiscais, bancários, especialidades e a Ciência.
# (etapa, campo da prévia, seletor) dos campos de texto e selects, na ordem do envio
TEXTOS = (
    (1, "cnpj", "#documento"),
    (2, "razao_social", "#razaoSocial"),
    (2, "susep", "#susep"),
    (2, "inscricao_municipal", "#inscricaoMunicipal"),
    (2, "cep", "#cep"),
    (2, "logradouro", "#logradouro"),
    (2, "numero", "#numero"),
    (2, "complemento", "#complemento"),
    (2, "bairro", "#bairro"),
    (2, "cidade", "#cidade"),
    (2, "uf", "#estado"),
    (2, "contato_nome", CONTATO.format("nome")),
    (2, "contato_tipo", CONTATO.format("tipo")),
    (2, "email", CONTATO.format("email")),
    (2, "telefone", CONTATO.format("telefone")),
    (2, "whatsapp", CONTATO.format("whatsapp")),
    (2, "assessoria_documento", "#assessoriaDocumento"),
    (2, "assessoria_nome", "#assessoriaNome"),
    (2, "outras_seguradoras", "#outrasSeguradorasTexto"),
    (3, "aliquota_iss", "#aliquotaISS"),
    (3, "banco", "#banco"),
    (3, "banco_codigo", "#bancoCodigo"),
    (3, "agencia", "#agencia"),
    (3, "conta", "#conta"),
    (3, "digito", "#digito"),
    (3, "pix_tipo", "#pixTipo"),
    (3, "pix_chave", "#pixChave"),
)
# criados pelo JS do site depois da consulta do documento (#camposDinamicos): o canário não os
# procura no carregamento. Ids conferidos no cadastro.js do site (09/12).
DINAMICOS = frozenset({"#razaoSocial", "#susep", "#inscricaoMunicipal"})
CONTATO_TIPOS = ("comercial", "residencial")
# valor do checkbox "Onde conheceu a Excelsior?" -> campo de detalhe que ele abre
CONHECEU = {
    "LinkedIn": None,
    "Instagram": None,
    "Google": None,
    "Time Comercial": "#membroTimeComercial",
    "Evento": "#qualEvento",
    "Indicação": "#quemIndicou",
    "Outros": "#comoConheceuOutros",
}


class Parada(Exception):
    """Para a execução sem gravar prévia: situação final e motivo (código curto)."""

    def __init__(
        self,
        situacao: str,
        motivo: str,
        campos: list[str] | None = None,
        *,
        regra: str | None = None,
    ) -> None:
        super().__init__(motivo)
        self.situacao = situacao
        self.motivo = motivo
        self.campos = campos or []
        self.regra = regra

    def campos_com_erro(self, robo: str) -> list[CampoComErro]:
        return descrever(robo, self.motivo, self.campos, self.regra)


@dataclass(frozen=True)
class Execucao:
    id: uuid.UUID
    tenant_id: uuid.UUID
    par_id: uuid.UUID
    # quem reivindicou: as funções robo_svc_* só atendem o dono da trava viva
    dono: uuid.UUID | None = field(default=None, compare=False)
    pedido_id: uuid.UUID | None = field(default=None, compare=False)


Preencher = Callable[[dict[str, Any]], list[dict[str, Any]]]
Fotografar = Callable[[str], None]
Recarregar = Callable[[float], None]  # recarregar(timeout_ms)

# --- fila com lease ---

_REIVINDICAR = """
    SELECT id, tenant_id, par_id, pedido_id
      FROM robo_svc_reivindicar(:seguradora, 'preparar', :dono, :lease)
"""


def reivindicar(
    engine: Engine,
    dono: uuid.UUID,
    lease: int = LEASE_PREPARAR_SEGUNDOS,
    seguradora: str = "excelsior",
) -> Execucao | None:
    """Só execuções da própria seguradora: a fila (robo_execucoes) é comum aos robôs."""
    with Session(engine) as s, s.begin():
        linha = s.execute(
            text(_REIVINDICAR), {"dono": dono, "lease": lease, "seguradora": seguradora}
        ).one_or_none()
    if linha is None:
        return None
    return Execucao(linha.id, linha.tenant_id, linha.par_id, dono, linha.pedido_id)


def com_diagnostico(
    gravar: Callable[[str | None], None], diagnostico: str | None, execucao_id: uuid.UUID
) -> None:
    """O banco recusa a conclusão inteira se o diagnóstico está fora do formato: grava sem ele, para
    a execução não voltar à fila e perder o motivo real (spec 057, seção 3)."""
    try:
        gravar(diagnostico)
    except DBAPIError as erro:
        if diagnostico is None or codigo_sql(erro) != "parametro_invalido":
            raise
        log.warning("robô %s: diagnóstico recusado pelo banco, gravado sem ele", execucao_id)
        gravar(None)


class _PrintNaoSalvo(Exception):
    pass


def _fotografar_parada(
    seguradora: str, situacao: str, motivo: str | None, diagnostico: str | None
) -> bytes | None:
    robo = "bradesco_cadastro" if seguradora == "bradesco" else seguradora
    sucesso = situacao == "previa_pronta"
    info = historico.motivo_info(robo, motivo or situacao)
    explicacao = (
        info[1] if info else ("Etapa concluída." if sucesso else "A etapa foi interrompida.")
    )
    campos = ler_campos(json.loads(diagnostico)) if diagnostico else []
    return historico.capturar_png(
        lambda: historico.fotografar_rodada(
            robo, "prévia", sucesso, historico.abriu_site(), explicacao, campos
        )
    )


def concluir(
    engine: Engine,
    execucao: Execucao,
    dono: uuid.UUID,
    situacao: str,
    motivo: str | None = None,
    previa: list[dict[str, Any]] | None = None,
    dados_sha256: bytes | None = None,
    config_versao: int | None = None,
    prints: list[str] | None = None,
    tempos: list[dict[str, Any]] | None = None,
    *,
    diagnostico: str | None = None,
) -> bool:
    """Grava o resultado e os prints enquanto a lease ainda pertence ao worker."""
    hash_previa = previa_sha256(dados_sha256, previa) if previa and dados_sha256 else None
    try:
        png = None
        if not prints:
            snap, _, _ = snapshot(engine, replace(execucao, dono=dono))
            png = _fotografar_parada(snap["par"]["seguradora"], situacao, motivo, diagnostico)

        def gravar(diag: str | None, nomes: list[str] | None) -> None:
            with Session(engine) as s, s.begin():
                s.execute(
                    text(
                        "SELECT robo_svc_concluir_preparo(:id, :dono, :s, :m,"
                        " CAST(:previa AS jsonb), CAST(:dh AS bytea), CAST(:ph AS bytea),"
                        " CAST(:cv AS integer), CAST(:pr AS text[]), CAST(:tempos AS jsonb),"
                        " CAST(:diag AS jsonb))"
                    ),
                    {
                        "id": execucao.id,
                        "dono": dono,
                        "s": situacao,
                        "m": motivo,
                        "previa": json.dumps(previa) if hash_previa else None,
                        "dh": dados_sha256 if hash_previa else None,
                        "ph": hash_previa,
                        "cv": config_versao if hash_previa else None,
                        "pr": nomes,
                        "tempos": json.dumps(tempos) if tempos else None,
                        "diag": diag,
                    },
                )
                # A linha fica travada até o commit: outro worker não grava aqui.
                if png is not None and nomes and not _salvar_png(execucao.id, 1, png):
                    raise _PrintNaoSalvo

        def gravar_com_print(diag: str | None) -> None:
            try:
                gravar(diag, ["parada"] if png is not None else prints or None)
            except _PrintNaoSalvo:
                gravar(diag, None)

        com_diagnostico(gravar_com_print, diagnostico, execucao.id)
    except DBAPIError as erro:
        if codigo_sql(erro) != "lease_perdida":
            raise
        return False
    if not prints:
        historico.guardar_print_final(png, local=True)
    return True


def snapshot(engine: Engine, execucao: Execucao) -> tuple[dict[str, Any], bytes, str]:
    """(snapshot, sha256 dos dados, status atual do par). Sem a trava viva, erro lease_perdida."""
    with Session(engine) as s:
        linha = s.execute(
            text("SELECT snap, hash, status FROM robo_svc_snapshot(:id, :dono)"),
            {"id": execucao.id, "dono": execucao.dono},
        ).one()
    return linha.snap, bytes(linha.hash), linha.status


def canario_falhou(
    engine: Engine, tenant: uuid.UUID, seguradora: str = "excelsior", *, so_fixtures: bool = False
) -> bool:
    """Regra 13 (F4b): canário do tenant em falha recusa o preparar; nunca rodou não bloqueia."""
    with Session(engine) as s:
        ultimo = s.execute(
            text("SELECT situacao, fixtures_ok FROM robo_svc_canario_estado(:t, :s)"),
            {"t": tenant, "s": seguradora},
        ).one_or_none()
    if ultimo is None:
        return False
    return not ultimo.fixtures_ok if so_fixtures else ultimo.situacao == "falha"


def registrar_parada(erros: list[Parada] | None, parada: Parada) -> None:
    if erros is None:
        raise parada
    erros.append(parada)


def conferir_antes(snap: dict[str, Any], status: str, erros: list[Parada] | None = None) -> None:
    if snap["par"]["seguradora"] != "excelsior":
        registrar_parada(erros, Parada("bloqueado", "seguradora_sem_robo"))
    if status != "pronto_para_envio":
        registrar_parada(erros, Parada("bloqueado", "status_invalido"))
    if not (snap.get("aceite") or {}).get("ciencia"):
        registrar_parada(erros, Parada("bloqueado", "sem_aceite"))  # regra 14: importado sem aceite
    fixos = (snap.get("config") or {}).get("valores_fixos") or {}
    if not isinstance(fixos.get("assessoria_documento"), str):
        registrar_parada(
            erros, Parada("revisao_manual", "config_incompleta", ["assessoria_documento"])
        )
    # campos do site novo (09/12) que o CRM não tem: só de valores_fixos, nunca inventados
    if fixos.get("contato_tipo") not in CONTATO_TIPOS:
        registrar_parada(erros, Parada("revisao_manual", "contato_tipo_ausente"))
    conheceu = fixos.get("conheceu")
    if not isinstance(conheceu, str) or conheceu not in CONHECEU:
        registrar_parada(erros, Parada("revisao_manual", "conheceu_ausente"))
    elif CONHECEU[conheceu] and not isinstance(fixos.get("conheceu_detalhe"), str):
        registrar_parada(erros, Parada("revisao_manual", "conheceu_detalhe_ausente"))
    if fixos.get("sem_rede_social") is not True:
        registrar_parada(erros, Parada("revisao_manual", "rede_social_ausente"))
    if not fixos.get("seguradoras_site"):
        registrar_parada(erros, Parada("revisao_manual", "seguradoras_site_ausente"))
    if "Outros" in (fixos.get("seguradoras_site") or []) and not isinstance(
        fixos.get("outras_seguradoras"), str
    ):
        registrar_parada(erros, Parada("revisao_manual", "outras_seguradoras_ausente"))
    if not fixos.get("especialidades"):
        registrar_parada(erros, Parada("revisao_manual", "especialidades_ausente"))
    p = snap["pedido"]
    if len(re.sub(r"\D", "", str(p.get("cnpj") or ""))) != 14:
        registrar_parada(erros, Parada("revisao_manual", "formato_invalido", ["cnpj"]))
    if p.get("simples") is None:
        registrar_parada(erros, Parada("revisao_manual", "simples_ausente"))
    if not (p.get("telefone") or p.get("whatsapp")):
        registrar_parada(erros, Parada("revisao_manual", "telefone_ausente"))


# --- página ---


def _texto(valor: Any) -> str:
    return "" if valor is None else str(valor)


def _aliquota(valor: Any) -> str:
    """2 -> "2"; 2.34 -> "2,34" (formato pedido no campo)."""
    return f"{Decimal(str(valor)).normalize():f}".replace(".", ",")


def conferir_cadastro_novo(page: Page) -> None:
    """Regra 12.6: título "Atualize seus dados" visível = modo atualizar cadastro.

    Desde 09/12 a seção de contatos traz o parágrafo fixo "Atualize seus dados." também no
    cadastro novo: só o título (heading) conta. O botão "Sair" também não conta: o site abre
    sessão e mostra "Sair" para todo documento validado na SUSEP, novo ou existente
    (updateHeaderLayout e api/login no cadastro.js); o modo vem do existe-cnpj.
    """
    if page.get_by_role("heading", name="Atualize seus dados").first.is_visible():
        raise Parada("revisao_manual", "modo_atualizar")


def pasta_falhas() -> Path:
    """$CRM_RAIZ/robo-falhas (em produção ~/.local/state/crm/robo-falhas, como antes)."""
    return raiz_estado() / "robo-falhas"


# SUSEP já consultada: campos dinâmicos criados e nada "Aguardando…" no valor do campo nem num
# aviso no mesmo contêiner. O placeholder não conta: pode dizer "Aguardando…" para sempre.
# Consulta terminada com o valor vazio = "vazia" (a SUSEP não devolveu número).
ESTADO_SUSEP_JS = """() => {
    const s = document.querySelector('#susep');
    if (!s || !document.querySelector('#razaoSocial')) return 'campos';
    const caixa = s.closest('label, .form-group, .mb-3') || s.parentElement || s;
    const espera = /aguardando/i;
    if (espera.test(s.value) || espera.test(caixa.innerText || '')) return 'susep';
    return s.value.trim() ? 'pronta' : 'vazia';
}"""


def _esperar_susep(page: Page) -> None:
    """Espera a consulta SUSEP da etapa 2 terminar antes de preencher (falha de 12/12)."""
    terminou = f"['pronta', 'vazia'].includes(({ESTADO_SUSEP_JS})())"
    try:
        page.wait_for_function(terminou, timeout=ESPERA_SUSEP_MS)
        if page.evaluate(ESTADO_SUSEP_JS) == "vazia":
            # o campo pode nascer vazio por um instante antes do "Aguardando…": confirma
            page.wait_for_function(f"({ESTADO_SUSEP_JS})() === 'pronta'", timeout=ESPERA_GRACA_MS)
    except PlaywrightTimeout:
        estado = page.evaluate(ESTADO_SUSEP_JS)
        if estado == "susep":
            raise Parada("revisao_manual", "susep_consulta_lenta") from None
        if estado == "vazia":
            raise Parada("revisao_manual", "susep_vazia") from None
        raise Parada("revisao_manual", "segunda_etapa_nao_abriu") from None


def _digitar_documento(
    page: Page, cnpj: str, foto: Fotografar, timeout: float = ESPERA_CONSULTA_MS
) -> None:
    """Digita o documento e confere o modo pelo existe-cnpj (D2)."""
    with page.expect_response(
        lambda r: urlparse(r.url).path.endswith("/api/existe-cnpj"), timeout=timeout
    ) as resposta:
        page.fill("#documento", cnpj)
        foto("documento")  # antes do Tab: com ele o site consulta e avança sozinho
        page.press("#documento", "Tab")
    if resposta.value.status >= 500:  # site fora, não modo incerto
        raise Parada("revisao_manual", "site_fora")
    # Uma resposta bem formada precisa dizer explicitamente se o cadastro existe.
    try:
        existe = resposta.value.json().get("exists")
    except (ValueError, AttributeError):
        existe = None
    if existe is True:
        raise Parada("ja_cadastrado", "ja_cadastrado")
    if existe is not False:
        raise Parada("revisao_manual", "modo_incerto")


def _resta_ms(fim: float) -> float:
    # piso de 1 ms: timeout=0 no Playwright significa "sem limite"
    return max(1.0, (fim - time.monotonic()) * 1000)


@dataclass
class _Consultas:
    """Consultas do site (api/... do próprio host) em andamento, para o vigia da etapa 1."""

    no_ar: set[Request] = field(default_factory=set)
    ultima: float = 0.0  # time.monotonic() do fim da última consulta


def _esperar_etapa2(
    page: Page, alvo: Locator, proximo: Locator, fim: float, consultas: _Consultas | None
) -> bool:
    """Espera a etapa 2 (ou "Próximo") até `fim`; PlaywrightTimeout no fim do prazo.

    Com `consultas`, vigia a página: False = travada, sem consulta no ar, etapa 2, "Próximo"
    nem SUSEP "Aguardando" por ESPERA_TRAVADA_MS (contado do fim da última consulta).
    """
    parado_desde = time.monotonic()
    try:  # curta espera: se o site avançar sozinho, não há nada a clicar
        alvo.first.wait_for(state="visible", timeout=min(ESPERA_GRACA_MS, _resta_ms(fim)))
        return True
    except PlaywrightTimeout:
        pass
    while True:
        # site lento: ainda pode avançar sozinho; só clica se "Próximo" vier antes da etapa 2
        try:
            espera = _resta_ms(fim) if consultas is None else min(VIGIA_MS, _resta_ms(fim))
            alvo.or_(proximo).first.wait_for(state="visible", timeout=espera)
            return True
        except PlaywrightTimeout:
            agora = time.monotonic()
            if consultas is None or agora >= fim:
                raise
            parado_desde = max(parado_desde, consultas.ultima)
            try:
                aguardando = bool(consultas.no_ar) or page.evaluate(ESTADO_SUSEP_JS) == "susep"
            except PlaywrightError:
                aguardando = True  # contexto destruído (navegação): não é sinal de travamento
            if aguardando:
                parado_desde = agora  # consulta lenta não é travamento: vale o teto
            elif agora - parado_desde >= ESPERA_TRAVADA_MS / 1000:
                return False


def _clicar_proximo(alvo: Locator, proximo: Locator, fim: float) -> None:
    """Clica em prazos curtos: se o site avançar sozinho, o locator deixa de casar com o botão."""
    while True:
        # antes de cada tentativa: com a etapa 2 aberta, o "Próximo" levaria à etapa 3
        if alvo.first.is_visible():
            return
        try:
            proximo.click(timeout=min(CLIQUE_PROXIMO_MS, _resta_ms(fim)))
            return
        except PlaywrightTimeout:
            if time.monotonic() >= fim:
                raise Parada("revisao_manual", "proximo_nao_clicou") from None


def _consultar_documento(
    page: Page, cnpj: str, foto: Fotografar, recarregar: Recarregar | None = None
) -> None:
    """Etapa 1: o documento decide o modo (D2); nada mais é preenchido antes disso.

    Com `recarregar`, a página travada é recarregada (até RECARGAS_ETAPA2 vezes) e o documento
    redigitado, com o modo conferido de novo; travou depois disso = segunda_etapa_nao_abriu.
    """
    consultas = _Consultas()
    host = (urlparse(page.url).hostname or "").lower()

    def saiu(request: Request) -> None:
        destino = urlparse(request.url)
        if (destino.hostname or "").lower() == host and "/api/" in destino.path:
            consultas.no_ar.add(request)

    def volta(request: Request) -> None:
        if request in consultas.no_ar:
            consultas.no_ar.discard(request)
            consultas.ultima = time.monotonic()

    page.on("request", saiu)
    page.on("requestfinished", volta)
    page.on("requestfailed", volta)
    # etapa 2 aberta (ativa, mesmo com a SUSEP ainda em consulta) ou título do modo atualizar: o
    # que aparecer primeiro. :visible porque o .first pega o 1º do DOM, oculto ou não
    alvo = (
        page.locator("#step2:visible")
        .or_(page.locator("#razaoSocial:visible"))
        .or_(page.get_by_role("heading", name="Atualize seus dados"))
    )
    # layout de 10/12: o site pode parar na etapa 1 com "Próximo" liberado, sem avançar sozinho.
    proximo = page.locator("#btnProximo:enabled:visible")
    try:
        _digitar_documento(page, cnpj, foto)
        # Um prazo só para esperar (com as recargas), clicar e esperar a etapa 2.
        fim = time.monotonic() + ESPERA_ETAPA2_MS / 1000
        try:
            recargas = 0
            vigia = consultas if recarregar else None
            while not _esperar_etapa2(page, alvo, proximo, fim, vigia):
                # a recarga cabe no teto: sem tempo para travar e esperar de novo, desiste já
                sem_tempo = _resta_ms(fim) < ESPERA_TRAVADA_MS + ESPERA_GRACA_MS
                if recarregar is None or recargas == RECARGAS_ETAPA2 or sem_tempo:
                    raise Parada("revisao_manual", "segunda_etapa_nao_abriu")
                recargas += 1
                log.info("robô %s: etapa 1 travada, recarregando a página", _EXECUCAO.get())
                consultas.no_ar.clear()
                recarregar(_resta_ms(fim))
                # o print já foi tirado
                _digitar_documento(page, cnpj, lambda _nome: None, _resta_ms(fim))
            if not alvo.first.is_visible():
                if proximo.inner_text().strip().lower() != "próximo":
                    raise Parada("revisao_manual", "botao_inesperado") from None
                # logo antes do clique: se o site avançou sozinho nesse meio-tempo, não clica (o
                # "Próximo" da etapa 2 levaria à etapa 3 sem preencher nada)
                if not alvo.first.is_visible():
                    _clicar_proximo(alvo, proximo, fim)
                    alvo.first.wait_for(state="visible", timeout=_resta_ms(fim))
        except PlaywrightTimeout:
            # etapa 2 sem #step2 e com os campos ocultos até a SUSEP voltar: o motivo é a consulta
            if page.evaluate(ESTADO_SUSEP_JS) == "susep":
                raise Parada("revisao_manual", "susep_consulta_lenta") from None
            raise Parada("revisao_manual", "segunda_etapa_nao_abriu") from None
    finally:
        page.remove_listener("request", saiu)
        page.remove_listener("requestfinished", volta)
        page.remove_listener("requestfailed", volta)
    conferir_cadastro_novo(page)


def _avancar(page: Page, motivo: str) -> None:
    """O site só libera "Próximo" com a etapa válida; desativado = faltou algum obrigatório."""
    try:
        page.wait_for_selector("#btnProximo:enabled", state="visible", timeout=ESPERA_PROXIMO_MS)
    except PlaywrightTimeout:
        raise Parada("revisao_manual", motivo) from None
    page.click("#btnProximo")


def _marcar_seguradoras(page: Page, rotulos: list[Any]) -> None:
    if not page.is_visible("#seguradorasDropdown"):
        page.click("#seguradorasDisplay")
    for rotulo in rotulos:
        opcao = page.locator(".seguradora-option").filter(
            has_text=re.compile(rf"^\s*{re.escape(str(rotulo))}\s*$")
        )
        if opcao.count() != 1:
            raise Parada("revisao_manual", "seguradora_site")
        opcao.click()
    if page.is_visible("#seguradorasDropdown"):
        page.click("#seguradorasDisplay")


def _marcar_especialidade(page: Page, alvo: str) -> None:
    if not ESPECIALIDADE.match(alvo):
        raise Parada("revisao_manual", "config_incompleta")
    if not page.is_visible(f"#{alvo}"):  # abre o acordeão da categoria
        painel = page.eval_on_selector(f"#{alvo}", "e => e.closest('.accordion-collapse')?.id")
        if painel:
            page.click(f'[data-bs-target="#{painel}"]')
    page.check(f"#{alvo}")


def _carregando_nome(page: Page) -> bool:
    # só o spinner do contêiner do próprio campo: aria-busy de outro lugar não segura a espera
    pai = page.locator("#assessoriaNome").locator("xpath=..")
    return pai.locator(".spinner-border").first.is_visible()


def _esperar_nome(page: Page, fim: float) -> bool:
    """Espera o nome da assessoria; com indicador de carregamento visível, continua até `fim`."""
    while True:
        resta = (fim - time.monotonic()) * 1000
        espera = max(1.0, min(ESPERA_NOME_MS, resta))
        try:
            page.wait_for_function(
                "s => document.querySelector(s).value.trim() !== ''",
                arg="#assessoriaNome",
                timeout=espera,
            )
            return True
        except PlaywrightTimeout:
            if not _carregando_nome(page) or time.monotonic() >= fim:
                return False


def preencher_pagina(
    page: Page,
    snap: dict[str, Any],
    passos: list[str] | None = None,
    fotografar: Fotografar | None = None,
    recarregar: Recarregar | None = None,
) -> list[dict[str, Any]]:
    """passos recebe o nome de cada etapa ao começar (o último é onde parou; só para o log).

    fotografar(nome) é chamado com cada etapa preenchida, antes de avançar, e na tela final.
    recarregar() reabre a página na etapa 1 travada (sem ele, o vigia não age: espera o teto).
    """
    foto = fotografar or (lambda _nome: None)
    p = snap["pedido"]
    b = snap.get("bancario") or {}
    fixos = snap["config"]["valores_fixos"]
    passo = (passos if passos is not None else []).append

    passo("documento")

    # etapa 1: com o documento validado na SUSEP o site abre sessão e vai sozinho para a etapa 2
    # (goToStep(2) no cadastro.js); não há "Próximo" a clicar aqui
    _consultar_documento(page, p["cnpj"], foto, recarregar)
    _esperar_susep(page)
    try:
        page.wait_for_selector("#razaoSocial", state="visible")
    except PlaywrightTimeout:
        raise Parada("revisao_manual", "segunda_etapa_nao_abriu") from None

    passo("empresa")
    # etapa 2: os campos da empresa aparecem depois da consulta do documento. O site preenche
    # razão social, SUSEP e endereço (Receita/SUSEP) como somente leitura: vale o valor dele
    for campo, seletor in (
        ("razao_social", "#razaoSocial"),
        ("susep", "#susep"),
        ("inscricao_municipal", "#inscricaoMunicipal"),
        ("cep", "#cep"),
        ("logradouro", "#logradouro"),
        ("numero", "#numero"),
        ("complemento", "#complemento"),
        ("bairro", "#bairro"),
        ("cidade", "#cidade"),
    ):
        if page.is_editable(seletor):
            page.fill(seletor, _texto(p.get(campo)))
    if page.is_enabled("#estado"):
        page.select_option("#estado", value=_texto(p.get("uf")))
    page.fill(CONTATO.format("nome"), _texto(p.get("contato_nome")))
    # com CNPJ o site trava o 1º contato como "fiscal" (select desativado + hidden)
    if page.is_enabled(CONTATO.format("tipo")):
        page.select_option(CONTATO.format("tipo"), value=fixos["contato_tipo"])
    page.fill(CONTATO.format("email"), _texto(p.get("email")))
    page.fill(CONTATO.format("telefone"), _texto(p.get("telefone")))
    page.fill(CONTATO.format("whatsapp"), _texto(p.get("whatsapp")))
    passo("assessoria")
    # digitado tecla a tecla: o campo tem máscara jQuery e só consulta o nome (cartao-cnpj)
    # ao completar 14 dígitos (evento exato do site real não confirmado: input ou change, por isso
    # o Tab no fim); fill() direto passava pela máscara sem consultar
    page.fill("#assessoriaDocumento", "")
    page.locator("#assessoriaDocumento").press_sequentially(
        "".join(c for c in fixos["assessoria_documento"] if c.isdigit()), delay=30
    )
    page.press("#assessoriaDocumento", "Tab")
    fim = time.monotonic() + ESPERA_NOME_TOTAL_MS / 1000
    # o site preenche o nome sozinho; na 1ª espera sobra tempo para a redigitação
    if not _esperar_nome(page, fim - ESPERA_NOME_MS / 1000):
        # redigita só sem consulta no ar: duas cartao-cnpj sobrepostas disputariam o campo
        if not _carregando_nome(page) and not page.input_value("#assessoriaNome").strip():
            page.fill("#assessoriaDocumento", "")
            page.locator("#assessoriaDocumento").press_sequentially(
                "".join(c for c in fixos["assessoria_documento"] if c.isdigit()), delay=30
            )
            page.press("#assessoriaDocumento", "Tab")
        if not _esperar_nome(page, fim):
            raise Parada("revisao_manual", "assessoria_nome_vazio")
    passo("seguradoras")
    _marcar_seguradoras(page, fixos["seguradoras_site"])
    if "Outros" in fixos["seguradoras_site"]:
        page.fill("#outrasSeguradorasTexto", fixos["outras_seguradoras"])
    page.check(f'input[name="conheceu[]"][value="{fixos["conheceu"]}"]')
    if detalhe := CONHECEU[fixos["conheceu"]]:
        page.fill(detalhe, fixos["conheceu_detalhe"])
    page.check("#semRedeSocial")
    foto("empresa")
    passo("avancar_etapa3")
    _avancar(page, "segunda_etapa_incompleta")

    passo("fiscal_bancario")
    # etapa 3: PIS/INSS e dependentes são só de CPF; visíveis = o site tratou como CPF
    page.wait_for_selector("#simplesNacionalSim", state="visible", timeout=ESPERA_ETAPA3_MS)
    if page.is_visible("#pis_inss") or page.is_visible("#dependenteNao"):
        raise Parada("revisao_manual", "modo_cpf")
    if p.get("simples") is True:
        page.check("#simplesNacionalSim")
        page.fill("#aliquotaISS", _aliquota(p["aliquota_iss"]) if p.get("aliquota_iss") else "")
    elif p.get("simples") is False:
        page.check("#simplesNacionalNao")
    else:
        raise Parada("revisao_manual", "simples_ausente")
    if b.get("banco_codigo"):
        codigo = str(b["banco_codigo"]).zfill(3)
        page.fill("#banco", codigo)
        item = page.locator(".autocomplete-item", has_text=re.compile(rf"^{codigo} "))
        try:  # a lista do autocomplete pode chegar depois do fill: espera, não checa uma vez
            item.first.wait_for(state="visible")
        except PlaywrightTimeout:
            raise Parada("revisao_manual", "banco_nao_encontrado") from None
        if item.count() != 1:
            raise Parada("revisao_manual", "banco_nao_encontrado")
        item.click()
        if page.input_value("#bancoCodigo") != codigo:
            raise Parada("revisao_manual", "banco_nao_encontrado")
        page.fill("#agencia", _texto(b.get("agencia")))
        page.fill("#conta", _texto(b.get("conta")))
        page.fill("#digito", _texto(b.get("digito")))
    if b.get("pix_tipo"):
        page.select_option("#pixTipo", value=str(b["pix_tipo"]))
        # PIX tipo CPF/CNPJ: o site preenche a chave com o próprio documento e trava o campo
        if page.is_editable("#pixChave"):
            page.fill("#pixChave", _texto(b.get("pix_chave")))
    foto("fiscal_bancario")
    passo("especialidades")
    for alvo in fixos["especialidades"]:
        _marcar_especialidade(page, str(alvo))
    # a Ciência da Excelsior (aceite conferido antes) autoriza #termos
    page.check("#termos")
    # PARA AQUI: o clique em "Finalizar" (#btnFinalizar) é de app.robos.finalizar.
    passo("previa")
    conferir_cadastro_novo(page)
    foto("final")  # parado antes de "Finalizar"
    return ler_previa(page)


def ler_previa(page: Page) -> list[dict[str, Any]]:
    """Os campos exatamente como estão na página, isto é, como seriam enviados."""
    campos: list[dict[str, Any]] = [
        {"etapa": etapa, "campo": campo, "valor": page.input_value(seletor)}
        for etapa, campo, seletor in TEXTOS
    ]
    simples = (
        "sim"
        if page.is_checked("#simplesNacionalSim")
        else "nao"
        if page.is_checked("#simplesNacionalNao")
        else ""
    )

    def marcados(seletor: str, expr: str = "els => els.map(e => e.value)") -> Any:
        return page.eval_on_selector_all(seletor, expr)

    campos += [
        {
            "etapa": 2,
            "campo": "seguradoras_site",
            "valor": marcados(
                ".seguradora-option input:checked",
                "els => els.map(e => e.parentElement.innerText.trim())",
            ),
        },
        {"etapa": 2, "campo": "conheceu", "valor": marcados('input[name="conheceu[]"]:checked')},
        {
            "etapa": 2,
            "campo": "redes_sociais",
            "valor": marcados('input[name="redesSociais[]"]:checked'),
        },
        {"etapa": 2, "campo": "sem_rede_social", "valor": page.is_checked("#semRedeSocial")},
        {"etapa": 3, "campo": "simples", "valor": simples},
        {
            "etapa": 3,
            "campo": "especialidades",
            "valor": marcados("input.especialidade-check:checked", "els => els.map(e => e.id)"),
        },
        {"etapa": 3, "campo": "termos", "valor": page.is_checked("#termos")},
    ]
    return campos


def _motivo_pagina(erro: PlaywrightError) -> str:
    mensagem = str(erro).lower()
    if "net::err_" in mensagem:
        return "site_fora"
    if "failed to find element matching selector" in mensagem:
        return "seletor"
    if isinstance(erro, PlaywrightTimeout):
        if "waiting for locator(" in mensagem and "locator resolved to" not in mensagem:
            return "seletor"
        return "timeout"
    return "tela"


def _motivo(erro: Exception) -> str | None:
    if isinstance(erro, Parada):
        return erro.motivo
    if isinstance(erro, PlaywrightError):
        return _motivo_pagina(erro)
    return None


def com_retentativas(
    tentar: Callable[[int], list[dict[str, Any]]],
    esperas: Iterable[float] = ESPERAS_RETENTATIVA,
    dormir: Callable[[float], None] = time.sleep,
) -> list[dict[str, Any]]:
    """tentar(n), n = 1..len(esperas)+1; refaz só falha transitória (MOTIVOS_TRANSITORIOS)."""
    esperas = tuple(esperas)
    for n in range(1, len(esperas) + 2):
        try:
            return tentar(n)
        except (Parada, PlaywrightError) as erro:
            if n > len(esperas) or _motivo(erro) not in MOTIVOS_TRANSITORIOS:
                raise
            log.info("robô: %s na tentativa %d, refazendo", _motivo(erro), n)
            dormir(esperas[n - 1])
    raise AssertionError("inalcançável")


def limpar_falhas(base: Path, agora: float | None = None) -> None:
    """Apaga artefatos de falha com mais de RETENCAO_FALHAS_SEGUNDOS."""
    limite = (agora if agora is not None else time.time()) - RETENCAO_FALHAS_SEGUNDOS
    if not base.is_dir():
        return
    for pasta in base.iterdir():
        if pasta.is_dir() and pasta.stat().st_mtime < limite:
            shutil.rmtree(pasta, ignore_errors=True)


def pasta_da_falha(base: Path, execucao_id: str) -> Path:
    """<base>/<execucao_id>/ com permissão 700 (o trace pode ter dados do pedido)."""
    limpar_falhas(base)
    pasta = base / execucao_id
    pasta.mkdir(mode=0o700, parents=True, exist_ok=True)
    for nivel in (base, pasta):
        nivel.chmod(0o700)
    return pasta


# execução em curso, para nomear a pasta de artefatos (o Preencher só recebe o snapshot)
_EXECUCAO: ContextVar[uuid.UUID | None] = ContextVar("robo_execucao", default=None)
# retrato saneado da falha final, para o diagnóstico por IA depois de fechar o navegador
_FALHAS: ContextVar[list[Falha] | None] = ContextVar("robo_falhas", default=None)
# nomes das etapas já fotografadas nesta execução (o PNG n é o n-ésimo nome)
_PRINTS: ContextVar[list[str] | None] = ContextVar("robo_prints", default=None)
# tempo de cada passo, por tentativa, para calibrar as esperas com o site real
_TEMPOS: ContextVar[list[dict[str, Any]] | None] = ContextVar("robo_tempos", default=None)


class Cronometro(batimento.Passos):
    """Lista de passos (a de preencher_pagina) que anota quando cada um começou."""

    def __init__(self) -> None:
        super().__init__()
        self.inicios: list[float] = []

    def append(self, nome: str) -> None:
        super().append(nome)
        self.inicios.append(time.monotonic())

    def tempos_ms(self, fim: float) -> list[dict[str, Any]]:
        """[{passo, ms}]: cada passo dura até o começo do seguinte; o último, até `fim`."""
        limites = [*self.inicios[1:], fim]
        return [
            {"passo": nome, "ms": round((ate - de) * 1000)}
            for nome, de, ate in zip(self, self.inicios, limites, strict=True)
        ]


def _anotar_tempos(passos: Cronometro, motivo: str | None) -> None:
    tempos = _TEMPOS.get()
    if tempos is not None:
        tempos.append(
            {
                "tentativa": len(tempos) + 1,
                "motivo": motivo,
                "passos": passos.tempos_ms(time.monotonic()),
            }
        )


def fotografar_previa(page: Page, nome: str) -> None:
    png = historico.capturar_png(lambda: page.screenshot(full_page=True))
    if png is not None:
        guardar_print(nome, png)


def guardar_print(nome: str, png: bytes) -> None:
    """Grava o próximo PNG da execução em curso (pasta 700, arquivo 600: dados da corretora)."""
    execucao, prints = _EXECUCAO.get(), _PRINTS.get()
    if execucao is None or prints is None:
        return
    if _salvar_png(execucao, len(prints) + 1, png):
        prints.append(nome)


def _salvar_png(execucao: uuid.UUID, n: int, png: bytes) -> bool:
    try:
        destino = caminho_print(execucao, n)
        destino.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        for nivel in (destino.parent.parent, destino.parent):
            nivel.chmod(0o700)
        destino.touch(mode=0o600)
        destino.write_bytes(png)
    except OSError as erro:
        log.warning("robô %s: print não salvo (%s)", execucao, type(erro).__name__)
        return False
    return True


def reiniciar_prints() -> None:
    execucao, prints = _EXECUCAO.get(), _PRINTS.get()
    if execucao is not None and prints is not None:
        prints.clear()
        shutil.rmtree(pasta_prints(execucao), ignore_errors=True)


# O campo ou o botão procurado não está onde estava: a única parada em que a IA aponta um elemento
MOTIVOS_ELEMENTO = frozenset(
    {"seletor", "formulario_mudou", "campo_nao_apareceu", "botao_inesperado"}
)
# Spec 048, regra 7. Só o visível: o hCaptcha invisível fica no DOM da página normal.
LOGIN_OU_CAPTCHA = ", ".join(
    f"{alvo}:visible"
    for alvo in (
        "input[type=password]",
        "input[autocomplete=one-time-code]",
        "input[name*=captcha i]",
        "iframe[src*=captcha i][src*=challenge i]",
        "iframe[title*='captcha challenge' i]",
    )
)


def guardar_retrato(
    page: Page,
    snap: dict[str, Any],
    passo: str,
    motivo: str | None,
    erro: BaseException,
    com_texto: bool = True,
    preparo: bool = False,
) -> None:
    """Retrato saneado da página (sem valores, sem dados do par) para diagnosticar depois. No
    preparo, sem login nem captcha na tela, e numerado se a parada for por campo ou botão."""
    falhas = _FALHAS.get()
    if falhas is None:
        return
    try:
        if preparo and page.locator(LOGIN_OU_CAPTCHA).count():
            return
        html = page.content()
    except PlaywrightError:
        html = ""
    if preparo and motivo in MOTIVOS_ELEMENTO:
        arvore, elementos = retrato_numerado(html, snap, com_texto)
    else:
        arvore, elementos = retrato(html, snap, com_texto=com_texto), ()
    seletor = seletor_do_erro(erro, snap)
    falhas.append(
        Falha(passo, motivo or "tela", arvore, seletor, seletor in seletores_fixos(), elementos)
    )


def diagnosticar_falhas(engine: Engine, execucao_id: uuid.UUID, falhas: list[Falha]) -> None:
    if falhas:
        diagnosticar_execucao(engine, execucao_id, falhas[-1])


CONSULTAS_DE_LEITURA = ("/api/existe-cnpj", "/api/cartao-cnpj", "/api/susep-cnpj")
TENTATIVAS_CONSULTA = 3


def consulta_de_leitura(url: str, host_do_site: str | None) -> bool:
    """Consultas de CNPJ do próprio site: só leem, então podem ser repetidas com segurança."""
    partes = urlparse(url)
    return (partes.hostname or "").lower() == (host_do_site or "").lower() and partes.path.endswith(
        CONSULTAS_DE_LEITURA
    )


def repassar_consulta(
    route: Route, *, sessao: bool = False, bloquear_redirect: Callable[[], None] | None = None
) -> None:
    """Faz a consulta pelo Playwright, fora da pilha de rede do Chromium.

    No WSL (rede "mirrored") o Chromium aborta requisições em voo com net::ERR_NETWORK_CHANGED;
    reproduzido em 10/12 em todas as tentativas, sempre nas consultas de CNPJ.
    Uma consulta lenta não é erro de rede: todas as tentativas cabem em ESPERA_CONSULTA_MS (o
    padrão do route.fetch, 30 s, cortava a consulta SUSEP e o site ficava "Aguardando consulta").
    """
    fim = time.monotonic() + ESPERA_CONSULTA_MS / 1000
    tentativas = 1 if sessao else TENTATIVAS_CONSULTA
    for tentativa in range(1, tentativas + 1):
        resta = (fim - time.monotonic()) * 1000
        try:
            resposta = route.fetch(timeout=max(1.0, resta), max_redirects=0)
            if 300 <= resposta.status < 400:
                if bloquear_redirect:
                    bloquear_redirect()
                route.abort()
                return
            route.fulfill(response=resposta)
            return
        except PlaywrightError:
            if tentativa == tentativas or fim - time.monotonic() < 2:
                route.abort()
                return
            time.sleep(2)


def instalar_guarda(
    contexto: BrowserContext, url: str, app_env: str, *, preparo: bool = False
) -> Callable[[], None]:
    site = urlparse(url)
    prefixos = {urlparse(urljoin(url, "api/")).path, "/cadastrocorretorupd/api/"}
    sessoes = {prefixo + "login" for prefixo in prefixos}
    consultas = {
        prefixo + rota.rsplit("/", 1)[-1] for prefixo in prefixos for rota in CONSULTAS_DE_LEITURA
    }
    bloqueada = False

    def marcar_bloqueio() -> None:
        nonlocal bloqueada
        if not bloqueada:
            log.warning(
                "robô %s: preparo barrou requisição de formulário inesperada", _EXECUCAO.get()
            )
        bloqueada = True

    def guarda(route: Route) -> None:
        destino = route.request.url
        partes = urlparse(destino)
        mesmo_site = (partes.scheme, partes.netloc) == (site.scheme, site.netloc)
        if mesmo_site and partes.path == "/cdn-cgi/rum":
            # medição do Cloudflare: abortar viraria falha de rede do site
            route.fulfill(status=204)
        elif not pode_requisitar(destino, app_env) or rastreador(destino, site.hostname):
            route.abort()
        elif preparo and route.request.method not in {"GET", "HEAD", "OPTIONS"}:
            sessao = partes.path in sessoes
            if (
                mesmo_site
                and route.request.method == "POST"
                and (partes.path in consultas or sessao)
            ):
                repassar_consulta(route, sessao=sessao, bloquear_redirect=marcar_bloqueio)
            else:
                marcar_bloqueio()
                route.abort()
        elif mesmo_site and consulta_de_leitura(destino, site.hostname):
            repassar_consulta(route)
        else:
            route.continue_()

    def conferir() -> None:
        if bloqueada:
            raise Parada("revisao_manual", "tela")

    contexto.route("**/*", guarda)
    return conferir


def abrir_pagina(
    page: Page, url: str, timeout: float | None = None, *, situacao: str = "revisao_manual"
) -> None:
    limite = ESPERA_PAGINA_MS if timeout is None else min(ESPERA_PAGINA_MS, timeout)
    resposta = page.goto(url, timeout=limite)
    if resposta and resposta.status >= 500:
        raise Parada(situacao, "site_fora")


def recarregar_etapa1(page: Page, url: str, timeout: float) -> None:
    try:
        page.evaluate("() => { localStorage.clear(); sessionStorage.clear(); }")
    except PlaywrightError as erro:
        log.warning("robô %s: armazenamento não limpo (%s)", _EXECUCAO.get(), type(erro).__name__)
    page.context.clear_cookies()
    abrir_pagina(page, url, timeout)


def preencher_no_navegador(url: str, app_env: str) -> Preencher:
    validar_url(url, app_env)

    def tentar(snap: dict[str, Any], n: int, ultima: bool) -> list[dict[str, Any]]:
        with sync_playwright() as pw:
            navegador = pw.chromium.launch(headless=True)
            try:
                contexto = navegador.new_context(service_workers="block")
                contexto.set_default_timeout(TIMEOUT_MS)
                contexto.tracing.start(screenshots=True, snapshots=True)

                conferir_guarda = instalar_guarda(contexto, url, app_env, preparo=True)
                page = contexto.new_page()
                reiniciar_prints()  # nova tentativa: os prints da anterior não valem
                falha_de_rede = recarregando = False
                passos = Cronometro()

                def registrar_falha(request: Request) -> None:
                    nonlocal falha_de_rede
                    if recarregando and request.failure == "net::ERR_ABORTED":
                        return  # requisição da página antiga, abortada pela recarga
                    if request.resource_type in {"document", "xhr", "fetch"} and (
                        urlparse(request.url).netloc == urlparse(url).netloc
                    ):
                        falha_de_rede = True

                page.on("requestfailed", registrar_falha)
                page.on(
                    "response", lambda r: registrar_falha(r.request) if r.status >= 500 else None
                )

                def recarregar(timeout: float) -> None:
                    nonlocal falha_de_rede, recarregando
                    conferir_guarda()
                    _print_local(page, f"tentativa-{n}-recarga.png")
                    passos.append("recarregar")
                    # falhas da página antiga não contam; as da nova (5xx inclusive), sim
                    falha_de_rede, recarregando = False, True
                    try:
                        recarregar_etapa1(page, url, timeout)
                    finally:
                        recarregando = False
                    passos.append("documento")

                try:
                    passos.append("abrir")
                    try:
                        abrir_pagina(page, url)
                        conferir_guarda()
                        previa = preencher_pagina(
                            page,
                            snap,
                            passos,
                            lambda nome: fotografar_previa(page, nome),
                            recarregar,
                        )
                    except (Parada, PlaywrightError):
                        conferir_guarda()
                        if falha_de_rede:
                            raise Parada("revisao_manual", "site_fora") from None
                        raise
                    conferir_guarda()
                    if falha_de_rede:
                        raise Parada("revisao_manual", "site_fora")
                    _anotar_tempos(passos, None)
                    return previa
                except (Parada, PlaywrightError) as erro:
                    motivo = _motivo(erro)
                    _anotar_tempos(passos, motivo)
                    situacao = erro.situacao if isinstance(erro, Parada) else "revisao_manual"
                    # falha final: esgotou as tentativas ou não é transitória (ja_cadastrado não)
                    if situacao == "revisao_manual" and (
                        ultima or motivo not in MOTIVOS_TRANSITORIOS
                    ):
                        _print_da_falha(page)
                        guia = CATALOGO.get(f"excelsior.{motivo}") or CATALOGO.get(str(motivo))
                        if guia is None or guia.tipo == "tecnico":  # dado e recusa não vão à IA
                            guardar_retrato(page, snap, passos[-1], motivo, erro, preparo=True)
                        _guardar_falha(page, contexto, passos[-1], motivo)
                    elif situacao == "revisao_manual":  # vai ser refeita: print só no disco
                        _print_local(page, f"tentativa-{n}-falha.png")
                    raise
                finally:
                    historico.fotografar_final(page)
            finally:
                navegador.close()

    def preencher(snap: dict[str, Any]) -> list[dict[str, Any]]:
        total = len(ESPERAS_RETENTATIVA) + 1
        return com_retentativas(lambda n: tentar(snap, n, ultima=n == total), ESPERAS_RETENTATIVA)

    return preencher


def _print_da_falha(page: Page) -> None:
    """Acrescenta a página inteira no momento da falha final (spec 024)."""
    fotografar_previa(page, "falha")


def _print_local(page: Page, nome: str) -> None:
    """Print local em robo-falhas/<execução>/ (retenção de 30 dias): não vai ao
    banco. Recarga da página travada e falha de tentativa que vai ser refeita."""
    execucao = _EXECUCAO.get()
    try:
        pasta = pasta_da_falha(pasta_falhas(), str(execucao or uuid.uuid4()))
        page.screenshot(path=str(pasta / nome), full_page=True)
    except (OSError, PlaywrightError) as erro:
        log.warning("robô %s: print %s não salvo (%s)", execucao, nome, type(erro).__name__)
        return
    log.info("robô %s: print %s em %s", execucao, nome, pasta)


def _guardar_falha(page: Page, contexto: Any, passo: str, motivo: str | None) -> None:
    """Trace + screenshot da falha final; o log leva só o caminho, o passo e o motivo."""
    execucao = _EXECUCAO.get()
    try:
        pasta = pasta_da_falha(pasta_falhas(), str(execucao or uuid.uuid4()))
        page.screenshot(path=str(pasta / "tela.png"), full_page=True)
        contexto.tracing.stop(path=str(pasta / "trace.zip"))
    except (OSError, PlaywrightError) as erro:
        log.warning("robô %s: artefatos não salvos (%s)", execucao, type(erro).__name__)
        return
    log.warning("robô %s: parou no passo %s (%s); artefatos em %s", execucao, passo, motivo, pasta)


# --- ciclo ---


@batimento.durante("excelsior")
def processar_um(engine: Engine, preencher: Preencher, dono: uuid.UUID | None = None) -> str | None:
    """Situação final da execução, 'lease_perdida', ou None se a fila está vazia."""
    dono = dono or uuid.uuid4()
    execucao = reivindicar(engine, dono)
    if execucao is None:
        return None
    inicio = datetime.now(UTC)
    previa: list[dict[str, Any]] | None = None
    campos_erro: list[CampoComErro] = []
    marca = _EXECUCAO.set(execucao.id)
    falhas: list[Falha] = []
    marca_falhas = _FALHAS.set(falhas)
    prints: list[str] = []
    marca_prints = _PRINTS.set(prints)
    tempos: list[dict[str, Any]] = []
    marca_tempos = _TEMPOS.set(tempos)
    try:
        snap, dados_sha256, status = snapshot(engine, execucao)
        if canario_falhou(engine, execucao.tenant_id):
            raise Parada("bloqueado", "canario_falhou")
        conferir_antes(snap, status)
        previa = preencher(snap)
        situacao, motivo = "previa_pronta", None
    except Parada as parada:
        situacao, motivo, previa = parada.situacao, parada.motivo, None
        campos_erro = parada.campos_com_erro("excelsior")
    except PlaywrightError as erro:
        log.warning("robô %s: falha na página (%s)", execucao.id, type(erro).__name__)
        situacao, motivo, previa = "revisao_manual", _motivo_pagina(erro), None
    except Exception as erro:  # noqa: BLE001 — a execução de preparo precisa ser concluída
        log.warning("robô %s: falha no preparo (%s)", execucao.id, codigo_sql(erro))
        if sem_acesso(erro):
            raise  # o defeito é do banco: o pedido não vai para a revisão manual por isso
        situacao, motivo, previa = "revisao_manual", "tela", None
    finally:
        _EXECUCAO.reset(marca)
        _FALHAS.reset(marca_falhas)
        _PRINTS.reset(marca_prints)
        _TEMPOS.reset(marca_tempos)
    ok = concluir(
        engine,
        execucao,
        dono,
        situacao,
        motivo,
        previa,
        dados_sha256 if previa else None,
        snap["config"]["versao"] if previa else None,
        prints,
        tempos,
        diagnostico=diagnostico_campos("excelsior", motivo, campos_erro),
    )
    historico.registrar_execucao(
        engine,
        execucao.tenant_id,
        "excelsior",
        inicio,
        "prévia",
        situacao if ok else "lease_perdida",
        motivo if ok else None,
        campos_erro if ok else [],
        par_id=execucao.par_id,
        pedido_id=execucao.pedido_id,
        execucao=execucao.id,
        dono=dono,
        previa=caminhos_prints(execucao.id, prints) if ok else (),
    )
    if not ok:
        log.warning("robô %s: lease perdida, resultado descartado", execucao.id)
        return "lease_perdida"
    if previa is None:
        diagnosticar_falhas(engine, execucao.id, falhas)
    log.info("robô %s: %s", execucao.id, situacao if motivo is None else f"{situacao} ({motivo})")
    if tempos:  # só nomes de passo e ms: nada do pedido
        log.info("robô %s: tempos %s", execucao.id, json.dumps(tempos))
    return situacao


def main(argv: list[str] | None = None) -> int:
    configurar_logs()
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--uma-vez", action="store_true", help="esvazia a fila e sai")
    parser.add_argument("--intervalo", type=float, default=30.0)
    args = parser.parse_args(argv)
    settings = get_settings()
    engine = abrir_engine(settings.migration_database_url)
    if engine is None:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    from app.robos import canario, finalizar
    from app.robos.batimento import bater

    url = os.environ.get("EXCELSIOR_URL", "")
    try:
        verificar = canario.verificar_no_navegador(url, settings.app_env)
        preencher = preencher_no_navegador(url, settings.app_env)
        finalizador = finalizar.finalizar_no_navegador(url, settings.app_env)
    except UrlRecusada as erro:
        print(f"EXCELSIOR_URL recusada: {erro}", file=sys.stderr)
        return 2
    limpar_falhas(pasta_falhas())  # retenção de 30 dias vale mesmo sem falha nova
    limpar_prints()
    try:
        ultima_batida, estado = float("-inf"), "ok"
        # etapas em que faltou permissão: só um trabalho que passou por ela as tira
        negadas: set[str] = set()
        while True:
            etapa = "canario"
            try:
                if time.monotonic() - ultima_batida >= 60:
                    bater(engine, "excelsior", estado)
                    limpar_prints()  # prévia vale 24 h; os prints dela também
                    ultima_batida = time.monotonic()
                canario_processado = canario.consumir_pedido(engine, verificar)
                if canario_processado:
                    negadas.discard("canario")
                etapa = "preparo"
                preparado = processar_um(engine, preencher)
                if preparado not in (None, "lease_perdida"):
                    negadas -= {"canario", "preparo"}
                etapa = "envio"
                finalizado = finalizar.processar_um(engine, finalizador)
                if finalizado == "enviado":  # só ele passa por todas as funções do envio
                    negadas -= {"canario", "envio"}
            except Exception as erro:  # noqa: BLE001 — recupera na próxima volta
                log.warning("robô excelsior: volta do laço falhou (%s)", codigo_sql(erro))
                if sem_acesso(erro):  # não é fila vazia: o painel mostra o robô em erro
                    negadas.add(etapa)
                    ultima_batida, estado = float("-inf"), "erro"
                if args.uma_vez:
                    return 1
                time.sleep(args.intervalo)
                continue
            if estado == "erro" and not negadas:
                ultima_batida, estado = float("-inf"), "ok"
            if canario_processado or preparado is not None or finalizado is not None:
                continue
            if args.uma_vez:
                return 0
            time.sleep(args.intervalo)
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
