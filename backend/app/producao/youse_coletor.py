"""python -m app.producao.youse_coletor --meses AAAA-MM[,AAAA-MM...] [--pode-entrar]  (spec 059)

Coleta a produção da Youse numa aba própria do Chrome dos robôs (9224) e grava o pacote que o CRM
importa em ~/.local/state/crm/youse-coleta. Só lê o portal e fecha só a própria aba.

Sem banco: roda sem MIGRATION_DATABASE_URL e DATABASE_URL. A trava `chrome-9224` fica com quem
chama (o gravador, parte 3 da spec): este processo NÃO a pega. Fora de APP_ENV=production só abre
o portal falso local.

Sessão caída devolve `login_necessario`, sem clicar. Com --pode-entrar há no máximo um envio do
formulário que o próprio Chrome preencheu; quem chama já reservou o login do dia. Nunca lê nem
digita senha. A saída é uma linha JSON só com código, meses e contagens.
"""

import argparse
import json
import os
import shutil
import signal
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlsplit

from bot_youse_renda import relatorios
from bot_youse_renda.contrato_crm import CARDS_DINHEIRO, FUSO, LoteYouse, MesYouse
from bot_youse_renda.relatorios import (
    SELETORES,
    Baixar,
    CardsInstaveis,
    ErroPortal,
    filtrar,
    janela,
    ler_assessoria,
    ler_cards,
)
from bot_youse_renda.rodada import (
    Mes,
    com_tentativas,
    gravar_pacote,
    meses_da_rodada,
    meses_explicitos,
    montar_mes,
    ultimo_dia,
)
from playwright.async_api import BrowserContext, Route
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page
from playwright.sync_api import TimeoutError as PlaywrightTimeout
from pydantic import ValidationError

from app.cadastros import codigo_email
from app.cadastros.drive_legados import FalhaDrive, contexto_chrome
from app.cadastros.listas import (
    _CAPTCHA_VISIVEL,
    CAMPO_SENHA,
    FalhaLista,
    entrar_youse,
    motivo_login,
)
from app.cadastros.vistoria import _PORTAL as PORTAL
from app.robos import youse as robo
from app.robos.excelsior import Parada
from app.robos.previa import pode_requisitar, validar_url
from app.settings import get_settings

PASTA = Path.home() / ".local/state/crm/youse-coleta"
# A mesma pasta, como o Chrome (Windows) e como o WSL a enxergam
DL_WIN = os.environ.get("CRM_YOUSE_DL_WIN", r"C:\Users\user\Downloads\crm-youse")
DL = Path(os.environ.get("CRM_YOUSE_DL", "/mnt/c/Users/user/Downloads/crm-youse"))
PREFIXO = "coleta-"  # subpasta de cada download: só o que é nosso é apagado
ESPERAS: tuple[float, ...] = (30, 120)  # segundos entre as tentativas de um mês (3 no total)
TELA_MS = 60_000
ABERTURA_MS = 20_000
DOWNLOAD_MS = 180_000
PASSO_MS = 500
PRAZO_S = 25 * 60  # rodada inteira, login incluído
MAX_DIAS = 10  # máximo de dias por rodada (spec 066, parte 5)
COGNITO = "cognito-idp.sa-east-1.amazonaws.com"  # a região que o portal usa
# A rota da aba não vale para popup: nada abre aba nova.
# `_self` fica na própria aba, sob a guarda: é assim que o portal abre o CSV.
# shortcut: link fora do documento e form.submit() escapam; o evento "popup" fecha e para a rodada
SEM_POPUP = """
window.open = (url, alvo) => {
  if (url && alvo === '_self') location.assign(url);
  return null;
};
for (const tipo of ['click', 'auxclick', 'submit'])
  addEventListener(tipo, (e) => {
    const alvo = e.target.closest?.('a, area, form');
    if (alvo) alvo.target = '_self';
  }, true);
"""
TITULO = "h1:has-text('Relatórios')"
# `filtrar` procura a consulta entre as requisições da página: o padrão guarda só as 250 primeiras
SEM_LIMITE_DE_REGISTRO = "performance.setResourceTimingBufferSize(10000);"


class FalhaColeta(RuntimeError):
    """Não adianta tentar de novo. A mensagem é só um código."""


@dataclass
class Resultado:
    codigo: str
    meses: list[str] = field(default_factory=list)
    publicaveis: int = 0
    nao_conferem: dict[str, list[str]] = field(default_factory=dict)
    perdidos: dict[str, str] = field(default_factory=dict)  # mês antigo que falhou -> motivo
    dias: list[str] | None = None
    dias_perdidos: dict[str, str] | None = None


