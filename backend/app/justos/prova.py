"""Arquivo de prova da coleta da Justos (spec 053): o que foi lido em cada mês, guardado por 5 anos.

Um arquivo por conteúdo em $CRM_RAIZ/justos-prova/<tenant>/<sha256>.json; a tabela justos_provas diz
qual deles sustenta cada mês de cada coleta. Apólice e corretora entram só como HMAC.
"""

import hashlib
import json
import os
import re
import stat
import time
import uuid
from contextlib import suppress
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.justos.apolices import _codigo, segredo
from app.justos.coletor import FUSO, PESSOA_FISICA, Extrato, Linha
from app.robos.previa import raiz_estado

FORMATO = 2  # o 1 não tinha as apólices nem as emissões do portal
# Regra de cálculo da spec 046; a versão sobe quando a conta de coletor.py ou apolices.py mudar.
REGRA, VERSAO = "premio_liquido_por_emissao", 1
IDADE_PARCIAL = 3600.0
# Só o que _gravar_arquivo cria; a limpeza não toca em mais nada.
PROVA, PARCIAL = re.compile(r"[0-9a-f]{64}\.json"), re.compile(r"\..*\.parcial")


# policy_uuid: situação, início e fim da vigência, como o portal mostra; só na memória.
Situacoes = dict[str, tuple[str, str | None, str | None]]


def raiz_provas() -> Path:
    return raiz_estado() / "justos-prova"


def _decimal(valor: Decimal | None) -> str | None:
    """Sem zeros no fim: 100.0 e 100.00 são a mesma leitura."""
    if valor is None:
        return None
    texto = format(valor, "f")
    return texto.rstrip("0").rstrip(".") if "." in texto else texto


