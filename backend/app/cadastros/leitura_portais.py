"""Comando leitura-portais (spec 043, entrega 1): lê, uma por vez, a lista de cada seguradora
ligada e aplica as regras de base_corretores.leitura_portal.

- Chave por seguradora: CRM_LEITURA_PORTAIS (códigos separados por vírgula); vazio = todas
  desligadas. --dry-run roda em qualquer uma e não grava nada.
- No máximo 2 leituras por seguradora por dia (o timer chama de novo; quem já leu no dia é
  pulado). Captcha, código, senha vencida ou campo vazio no login bloqueiam o resto do dia.
- Uma linha em leituras_portal por leitura; o aviso pelo Telegram leva só contagens.
- Com a coleta da renda Justos ligada no CRM (spec 046), ela roda no fim, na mesma trava.
- A saída do comando só tem códigos e contagens: nada de documento ou nome.
"""

import os
import sys
from collections import Counter
from collections.abc import Callable
from datetime import datetime
from uuid import UUID

import httpx
from playwright.sync_api import Error as PlaywrightError
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.base_corretores import leitura_portal as lp
from app.cadastros import listas
from app.cadastros.leitura_gravador import ROBO as ROBO
from app.cadastros.leitura_gravador import Consultas as Consultas
from app.cadastros.leitura_gravador import Resultado, _avisar, aplicar_coleta
from app.cadastros.leitura_gravador import _concluir as _concluir
from app.cadastros.leitura_gravador import _historico as _historico
from app.cadastros.leitura_gravador import _iniciar as _iniciar
from app.cadastros.leitura_gravador import _interromper_abandonadas as _interromper_abandonadas
from app.cadastros.leitura_gravador import pular as pular
from app.cadastros.leitura_gravador import situacao_da_falha as situacao_da_falha
from app.cadastros.vistoria import FalhaVistoria, _tenant, cliente_youse
from app.producao import revincular
from app.robos.conexao import abrir_engine

CHAVE = "CRM_LEITURA_PORTAIS"
TIMER = "crm-leitura-portais.timer"


def ligadas() -> set[str]:
    valor = os.environ.get(CHAVE, "")
    return {s.strip() for s in valor.split(",") if s.strip() in lp.SEGURADORAS}


def coletar_youse(reservar_login: Callable[[], None]) -> listas.Coleta:
    with cliente_youse(reservar_login) as youse:
        youse.nossas()
        linhas = [
            (c.codigo, c.nome, cnpj, "Cadastrado") for cnpj, c in sorted(youse.registros.items())
        ]
    return linhas, len(linhas)


def coletor(seguradora: str, reservar_login: Callable[[], None]) -> Callable[[str], listas.Coleta]:
    if seguradora == "youse":
        return lambda _: coletar_youse(reservar_login)
    return lambda s: listas.coletar(s, reservar_login=reservar_login)


def ler_uma(
    engine: Engine,
    tenant: UUID,
    seguradora: str,
    consultas: lp.Consultas,
    dry_run: bool,
    *,
    processar: Callable[..., int] = listas.processar,
) -> Resultado:
    """(situação, motivo, total no portal, contagem). Nunca levanta FalhaLista/FalhaVistoria."""
    try:
        return aplicar_coleta(
            engine,
            tenant,
            seguradora,
            consultas,
            dry_run,
            coletor(seguradora, lambda: listas._reservar_login(engine, tenant, seguradora)),
            processar=processar,
        )
    except FalhaVistoria as falha:
        motivo = str(falha)
        return situacao_da_falha(motivo), motivo, None, Counter()
    except PlaywrightError:
        return "falha", "falha_na_coleta_ou_no_arquivo", None, Counter()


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
                if not dry_run and (motivo := pular(_historico(engine, tenant_id, seguradora))):
                    print(f"{seguradora}: pulada {motivo}")
                    continue
                leitura = None if dry_run else _iniciar(engine, tenant_id, seguradora)
                if not dry_run and leitura is None:
                    print(f"{seguradora}: pulada em_andamento")
                    continue
                situacao, motivo_falha, total, contagem = ler_uma(
                    engine, tenant_id, seguradora, consultas, dry_run
                )
                if leitura is not None:
                    _concluir(engine, tenant_id, leitura, situacao, motivo_falha, total, contagem)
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
