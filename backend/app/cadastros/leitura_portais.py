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

import csv
import os
import sys
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from uuid import UUID

import httpx
from playwright.sync_api import Error as PlaywrightError
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.base_corretores import leitura_portal as lp
from app.base_corretores.adapters._portal_csv import ler_coletado
from app.base_corretores.matcher import RegistroFonte
from app.base_corretores.receita import DadosReceita
from app.base_corretores.receita import consultar as consultar_receita
from app.base_corretores.susep import RegistroSusep, consultar_susep
from app.cadastros import listas
from app.cadastros.vistoria import FalhaVistoria, _tenant, cliente_youse
from app.db import sqlalchemy_url
from app.producao import revincular

CHAVE = "CRM_LEITURA_PORTAIS"
ROBO = "leitura_portais"
TIMER = "crm-leitura-portais.timer"
LEITURAS_DIA = 2
_CACHE = Path.home() / ".local/state/crm/leitura-portais"
# login que não se resolve sozinho: só volta a tentar no dia seguinte
_BLOQUEIA_DIA = {
    "login_recusado", "login_bloqueado", "login_captcha", "login_codigo",
    "login_senha", "login_campo_vazio", "captcha_no_portal",
}  # fmt: skip
_SEM_STATUS = {"zurich", "justos", "mapfre"}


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


def registros_de(seguradora: str, linhas: list[listas.Linha]) -> list[RegistroFonte]:
    """Mesmo leitor do CSV gravado (ler_coletado), numa pasta temporária 0700."""
    with TemporaryDirectory() as pasta:
        arquivo = Path(pasta) / "lista.csv"
        with arquivo.open("w", encoding="utf-8", newline="") as saida:
            escritor = csv.writer(saida, delimiter=";")
            escritor.writerow(("codigo", "nome", "cnpj", "status_no_portal"))
            escritor.writerows(linhas)
        return ler_coletado(arquivo, sem_status=seguradora in _SEM_STATUS)


class Consultas:
    """Receita e SUSEP de verdade, sempre renovadas (ajuste 6)."""

    def __init__(self, http: httpx.Client, cache: Path = _CACHE) -> None:
        self.http = http
        self.receita_dir = cache / "receita"
        for pasta in (cache, self.receita_dir):
            pasta.mkdir(parents=True, mode=0o700, exist_ok=True)

    def receita(self, cnpj: str) -> DadosReceita | None:
        return consultar_receita(cnpj, self.receita_dir, self.http, renovar=True)

    def susep(self, documento: str) -> RegistroSusep | None | Literal["falha"]:
        return consultar_susep(documento, None, self.http, renovar=True)


def pular(historico: list[tuple[str, str | None]]) -> str | None:
    """Por que não ler hoje, pelas leituras do dia (situação, motivo)."""
    if any(s in ("concluida", "freio") for s, _ in historico):
        return "ja_lida_hoje"
    if any(s == "precisa_login" and m in _BLOQUEIA_DIA for s, m in historico):
        return "login_bloqueado"
    if len(historico) >= LEITURAS_DIA:
        return "tentativas_esgotadas"
    return None


def _historico(engine: Engine, tenant: UUID, seguradora: str) -> list[tuple[str, str | None]]:
    with engine.begin() as conn:
        return [
            (s, m)
            for s, m in conn.execute(
                text(
                    "SELECT situacao, motivo FROM leituras_portal WHERE tenant_id = :t"
                    " AND seguradora = :s AND situacao <> 'rodando'"
                    " AND (iniciada_em AT TIME ZONE 'America/Sao_Paulo')::date"
                    " = (now() AT TIME ZONE 'America/Sao_Paulo')::date"
                ),
                {"t": tenant, "s": seguradora},
            )
        ]


def _interromper_abandonadas(engine: Engine, tenant: UUID) -> None:
    """O chamador já detém a trava exclusiva do Chrome."""
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE leituras_portal SET situacao='falha', motivo='interrompida',"
                " concluida_em=now() WHERE tenant_id=:t AND situacao='rodando'"
            ),
            {"t": tenant},
        )


