"""CLI do bot. Fora o `ver`, sempre imprime uma linha JSON e sai com o código.

python -m bot_ezze_producao coletar [--desde AAAA-MM | --meses AAAA-MM,...]
python -m bot_ezze_producao sessao [--liberar]           # só confere o login
python -m bot_ezze_producao calibrar --meses AAAA-MM,...
python -m bot_ezze_producao ver [--mes AAAA-MM]           # valores do último pacote, na tela
python -m bot_ezze_producao planilha                      # uma linha por apólice, num arquivo

A linha é feita para ser colada numa conversa: sem senha, usuário, nome de corretora ou de
cliente, sem caminho de arquivo e sem traceback.
"""

import argparse
import json
import logging
import re
import sys
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import NoReturn

from playwright.sync_api import Error as ErroPlaywright
from playwright.sync_api import Page
from pydantic import ValidationError

from bot_ezze_producao.calibracao import (
    ErroMeses,
    Mes,
    calibrar,
    meses_pedidos,
)
from bot_ezze_producao.config import PREFIXO, Config, carregar
from bot_ezze_producao.navegador import Guarda, abrir
from bot_ezze_producao.pacote import ErroPacote
from bot_ezze_producao.painel import FUSO, ErroPortal
from bot_ezze_producao.respostas import ErroResposta
from bot_ezze_producao.rodada import (
    ERRO,
    OK,
    PRECISA_LOGIN,
    ErroRodada,
    destino_do_pacote,
    meses_da_rodada,
    rodar,
    trava,
)
from bot_ezze_producao.sessao import (
    PrecisaLogin,
    garantir_sessao,
    ler_conta,
    liberar_login,
    nome_da_tela,
    saneado,
)
from bot_ezze_producao.ver import gravar_planilha, tabela, ultimo_lote

_ARQUIVO = "~/.config/secrets/ezze-producao.env"


class _ErroArgumentos(Exception):
    pass


def _avisar(texto: str) -> None:
    """O andamento, só para quem está olhando: a linha JSON continua sozinha no stdout."""
    if sys.stderr.isatty():
        print(texto, file=sys.stderr, flush=True)


