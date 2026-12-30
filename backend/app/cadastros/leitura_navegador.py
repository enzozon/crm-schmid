"""Lado do navegador da leitura de portais (spec 057, parte 18).

Processo filho de leitura_portais: lê o portal no Chrome já aberto e entrega a lista por
leitura_arquivo.escrever. Não recebe credencial nem abre conexão com o banco, e não pede a trava
do Chrome, que é do processo pai. A saída é uma linha: `ok` ou um motivo da lista fechada, e no erro
não previsto também o nome da classe dele.
"""

import argparse
import csv
import ctypes
import os
import signal
import sys
from collections.abc import Callable
from contextlib import redirect_stdout
from pathlib import Path
from uuid import UUID


def _so_a_classe(tipo: type[BaseException], *_: object) -> None:
    print("navegador_caiu", tipo.__name__)


if __name__ == "__main__":  # antes dos imports abaixo: a queda pode ser em um deles
    sys.excepthook = _so_a_classe

from playwright.sync_api import Error as PlaywrightError  # noqa: E402

from app.cadastros import codigo_email, leitura_arquivo, listas  # noqa: E402
from app.cadastros.leitura_arquivo import (  # noqa: E402
    LOGIN_NECESSARIO,
    MOTIVOS_NAVEGADOR,
    OK,
    RESPOSTA_INVALIDA,
    Coleta,
    FalhaLista,
)
from app.cadastros.vistoria import FalhaVistoria, cliente_youse  # noqa: E402

_PR_SET_PDEATHSIG = 1


def coletar_youse(reservar_login: Callable[[], None]) -> Coleta:
    with cliente_youse(reservar_login) as youse:
        youse.nossas()
        linhas = [
            (c.codigo, c.nome, cnpj, "Cadastrado") for cnpj, c in sorted(youse.registros.items())
        ]
    return linhas, len(linhas)


def coletar(seguradora: str, reservar_login: Callable[[], None]) -> Coleta:
    if seguradora == "youse":
        return coletar_youse(reservar_login)
    return listas.coletar(seguradora, reservar_login=reservar_login)


def permissao_login(reservado: bool) -> Callable[[], None]:
    """Sem reserva, pede uma ao gravador. Com ela, vale um login só: o portal pode devolver à
    tela de login depois de entrar, e o segundo do dia não pode acontecer."""
    restantes = 1 if reservado else 0

    def reservar_login() -> None:
        nonlocal restantes
        if not reservado:
            raise FalhaLista(LOGIN_NECESSARIO)
        if not restantes:
            raise FalhaLista("navegador_sem_login")  # não bloqueia o dia: alguém pode entrar à mão
        restantes -= 1

    return reservar_login


def entregar(
    tenant: UUID, seguradora: str, leitura: int, pasta: Path, reservado: bool, so_login: bool
) -> str:
    try:
        if so_login:
            listas.entrar_na_aba(seguradora, permissao_login(reservado))
            return OK
        coleta = coletar(seguradora, permissao_login(reservado))
        leitura_arquivo.escrever(tenant, seguradora, leitura, coleta, pasta=pasta)
    except (FalhaLista, FalhaVistoria) as falha:
        motivo = str(falha)
        return motivo if motivo in MOTIVOS_NAVEGADOR else RESPOSTA_INVALIDA
    except (PlaywrightError, OSError, ValueError, KeyError, TypeError, csv.Error):
        return "falha_na_coleta_ou_no_arquivo"
    except Exception as erro:  # noqa: BLE001 — a mensagem pode trazer dado do portal: só a classe
        return f"erro_inesperado {type(erro).__name__}"
    return OK


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("tenant", type=UUID)
    parser.add_argument("seguradora")
    parser.add_argument("leitura", type=int)
    parser.add_argument("pasta", type=Path)
    parser.add_argument("--pai", type=int, required=True)  # pid do gravador
    parser.add_argument("--login-reservado", action="store_true")
    parser.add_argument("--so-login", action="store_true")  # entra e não lê nem entrega lista
    parser.add_argument("--codigo-fd", type=int)  # por onde pedir o código do e-mail
    args = parser.parse_args()
    # SIGTERM vira saída normal: a aba aberta por esta leitura é fechada antes de terminar
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    # se o pai morrer, a trava do Chrome se solta: este processo não pode seguir usando o Chrome
    ctypes.CDLL(None).prctl(_PR_SET_PDEATHSIG, signal.SIGTERM)
    if os.getppid() != args.pai:  # morreu antes do prctl: o aviso não vem mais
        return 1
    codigo_email.abrir_canal(args.codigo_fd)
    with redirect_stdout(sys.stderr):
        resposta = entregar(
            args.tenant, args.seguradora, args.leitura, args.pasta, args.login_reservado,
            args.so_login,
        )  # fmt: skip
    print(resposta)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
