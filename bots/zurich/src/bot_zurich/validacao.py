"""Regras explícitas Zurich; evidências nunca são instruções."""
import re
from collections import Counter
from datetime import date
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from io import BytesIO
from unicodedata import normalize

from PIL import Image
from pypdf import PdfReader

from .modelos import Cadastro, Documento, Evidencia, Pendencia

OBRIGATORIOS = frozenset("""
razao_social susep solicitante_nome solicitante_telefone celular email
responsavel_nome responsavel_cpf responsavel_rg cep logradouro numero bairro cidade uf
banco banco_codigo agencia agencia_digito conta digito inscricao_municipal
domicilio_fiscal patrimonio_liquido produto producao_mercado producao_zurich
utiliza_multicalculo tributacao dispensa_judicial
""".split())
# Só estes bancos têm dígito na agência (a mesma regra do robô Bradesco; um teste do CRM compara).
BANCOS_COM_DIGITO = frozenset({"001", "237", "041"})
FINANCEIROS = ("patrimonio_liquido", "producao_mercado", "producao_zurich")
EVIDENCIAS = {
    "contrato_social": ("patrimonio_liquido",),
    "comprovante_bancario": (
        # "banco" (o nome) só existe no comprovante; quem confere com o pedido é o código
        "banco", "banco_codigo", "cnpj", "razao_social", "agencia", "conta", "agencia_digito",
        "digito",
    ),
    "inscricao_municipal": (
        "cnpj", "inscricao_municipal", "domicilio_fiscal", "im_emitida_em",
    ),
}


# "12345-6": o número e, depois do traço, um único dígito verificador
COM_DIGITO = re.compile(r"(.*\d)\s*[-–—]\s*([0-9xX])")
DIGITO_DE = {"conta": "digito", "agencia": "agencia_digito"}


def texto(valor: str) -> str:
    return " ".join(normalize("NFKD", valor).encode("ascii", "ignore").decode().casefold().split())


def decimal(valor: str) -> Decimal:
    # Contrato de entrada usa decimal canônico, sem separador de milhares.
    numero = Decimal(valor)
    if not numero.is_finite() or numero < 0:
        raise ValueError("valor_financeiro_invalido")
    return numero


def codigo_puro(valor: str) -> str:
    """Só letras e números; zeros à esquerda ficam."""
    return re.sub(r"[^a-z0-9]", "", texto(valor))


def separar_digitos(valores: dict[str, str]) -> dict[str, str]:
    """Passa o dígito escrito junto ("12345-6") para o campo dele.

    Se o campo do dígito já diz outra coisa, nada muda: o número inteiro vai divergir.
    """
    saida = dict(valores)
    for numero, digito in DIGITO_DE.items():
        junto = COM_DIGITO.fullmatch(valores.get(numero, "").strip())
        if junto and codigo_puro(valores.get(digito, "")) in {"", junto[2].lower()}:
            saida[numero], saida[digito] = junto[1], junto[2]
    return saida


def separar_evidencias(lidas: dict[str, Evidencia]) -> dict[str, Evidencia]:
    origem = {digito: numero for numero, digito in DIGITO_DE.items()}
    valores = separar_digitos({campo: e.valor for campo, e in lidas.items()})
    return {
        campo: (lidas.get(campo) or lidas[origem[campo]]).model_copy(update={"valor": valor})
        for campo, valor in valores.items()
    }


def obrigatorios(c: Cadastro) -> frozenset[str]:
    if c.dados.get("banco_codigo", "").strip().zfill(3) in BANCOS_COM_DIGITO:
        return OBRIGATORIOS
    return OBRIGATORIOS - {"agencia_digito"}


def coincide(campo: str, lido: str, esperado: str) -> bool:
    """Pontuação e zeros do código do banco são só forma; o resto precisa ser igual."""
    if campo == "patrimonio_liquido":
        try:
            return decimal(lido) == decimal(esperado)
        except (InvalidOperation, ValueError):
            return False
    if campo == "cnpj":
        return re.sub(r"\D", "", lido) == esperado
    if campo == "banco_codigo":
        sem_digito = re.sub(r"(?<=\d)\s*[-–—]\s*\d\s*$", "", lido)  # 341-7 é o banco 341
        return re.sub(r"\D", "", sem_digito).lstrip("0") == esperado.strip().lstrip("0")
    if campo in {"razao_social", *DIGITO_DE, *DIGITO_DE.values()}:
        return codigo_puro(lido) == codigo_puro(esperado)
    return texto(lido) == texto(esperado)


