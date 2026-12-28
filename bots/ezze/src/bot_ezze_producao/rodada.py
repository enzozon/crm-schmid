"""Uma coleta completa (design, seções 7.2, 7.5 e 7.6): sessão, meses, conferência e pacote.

Tudo ou nada: um mês que não pôde ser lido encerra a rodada sem gravar. O que foi gravado
fica sem prazo: o bot nunca apaga um pacote.

Códigos de saída: 0 ok, 5 sem novidade, 6 algum mês não confere, 7 precisa de login, 1 erro.
"""

import json
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import IO

from playwright.sync_api import Error as ErroPlaywright
from playwright.sync_api import Page

from bot_ezze_producao.calibracao import ErroMeses, Mes, mes_pedido, meses_pedidos
from bot_ezze_producao.coleta import coletar_mes
from bot_ezze_producao.conferencia import ARQUIVOS, montar_mes
from bot_ezze_producao.config import Config
from bot_ezze_producao.contrato_crm import LoteEzze, MesEzze, codigo_da_conta
from bot_ezze_producao.navegador import Guarda
from bot_ezze_producao.pacote import (
    MAX_ARQUIVO,
    MAX_ARQUIVOS,
    MAX_TOTAL,
    ErroPacote,
    empacotar,
    nomes_do_mes,
)
from bot_ezze_producao.painel import ErroPortal
from bot_ezze_producao.propostas import Caderno, gravar_caderno, ler_caderno
from bot_ezze_producao.respostas import ErroResposta
from bot_ezze_producao.sessao import (
    PrecisaLogin,
    garantir_sessao,
    gravar,
    ler_conta,
    reabrir_mapa,
)

OK, ERRO, SEM_NOVIDADE, NAO_CONFERE, PRECISA_LOGIN = 0, 1, 5, 6, 7
SITUACOES = {OK: "ok", SEM_NOVIDADE: "sem_novidade", NAO_CONFERE: "nao_confere"}
ESPERAS: tuple[float, ...] = (30, 120)  # entre as tentativas de um mês (3 no total)
MAX_MESES = MAX_ARQUIVOS // len(ARQUIVOS)  # o que cabe num pacote


class ErroRodada(RuntimeError):
    """`motivo` é só um código, com o mês quando foi ele que falhou; nunca texto do portal."""

    def __init__(self, motivo: str, http: int | None = None) -> None:
        super().__init__(motivo)
        self.motivo = motivo
        self.http = http


def meses_da_rodada(hoje: date, desde: str | None = None, lista: str | None = None) -> list[Mes]:
    """Os meses da `lista`, ou de `desde` até o corrente, ou desde janeiro do ano do mês anterior.

    O padrão é o ano todo porque uma apólice cancelada depois diminui um mês já fechado.
    """
    meses = _ate_o_corrente(hoje, desde) if lista is None else meses_pedidos(lista, hoje)
    if len(meses) > MAX_MESES:  # leria o portal por horas para nada: o pacote seria recusado
        raise ErroMeses("meses_demais")
    return meses


def _ate_o_corrente(hoje: date, desde: str | None) -> list[Mes]:
    if desde is None:
        primeiro = (hoje.replace(day=1) - timedelta(days=1)).replace(month=1, day=1)
    else:
        primeiro, _ = mes_pedido(desde, hoje)
    meses: list[Mes] = []
    fim = hoje
    while fim >= primeiro:
        meses.append((fim.replace(day=1), fim))
        fim = fim.replace(day=1) - timedelta(days=1)
    return meses[::-1]


def destino_do_pacote(config: Config, agora: datetime) -> Path:
    """Onde gravar o pacote da rodada; um que já existe nunca é trocado."""
    destino = config.pasta_dados / "pacotes" / f"ezze-{agora:%Y%m%d-%H%M%S}.zip"
    if destino.exists():
        raise ErroRodada("pacote_ja_existe")
    return destino


