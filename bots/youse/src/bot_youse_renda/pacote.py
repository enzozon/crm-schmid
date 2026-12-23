"""Pacote de uma coleta: um ZIP com `lote.json` e os CSVs que o sustentam.

É o arquivo que vai para o CRM. Quem recebe usa `ler_pacote`, que não confia no conteúdo: confere
nomes, tamanhos e SHA-256 dos relatórios e refaz a conferência de cada mês.
"""

import hashlib
import io
import struct
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from bot_youse_renda.conferencia import conferir, linhas_fora_do_card
from bot_youse_renda.contrato_crm import LoteYouse, MesYouse
from bot_youse_renda.csvs import Cancelamento, ErroCsv, Venda, ler_cancelamentos, ler_vendas

LOTE = "lote.json"
MAX_ARQUIVO = 8 * 1024 * 1024
MAX_TOTAL = 32 * 1024 * 1024  # descompactado
MAX_ARQUIVOS = 1 + 2 * 60  # cinco anos de meses

COMPRESSOES = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
# ZIP corrompido: o zipfile não tem uma exceção única.
ERROS_ZIP = (
    zipfile.BadZipFile,
    zlib.error,
    EOFError,
    OSError,
    ValueError,
    RuntimeError,  # com senha; inclui NotImplementedError
    struct.error,
)


class ErroPacote(ValueError):
    """A mensagem é só um código, com o nome do arquivo ou do mês. Nunca leva conteúdo."""


@dataclass(frozen=True, repr=False)
class Pacote:
    lote: LoteYouse
    relatorios: dict[str, bytes]


def nomes_do_mes(mes: MesYouse) -> tuple[str, str]:
    prefixo = f"{mes.competencia:%Y-%m}"
    return f"{prefixo}-vendas.csv", f"{prefixo}-cancelamentos.csv"


def conferir_relatorios(
    mes: MesYouse, vendas: bytes, cancelamentos: bytes
) -> tuple[list[str], list[str]]:
    """Refaz a conferência a partir dos CSVs. Devolve `(regras_falhas, avisos)`."""
    lidas: list[Venda] = []
    canceladas: list[Cancelamento] = []
    try:
        lidas = ler_vendas(vendas)
        canceladas = ler_cancelamentos(cancelamentos)
    except ErroCsv as erro:
        return [f"csv:{erro.motivo}"], []
    cards = mes.cards()
    _, falhas = conferir(cards, lidas, canceladas, mes.competencia, mes.periodo_fim)
    return falhas, [] if falhas else linhas_fora_do_card(cards, lidas, canceladas)


def _validar(lote: LoteYouse, relatorios: dict[str, bytes]) -> None:
    meses = [m.competencia for m in lote.meses]
    if not meses or len(set(meses)) != len(meses):
        raise ErroPacote("lote_invalido")
    for mes in lote.meses:
        hashes = (mes.csv_vendas_sha256, mes.csv_cancelamentos_sha256)
        for nome, sha in zip(nomes_do_mes(mes), hashes, strict=True):
            if nome not in relatorios:
                raise ErroPacote(f"relatorio_ausente:{nome}")
            if hashlib.sha256(relatorios[nome]).hexdigest() != sha:
                raise ErroPacote(f"relatorio_diferente:{nome}")


def empacotar(lote: LoteYouse, pasta: Path) -> bytes:
    """ZIP do lote com os CSVs de `pasta`. Recusa relatório ausente ou diferente do conferido."""
    nomes = [nome for mes in lote.meses for nome in nomes_do_mes(mes)]
    relatorios = {n: (pasta / n).read_bytes() for n in nomes if (pasta / n).is_file()}
    _validar(lote, relatorios)
    saida = io.BytesIO()
    with zipfile.ZipFile(saida, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(LOTE, lote.model_dump_json(indent=2).encode())
        for nome, conteudo in relatorios.items():
            z.writestr(nome, conteudo)
    return saida.getvalue()


def ler_pacote(dados: bytes) -> Pacote:
    try:
        with zipfile.ZipFile(io.BytesIO(dados)) as z:
            itens = z.infolist()
            tamanhos = [i.file_size for i in itens]
            if (
                len(itens) > MAX_ARQUIVOS
                or max(tamanhos, default=0) > MAX_ARQUIVO
                or sum(tamanhos) > MAX_TOTAL
            ):
                raise ErroPacote("pacote_grande")
            if any(i.compress_type not in COMPRESSOES for i in itens):
                raise ErroPacote("nao_e_zip")
            arquivos = {i.filename: z.read(i) for i in itens}
    except ErroPacote:
        raise
    except ERROS_ZIP as erro:
        raise ErroPacote("nao_e_zip") from erro
    if LOTE not in arquivos:
        raise ErroPacote("lote_ausente")
    try:
        lote = LoteYouse.model_validate_json(arquivos.pop(LOTE))
    except ValidationError:
        raise ErroPacote("lote_invalido") from None  # o erro do Pydantic cita o conteúdo
    _validar(lote, arquivos)
    if set(arquivos) != {nome for mes in lote.meses for nome in nomes_do_mes(mes)}:
        raise ErroPacote("arquivo_inesperado")
    for mes in lote.meses:
        falhas, avisos = conferir_relatorios(mes, *(arquivos[n] for n in nomes_do_mes(mes)))
        # Relatório fora do formato pode trazer dado pessoal: recusa em vez de guardar como prévia.
        if any(f.startswith("csv:") for f in falhas):
            raise ErroPacote(f"relatorio_ilegivel:{mes.competencia:%Y-%m}")
        esperado = ("nao_confere" if falhas else "ok", falhas, avisos)
        if (mes.conferencia, mes.regras_falhas, mes.avisos) != esperado:
            raise ErroPacote(f"conferencia_diferente:{mes.competencia:%Y-%m}")
    return Pacote(lote, arquivos)
