"""Arquivos das listas dos portais, sem banco e sem navegador (spec 057, parte 17).

- processar: o CSV guardado por 30 dias e as travas de volume (total declarado e 80%).
- escrever/ler: o arquivo de uma leitura, que o navegador entrega ao gravador (leitura_gravador).
  Formato fechado; recusa sempre com motivo fixo, sem mostrar o conteúdo.
"""

import csv
import os
import re
import stat
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from fcntl import LOCK_EX, flock
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    NonNegativeInt,
    PositiveInt,
    StringConstraints,
    ValidationError,
)

from app.base_corretores.adapters._portal_csv import ler_coletado

_PASTA = Path.home() / ".local/state/crm/listas"
# separada do histórico: quem só entrega leituras não precisa tocar na base dos 80%
_ENTREGAS = Path.home() / ".local/state/crm/listas-entregas"
_CAB = ("codigo", "nome", "cnpj", "status_no_portal")
_ARQUIVO = re.compile(r"(ezze|zurich|suhai|justos|youse|mapfre)_[\w-]+\.csv")
MAX_BYTES = 10 * 1024 * 1024
MAX_LINHAS = 20_000
# resposta do navegador ao gravador: OK ou um destes motivos; qualquer outra vira RESPOSTA_INVALIDA
OK = "ok"
LOGIN_NECESSARIO = "login_necessario"  # pedido de reserva ao gravador; nunca é motivo final
RESPOSTA_INVALIDA = "navegador_resposta_invalida"
MOTIVOS_NAVEGADOR = frozenset(
    {
        LOGIN_NECESSARIO,
        RESPOSTA_INVALIDA,
        "aba_nao_abriu",
        "arquivo_formato",
        "arquivo_grande",
        "captcha_no_portal",
        "documento_invalido",
        "erro_inesperado",
        "erro_portal",
        "escolha_de_usuario",
        "falha_na_coleta_ou_no_arquivo",
        "lista_inesperada",
        "login_bloqueado",
        "login_campo_vazio",
        "login_captcha",
        "login_codigo",
        "login_fora_do_portal",
        "login_recusado",
        "login_senha",
        "navegador_indisponivel",
        "navegador_sem_login",
        "paginacao_incompleta",
        "registro_invalido",
        "resposta_inesperada",
        "resposta_invalida",
        "tela_inesperada",
        "tela_inesperada_ou_incompleta",
        "timeout",
        "total_incompleto",
        "total_indisponivel",
    }
)
Linha = tuple[str, str, str, str]
Coleta = tuple[list[Linha], int]
# o PostgreSQL não guarda NUL em texto
_Campo = Annotated[str, StringConstraints(max_length=500, pattern=r"^[^\x00]*$")]


class FalhaLista(RuntimeError):
    pass


class Entrega(BaseModel):
    """O arquivo de uma leitura. Mudança de campo exige versão nova."""

    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    versao: Annotated[int, Field(ge=1, le=1)]  # Literal[1] aceitaria true
    tenant: UUID
    seguradora: str
    leitura: PositiveInt  # leituras_portal.id reservado pelo gravador
    coletada_em: AwareDatetime
    total: NonNegativeInt  # declarado pelo portal
    linhas: Annotated[list[tuple[_Campo, _Campo, _Campo, _Campo]], Field(max_length=MAX_LINHAS)]


def caminho(pasta: Path, tenant: UUID, seguradora: str, leitura: int) -> Path:
    return pasta / f"{seguradora}_{tenant}_{leitura}.json"


def escrever(
    tenant: UUID, seguradora: str, leitura: int, coleta: Coleta, *, pasta: Path = _ENTREGAS
) -> Path:
    """Lado do navegador: grava a leitura de uma vez só (0600, pasta 0700)."""
    linhas, total = coleta
    try:
        entrega = Entrega(
            versao=1,
            tenant=tenant,
            seguradora=seguradora,
            leitura=leitura,
            coletada_em=datetime.now(UTC),
            total=total,
            linhas=linhas,
        )
    except ValidationError:
        raise FalhaLista("arquivo_formato") from None
    dados = entrega.model_dump_json().encode()
    if len(dados) > MAX_BYTES:
        raise FalhaLista("arquivo_grande")
    pasta.mkdir(parents=True, mode=0o700, exist_ok=True)
    pasta.chmod(0o700)
    destino = caminho(pasta, tenant, seguradora, leitura)
    # o prefixo deixa descartar_entregas apagar também o rascunho de um processo que caiu
    with NamedTemporaryFile(dir=pasta, prefix=f"{destino.name}.", delete=False) as temporario:
        rascunho = Path(temporario.name)
        try:
            temporario.write(dados)
            temporario.flush()
            os.fsync(temporario.fileno())
            rascunho.replace(destino)
        finally:
            rascunho.unlink(missing_ok=True)
    return destino