def _saida(resultado: Resultado) -> dict[str, Any]:
    dados = asdict(resultado)
    if resultado.dias is None:
        dados.pop("dias", None)
    if resultado.dias_perdidos is None:
        dados.pop("dias_perdidos", None)
    return dados


def _motivo(erro: Exception) -> str:
    """Código sem conteúdo da tela nem dos relatórios."""
    if isinstance(erro, (FalhaColeta, ErroPortal, FalhaLista, Parada)):
        return str(erro)
    if isinstance(erro, FalhaDrive):
        return "navegador_fora"
    if isinstance(erro, PlaywrightTimeout):
        return "tempo_esgotado"
    if isinstance(erro, PlaywrightError):
        return "erro_portal"
    if isinstance(erro, ValidationError):
        return "leitura_invalida"
    return f"erro:{type(erro).__name__}"


def _sem_popup(popups: list[Any]) -> None:
    if popups:
        raise FalhaColeta("popup_bloqueado")


def _no_prazo(prazo: float) -> None:
    if time.monotonic() >= prazo:
        raise FalhaColeta("prazo_esgotado")  # não é `ErroPortal`: não há nova tentativa


# --- login ---


def _destino_de_login(url: str) -> bool:
    host = urlsplit(url).hostname or ""
    return host in (urlsplit(PORTAL).hostname, "youse.com.br", COGNITO) or host.endswith(
        ".youse.com.br"
    )


async def _entrar_na_aba(contexto: BrowserContext, app_env: str) -> bool:
    async def guarda(rota: Route) -> None:
        # o login é um POST comum: a guarda de leitura o barraria. Escrita continua barrada
        pedido = rota.request
        classe = robo.operacao(cast(Any, pedido))
        destino = pedido.method in ("GET", "HEAD", "OPTIONS") or _destino_de_login(pedido.url)
        if (
            pode_requisitar(pedido.url, app_env)
            and destino
            and classe in (None, "consulta", "outro")
        ):
            await rota.continue_()
        else:
            await rota.abort()

    popups: list[Any] = []

    async def fechar(popup: Any) -> None:
        popups.append(popup)
        await popup.close()

    pagina = await contexto.new_page()
    try:
        await pagina.add_init_script(SEM_POPUP)
        pagina.on("popup", fechar)
        await pagina.route("**/*", guarda)
        try:
            resposta = await pagina.goto(
                f"{PORTAL}/relatorios", wait_until="domcontentloaded", timeout=TELA_MS
            )
        except PlaywrightTimeout:
            raise FalhaColeta("tela_lenta") from None
        except PlaywrightError:
            raise FalhaColeta("site_fora") from None
        if resposta and resposta.status >= 400 and resposta.status != 401:
            raise FalhaColeta("site_fora")
        titulo = pagina.locator(TITULO).first
        definida = titulo.or_(pagina.locator(f"{CAMPO_SENHA}, {_CAPTCHA_VISIVEL}")).first
        try:
            await definida.wait_for(timeout=ABERTURA_MS)
        except PlaywrightTimeout:
            # tela de código não tem senha: quem dá o motivo é `entrar_youse`
            if not motivo_login(await pagina.locator("body").inner_text()):
                raise FalhaColeta("tela_lenta") from None
        # requisições de um service worker escapariam da rota
        if await pagina.evaluate("() => Boolean(navigator.serviceWorker?.controller)"):
            raise FalhaColeta("requisicao_inesperada")
        if await titulo.is_visible():
            return False
        try:
            await entrar_youse(pagina, PORTAL, lambda: None)
        except PlaywrightError:
            raise FalhaColeta("login_recusado") from None
        return True
    finally:
        await pagina.close()
        _sem_popup(popups)


def _entrar(app_env: str) -> bool:
    """True se enviou o formulário. Roda antes da sessão síncrona: `entrar_youse` é async."""
    with contexto_chrome() as (contexto, runner):
        return runner.run(_entrar_na_aba(contexto, app_env))


# --- download ---


def _limpar_downloads() -> None:
    for sobra in DL.glob(f"{PREFIXO}*"):
        shutil.rmtree(sobra, ignore_errors=True)


