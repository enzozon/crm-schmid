"""Leitura local do cartão CNPJ, da certidão da SUSEP e do contrato social (spec 044, regra 7).

Sem IA e sem rede. O arquivo é entrada não confiável: o pypdf roda em processo separado
(pdf_texto.py). O texto extraído nunca vai para log nem é gravado: sai só como proposta.
"""

import json
import re
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path
from threading import BoundedSemaphore
from typing import NamedTuple
from unicodedata import normalize

from app.base_corretores.susep import ATIVAS
from app.corretores.schemas import cnpj_valido

TIPOS = ("cartao_cnpj", "comprovante_susep", "contrato_social")
PRAZO = 15.0
PRAZO_VAGA = 10.0
_FILHO = Path(__file__).with_name("pdf_texto.py")
_vagas = BoundedSemaphore(2)  # 2 leituras por vez: o notebook tem 8 GB


class Ilegivel(Exception):
    """Cifrado, corrompido, acima do limite ou lento demais."""


class SemTexto(Exception):
    """Foto ou digitalização: não há texto para ler."""


class Ocupado(Exception):
    """As vagas de leitura não abriram no prazo; não diz nada sobre o arquivo."""


class Lido(NamedTuple):
    campo: str
    valor: str
    trecho: str
    pagina: int
    firme: bool = False  # o rótulo é da própria empresa: só este valor pode bloquear


def _paginas(caminho: Path) -> list[str]:
    if not _vagas.acquire(timeout=PRAZO_VAGA):
        raise Ocupado
    try:
        with caminho.open("rb") as arquivo:
            saida = subprocess.run(
                [sys.executable, "-I", str(_FILHO)],
                stdin=arquivo,
                capture_output=True,
                timeout=PRAZO,
                env={},
                check=True,
            ).stdout
        paginas = [str(p) for p in json.loads(saida)]
    except (subprocess.SubprocessError, ValueError):
        # sem encadear: o stderr do filho pode citar o conteúdo do arquivo
        raise Ilegivel from None
    finally:
        _vagas.release()
    if len(re.sub(r"\W", "", "".join(paginas))) < 20:
        raise SemTexto
    return paginas


def ler(caminho: Path, tipo: str) -> list[Lido]:
    return extrair(tipo, _paginas(caminho))


# --- extração (texto puro, sem arquivo) ---

_ROTULOS = {
    "cnpj": r"numero de inscricao|cnpj(?:/mf)?",
    "razao_social": r"nome empresarial|razao social|denominacao social",
    "susep": r"(?:codigo|registro|numero|no?)(?: d[ao])? susep|numero do registro|susep",
    "cep": r"cep",
    "cidade": r"municipio|cidade",
    "uf": r"uf",
    "situacao": r"situacao(?: cadastral)?",
}
_ALGUM = "|".join(_ROTULOS.values())
_UFS = frozenset(
    "AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO".split()
)
_CNPJ = r"\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}(?!\d)"
_CEP = r"\d{2}\.?\d{3}-?\d{3}(?!\d)"
_SITUACAO = r"(?:ativ|baixad|suspens|cancelad|inativ|nul)[oa]\b|inapt[oa]\b"


def sem_acento(texto: str) -> str:
    """Minúsculas sem acento, com o mesmo comprimento (as posições valem no original)."""
    return "".join((normalize("NFKD", c)[:1] or c).lower()[:1] or c for c in texto)


def digitos(valor: str) -> str:
    return re.sub(r"\D", "", valor)


def _validar(campo: str, bruto: str) -> str | None:
    bruto = bruto.strip(" \t.:;-–|")
    if campo == "cnpj":
        m = re.search(_CNPJ, bruto)
        return digitos(m[0]) if m and cnpj_valido(digitos(m[0])) else None
    if campo == "cep":
        m = re.match(_CEP, bruto)
        return digitos(m[0]) if m else None
    if campo == "uf":
        return bruto[:2] if bruto[:2] in _UFS and not bruto[2:3].isalpha() else None
    if campo == "situacao":
        m = re.match(_SITUACAO, sem_acento(bruto))
        return m[0].upper() if m else None
    if campo == "susep":
        m = re.match(r"\d[\d.\-/]{4,28}\d", bruto)
        return m[0] if m else None
    if campo == "cidade":
        return bruto if re.fullmatch(r"[^\W\d_][^\d:;/]{1,79}", bruto) else None
    return bruto if 3 <= len(bruto) <= 200 and re.search(r"[^\W\d_]{2}", bruto) else None