def ler(arquivo: Path) -> Entrega:
    """Lado do gravador: só arquivo comum, do próprio usuário, fechado aos outros e no formato."""
    try:
        # NONBLOCK: um FIFO no lugar do arquivo não pode prender o gravador
        descritor = os.open(arquivo, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descritor, "rb") as fonte:
            info = os.fstat(fonte.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) & 0o077
            ):
                raise FalhaLista("arquivo_inseguro")
            dados = fonte.read(MAX_BYTES + 1)
    except FileNotFoundError:
        raise FalhaLista("arquivo_ausente") from None
    except OSError:
        raise FalhaLista("arquivo_inseguro") from None
    if len(dados) > MAX_BYTES:
        raise FalhaLista("arquivo_grande")
    try:
        return Entrega.model_validate_json(dados)
    except ValidationError:
        raise FalhaLista("arquivo_formato") from None


def descartar_entregas(pasta: Path, tenant: UUID, seguradora: str) -> None:
    """Sobras de leituras anteriores: têm dado pessoal e nenhuma pode mais ser aplicada."""
    for arquivo in pasta.glob(f"{seguradora}_{tenant}_*.json*"):
        arquivo.unlink(missing_ok=True)


def _arquivos(pasta: Path, agora: datetime, *, expurgar: bool) -> list[Path]:
    corte = (agora - timedelta(days=30)).timestamp()
    recentes = []
    for arquivo in pasta.glob("*.csv"):
        if not _ARQUIVO.fullmatch(arquivo.name) or arquivo.is_symlink() or not arquivo.is_file():
            continue
        if arquivo.stat().st_mtime < corte:
            if expurgar:
                arquivo.unlink()
        else:
            recentes.append(arquivo)
    return recentes


def processar(
    seguradora: str,
    tenant: UUID,
    dry_run: bool,
    cruzar_arquivo: Callable[[str, Path, UUID], int],
    *,
    pasta: Path = _PASTA,
    coletor: Callable[[str], Coleta],
    ensaio: Callable[[list[Linha]], None] | None = None,
) -> int:
    """coletor: quem lê o portal (a Youse vem da vistoria). ensaio: no dry-run, recebe a lista
    já conferida (travas de total e 80%) sem nada gravado."""
    if not dry_run:
        pasta.mkdir(parents=True, mode=0o700, exist_ok=True)
    descritor = os.open(pasta, os.O_DIRECTORY | os.O_NOFOLLOW) if pasta.exists() else None
    try:
        if descritor is not None:
            flock(descritor, LOCK_EX)
            if not dry_run:
                os.fchmod(descritor, 0o700)
        agora = datetime.now(UTC)
        arquivos = _arquivos(pasta, agora, expurgar=not dry_run)
        prefixo = f"{seguradora}_{tenant}_"
        marcador = pasta / f"{prefixo}total"
        anteriores = [arq for arq in arquivos if arq.name.startswith(prefixo)]
        anterior = 0
        for arquivo in anteriores:
            with arquivo.open(encoding="utf-8", newline="") as fonte:
                anterior = max(anterior, sum(1 for _ in csv.reader(fonte, delimiter=";")) - 1)
        if (
            not anteriores
            and marcador.is_file()
            and marcador.stat().st_mtime >= (agora - timedelta(days=30)).timestamp()
        ):
            anterior = int(marcador.read_text(encoding="ascii"))
        linhas, esperado = coletor(seguradora)
        print(f"coletadas={len(linhas)} esperadas={esperado} anteriores={anterior}")
        if len(linhas) != esperado:
            raise FalhaLista("total_incompleto")
        if not linhas:
            raise FalhaLista("lista_vazia")
        if 5 * len(linhas) < 4 * anterior:
            raise FalhaLista("total_abaixo_de_80_por_cento")
        if dry_run:
            if ensaio is not None:
                ensaio(linhas)
            return 0
        destino = pasta / f"{prefixo}{agora:%Y%m%dT%H%M%S%f}.csv"
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="", dir=pasta, delete=False
        ) as temporario:
            rascunho = Path(temporario.name)
            try:
                escritor = csv.writer(temporario, delimiter=";")
                escritor.writerow(_CAB)
                escritor.writerows(linhas)
                temporario.close()
                ler_coletado(rascunho, sem_status=seguradora in {"zurich", "justos"})
                rascunho.replace(destino)
            finally:
                rascunho.unlink(missing_ok=True)
        # lista que não chegou a ser cruzada não pode virar a base dos 80% da próxima
        codigo = 1
        try:
            codigo = cruzar_arquivo(seguradora, destino, tenant)
        finally:
            if codigo != 0:
                destino.unlink(missing_ok=True)
        if codigo != 0:
            return codigo
        with NamedTemporaryFile(mode="w", encoding="ascii", dir=pasta, delete=False) as total:
            rascunho = Path(total.name)
            try:
                total.write(f"{len(linhas)}\n")
                total.close()
                rascunho.replace(marcador)
            finally:
                rascunho.unlink(missing_ok=True)
        return 0
    finally:
        if descritor is not None:
            os.close(descritor)