def _esperar_arquivo(page: Page, pasta: Path, prazo: float) -> Path:
    anterior = 0
    for _ in range(DOWNLOAD_MS // PASSO_MS):
        _no_prazo(prazo)
        page.wait_for_timeout(PASSO_MS)
        itens = list(pasta.iterdir())
        # o Chrome reserva o nome final com um arquivo vazio ao lado do .crdownload
        if len(itens) != 1 or itens[0].suffix in (".crdownload", ".tmp"):
            continue
        try:
            tamanho = itens[0].stat().st_size
        except FileNotFoundError:
            continue
        if tamanho and tamanho == anterior:
            return itens[0]
        anterior = tamanho
    raise ErroPortal("download_nao_terminou")


@contextmanager
def _downloads(page: Page, prazo: float) -> Iterator[Baixar]:
    """Os arquivos descem numa pasta do Windows, como no coletor do Bradesco. Cada download tem
    a sua subpasta: um arquivo atrasado nunca é tomado pelo seguinte."""
    navegador = page.context.browser
    assert navegador is not None
    cdp = navegador.new_browser_cdp_session()
    separador = "\\" if "\\" in DL_WIN else "/"

    def baixar(clicar: Any, destino: Path) -> None:
        _no_prazo(prazo)
        try:
            DL.mkdir(parents=True, exist_ok=True)
            pasta = Path(tempfile.mkdtemp(prefix=PREFIXO, dir=DL))
            cdp.send(
                "Browser.setDownloadBehavior",
                {"behavior": "allow", "downloadPath": f"{DL_WIN}{separador}{pasta.name}"},
            )
            clicar()
            shutil.copyfile(_esperar_arquivo(page, pasta, prazo), destino)
        except OSError:  # arquivo preso em /mnt/c: falha só deste mês, com nova tentativa
            raise ErroPortal("download_falhou") from None
        shutil.rmtree(pasta, ignore_errors=True)

    _limpar_downloads()
    try:
        yield baixar
    finally:
        with suppress(PlaywrightError):
            cdp.send("Browser.setDownloadBehavior", {"behavior": "default"})
        _limpar_downloads()


# --- coleta ---


def _pede_login(page: Page) -> bool:
    return (
        robo._tela_login(page)
        or page.locator(_CAPTCHA_VISIVEL).count() > 0
        or motivo_login(page.locator("body").inner_text()) is not None
    )


def _abrir_relatorios(page: Page, sem_sessao: str) -> None:
    try:
        robo._ir(page, f"{PORTAL}/relatorios")
    except Parada as erro:
        if erro.motivo == "sem_login":
            raise FalhaColeta(sem_sessao) from None
        raise ErroPortal(erro.motivo) from None
    for _ in range(ABERTURA_MS // PASSO_MS):
        if (
            page.locator(TITULO).first.is_visible()
            and page.locator(SELETORES["data_inicial"]).first.is_visible()
            # ao abrir, o portal consulta sozinho o mês corrente: filtrar antes do fim se perde
            and "Carregando..." not in page.locator("body").inner_text()
        ):
            return
        if _pede_login(page):
            raise FalhaColeta(sem_sessao)
        page.wait_for_timeout(PASSO_MS)
    raise ErroPortal("tela_inesperada")


def _coletar_mes(
    page: Page, mes: Mes, pasta: Path, baixar: Baixar, sem_sessao: str, prazo: float
) -> MesYouse:
    def preparar() -> None:
        _no_prazo(prazo)
        _abrir_relatorios(page, sem_sessao)
        primeiro, ultimo = janela(page)
        if mes[0] < primeiro or mes[1] > ultimo:
            raise FalhaColeta("fora_da_janela")

    pronto = montar_mes(com_tentativas(page, mes, pasta, baixar, preparar, ESPERAS), mes[2])
    # relatório fora do formato é falha de leitura, não mês que não confere (regra 13)
    for falha in pronto.regras_falhas:
        if falha.startswith("csv:"):
            raise FalhaColeta(falha)
    return pronto


def _nome(mes: date) -> str:
    return f"{mes:%Y-%m}"


def _dias_explicitos(texto: str, ref: date) -> list[date]:
    """Mantém a prioridade do pedido e elimina duplicatas."""
    partes = [p.strip() for p in texto.split(",")]
    if not texto.strip() or any(not p for p in partes):
        raise ValueError("dia_invalido")
    dias = []
    for parte in partes:
        dia = date.fromisoformat(parte)
        if dia > ref:
            raise ValueError("dia_futuro")
        dias.append(dia)
    return list(dict.fromkeys(dias))


def _coletar_dia(
    page: Page, dia: date, sem_sessao: str, prazo: float, aberta: bool
) -> tuple[dict[str, Decimal | int], bool]:
    """Lê os cards de um único dia duas vezes e só aceita valores iguais."""
    for tentativa in range(1, relatorios.TENTATIVAS + 1):
        _no_prazo(prazo)
        try:
            if not aberta:
                _abrir_relatorios(page, sem_sessao)
                aberta = True
            primeiro, ultimo = janela(page)
            if not primeiro <= dia <= ultimo:
                raise FalhaColeta("fora_da_janela")
            filtrar(page, dia, dia)
            _no_prazo(prazo)
            antes = ler_cards(page)
            page.wait_for_timeout(relatorios.ASSENTAR_MS)
            depois = ler_cards(page)
            if depois == antes:
                return depois, True
            if tentativa < relatorios.TENTATIVAS:
                aberta = False
                page.wait_for_timeout(relatorios.ASSENTAR_MS)
        except (PlaywrightError, ErroPortal):
            if _pede_login(page):
                raise FalhaColeta(sem_sessao) from None
            if tentativa >= relatorios.TENTATIVAS:
                raise
            aberta = False
            page.wait_for_timeout(relatorios.ASSENTAR_MS)
    raise CardsInstaveis()


def _formatar_cards_dia(cards: dict[str, Decimal | int]) -> dict[str, str]:
    return {
        nome: (
            f"{Decimal(valor).quantize(Decimal('0.01'))}" if nome in CARDS_DINHEIRO else str(valor)
        )
        for nome, valor in cards.items()
    }


def _gravar_dias_json(pasta: Path, carimbo: datetime, dias: dict[str, dict[str, str]]) -> Path:
    pasta.mkdir(mode=0o700, parents=True, exist_ok=True)
    destino = pasta / f"dias-{carimbo.astimezone(FUSO):%Y%m%d-%H%M%S}.json"
    parcial = destino.with_suffix(".parcial")
    parcial.touch(mode=0o600)
    parcial.write_text(json.dumps(dias, ensure_ascii=False, sort_keys=True))
    return parcial.replace(destino)


def _coletar_dias(
    page: Page,
    dias_pedidos: list[date],
    sem_sessao: str,
    prazo: float,
    popups: list[Any],
    *,
    aberta: bool,
    falhar_se_vazio: bool,
) -> tuple[dict[str, dict[str, str]], dict[str, str], str | None]:
    lidos: dict[str, dict[str, str]] = {}
    perdidos: dict[str, str] = {}
    tentados = 0
    erro_fatal: str | None = None
    for dia in dias_pedidos:
        if tentados >= MAX_DIAS:
            break
        if time.monotonic() >= prazo:
            perdidos[dia.isoformat()] = "prazo_esgotado"
            if falhar_se_vazio and not lidos:
                erro_fatal = "prazo_esgotado"
            break
        try:
            cards, aberta = _coletar_dia(page, dia, sem_sessao, prazo, aberta)
            lidos[dia.isoformat()] = _formatar_cards_dia(cards)
            tentados += 1
        except (FalhaColeta, ErroPortal, PlaywrightError, ValidationError) as erro:
            motivo = _motivo(erro)
            perdidos[dia.isoformat()] = motivo
            if motivo == "fora_da_janela":
                continue
            if motivo in ("prazo_esgotado", sem_sessao):
                if falhar_se_vazio and not lidos:
                    erro_fatal = motivo
                break
            tentados += 1
            aberta = False
        if popups:
            lidos.pop(dia.isoformat(), None)  # como nos meses: com popup a leitura não vale
            perdidos.setdefault(dia.isoformat(), "popup_bloqueado")
            if falhar_se_vazio and not lidos:
                erro_fatal = "popup_bloqueado"
            break
    return lidos, perdidos, erro_fatal


def coletar(
    texto_meses: str | None = None,
    pode_entrar: bool = False,
    texto_dias: str | None = None,
) -> Resultado:
    ref = ultimo_dia()
    if texto_meses is None and texto_dias is None:
        raise FalhaColeta("mes_invalido")
    pedidos: list[Mes] = []
    if texto_meses is not None:
        try:
            pedidos = sorted(set(meses_explicitos(texto_meses, ref)))
        except ValueError:
            raise FalhaColeta("mes_invalido") from None
        principais = meses_da_rodada(ref)
        pedidos.sort(key=lambda m: m not in principais)  # os principais primeiro (regra 11)
    else:
        principais = []

    dias_pedidos: list[date] = []
    if texto_dias is not None:
        try:
            dias_pedidos = _dias_explicitos(texto_dias, ref)
        except ValueError:
            raise FalhaColeta("dia_invalido") from None

    prazo = time.monotonic() + PRAZO_S
    app_env = get_settings().app_env
    validar_url(PORTAL, app_env)
    sem_sessao = "login_recusado" if pode_entrar and _entrar(app_env) else "login_necessario"
    PASTA.mkdir(mode=0o700, parents=True, exist_ok=True)
    PASTA.chmod(0o700)
    for sobra in PASTA.glob("tmp*"):  # de rodada morta sem passar pelos `finally`
        shutil.rmtree(sobra, ignore_errors=True)
    carimbo = datetime.now(FUSO)
    prontos: list[MesYouse] = []
    perdidos: dict[str, str] = {}
    dias_lidos: dict[str, dict[str, str]] = {}
    dias_perdidos: dict[str, str] = {}
    popups: list[Any] = []
    with (
        tempfile.TemporaryDirectory(dir=PASTA) as temporaria,
        robo.aba_logada() as page,
        _downloads(page, prazo) as baixar,
    ):
        relatorios_dir = Path(temporaria)
        page.set_viewport_size({"width": 1280, "height": 900})
        page.set_default_timeout(TELA_MS)
        page.add_init_script(SEM_POPUP)
        page.add_init_script(SEM_LIMITE_DE_REGISTRO)

        def fechar(popup: Page) -> None:
            popups.append(popup)
            popup.close()

        page.on("popup", fechar)
        page.route("**/*", robo._guarda_de_leitura(app_env))
        assessoria = ""
        for mes in pedidos:
            try:
                prontos.append(_coletar_mes(page, mes, relatorios_dir, baixar, sem_sessao, prazo))
                assessoria = assessoria or ler_assessoria(page)
            except (FalhaColeta, ErroPortal, PlaywrightError, ValidationError) as erro:
                if mes in principais:
                    raise
                perdidos[_nome(mes[0])] = _motivo(erro)
            finally:
                _sem_popup(popups)  # para a rodada, mesmo em mês antigo
        if pedidos:
            if not prontos:
                return Resultado("nenhum_mes", perdidos=perdidos)
            if not assessoria:
                raise ErroPortal("assessoria_ausente")
            prontos.sort(key=lambda m: m.competencia)
            lote = LoteYouse(coletado_em=carimbo, assessoria=assessoria, meses=prontos)
            gravar_pacote(PASTA, lote, relatorios_dir)
        if dias_pedidos:
            dias_lidos, dias_perdidos, erro_fatal = _coletar_dias(
                page,
                dias_pedidos,
                sem_sessao,
                prazo,
                popups,
                aberta=bool(prontos),
                falhar_se_vazio=not pedidos,
            )
            if erro_fatal is not None:
                return Resultado(erro_fatal, dias=[], dias_perdidos=dias_perdidos)
            so_fora = set(dias_perdidos.values()) == {"fora_da_janela"}
            if not pedidos and not dias_lidos and not so_fora:
                return Resultado("nenhum_dia", dias=[], dias_perdidos=dias_perdidos)
            if dias_lidos:
                try:
                    _gravar_dias_json(PASTA, carimbo, dias_lidos)
                except OSError:  # regra 12: o pacote dos meses já está gravado
                    dias_perdidos.update(dict.fromkeys(dias_lidos, "falha_arquivo"))
                    dias_lidos = {}
    nao_conferem = {
        _nome(m.competencia): falhas
        for m in prontos
        if (falhas := [r for r in m.regras_falhas if r != "mes_ja_veio_do_arquivo"])
    }
    return Resultado(
        "ok",
        meses=[_nome(m.competencia) for m in prontos],
        publicaveis=sum(m.conferencia == "ok" for m in prontos),
        nao_conferem=nao_conferem,
        perdidos=perdidos,
        dias=list(dias_lidos) if texto_dias is not None else None,
        dias_perdidos=dias_perdidos if texto_dias is not None else None,
    )


def _interromper(*_: object) -> None:
    raise SystemExit("interrompido")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.producao.youse_coletor")
    parser.add_argument("--meses", help="AAAA-MM separados por vírgula")
    parser.add_argument("--dias", help="AAAA-MM-DD separados por vírgula")
    parser.add_argument("--pode-entrar", action="store_true", help="permite um envio do login")
    parser.add_argument("--codigo-fd", type=int, help="por onde pedir o código do e-mail")
    args = parser.parse_args(argv)
    anterior = signal.signal(signal.SIGTERM, _interromper)  # para passar pelos `finally`
    try:
        codigo_email.abrir_canal(args.codigo_fd)
        resultado = coletar(args.meses, args.pode_entrar, args.dias)
    except SystemExit:
        resultado = Resultado("interrompido")
    except Exception as erro:  # última barreira: nunca sai sem a linha JSON
        resultado = Resultado(_motivo(erro))
    finally:
        signal.signal(signal.SIGTERM, anterior)
    print(json.dumps(_saida(resultado), ensure_ascii=False))
    return 0 if resultado.codigo == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
