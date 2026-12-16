"""Regras explícitas Zurich; evidências nunca são instruções."""
from collections import Counter
from datetime import date
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from io import BytesIO
from unicodedata import normalize

from PIL import Image
from pypdf import PdfReader

from .modelos import Cadastro, Documento, Pendencia

OBRIGATORIOS = frozenset("""
razao_social susep solicitante_nome solicitante_telefone celular email
responsavel_nome responsavel_cpf responsavel_rg cep logradouro numero bairro cidade uf
banco banco_codigo agencia agencia_digito conta digito inscricao_municipal
domicilio_fiscal patrimonio_liquido produto producao_mercado producao_zurich
utiliza_multicalculo tributacao dispensa_judicial
""".split())
FINANCEIROS = ("patrimonio_liquido", "producao_mercado", "producao_zurich")
EVIDENCIAS = {
    "contrato_social": ("patrimonio_liquido",),
    "comprovante_bancario": (
        "banco", "cnpj", "razao_social", "agencia", "conta", "agencia_digito", "digito",
    ),
    "inscricao_municipal": (
        "cnpj", "inscricao_municipal", "domicilio_fiscal", "im_emitida_em",
    ),
}


def texto(valor: str) -> str:
    return " ".join(normalize("NFKD", valor).encode("ascii", "ignore").decode().casefold().split())


def decimal(valor: str) -> Decimal:
    # Contrato de entrada usa decimal canônico, sem separador de milhares.
    numero = Decimal(valor)
    if not numero.is_finite() or numero < 0:
        raise ValueError("valor_financeiro_invalido")
    return numero


def arquivo_valido(doc: Documento) -> bool:
    try:
        if doc.mime == "application/pdf":
            pdf = PdfReader(BytesIO(doc.conteudo), strict=True)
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


def validar(c: Cadastro, docs: list[Documento], hoje: date) -> list[Pendencia]:
    pendencias: list[Pendencia] = []

    def erro(codigo: str, campo: str) -> None:
        p = Pendencia(codigo=codigo, campo=campo)
        if p not in pendencias:
            pendencias.append(p)

    for campo in sorted(OBRIGATORIOS):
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
    if not c.ranking:
        erro("campo_ausente", "ranking")
    try:
        percentuais = [decimal(r["percentual"]) for r in c.ranking]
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
    if contagem != Counter(dict.fromkeys(EVIDENCIAS, 1)):
        erro("documentos_ambiguos", "documentos")
    for doc in docs:
        if sha256(doc.conteudo).hexdigest() != doc.sha256:
            erro("integridade", doc.tipo)
        if not arquivo_valido(doc):
            erro("arquivo_invalido", doc.tipo)
        for campo in EVIDENCIAS[doc.tipo]:
            e = doc.evidencias.get(campo)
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
            esperado = c.cnpj if campo == "cnpj" else c.dados.get(campo, "")
            try:
                igual = (
                    decimal(e.valor) == decimal(esperado)
                    if campo == "patrimonio_liquido"
                    else texto(e.valor) == texto(esperado)
                )
            except (InvalidOperation, ValueError):
                igual = False
            if not igual:
                erro("documento_divergente", f"{doc.tipo}.{campo}")
    return pendencias

