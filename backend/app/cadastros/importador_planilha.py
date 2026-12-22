"""Leitura da planilha única de respostas do Forms, com erros sem valores de origem."""

import csv
import re
import unicodedata
from collections.abc import Generator, Iterator
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO, StringIO
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from openpyxl import load_workbook

from app.corretores.schemas import cnpj_valido
from app.producao.importadores.bi_xlsx import conferir_tamanho

COLUNAS = {
    "enviado_em": "Carimbo de data/hora",
    "razao_social": "Razão Social",
    "cnpj": "CNPJ",
    "susep": "SUSEP da Corretora",
    "logradouro": "Endereço Completo",
    "multicalculo": "A corretora utiliza multicálculo? Se sim, qual?",
    "telefone": "Telefone da Corretora",
    "email": "E-mail da Corretora",
    "foco": "Qual o foco da corretora?",
    "producao_ano": "Produção da corretora no último ano",
    "seguradoras": "Quais seguradoras deseja cadastrar?",
    "simples": "Optante pelo Simples? Se sim, informar a alíquota.",
    "comprovante_endereco": "Comprovante de Endereço",
    "contrato_social": "Contrato Social",
    "cartao_cnpj": "Cartão CNPJ",
    "comprovante_bancario": "Comprovante de Dados Bancários",
    "inscricao_municipal": "Inscrição Municipal",
    "documento_socios": "Documento do Responsável Técnico e Sócios",
    "termo": "Informativo sobre a LGPD e Termo de Consentimento",
    "documentos_adicionais": "Documentos e declarações adicionais",
    "retorno": "RETORNO HEVELYN",
}
DOCUMENTOS = (
    "comprovante_endereco",
    "contrato_social",
    "cartao_cnpj",
    "comprovante_bancario",
    "documento_socios",
    "documentos_adicionais",
)
TEXTOS = (
    "susep",
    "logradouro",
    "numero",
    "complemento",
    "bairro",
    "cidade",
    "contato_nome",
    "inscricao_municipal",
)
OPCIONAIS = set(TEXTOS) | {"cep", "uf", "whatsapp", "aliquota_iss"}
FUSO = ZoneInfo("America/Sao_Paulo")


class EntradaInvalida(ValueError):
    pass


@dataclass
class Linha:
    numero: int
    enviado_em: datetime = datetime.min.replace(tzinfo=UTC)
    cnpj: str = ""
    campos: dict[str, object] = field(default_factory=dict)
    seguradoras: list[str] = field(default_factory=list)
    documentos: list[tuple[str, str]] = field(default_factory=list)
    termo: str = ""
    retorno: str = ""
    rejeicao: str | None = None
    avisos: list[str] = field(default_factory=list)


def normalizar(valor: str, *, palavras: bool = False) -> str:
    plano = "".join(
        c for c in unicodedata.normalize("NFKD", valor.casefold()) if not unicodedata.combining(c)
    )
    return re.sub(r"[^a-z0-9]+", " " if palavras else "", plano).strip()


def _cabecalho(valor: str) -> str:
    return re.sub(r"^iinformativo", "informativo", normalizar(valor))


def _texto(valor: object) -> str:
    return str(valor).strip() if valor is not None else ""


def _lista(valor: str) -> list[str]:
    return [v.strip() for v in re.split(r"[,;]", valor) if v.strip()]


def _registros(dados: bytes, formato: str) -> Generator[tuple[int, tuple[object, ...]], None, None]:
    if formato == ".csv":
        leitor = csv.reader(StringIO(dados.decode("utf-8-sig"), newline=""), strict=True)
        while True:
            numero = leitor.line_num + 1
            registro = next(leitor, None)
            if registro is None:
                return
            yield numero, tuple(registro)
    elif formato == ".xlsx":
        conferir_tamanho(BytesIO(dados))
        with closing(load_workbook(BytesIO(dados), read_only=True, data_only=True)) as livro:
            yield from enumerate(livro.worksheets[0].values, 1)
    else:
        raise EntradaInvalida("formato_invalido")


def _cnpj(valor: str) -> str:
    if re.fullmatch(r"[0-9]+(?:[.,][0-9]+)?(?:[eE][+-]?[0-9]+)?", valor):
        digitos = valor
        if not valor.isdecimal():
            numero = Decimal(valor.replace(",", "."))
            if not 0 <= numero < 10**14 or numero != numero.to_integral_value():
                raise EntradaInvalida("cnpj_invalido")
            digitos = str(int(numero))
    elif re.fullmatch(r"[0-9./ -]+", valor):
        digitos = re.sub(r"[^0-9]", "", valor)
    else:
        raise EntradaInvalida("cnpj_invalido")
    digitos = digitos.zfill(14)
    if not cnpj_valido(digitos):
        raise EntradaInvalida("cnpj_invalido")
    return digitos


def _data(valor: str) -> datetime:
    try:
        try:
            data = datetime.fromisoformat(valor)
        except ValueError:
            data = datetime.strptime(valor, "%d/%m/%Y %H:%M:%S")
        return data.replace(tzinfo=data.tzinfo or FUSO).astimezone(UTC)
    except (ValueError, OverflowError) as erro:
        raise EntradaInvalida("carimbo_invalido") from erro


