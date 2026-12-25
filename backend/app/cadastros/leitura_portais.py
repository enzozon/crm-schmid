"""Comando leitura-portais (spec 043, entrega 1): lê, uma por vez, a lista de cada seguradora
ligada e aplica as regras de base_corretores.leitura_portal.

- Chave por seguradora: CRM_LEITURA_PORTAIS (códigos separados por vírgula); vazio = todas
  desligadas. --dry-run roda em qualquer uma e não grava nada.
- No máximo 2 leituras por seguradora por dia (o timer chama de novo; quem já leu no dia é
  pulado). Captcha, código, senha vencida ou campo vazio no login bloqueiam o resto do dia.
- Uma linha em leituras_portal por leitura; o aviso pelo Telegram leva só contagens.
- Com a coleta da renda Justos ligada no CRM (spec 046), ela roda no fim, na mesma trava.
- A saída do comando só tem códigos e contagens: nada de documento ou nome.
- Este processo é o gravador (spec 057, parte 18): tem a credencial do banco e a trava do Chrome.
  Cada lista é lida por um filho sem credencial (leitura_navegador), que entrega um arquivo.
"""

import os
import signal
import subprocess
import sys
from collections import Counter
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile
from uuid import UUID

import httpx
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.base_corretores import leitura_portal as lp
from app.cadastros import leitura_arquivo, listas
from app.cadastros.leitura_arquivo import LOGIN_NECESSARIO, MOTIVOS_NAVEGADOR, OK, RESPOSTA_INVALIDA
from app.cadastros.leitura_gravador import ROBO as ROBO
from app.cadastros.leitura_gravador import Consultas as Consultas
from app.cadastros.leitura_gravador import (
    Resultado,
    _avisar,
    _reservar_login,
    ensaiar,
    gravar,
    reservar,
)
from app.cadastros.leitura_gravador import _concluir as _concluir
from app.cadastros.leitura_gravador import _historico as _historico
from app.cadastros.leitura_gravador import _iniciar as _iniciar
from app.cadastros.leitura_gravador import _interromper_abandonadas as _interromper_abandonadas
from app.cadastros.leitura_gravador import pular as pular
from app.cadastros.leitura_gravador import situacao_da_falha as situacao_da_falha
from app.cadastros.vistoria import FalhaVistoria, _tenant
from app.producao import revincular
from app.robos.conexao import abrir_engine

CHAVE = "CRM_LEITURA_PORTAIS"
TIMER = "crm-leitura-portais.timer"
_COMANDO = (sys.executable, "-m", "app.cadastros.leitura_navegador")
_PRAZO_NAVEGADOR_S = 600.0  # por passada; a unit dá 70 min à rodada inteira
_PRAZO_ENCERRAR_S = 10.0
# WSL*: abrir o Chrome do Windows passa pelo powershell.exe
_AMBIENTE = {"HOME", "PATH", "USER", "LOGNAME", "SHELL", "LANG", "LANGUAGE", "TZ", "TMPDIR"}
_AMBIENTE_PREFIXOS = ("LC_", "XDG_", "WSL", "PYTHON", "PLAYWRIGHT_")


def ligadas() -> set[str]:
    valor = os.environ.get(CHAVE, "")
    return {s.strip() for s in valor.split(",") if s.strip() in lp.SEGURADORAS}


def ambiente_navegador() -> dict[str, str]:
    """Lista do que passa, não do que sai: um segredo novo no serviço nunca chega ao navegador."""
    return {
        nome: valor
        for nome, valor in os.environ.items()
        if nome in _AMBIENTE or nome.startswith(_AMBIENTE_PREFIXOS)
    }


def _encerrar(filho: subprocess.Popen[bytes]) -> None:
    """SIGTERM deixa o filho fechar a aba; depois cai o grupo, com o driver do Playwright."""
    if filho.poll() is None:
        filho.terminate()
        with suppress(subprocess.TimeoutExpired):
            filho.wait(_PRAZO_ENCERRAR_S)
    with suppress(ProcessLookupError):
        os.killpg(filho.pid, signal.SIGKILL)
    filho.wait()


