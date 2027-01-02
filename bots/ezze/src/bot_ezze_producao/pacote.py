"""Pacote de uma coleta: um ZIP com `lote.json` e as respostas que o sustentam.

É o arquivo que vai para o CRM. Quem recebe usa `ler_pacote`, que não confia no conteúdo:
confere nomes, tamanhos, SHA-256 e formato dos arquivos e refaz cada mês a partir deles.

O ZIP e o `lote.json` têm uma forma só, comparada byte a byte: não há onde esconder texto.
"""

import hashlib
import io
import json
import struct
import zipfile
import zlib
from dataclasses import dataclass

from bot_ezze_producao.conferencia import ARQUIVOS, montar_mes
from bot_ezze_producao.contrato_crm import LoteEzze, MesEzze
from bot_ezze_producao.respostas import escrever_propostas, ler_propostas, reduzir

LOTE = "lote.json"
MAX_ARQUIVO = 8 * 1024 * 1024
MAX_TOTAL = 32 * 1024 * 1024  # descompactado
MAX_ARQUIVOS = 1 + len(ARQUIVOS) * 60  # cinco anos de meses
MAX_PACOTE = MAX_TOTAL + 1024 * 1024  # sem compressão: o conteúdo e a folga dos cabeçalhos

DATA_DAS_ENTRADAS = (1980, 1, 1, 0, 0, 0)  # fixa: o mesmo lote dá os mesmos bytes
CIFRADO = 0x1  # bit das opções de uma entrada do ZIP
# ZIP corrompido: o zipfile não tem uma exceção única.
ERROS_ZIP = (
    zipfile.BadZipFile,
    zlib.error,
    EOFError,
    OSError,
    ValueError,
    RuntimeError,  # inclui NotImplementedError
    struct.error,
)


class ErroPacote(ValueError):
    """A mensagem é só um código, com o nome de arquivo esperado ou o mês. Nunca leva conteúdo.

    É sempre lançado fora do `except`: o erro original pode guardar conteúdo.
    """


@dataclass(frozen=True, repr=False)
class Pacote:
    lote: LoteEzze
    arquivos: dict[str, bytes]  # pelo nome no ZIP


def nomes_do_mes(mes: MesEzze) -> dict[str, str]:
    """Da chave do arquivo na coleta (`status-valores` etc.) para o nome dele no ZIP."""
    return {chave: f"{mes.competencia:%Y-%m}-{chave}.json" for chave in sorted(ARQUIVOS)}


def _canonico(chave: str, dados: bytes) -> bytes:
    """Os bytes como o bot grava: chave repetida ou texto a mais não leva nada escondido."""
    if chave == "propostas":
        return escrever_propostas(ler_propostas(dados))
    if not chave.startswith("tela-"):
        return reduzir(dados)
    tela = json.loads(dados)
    return json.dumps({"total": tela["total"], "dias": tela["dias"]}).encode()


def _validar_mes(mes: MesEzze, arquivos: dict[str, bytes]) -> MesEzze:
    """Refaz o mês com os arquivos dele; devolve o refeito, igual ao do lote."""
    nomes = nomes_do_mes(mes)
    for chave, nome in nomes.items():
        if nome not in arquivos:
            raise ErroPacote(f"arquivo_ausente:{nome}")
        if hashlib.sha256(arquivos[nome]).hexdigest() != mes.respostas_sha256.get(chave):
            raise ErroPacote(f"arquivo_diferente:{nome}")
    da_coleta = {chave: arquivos[nome] for chave, nome in nomes.items()}
    refeito: MesEzze | None = None
    fora_do_formato: str | None = None
    try:
        refeito = montar_mes(mes.competencia, mes.periodo_fim, mes.fechado, da_coleta)
        fora_do_formato = next(
            (nomes[c] for c, d in da_coleta.items() if _canonico(c, d) != d), None
        )
    except (ValueError, ArithmeticError):
        refeito = None
    if refeito is None:
        raise ErroPacote(f"resposta_ilegivel:{mes.competencia:%Y-%m}")
    if fora_do_formato:
        raise ErroPacote(f"arquivo_fora_do_formato:{fora_do_formato}")
    if refeito != mes:
        raise ErroPacote(f"mes_diferente:{mes.competencia:%Y-%m}")
    return refeito


def _validar(lote: LoteEzze, arquivos: dict[str, bytes]) -> list[MesEzze]:
    meses = [m.competencia for m in lote.meses]
    if not meses or len(set(meses)) != len(meses):
        raise ErroPacote("lote_invalido")
    refeitos = [_validar_mes(mes, arquivos) for mes in lote.meses]
    if arquivos.keys() != {nome for mes in lote.meses for nome in nomes_do_mes(mes).values()}:
        raise ErroPacote("arquivo_inesperado")
    return refeitos