def _iniciar(engine: Engine, tenant: UUID, seguradora: str) -> int | None:
    with engine.begin() as conn:
        id_: int | None = conn.execute(
            text(
                "INSERT INTO leituras_portal (tenant_id, seguradora, situacao)"
                " VALUES (:t, :s, 'rodando') ON CONFLICT DO NOTHING RETURNING id"
            ),
            {"t": tenant, "s": seguradora},
        ).scalar_one_or_none()
        return id_


def _concluir(
    engine: Engine,
    tenant: UUID,
    leitura: int,
    situacao: str,
    motivo: str | None,
    total: int | None,
    contagem: Counter[str],
) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE leituras_portal SET situacao = :sit, motivo = :m, concluida_em = now(),"
                " total_portal = :total, novos = :novos, revisao = :rev, saidas = :saidas"
                " WHERE tenant_id = :t AND id = :id"
            ),
            {
                "t": tenant,
                "id": leitura,
                "sit": situacao,
                "m": motivo,
                "total": total,
                "novos": contagem["novos"],
                "rev": contagem["revisao"],
                "saidas": contagem["saidas"],
            },
        )


def situacao_da_falha(motivo: str) -> str:
    if motivo.startswith("login_") or motivo in (
        "navegador_sem_login",
        "captcha_no_portal",
        "escolha_de_usuario",
    ):
        return "precisa_login"
    return "falha"


def ler_uma(
    engine: Engine,
    tenant: UUID,
    seguradora: str,
    consultas: lp.Consultas,
    dry_run: bool,
    *,
    processar: Callable[..., int] = listas.processar,
) -> tuple[str, str | None, int | None, Counter[str]]:
    """(situação, motivo, total no portal, contagem). Nunca levanta FalhaLista/FalhaVistoria."""
    contagem: Counter[str] = Counter()
    total: list[int] = []

    def aplicar(registros: list[RegistroFonte], lista_em: datetime | None, ensaio: bool) -> None:
        total.append(len(registros))
        contagem.update(
            lp.aplicar(engine, tenant, seguradora, registros, consultas, lista_em, dry_run=ensaio)
        )

    def cruzar_arquivo(seg: str, arquivo: Path, _tenant: UUID) -> int:
        registros = ler_coletado(arquivo, sem_status=seg in _SEM_STATUS)
        aplicar(registros, datetime.fromtimestamp(arquivo.stat().st_mtime, UTC), False)
        return 0

    try:
        processar(
            seguradora,
            tenant,
            dry_run,
            cruzar_arquivo,
            coletor=coletor(seguradora, lambda: listas._reservar_login(engine, tenant, seguradora)),
            ensaio=lambda linhas: aplicar(registros_de(seguradora, linhas), None, True),
        )
    except (listas.FalhaLista, FalhaVistoria, lp.ListaDiferente) as falha:
        motivo = str(falha)
        return situacao_da_falha(motivo), motivo, None, contagem
    except (PlaywrightError, OSError, ValueError, KeyError, TypeError, csv.Error):
        return "falha", "falha_na_coleta_ou_no_arquivo", None, contagem
    except SQLAlchemyError:
        return "falha", "falha_banco", None, contagem
    if contagem["freio"]:
        return "freio", None, total[0] if total else None, contagem
    return "concluida", None, total[0] if total else None, contagem


def _avisar(engine: Engine, tenant: UUID, resultados: dict[str, tuple[str, Counter[str]]]) -> None:
    from app.robos.avisos import avisar

    nomes = {s: s.capitalize() for s in resultados}
    if login := [nomes[s] for s, (sit, _) in resultados.items() if sit == "precisa_login"]:
        avisar(engine, tenant, ROBO, "leitura_login", ", ".join(login))
    if freio := [nomes[s] for s, (sit, _) in resultados.items() if sit == "freio"]:
        avisar(engine, tenant, ROBO, "leitura_freio", ", ".join(freio))
    repetidas = [
        nomes[s]
        for s, (sit, _) in resultados.items()
        if sit == "falha"
        and [h for h, _ in _historico(engine, tenant, s)].count("falha") >= LEITURAS_DIA
    ]
    if repetidas:
        avisar(engine, tenant, ROBO, "leitura_falha", ", ".join(repetidas))
    criados = [f"{nomes[s]} {c['novos']}" for s, (_, c) in resultados.items() if c["novos"]]
    if criados:
        avisar(engine, tenant, ROBO, "leitura_cadastros", ", ".join(criados))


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
    if not url:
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
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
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