def _passada(
    tenant: UUID, seguradora: str, leitura: int, entregas: Path, login_reservado: bool
) -> str:
    """Um processo de navegador: OK, com o arquivo entregue, ou o motivo da falha."""
    comando = [*_COMANDO, str(tenant), seguradora, str(leitura), str(entregas)]
    if login_reservado:
        comando.append("--login-reservado")
    # arquivo e não pipe: um neto que segure a saída não prende a espera
    with TemporaryFile() as saida:
        try:
            filho = subprocess.Popen(
                comando,
                cwd=Path(__file__).parents[2],
                env=ambiente_navegador(),
                stdin=subprocess.DEVNULL,
                stdout=saida,
                stderr=subprocess.DEVNULL,  # um erro solto pode citar dado do portal
                start_new_session=True,
            )
        except OSError:
            return "navegador_caiu"
        try:
            codigo = filho.wait(_PRAZO_NAVEGADOR_S)
        except subprocess.TimeoutExpired:
            return "navegador_travado"
        finally:
            _encerrar(filho)
        if codigo != 0:
            return "navegador_caiu"
        saida.seek(0)
        resposta = saida.read(200).decode("ascii", "replace").removesuffix("\n")
    return resposta if resposta == OK or resposta in MOTIVOS_NAVEGADOR else RESPOSTA_INVALIDA


def _navegar(
    engine: Engine, tenant: UUID, seguradora: str, leitura: int, entregas: Path
) -> str | None:
    """No máximo duas passadas: a segunda só com a sessão caída e o login do dia reservado."""
    resposta = _passada(tenant, seguradora, leitura, entregas, False)
    if resposta == LOGIN_NECESSARIO:
        try:
            _reservar_login(engine, tenant, seguradora)
        except listas.FalhaLista as falha:
            # Youse: a sessão é de todos os inquilinos, e o login gasto por outro não bloqueia o dia
            return "navegador_sem_login" if seguradora == "youse" else str(falha)
        except SQLAlchemyError:
            return "falha_banco"
        resposta = _passada(tenant, seguradora, leitura, entregas, True)
        if resposta == LOGIN_NECESSARIO:
            return RESPOSTA_INVALIDA
    return None if resposta == OK else resposta


def _ler_e_gravar(
    engine: Engine, tenant: UUID, seguradora: str, consultas: lp.Consultas, leitura: int
) -> Resultado:
    entregas, pasta = leitura_arquivo._ENTREGAS, leitura_arquivo._PASTA
    if motivo := _navegar(engine, tenant, seguradora, leitura, entregas):
        # o filho pode ter caído depois de escrever: o arquivo tem dado pessoal
        leitura_arquivo.descartar_entregas(entregas, tenant, seguradora)
        resultado: Resultado = (situacao_da_falha(motivo), motivo, None, Counter())
        _concluir(engine, tenant, leitura, *resultado)
        return resultado
    return gravar(engine, tenant, seguradora, leitura, consultas, entregas=entregas, pasta=pasta)


def _ler_ensaio(
    engine: Engine, tenant: UUID, seguradora: str, consultas: lp.Consultas
) -> Resultado:
    with TemporaryDirectory() as temporaria:
        entregas = Path(temporaria)
        if motivo := _navegar(engine, tenant, seguradora, 1, entregas):
            return situacao_da_falha(motivo), motivo, None, Counter()
        return ensaiar(
            engine, tenant, seguradora, 1, consultas,
            entregas=entregas, pasta=leitura_arquivo._PASTA,
        )  # fmt: skip


def ler_uma(
    engine: Engine, tenant: UUID, seguradora: str, consultas: lp.Consultas, leitura: int | None
) -> Resultado:
    """(situação, motivo, total no portal, contagem), com a leitura já encerrada no banco.

    leitura None: --dry-run. O chamador detém a trava do Chrome. Só levanta erro de banco e papel:
    qualquer outro vira falha desta seguradora e a próxima segue."""
    try:
        if leitura is None:
            return _ler_ensaio(engine, tenant, seguradora, consultas)
        return _ler_e_gravar(engine, tenant, seguradora, consultas, leitura)
    except (SQLAlchemyError, listas.FalhaLista):
        raise
    except Exception as erro:  # noqa: BLE001 — a mensagem pode trazer dado pessoal: só o tipo
        print(f"{seguradora}: {type(erro).__name__}", file=sys.stderr)
        if leitura is not None:
            _concluir(engine, tenant, leitura, "falha", "erro_inesperado", None, Counter())
        return "falha", "erro_inesperado", None, Counter()