def _numero(valor: str, motivo: str) -> Decimal:
    valor = valor.removeprefix("R$").strip().removesuffix("%").strip()
    if "," in valor:
        valor = valor.replace(".", "").replace(",", ".")
    try:
        numero = Decimal(valor)
    except InvalidOperation as erro:
        raise EntradaInvalida(motivo) from erro
    if not numero.is_finite() or abs(numero.adjusted()) > 100:
        raise EntradaInvalida(motivo)
    return numero


def _campos(linha: Linha, valores: dict[str, str]) -> None:
    if not valores["razao_social"]:
        raise EntradaInvalida("razao_social_ausente")
    linha.campos["razao_social"] = valores["razao_social"]
    linha.campos.update({campo: valores[campo] for campo in TEXTOS if valores.get(campo)})
    for campo in ("multicalculo", "foco"):
        linha.campos[campo] = _lista(valores[campo])
    if email := valores["email"].lower():
        if not re.fullmatch(r"[^@\s]+@[^@\s]+", email):
            raise EntradaInvalida("email_invalido")
        linha.campos["email"] = email
    for campo in ("telefone", "whatsapp", "cep"):
        if valor := valores.get(campo):
            digitos = re.sub(r"[^0-9]", "", valor)
            valido = len(digitos) == 8 if campo == "cep" else 10 <= len(digitos) <= 13
            if not valido:
                raise EntradaInvalida(f"{campo}_invalido")
            linha.campos[campo] = digitos
    if uf := valores.get("uf"):
        if (
            uf.upper()
            not in (
                "AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO"
            ).split()
        ):
            raise EntradaInvalida("uf_invalida")
        linha.campos["uf"] = uf.upper()
    if producao := valores["producao_ano"]:
        quantidade = _numero(producao, "producao_invalida")
        if quantidade < 0:
            raise EntradaInvalida("producao_invalida")
        linha.campos["producao_ano"] = str(quantidade)
    if simples := valores["simples"]:
        resposta = normalizar(simples, palavras=True)
        if resposta in {"nao", "nao optante"}:
            linha.campos["simples"] = False
        else:
            taxa = re.sub(r"^sim\b[\s,:;\-]*", "", simples, flags=re.I)
            linha.campos["simples"] = True
            if aliquota := valores.get("aliquota_iss") or taxa:
                decimal = _numero(aliquota, "aliquota_iss_invalida")
                if not Decimal(".01") <= decimal <= 5:
                    raise EntradaInvalida("aliquota_iss_invalida")
                linha.campos["aliquota_iss"] = str(decimal)


def _links(linha: Linha, valores: dict[str, str]) -> None:
    inscricao = valores["inscricao_municipal"]
    if "://" in inscricao:
        linha.campos.pop("inscricao_municipal", None)
    for tipo in (*DOCUMENTOS, "inscricao_municipal"):
        if tipo == "inscricao_municipal" and "://" not in inscricao:
            continue
        for url in dict.fromkeys(re.split(r"[,;\s]+", valores[tipo])):
            if not url:
                continue
            try:
                partes = urlsplit(url)
                valido = (
                    partes.scheme == "https"
                    and partes.netloc.lower() in {"drive.google.com", "docs.google.com"}
                    and partes.path not in {"", "/"}
                    and not any(ord(c) < 32 for c in url)
                )
            except ValueError:
                valido = False
            if valido:
                linha.documentos.append((tipo, url))
            elif f"{tipo}_link_invalido" not in linha.avisos:
                linha.avisos.append(f"{tipo}_link_invalido")


def ler_linhas(dados: bytes, caminho: Path, colunas: dict[str, str]) -> Iterator[Linha]:
    registros = _registros(dados, caminho.suffix.lower())
    with closing(registros):
        primeiro = next(registros, None)
        if primeiro is None:
            raise EntradaInvalida("cabecalho_ausente")
        _, cabecalho = primeiro
        indices: dict[str, int] = {}
        nomes = {_cabecalho(nome): campo for campo, nome in colunas.items()}
        termo = _cabecalho(colunas["termo"])
        for i, valor in enumerate(cabecalho):
            nome = _cabecalho(_texto(valor))
            if nome.startswith(termo):
                nome = termo
            if nome in nomes:
                campo = nomes[nome]
                if campo in indices:
                    raise EntradaInvalida("cabecalho_duplicado")
                indices[campo] = i
        if not {"enviado_em", "cnpj", "razao_social", "seguradoras"} <= indices.keys():
            raise EntradaInvalida("cabecalho_obrigatorio_ausente")
        for numero, registro in registros:
            if not any(_texto(v) for v in registro):
                continue
            valores = dict.fromkeys(COLUNAS.keys() | OPCIONAIS, "")
            valores.update(
                {
                    campo: _texto(registro[i]) if i < len(registro) else ""
                    for campo, i in indices.items()
                }
            )
            linha = Linha(numero, retorno=valores["retorno"], termo=valores["termo"])
            try:
                if any("\x00" in v for v in valores.values()):
                    raise EntradaInvalida("caractere_invalido")
                linha.cnpj = _cnpj(valores["cnpj"])
                linha.enviado_em = _data(valores["enviado_em"])
                _campos(linha, valores)
                linha.seguradoras = _lista(valores["seguradoras"])
                _links(linha, valores)
            except EntradaInvalida as erro:
                linha.rejeicao = str(erro)
            yield linha