def _json(valor: Any) -> str:
    return json.dumps(valor, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _linha(li: Linha, chave: bytes, tenant: UUID) -> dict[str, Any]:
    """Lista fixa: campo novo do portal só entra se for escrito aqui."""
    return {
        "tipo": li.tipo,
        "apolice": _codigo(chave, tenant, li.apolice),
        # Corretora pessoa física não tem o número nem na memória: fica só a marca "pf".
        "corretora": li.corretora
        if li.corretora in (None, PESSOA_FISICA)
        else _codigo(chave, tenant, li.corretora),
        "parcela": list(li.parcela) if li.parcela else None,
        "movido_em": li.movido_em.astimezone(FUSO).isoformat(),
        "premio": _decimal(li.premio),
        "comissao": _decimal(li.comissao),
    }


def _momento(valor: str | None) -> str | None:
    """Só data entra no arquivo; outro texto do portal, ou data fora do calendário, vira ausente."""
    try:
        quando = datetime.fromisoformat(valor or "")
        return (quando.astimezone(FUSO) if quando.tzinfo else quando).isoformat()
    except (ValueError, OverflowError):
        return None


def _apolices(
    e: Extrato, situacoes: Situacoes, chave: bytes, tenant: UUID
) -> list[dict[str, str | None]]:
    """As que têm linha no mês e estão na lista do portal."""
    saida = []
    for apolice in {li.apolice for li in e.linhas} & situacoes.keys():
        situacao, inicio, fim = situacoes[apolice]
        saida.append(
            {
                "apolice": _codigo(chave, tenant, apolice),
                "situacao": situacao,
                "inicio": _momento(inicio),
                "fim": _momento(fim),
            }
        )
    return sorted(saida, key=_json)


def conteudo(
    e: Extrato, defeito: str | None, chave: bytes, tenant: UUID, situacoes: Situacoes | None = None
) -> bytes:
    """A hora fica só no índice: com ela aqui, a mesma leitura mudaria de SHA-256 todo dia.
    `situacoes` é None quando a lista de apólices não foi lida nesta coleta."""
    linhas = sorted((_linha(li, chave, tenant) for li in e.linhas), key=_json)
    documento = {
        "formato": FORMATO,
        "seguradora": "justos",
        "regra": REGRA,
        "versao": VERSAO,
        "mes": f"{e.mes:%Y-%m}",
        "defeito": defeito or e.defeito,
        # Mês que não deu para ler inteiro não tem resumo, só as linhas aproveitadas.
        "resumo": None
        if e.defeito
        else {
            "linhas": e.total,
            "premio": _decimal(e.premio),
            "comissao": _decimal(e.comissao),
            "provisorio": e.provisorio,
            "emissoes": e.emissoes,
        },
        "lista_lida": situacoes is not None,
        "apolices": None if situacoes is None else _apolices(e, situacoes, chave, tenant),
        "linhas": linhas,
    }
    return (_json(documento) + "\n").encode()


def ler(tenant: UUID, sha256: str) -> bytes | None:
    """O arquivo da prova, ou None se ele não existe ou não é mais o que foi gravado."""
    try:
        dados = (raiz_provas() / str(tenant) / f"{sha256}.json").read_bytes()
    except FileNotFoundError:
        return None
    return dados if hashlib.sha256(dados).hexdigest() == sha256 else None


def _sincronizar(pasta: Path) -> None:
    fd = os.open(pasta, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _gravar_arquivo(tenant: UUID, dados: bytes) -> str:
    """Grava uma vez cada conteúdo e só devolve o SHA-256 com o arquivo inteiro no disco."""
    sha256 = hashlib.sha256(dados).hexdigest()
    pasta = raiz_provas() / str(tenant)
    pasta.mkdir(mode=0o700, parents=True, exist_ok=True)
    for diretorio in (pasta.parent, pasta):
        os.chmod(diretorio, 0o700)
    if ler(tenant, sha256) is not None:
        return sha256
    parcial = pasta / f".{uuid.uuid4()}.parcial"
    try:
        fd = os.open(parcial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as arquivo:
            arquivo.write(dados)
            arquivo.flush()
            os.fsync(arquivo.fileno())
        os.replace(parcial, pasta / f"{sha256}.json")
    except BaseException:
        with suppress(OSError):
            parcial.unlink(missing_ok=True)
        raise
    _sincronizar(pasta)
    return sha256


def _codigo_dos_meses(motivo: str, meses: set[date]) -> str:
    return " ".join([motivo, *(f"{m:%Y-%m}" for m in sorted(meses))])


def _perdidas(db: Session, tenant: UUID) -> set[date]:
    """Meses do índice sem o arquivo no disco, ou com outro tamanho."""
    pasta = raiz_provas() / str(tenant)
    no_disco = {a.name: a.stat().st_size for a in pasta.glob("*.json")}
    return {
        r.mes
        for r in db.execute(
            text("SELECT DISTINCT mes,sha256,tamanho FROM justos_provas WHERE tenant_id=:t"),
            {"t": tenant},
        )
        if no_disco.get(f"{r.sha256}.json") != r.tamanho
    }


def guardar(
    db: Session, tenant: UUID, importacao: UUID, extratos: list[Extrato],
    defeitos: dict[date, str], agora: datetime, falha_apolices: str | None,
    situacoes: Situacoes | None,
) -> list[str]:  # fmt: skip
    """Grava os arquivos e depois o índice, na transação e com a trava da coleta. Nunca derruba a
    coleta: devolve os códigos do que ficou sem prova. Se a transação cair depois, sobra arquivo sem
    índice, nunca índice sem arquivo."""
    chave = segredo()
    if chave is None:
        return ["prova_sem_segredo"]
    if falha_apolices == "segredo_mudou":  # o HMAC não cruzaria com justos_apolices
        return ["prova_segredo_mudou"]
    falhas = []
    try:
        provas, sem_disco = [], set()
        for e in extratos:
            dados = conteudo(e, defeitos.get(e.mes), chave, tenant, situacoes)
            try:
                sha256 = _gravar_arquivo(tenant, dados)
            except OSError:
                sem_disco.add(e.mes)
                continue
            provas.append(
                {
                    "t": tenant,
                    "m": e.mes,
                    "l": agora,
                    "i": importacao,
                    "s": sha256,
                    "b": len(dados),
                    "r": REGRA,
                    "v": VERSAO,
                }
            )
        if sem_disco:
            falhas.append(_codigo_dos_meses("prova_sem_disco", sem_disco))
        if provas:
            with db.begin_nested():
                db.execute(
                    text(
                        "INSERT INTO justos_provas"
                        " (tenant_id,mes,lida_em,importacao_id,sha256,tamanho,regra,versao)"
                        " VALUES(:t,:m,:l,:i,:s,:b,:r,:v)"
                    ),
                    provas,
                )
    except SQLAlchemyError:
        return [*falhas, "prova_sem_indice"]
    except Exception:  # noqa: BLE001 — a mensagem pode trazer dado do portal: só o código
        return [*falhas, "prova_falhou"]
    try:
        with db.begin_nested():
            perdidas = _perdidas(db, tenant)
    except Exception:  # noqa: BLE001 — o índice desta coleta já entrou: só a conferência falhou
        return [*falhas, "prova_nao_conferida"]
    if perdidas:
        falhas.append(_codigo_dos_meses("prova_perdida", perdidas))
    return falhas


@dataclass
class Limpeza:
    provas: int = 0
    arquivos: int = 0
    falhas: int = 0


def expurgar(engine: Engine, agora: float | None = None, *, dry_run: bool = False) -> Limpeza:
    """Tira do índice as coletas de mais de 5 anos e apaga o arquivo que nenhuma coleta usa mais.
    Arquivo fora do índice (banco restaurado, transação que caiu) também espera os 5 anos."""
    agora = time.time() if agora is None else agora
    r = Limpeza()
    with engine.connect() as conn:
        corte: datetime = conn.execute(
            text("SELECT to_timestamp(:a) - interval '5 years'"), {"a": agora}
        ).scalar_one()
        r.provas = conn.execute(
            text("DELETE FROM justos_provas WHERE lida_em < :c"), {"c": corte}
        ).rowcount
        if not dry_run:
            conn.commit()  # o índice sai antes do arquivo: nunca aponta para o que não existe
        try:
            pastas = sorted(raiz_provas().iterdir())
        except FileNotFoundError:
            pastas = []
        except OSError:
            pastas = []
            r.falhas += 1
        for pasta in pastas:
            try:
                _limpar_pasta(conn, pasta, corte.timestamp(), agora, r, dry_run)
            except OSError:
                r.falhas += 1
            if not dry_run:
                conn.commit()
        conn.rollback()
    return r


def _limpar_pasta(
    conn: Connection, pasta: Path, corte: float, agora: float, r: Limpeza, dry_run: bool
) -> None:
    try:
        tenant = UUID(pasta.name)
    except ValueError:
        return
    # Um link levaria a limpeza para fora da pasta das provas.
    if str(tenant) != pasta.name or not stat.S_ISDIR(pasta.lstat().st_mode):
        return
    # A mesma trava da coleta: ela pode estar voltando a usar um arquivo antigo.
    conn.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k,0))"), {"k": f"justos:{tenant}"}
    )
    usados = set(
        conn.execute(
            text("SELECT DISTINCT sha256 FROM justos_provas WHERE tenant_id=:t"), {"t": tenant}
        ).scalars()
    )
    for arquivo in pasta.iterdir():
        if PROVA.fullmatch(arquivo.name):
            limite = corte
        elif PARCIAL.fullmatch(arquivo.name):
            limite = agora - IDADE_PARCIAL
        else:
            continue
        try:
            info = arquivo.lstat()
            if arquivo.stem in usados or not stat.S_ISREG(info.st_mode) or info.st_mtime >= limite:
                continue
            if not dry_run:
                arquivo.unlink()
            elif not os.access(pasta, os.W_OK | os.X_OK):
                raise PermissionError  # a rodada real também não apagaria
            r.arquivos += 1
        except OSError:
            r.falhas += 1