def _por_rotulo(texto: str, pagina: int) -> Iterable[Lido]:
    linhas = [" ".join(linha.split()) for linha in texto.splitlines() if linha.strip()]
    for i, linha in enumerate(linhas):
        norma = sem_acento(linha)
        for campo, rotulo in _ROTULOS.items():
            # rótulo que abre a linha (valor ao lado ou na linha de baixo) ou seguido de ":"
            m = re.match(rf"(?:{rotulo})(?![a-z])\s*:?", norma) or re.search(
                rf"(?<![a-z])(?:{rotulo})\s*:", norma
            )
            if m is None:
                continue
            fim = re.search(rf"\s(?:{_ALGUM})\s*:", norma[m.end() :])
            bruto = linha[m.end() : m.end() + fim.start() if fim else None]
            trecho = linha
            if not bruto.strip() and i + 1 < len(linhas):
                bruto = linhas[i + 1]
                if re.fullmatch(rf"(?:{_ALGUM})\s*:?", sem_acento(bruto)):
                    continue  # campo vazio: a linha de baixo já é o próximo rótulo
                trecho = f"{linha} {bruto}"
            if valor := _validar(campo, bruto):
                yield Lido(campo, valor, trecho[:200], pagina)


# contrato social é texto corrido
_PROSA = {
    "cnpj": rf"({_CNPJ})",
    "cep": rf"\bcep\D{{0,8}}({_CEP})",
    "razao_social": r"(?:denominacao social|nome empresarial|razao social)(?: de| e| sera)?"
    r"\s*:?\s*[\"“'‘]?([^\"”'’;:]{3,120}?\b(?:ltda|s/?a|eireli|slu)\b)",
    "cidade": r"(?:cidade|municipio) de ([a-z][a-z' ]{1,60}?)\s*[/,–-]\s*[a-z]{2}\b",
    "uf": r"(?:cidade|municipio) de [a-z][a-z' ]{1,60}?\s*[/,–-]\s*([a-z]{2})\b",
}


def _por_prosa(texto: str, pagina: int) -> Iterable[Lido]:
    corrido = " ".join(texto.split())
    norma = sem_acento(corrido)
    for campo, padrao in _PROSA.items():
        for m in re.finditer(padrao, norma):
            if valor := _validar(campo, corrido[m.start(1) : m.end(1)]):
                yield Lido(campo, valor, corrido[max(0, m.start() - 40) : m.end() + 40], pagina)


# Rótulo que, abrindo a linha, só pode ser da própria empresa. A certidão cita o CNPJ do órgão e a
# situação de cada produto; o contrato cita sócias. Fora daqui a divergência aparece sem bloquear.
_FIRMES = {
    ("cartao_cnpj", "cnpj"): "numero de inscricao",
    ("cartao_cnpj", "situacao"): "situacao cadastral",
    ("comprovante_susep", "situacao"): "situacao",
}


def _escolher(tipo: str, vistos: list[Lido], texto: str) -> Lido:
    """O valor sob o rótulo da empresa, se houver; firme só quando nada no documento o contradiz."""
    campo = vistos[0].campo
    rotulo = _FIRMES.get((tipo, campo))
    proprios = [x for x in vistos if rotulo and sem_acento(x.trecho).startswith(rotulo)]
    if not proprios:
        return vistos[0]
    unico = len({comparavel(campo, x.valor) for x in vistos}) == 1
    if tipo == "comprovante_susep":  # qualquer outra menção pode ser a situação da empresa
        unico = unico and len(re.findall(r"\bsituacao\b", texto)) == 1
    return proprios[0]._replace(firme=unico)


def extrair(tipo: str, paginas: Iterable[str]) -> list[Lido]:
    """No máximo uma proposta por campo, com o trecho e a página de onde saiu."""
    paginas = list(paginas)
    texto = sem_acento("\n".join(paginas))
    contrato = tipo == "contrato_social"
    candidatos: dict[str, list[Lido]] = {}
    for n, pagina in enumerate(paginas, 1):
        for lido in (_por_prosa if contrato else _por_rotulo)(pagina, n):
            candidatos.setdefault(lido.campo, []).append(lido)
    return [
        _escolher(tipo, candidatos[c], texto)
        for c in _ROTULOS
        if c in candidatos
        # contrato cita também sócios e filiais: valor ambíguo não é proposto (nem bloqueia)
        and (not contrato or len({comparavel(c, x.valor) for x in candidatos[c]}) == 1)
    ]


# --- comparação ---


def comparavel(campo: str, valor: str) -> str:
    """Forma usada só para comparar: caixa, acento, pontuação e ATIVO/ATIVA não divergem."""
    texto = re.sub(r"[^a-z0-9]+", " ", sem_acento(valor)).strip()
    if campo in ("cnpj", "cep", "susep"):
        return texto.replace(" ", "").lstrip("0") if campo == "susep" else digitos(texto)
    if campo == "situacao":
        return "ativa" if texto.upper() in ATIVAS else texto
    return texto


def bloqueios(lidos: Iterable[Lido], cnpj: str) -> list[str]:
    """Códigos que impedem o preparo (regra 8); nunca o valor lido."""
    return sorted(
        x.campo
        for x in lidos
        if x.firme
        and (
            (x.campo == "cnpj" and x.valor != cnpj)
            or (x.campo == "situacao" and comparavel("situacao", x.valor) != "ativa")
        )
    )