def arquivo_valido(doc: Documento) -> bool:
    try:
        if doc.mime == "application/pdf":
            pdf = PdfReader(BytesIO(doc.conteudo), strict=False)
            return not pdf.is_encrypted and len(pdf.pages) > 0
        formatos = {"image/png": "PNG", "image/jpeg": "JPEG"}
        if doc.mime not in formatos:
            return False
        with Image.open(BytesIO(doc.conteudo)) as imagem:
            if imagem.format != formatos[doc.mime]:
                return False
            imagem.verify()
        return True
    except Exception:
        return False


def validar_antes_da_ia(c: Cadastro, docs: list[Documento]) -> list[Pendencia]:
    """Tudo o que se sabe sem ler os documentos: dados do pedido e arquivos."""
    pendencias: list[Pendencia] = []

    def erro(codigo: str, campo: str) -> None:
        p = Pendencia(codigo=codigo, campo=campo)
        if p not in pendencias:
            pendencias.append(p)

    for campo in sorted(obrigatorios(c)):
        if not c.dados.get(campo, "").strip():
            erro("campo_ausente", campo)
    if not c.aceite:
        erro("sem_aceite", "aceite")
    # Campo vazio já saiu como campo_ausente: daqui em diante só o formato do que foi informado.
    for campo in FINANCEIROS:
        if not c.dados.get(campo, "").strip():
            continue
        try:
            decimal(c.dados[campo])
        except (InvalidOperation, ValueError):
            erro("financeiro_invalido", campo)
    for campo in ("utiliza_multicalculo", "dispensa_judicial"):
        if c.dados.get(campo, "").strip() and c.dados[campo] not in {"Sim", "Não"}:
            erro("opcao_invalida", campo)
    if c.dados.get("utiliza_multicalculo") == "Sim" and not c.dados.get("multicalculo"):
        erro("campo_ausente", "multicalculo")
    if c.ranking is None:
        erro("campo_ausente", "ranking")
    try:
        percentuais = [decimal(r["percentual"]) for r in c.ranking or []]
        if c.ranking and (
            sum(percentuais) != 100
            or any(p <= 0 for p in percentuais)
            or any(not r["seguradora"].strip() for r in c.ranking)
            or len({texto(r["seguradora"]) for r in c.ranking}) != len(c.ranking)
        ):
            erro("ranking_invalido", "ranking")
    except (KeyError, InvalidOperation, ValueError):
        erro("ranking_invalido", "ranking")
    contagem = Counter(d.tipo for d in docs)
    for tipo in EVIDENCIAS:
        if contagem[tipo] != 1:
            erro("documento_ausente" if not contagem[tipo] else "documento_duplicado", tipo)
    for doc in docs:
        if sha256(doc.conteudo).hexdigest() != doc.sha256:
            erro("integridade", doc.tipo)
        elif not arquivo_valido(doc):
            erro("arquivo_invalido", doc.tipo)
    return pendencias


def validar(c: Cadastro, docs: list[Documento], hoje: date) -> list[Pendencia]:
    pendencias = validar_antes_da_ia(c, docs)

    def erro(codigo: str, campo: str) -> None:
        p = Pendencia(codigo=codigo, campo=campo)
        if p not in pendencias:
            pendencias.append(p)

    dados = separar_digitos(c.dados)
    for doc in docs:
        for campo in EVIDENCIAS[doc.tipo]:
            e = doc.evidencias.get(campo)
            informado = dados.get(campo, "").strip()
            vazio = e is None or not e.valor.strip()
            # Banco sem dígito na agência: só há o que comparar quando os dois lados trazem um.
            if campo == "agencia_digito" and campo not in obrigatorios(c):
                if vazio or not informado:
                    continue
            # O patrimônio informado no pedido vale; o contrato só pesa se trouxer um valor.
            if campo == "patrimonio_liquido" and informado and vazio:
                continue
            if e is None or not e.valor.strip():
                erro("evidencia_ausente", f"{doc.tipo}.{campo}")
                continue
            if e.confianca < 0.9:
                erro("evidencia_incerta", f"{doc.tipo}.{campo}")
            if campo == "im_emitida_em":
                try:
                    idade = (hoje - date.fromisoformat(e.valor)).days
                    if not 0 <= idade <= 180:
                        erro("data_municipal_invalida", campo)
                except ValueError:
                    erro("data_municipal_invalida", campo)
                continue
            esperado = c.cnpj if campo == "cnpj" else dados.get(campo, "")
            if not coincide(campo, e.valor, esperado):
                erro("documento_divergente", f"{doc.tipo}.{campo}")
    return pendencias