@contextmanager
def trava(pasta: Path) -> Iterator[None]:
    """Uma execução por vez, porque todas usam o mesmo perfil do navegador.

    O sistema solta a trava se o processo morrer; o arquivo fica, vazio.
    """
    pasta.mkdir(parents=True, exist_ok=True)
    arquivo: IO[str] = open(pasta / ".trava", "a+")  # noqa: SIM115
    try:
        ocupada = False
        try:
            if sys.platform == "win32":
                import msvcrt

                msvcrt.locking(arquivo.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(arquivo.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            ocupada = True
        if ocupada:
            raise ErroRodada("ja_rodando")
        yield
    finally:
        arquivo.close()


@dataclass
class _Leitor:
    """Lê os meses de uma rodada; guarda se ela já gastou a única volta ao login."""

    page: Page
    guarda: Guarda
    config: Config
    hoje: date
    dormir: Callable[[float], None]
    caderno: Caderno = field(default_factory=Caderno)
    login_feito: bool = False
    refez_sessao: bool = False

    def garantir_sessao(self) -> None:
        """Uma falha aqui nunca é repetida: o login pode já ter saído."""
        entrou: bool | None = None
        try:
            entrou = garantir_sessao(self.page, self.config, self.guarda)
        except ErroPlaywright:  # o erro dele pode repetir texto da tela
            pass
        if entrou is None:
            raise ErroRodada("navegador_erro:sessao")
        self.login_feito = entrou

    def _ler(self, inicio: date, fim: date) -> tuple[MesEzze, dict[str, bytes]]:
        arquivos = coletar_mes(self.page, inicio, fim, self.caderno).arquivos
        mes = montar_mes(inicio, fim, fim < self.hoje, arquivos)
        antigas = self.caderno.do_mes(inicio, fim) & self.caderno.reaproveitadas
        if "propostas_x_total" in mes.regras_falhas and antigas:
            # uma proposta guardada pode ter mudado: abre de novo as deste mês, uma vez
            self.caderno.esquecer(antigas)
            arquivos = coletar_mes(self.page, inicio, fim, self.caderno).arquivos
            mes = montar_mes(inicio, fim, fim < self.hoje, arquivos)
        if "propostas_x_total" in mes.regras_falhas:  # não guarda o que não conferiu
            self.caderno.esquecer(self.caderno.do_mes(inicio, fim))
        return mes, arquivos

    def ler(self, inicio: date, fim: date) -> tuple[MesEzze, dict[str, bytes]]:
        """Até 3 tentativas. A sessão que cai não gasta tentativa, mas só é refeita uma vez."""
        esperas = iter(ESPERAS)
        while True:
            http = None
            try:
                return self._ler(inicio, fim)
            except PrecisaLogin as erro:
                # sem `refez_sessao`, um 401 com a sessão viva repetiria para sempre
                if erro.motivo != "sessao_caiu" or self.login_feito or self.refez_sessao:
                    raise
                codigo = None
            except ErroPortal as erro:
                codigo, http = erro.codigo, erro.http
            except ErroResposta as erro:
                codigo = f"resposta:{erro.motivo}"
            except ErroPlaywright:  # o erro dele pode repetir texto da tela
                codigo = "navegador_erro"
            if codigo is None:
                self.refez_sessao = True
                self.garantir_sessao()
                continue
            # `coletar_mes` já leu o mês três vezes antes de dizer que ele não para de mudar
            espera = None if codigo == "producao_mudando" else next(esperas, None)
            if espera is None:
                raise ErroRodada(f"{codigo}:{inicio:%Y-%m}", http)
            self.dormir(espera)
            reabrir_mapa(self.page, self.config)


def _chave(mes: MesEzze) -> str:
    return f"{mes.competencia:%Y-%m}"


def ler_ultimo(pasta: Path) -> dict[str, str]:
    """O hash da última vez em que cada mês conferiu. Ilegível é como vazio: tudo é novidade."""
    try:
        corpo = json.loads((pasta / "ultimo.json").read_bytes())
    except (OSError, ValueError, RecursionError):
        return {}
    if not isinstance(corpo, dict):
        return {}
    return {mes: sha for mes, sha in corpo.items() if isinstance(sha, str)}


def _conferir_tamanho(arquivos: dict[str, bytes]) -> None:
    """O pacote seria recusado no fim: para antes de ler os outros meses."""
    tamanhos = [len(dados) for dados in arquivos.values()]
    if max(tamanhos) > MAX_ARQUIVO or sum(tamanhos) > MAX_TOTAL:
        raise ErroPacote("pacote_grande")


def _sem_corretora_pct(mes: MesEzze) -> dict[str, float]:
    """A parte do mês sem corretora, em % do valor (da quantidade, se o mês não tem valor)."""
    sem = mes.sem_corretora
    if sem is None:
        return {}
    parte, total = (sem.valor, mes.valor) if mes.valor else (sem.quantidade, mes.quantidade)
    # total zero com sobra num dia só acontece em mês que não confere
    pct = Decimal(100) * parte / total if total else Decimal(0)
    return {"sem_corretora_pct": float(pct.quantize(Decimal("0.1"), ROUND_HALF_UP))}


def _codigo(meses: list[MesEzze], novidades: list[bool]) -> int:
    if any(mes.conferencia != "ok" for mes in meses):
        return NAO_CONFERE
    return OK if any(novidades) else SEM_NOVIDADE


def rodar(
    page: Page,
    guarda: Guarda,
    config: Config,
    meses: list[Mes],
    agora: datetime,
    saida: dict[str, object],
    dormir: Callable[[float], None] = time.sleep,
    avisar: Callable[[str], None] = lambda texto: None,
) -> int:
    """Lê os meses e grava o pacote; preenche `saida` e devolve o código.

    `agora` é a única leitura do relógio, no fuso de São Paulo: `meses` saiu dela, e o pacote
    continua coerente se a coleta passar da meia-noite. Quem chama segura a `trava`.
    """
    leitor = _Leitor(page, guarda, config, agora.date(), dormir, ler_caderno(config.pasta_dados))
    lidos: list[MesEzze] = []
    arquivos: dict[str, bytes] = {}
    try:
        leitor.garantir_sessao()
        if not (conta := ler_conta(page)):
            raise ErroRodada("conta_ausente")
        for posicao, (inicio, fim) in enumerate(meses, 1):
            avisar(f"lendo {inicio:%m/%Y} ({posicao} de {len(meses)})")
            try:
                mes, da_coleta = leitor.ler(inicio, fim)
            finally:  # se parar no meio, a próxima rodada continua daqui
                gravar_caderno(config.pasta_dados, leitor.caderno)
            lidos.append(mes)
            arquivos |= {nome: da_coleta[chave] for chave, nome in nomes_do_mes(mes).items()}
            _conferir_tamanho(arquivos)
    finally:
        saida["login_feito"] = leitor.login_feito

    dados = empacotar(
        LoteEzze(coletado_em=agora, conta=codigo_da_conta(conta), meses=lidos), arquivos
    )
    destino = destino_do_pacote(config, agora)  # com a `trava`, ninguém cria outro até gravar
    gravar(destino, dados)
    saida["pacote"] = destino.name

    ultimo = ler_ultimo(config.pasta_dados)
    novidades = [ultimo.get(_chave(mes)) != mes.conteudo_sha256() for mes in lidos]
    ultimo |= {_chave(mes): mes.conteudo_sha256() for mes in lidos if mes.conferencia == "ok"}
    gravar(config.pasta_dados / "ultimo.json", json.dumps(ultimo, sort_keys=True).encode())

    codigo = _codigo(lidos, novidades)
    saida["situacao"] = SITUACOES[codigo]
    saida["meses"] = [
        {
            "mes": _chave(mes),
            "fim": mes.periodo_fim.isoformat(),
            "fechado": mes.fechado,
            "conferencia": mes.conferencia,
            "regras_falhas": mes.regras_falhas,
            "avisos": mes.avisos,
            **_sem_corretora_pct(mes),
            "novidade": novidade,
        }
        for mes, novidade in zip(lidos, novidades, strict=True)
    ]
    return codigo