class _Argumentos(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:  # o do argparse escreve o que foi digitado
        raise _ErroArgumentos


def _argumentos(argv: list[str] | None) -> argparse.Namespace:
    p = _Argumentos(prog="bot_ezze_producao")
    sub = p.add_subparsers(dest="comando", required=True)
    coletar = sub.add_parser("coletar", help="lê a produção e grava o pacote para o CRM")
    quais = coletar.add_mutually_exclusive_group()  # sem nada: mês anterior e corrente
    quais.add_argument("--desde", help="AAAA-MM; daí até o mês corrente")
    quais.add_argument("--meses", help="lista AAAA-MM separada por vírgula")
    sessao = sub.add_parser("sessao", help="confere o login, entrando se precisar")
    sessao.add_argument("--liberar", action="store_true", help="só remove a trava de login")
    cal = sub.add_parser("calibrar", help="mede o portal; só totais e nomes de campos")
    cal.add_argument("--meses", required=True, help="lista AAAA-MM separada por vírgula")
    ver = sub.add_parser("ver", help="mostra os valores do último pacote")
    ver.add_argument("--mes", help="AAAA-MM; mostra os dias desse mês")
    sub.add_parser("planilha", help="grava uma linha por apólice, só neste computador")
    return p.parse_args(argv)


def _sem_configuracao(erro: ValueError) -> dict[str, object]:
    """Só nomes de campos: o erro do Pydantic ainda carrega os valores."""
    if not isinstance(erro, ValidationError):  # o único outro `ValueError` de `carregar`
        return {
            "motivo": "segredos_nao_utf8",
            "mensagem": f"salve {_ARQUIVO} com a codificação UTF-8",
        }
    campos = sorted({f"{PREFIXO}{e['loc'][0]}".upper() for e in erro.errors() if e["loc"]})
    return {
        "motivo": "configuracao",
        "mensagem": f"preencha ou corrija {', '.join(campos)} em {_ARQUIVO} "
        "(confira se o nome não terminou em .env.txt)",
    }


def caminhos(bloqueadas: list[str]) -> list[str]:
    """Os pedidos bloqueados sem repetição, e sem números que possam identificar alguém."""
    return list(dict.fromkeys(re.sub(r"\d+", "#", pedido) for pedido in bloqueadas))


@contextmanager
def _navegador(config: Config) -> Iterator[tuple[Page, Guarda]]:
    """`abrir`, com um motivo próprio quando o navegador não chega a abrir."""
    aberto = False
    try:
        with abrir(config) as aberta:
            aberto = True
            yield aberta
    except (ErroPlaywright, OSError):
        if aberto:
            raise
    if not aberto:  # fora do except: o erro original tem caminhos da máquina
        raise ErroRodada("navegador_erro:abrir")


def _no_portal(config: Config, args: argparse.Namespace, saida: dict[str, object]) -> int:
    """O que precisa do navegador; `saida` vai sendo preenchida, e fica se algo falhar."""
    agora = datetime.now(FUSO)
    meses: list[Mes] = []
    # o que já se sabe errado para antes de abrir o navegador
    if args.comando == "coletar":
        meses = meses_da_rodada(agora.date(), args.desde, args.meses)
        destino_do_pacote(config, agora)
    elif args.comando == "calibrar":
        meses = meses_pedidos(args.meses, agora.date())
    with _navegador(config) as (page, guarda):
        try:
            if args.comando == "sessao":
                saida["login_feito"] = garantir_sessao(page, config, guarda)
                saida["conta_lida"] = bool(ler_conta(page))  # o nome nunca sai
                return OK
            if args.comando == "coletar":
                return rodar(page, guarda, config, meses, agora, saida, avisar=_avisar)
            saida["login_feito"] = garantir_sessao(page, config, guarda)
            resultado: list[dict[str, object]] = []
            saida["meses"] = resultado
            calibrar(page, config, meses, saida, resultado)
        except PrecisaLogin as erro:
            if erro.codigo is not None:
                saida["codigo_do_portal"] = erro.codigo  # só o número
            saida["tela"] = nome_da_tela(page.url)
            raise
        finally:
            # vale para a rodada toda: ela só abre a janela de login uma vez
            saida["login_enviado"] = guarda.login_saiu
            saida["caminhos_bloqueados"] = caminhos(guarda.bloqueadas)
    if any("erro" in mes for mes in resultado):
        saida |= {"situacao": "erro", "motivo": "mes_com_erro"}
        return ERRO
    return OK


def _executar(args: argparse.Namespace, config: Config, saida: dict[str, object]) -> int:
    try:
        if args.comando == "ver":
            print(tabela(*ultimo_lote(config.pasta_dados), args.mes))
            return OK
        if args.comando == "planilha":
            saida |= gravar_planilha(config.pasta_dados)
            return OK
        with trava(config.pasta_dados):  # todos os comandos: o perfil do navegador é um só
            if args.comando == "sessao" and args.liberar:
                liberar_login(config)
                saida["liberado"] = True
                return OK
            return _no_portal(config, args, saida)
    except PrecisaLogin as erro:
        saida |= {"situacao": "precisa_login", "motivo": erro.motivo}
        return PRECISA_LOGIN
    except ErroMeses as erro:
        motivo = erro.motivo
    except ErroRodada as erro:
        motivo = erro.motivo
        if erro.http is not None:
            saida["http"] = erro.http
    except ErroPacote as erro:  # a mensagem é só um código
        motivo = f"pacote:{erro}"
    except ErroPortal as erro:
        motivo = erro.codigo
    except ErroResposta as erro:
        motivo = f"resposta:{erro.motivo}"
    saida |= {"situacao": "erro", "motivo": motivo}
    return ERRO


def _limpar(valor: object, segredos: Iterable[str]) -> object:
    """Passa cada texto da saída pelo `saneado`: parte deles vem do portal."""
    if isinstance(valor, str):
        return saneado(Exception(valor), segredos).removeprefix("Exception: ")
    if isinstance(valor, dict):
        return {chave: _limpar(item, segredos) for chave, item in valor.items()}
    if isinstance(valor, list):
        return [_limpar(item, segredos) for item in valor]
    return valor


def main(argv: list[str] | None = None) -> int:
    logging.disable(logging.CRITICAL)  # o asyncio do Playwright escreveria traceback no stderr
    saida: dict[str, object] = {"comando": None, "situacao": "ok"}
    segredos: tuple[str, ...] = ()
    try:
        args = _argumentos(argv)
        saida["comando"] = args.comando
        try:
            config = carregar()
        except ValueError as erro:
            saida |= {"situacao": "erro"} | _sem_configuracao(erro)
            codigo = ERRO
        else:
            segredos = config.segredos
            codigo = _executar(args, config, saida)
            if args.comando == "ver" and codigo == OK:
                return codigo  # a tabela já saiu, e é para ler, não para colar
    except _ErroArgumentos:
        saida |= {"situacao": "erro", "motivo": "argumentos"}
        codigo = ERRO
    except KeyboardInterrupt:
        saida |= {"situacao": "erro", "motivo": "interrompido"}
        codigo = ERRO
    except Exception as erro:  # noqa: BLE001 - última barreira: nunca sai sem a linha JSON
        # a mensagem não sai: pode repetir texto da tela ou o que foi digitado
        saida |= {"situacao": "erro", "motivo": "inesperado", "classe": type(erro).__name__}
        codigo = ERRO
    limpa = _limpar(saida, segredos)
    try:
        print(json.dumps(limpa, ensure_ascii=False))
    except UnicodeEncodeError:  # console que não escreve algum caractere
        print(json.dumps(limpa))
    return codigo


if __name__ == "__main__":
    sys.exit(main())