def _serializar(lote: LoteEzze) -> bytes:
    """O `lote.json`, na única forma aceita."""
    texto: bytes | None = None
    try:
        texto = lote.model_dump_json(indent=2, warnings="error").encode()
    except ValueError:  # o erro dele pode citar o conteúdo
        pass
    if texto is None:
        raise ErroPacote("lote_invalido")
    return texto


def _montar_zip(entradas: dict[str, bytes]) -> bytes:
    """O único ZIP aceito para essas entradas: sem compressão, em ordem de nome."""
    saida = io.BytesIO()
    with zipfile.ZipFile(saida, "w") as z:
        for nome in sorted(entradas):
            entrada = zipfile.ZipInfo(nome, date_time=DATA_DAS_ENTRADAS)
            entrada.compress_type = zipfile.ZIP_STORED
            entrada.create_system = 3  # o padrão muda com o sistema operacional
            entrada.external_attr = 0o600 << 16
            z.writestr(entrada, entradas[nome])
    return saida.getvalue()


def empacotar(lote: LoteEzze, arquivos: dict[str, bytes]) -> bytes:
    """ZIP do lote com os arquivos de cada mês. Só devolve o que `ler_pacote` aceita."""
    if arquivos.keys() - {nome for mes in lote.meses for nome in nomes_do_mes(mes).values()}:
        raise ErroPacote("arquivo_inesperado")  # antes de escrever um nome qualquer no ZIP
    dados = _montar_zip(arquivos | {LOTE: _serializar(lote)})
    ler_pacote(dados)  # a mesma validação de quem recebe
    return dados


def _abrir(dados: bytes) -> dict[str, bytes]:
    """As entradas do ZIP. Nada é lido antes de conferir o que o diretório declara."""
    if len(dados) > MAX_PACOTE:
        raise ErroPacote("pacote_grande")
    motivo = "nao_e_zip"
    try:
        with zipfile.ZipFile(io.BytesIO(dados)) as z:
            itens = z.infolist()
            tamanhos = [i.file_size for i in itens]
            if (
                len(itens) > MAX_ARQUIVOS
                or max(tamanhos, default=0) > MAX_ARQUIVO
                or sum(tamanhos) > MAX_TOTAL
            ):
                motivo = "pacote_grande"
            elif not all(i.filename.isascii() for i in itens):
                # o bot só grava ASCII; outro nome cresce ao remontar e estoura o cabeçalho
                motivo = "pacote_fora_do_formato"
            elif len({i.filename for i in itens}) != len(itens):
                motivo = "arquivo_repetido"
            elif any(i.flag_bits & CIFRADO for i in itens):
                motivo = "nao_e_zip"
            elif any(
                # com compressão, o tamanho declarado não limita o que se descompacta
                i.compress_type != zipfile.ZIP_STORED or i.compress_size != i.file_size
                for i in itens
            ):
                motivo = "pacote_fora_do_formato"
            else:
                entradas: dict[str, bytes] = {}
                for item in itens:
                    with z.open(item) as arquivo:
                        entradas[item.filename] = arquivo.read(item.file_size + 1)
                if all(len(entradas[i.filename]) == i.file_size for i in itens):
                    return entradas
                motivo = "pacote_fora_do_formato"
    except ERROS_ZIP:
        pass
    raise ErroPacote(motivo)


def ler_pacote(dados: bytes) -> Pacote:
    arquivos = _abrir(dados)
    # comentário, campo extra, sobra antes ou depois: nada disso volta ao remontar
    if _montar_zip(arquivos) != dados:
        raise ErroPacote("pacote_fora_do_formato")
    if LOTE not in arquivos:
        raise ErroPacote("lote_ausente")
    texto = arquivos.pop(LOTE)
    lote: LoteEzze | None = None
    try:
        lote = LoteEzze.model_validate_json(texto)
    except (ValueError, ArithmeticError):  # o validador do contrato pode estourar uma data
        pass
    if lote is None:
        raise ErroPacote("lote_invalido")
    refeito = lote.model_copy(update={"meses": _validar(lote, arquivos)})
    # com os meses refeitos: número escrito de outro jeito ou chave repetida não passa
    if _serializar(refeito) != texto:
        raise ErroPacote("lote_invalido")
    return Pacote(refeito, arquivos)