def _registrar_ocupado(engine: Engine, tenant: UUID) -> None:
    """A rodada saiu sem ler nada: batimento em falha e um aviso por dia."""
    from app.robos.avisos import FUSO, avisar
    from app.robos.batimento import bater, proxima_do_timer

    try:
        bater(engine, ROBO, "falha", proxima_do_timer(TIMER))
        hoje = datetime.now(FUSO).replace(hour=0, minute=0, second=0, microsecond=0)
        avisar(
            engine, tenant, ROBO, "chrome_ocupado",
            "Nenhum portal foi lido nesta rodada. A próxima tenta de novo.", desde=hoje,
        )  # fmt: skip
    except SQLAlchemyError:
        print("falha_banco", file=sys.stderr)


def _revincular_producao(engine: Engine, tenant: UUID) -> None:
    """Regra 13: a produção sem corretor encontra quem a leitura criou e quem a revisão ligou.

    Roda mesmo sem novos: a decisão da fila de revisão acontece entre uma leitura e outra."""
    with Session(engine) as db, db.begin():
        sessao = revincular.abrir_sessao(db, tenant, ("gestor",))
        if sessao is None:
            print("revinculo: sem gestor ativo", file=sys.stderr)
            return
        ligadas = revincular.aplicar(db, tenant, None)
        revincular.fechar_sessao(db, sessao)
    print(f"revinculo: linhas {ligadas['linhas']} premio_aceito {ligadas['premio_aceito']}")


def leitura_portais_cli(
    url: str | None, tenant: str, seguradoras: list[str] | None, dry_run: bool
) -> int:
    engine = abrir_engine(url)
    if engine is None:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    alvos = [s for s in lp.SEGURADORAS if s in (seguradoras or ligadas())]
    desligadas = [] if dry_run else [s for s in alvos if s not in ligadas()]
    # A renda da Justos só depende da chave na tela: com a lista desligada, ainda pode rodar.
    so_renda = "justos" in desligadas
    if desligadas and desligadas != ["justos"]:
        print(f"seguradora desligada ({CHAVE}): {','.join(desligadas)}", file=sys.stderr)
        return 2
    alvos = [s for s in alvos if s not in desligadas]
    com_justos = not dry_run and (not seguradoras or "justos" in seguradoras)
    if not alvos and not com_justos:
        print("nenhuma seguradora ligada")
        return 0
    from app.justos import coleta as justos_coleta

    justos_ok = True
    resultados: dict[str, tuple[str, Counter[str]]] = {}
    try:
        with engine.begin() as conn:
            tenant_id = _tenant(conn, tenant)
        try:
            com_justos = com_justos and justos_coleta.ligada(engine, tenant_id)
        except SQLAlchemyError:
            print("justos_renda: falha falha_banco")
            com_justos = justos_ok = False
        if so_renda and justos_ok and not com_justos:
            print(f"seguradora desligada ({CHAVE} e tela Justos): justos", file=sys.stderr)
            return 2
        if not alvos and not com_justos and justos_ok:
            print("nenhuma seguradora ligada")
            return 0
        with listas.trava_chrome(), httpx.Client(timeout=30) as http:
            _interromper_abandonadas(engine, tenant_id)
            consultas = Consultas(http)
            for seguradora in alvos:
                leitura = None
                if not dry_run:
                    leitura, motivo = reservar(
                        engine, tenant_id, seguradora, entregas=leitura_arquivo._ENTREGAS
                    )
                    if leitura is None:
                        print(f"{seguradora}: pulada {motivo}")
                        continue
                situacao, motivo_falha, _, contagem = ler_uma(
                    engine, tenant_id, seguradora, consultas, leitura
                )
                resultados[seguradora] = (situacao, contagem)
                print(f"{seguradora}: {situacao} {motivo_falha or ''} {lp.payload_log(contagem)}")
            if com_justos:
                justos_ok = justos_coleta.rodar(engine, tenant_id)
        if not dry_run:
            from app.robos.batimento import bater, proxima_do_timer

            ok = justos_ok and all(s in ("concluida", "freio") for s, _ in resultados.values())
            bater(engine, ROBO, "ok" if ok else "falha", proxima_do_timer(TIMER))
            _avisar(engine, tenant_id, resultados)
            if alvos:
                _revincular_producao(engine, tenant_id)
    except (listas.FalhaLista, FalhaVistoria) as falha:
        print(str(falha), file=sys.stderr)
        if str(falha) == "chrome_ocupado" and not dry_run:
            _registrar_ocupado(engine, tenant_id)
        return 1
    except SQLAlchemyError:
        print("falha_banco", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    lidas = all(s in ("concluida", "freio") for s, _ in resultados.values())
    return 0 if justos_ok and lidas else 1
