"""Regras puras do robô MAPFRE (spec 025): e-mail, ficha XLSX, anexos e prévia.

Sem banco, sem rede e sem navegador. A lógica do e-mail e da leitura estrita dos PDFs veio do
protótipo da PR #227 (bots/mapfre/bot_mapfre.py).

A prévia segue o formato da Excelsior ({etapa, campo, valor}) com etapas numeradas:
1 = cabeçalhos e corpo do e-mail, 2 = os 7 campos do corpo, 3 = as 21 colunas da ficha,
4 = os anexos (valor = SHA-256, mais mime e tamanho).
"""

import hashlib
import html
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from email import policy
from email.message import EmailMessage
from email.utils import formatdate
from io import BytesIO
from typing import Any

from openpyxl import Workbook, load_workbook
from pypdf import PdfReader, PdfWriter

PDF = "application/pdf"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
FICHA = "formulario_mapfre.xlsx"
# tipo em pedido_documentos -> nome do anexo
DOCUMENTOS = {
    "contrato_social": "contrato_social.pdf",
    "cartao_cnpj": "cartao_cnpj.pdf",
    "comprovante_susep": "cartao_susep.pdf",
}
ANEXOS = (FICHA, *DOCUMENTOS.values())
IMAGENS = frozenset({"image/jpeg", "image/png"})
ABA_FICHA = "Formulário"
TITULO_ACESSO = "Dados do sócio para cadastro no Mapfre Negócios"
# shortcut: teto de 3 MB por requisição à Graph (o MIME vai em base64 no corpo do POST);
# a sessão de upload, para anexos maiores, fica para a fase do envio real
LIMITE_MB_TETO = 3
LIMITE_MB_PADRAO = LIMITE_MB_TETO
# Message-ID fixo por execução (regra 8): domínio do CRM, não da caixa
DOMINIO_MESSAGE_ID = "crm.tschmid.com.br"

# shortcut: rótulos provisórios (spec 025, regra 6) até chegar o modelo vazio da Hevelyn (D1);
# com ele, conferir os 21 cabeçalhos e a ordem aqui e no teste.
COLUNAS = (
    ("razao_social", "Razão social"),
    ("cnpj", "CNPJ"),
    ("susep", "Código SUSEP"),
    ("inscricao_municipal", "Inscrição municipal"),
    ("simples", "Optante pelo Simples"),
    ("cep", "CEP"),
    ("logradouro", "Logradouro"),
    ("numero", "Número"),
    ("complemento", "Complemento"),
    ("bairro", "Bairro"),
    ("cidade", "Cidade"),
    ("uf", "UF"),
    ("contato_nome", "Nome do contato"),
    ("email", "E-mail"),
    ("telefone", "Telefone"),
    ("banco_codigo", "Banco"),
    ("agencia", "Agência"),
    ("conta", "Conta com dígito"),
    ("assessoria_nome", "Assessoria"),
    ("assessoria_documento", "CNPJ da assessoria"),
    ("data_solicitacao", "Data da solicitação"),
)
OPCIONAIS = frozenset({"complemento"})
# valores_fixos obrigatórios da config `mapfre` (D2, D4); o CPF tem DV conferido
FIXOS = (
    "remetente",
    "destinatario",
    "saudacao",
    "assunto",
    "assessoria_nome",
    "assessoria_documento",
    "acesso_nome",
    "acesso_cpf",
    "acesso_email",
    "acesso_telefone",
)
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class Recusa(Exception):
    """Para o preparo com um motivo do catálogo (mapfre.<motivo>)."""

    def __init__(self, motivo: str) -> None:
        super().__init__(motivo)
        self.motivo = motivo


@dataclass(frozen=True)
class Documento:
    tipo: str
    mime: str
    conteudo: bytes


@dataclass(frozen=True)
class Pacote:
    """O e-mail como será enviado: a prévia é derivada daqui."""

    de: str
    para: str
    cc: str
    assunto: str
    corpo: str
    campos: tuple[tuple[str, str], ...]
    ficha: tuple[tuple[str, str, str], ...]  # (campo, coluna, valor)
    anexos: tuple[tuple[str, str, bytes], ...]  # (nome, mime, bytes), na ordem de ANEXOS

    def previa(self) -> list[dict[str, Any]]:
        email = [("de", self.de), ("para", self.para)]
        if self.cc:
            email.append(("cc", self.cc))
        email += [("assunto", self.assunto), ("corpo", self.corpo)]
        return [
            *({"etapa": 1, "campo": c, "valor": v} for c, v in email),
            *({"etapa": 2, "campo": c, "valor": v} for c, v in self.campos),
            *({"etapa": 3, "campo": c, "rotulo": r, "valor": v} for c, r, v in self.ficha),
            *(
                {
                    "etapa": 4,
                    "campo": nome,
                    "valor": hashlib.sha256(dados).hexdigest(),
                    "mime": mime,
                    "tamanho": len(dados),
                }
                for nome, mime, dados in self.anexos
            ),
        ]


def _digitos(valor: Any) -> str:
    return re.sub(r"\D", "", str(valor or ""))


def cpf_valido(cpf: str) -> bool:
    numeros = [int(c) for c in cpf]
    if len(numeros) != 11 or len(set(numeros)) == 1:
        return False
    for tamanho in (9, 10):
        soma = sum(n * (tamanho + 1 - i) for i, n in enumerate(numeros[:tamanho]))
        if (soma * 10 % 11) % 10 != numeros[tamanho]:
            return False
    return True


def formatar_cnpj(valor: Any) -> str:
    d = _digitos(valor)
    return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}" if len(d) == 14 else str(valor or "")


def formatar_cpf(cpf: str) -> str:
    return f"{cpf[:3]}.{cpf[3:6]}.{cpf[6:9]}-{cpf[9:]}"


def conferir_fixos(fixos: Mapping[str, Any]) -> None:
    """Config `mapfre` completa (regra 5); senão, config_incompleta antes de qualquer arquivo."""
    for chave in FIXOS:
        valor = fixos.get(chave)
        if not isinstance(valor, str) or not valor.strip() or len(valor.splitlines()) != 1:
            raise Recusa("config_incompleta")
    if not cpf_valido(_digitos(fixos["acesso_cpf"])):
        raise Recusa("config_incompleta")
    for chave in ("remetente", "destinatario", "acesso_email"):
        if not EMAIL.match(fixos[chave].strip()):
            raise Recusa("config_incompleta")
    cc = fixos.get("cc")
    if cc is not None and (not isinstance(cc, str) or (cc and not EMAIL.match(cc.strip()))):
        raise Recusa("config_incompleta")


# --- documentos ---


def validar_pdf(conteudo: bytes) -> None:
    """Leitura estrita de todas as páginas (protótipo): PDF truncado ou sem página é recusado."""
    try:
        leitor = PdfReader(BytesIO(conteudo), strict=True)
        if not leitor.pages:
            raise ValueError("sem páginas")
        for pagina in leitor.pages:
            fluxo = pagina.get_contents()
            if fluxo is not None:
                _ = fluxo.operations  # o leitor só interpreta o fluxo ao acessar as operações
    except Exception as erro:
        raise Recusa("documento_ilegivel") from erro


def _juntar(pdfs: list[bytes]) -> bytes:
    if len(pdfs) == 1:
        return pdfs[0]
    escritor = PdfWriter()
    for pdf in pdfs:
        escritor.append(BytesIO(pdf))
    saida = BytesIO()
    escritor.write(saida)
    return saida.getvalue()


def montar_documentos(
    documentos: Iterable[Documento], converter: Callable[[bytes, str], bytes]
) -> dict[str, bytes]:
    """Os 3 anexos que vêm de documentos: imagem vira PDF (`converter`, no navegador do
    worker); 2 contratos sociais viram 1 PDF."""
    por_tipo: dict[str, list[bytes]] = {tipo: [] for tipo in DOCUMENTOS}
    for doc in documentos:
        if doc.tipo not in por_tipo:
            continue
        if doc.mime in IMAGENS:
            try:
                pdf = converter(doc.conteudo, doc.mime)
            except Exception as erro:
                raise Recusa("documento_ilegivel") from erro
        elif doc.mime == PDF:
            pdf = doc.conteudo
        else:
            raise Recusa("documento_ilegivel")
        validar_pdf(pdf)
        por_tipo[doc.tipo].append(pdf)
    if any(not pdfs for pdfs in por_tipo.values()):
        raise Recusa("documento_ausente")
    anexos = {DOCUMENTOS[tipo]: _juntar(pdfs) for tipo, pdfs in por_tipo.items()}
    for pdf in anexos.values():
        validar_pdf(pdf)
    return anexos


# --- ficha ---


def linhas_ficha(snap: Mapping[str, Any], dia: date) -> tuple[tuple[str, str, str], ...]:
    """As 21 colunas (campo, rótulo, valor); valor sem dado no CRM nunca é inventado."""
    pedido = snap.get("pedido") or {}
    bancario = snap.get("bancario") or {}
    fixos = (snap.get("config") or {}).get("valores_fixos") or {}
    simples = pedido.get("simples")
    conta, digito = bancario.get("conta"), bancario.get("digito")
    valores: dict[str, Any] = {
        **{c: pedido.get(c) for c, _ in COLUNAS},
        "cnpj": formatar_cnpj(pedido.get("cnpj")),
        "simples": None if simples is None else ("Sim" if simples else "Não"),
        "telefone": pedido.get("telefone") or pedido.get("whatsapp"),
        "banco_codigo": bancario.get("banco_codigo"),
        "agencia": bancario.get("agencia"),
        "conta": f"{conta}-{digito}" if conta and digito else conta,
        "assessoria_nome": fixos.get("assessoria_nome"),
        "assessoria_documento": formatar_cnpj(fixos.get("assessoria_documento")),
        "data_solicitacao": dia.strftime("%d/%m/%Y"),
    }
    linhas = []
    for campo, rotulo in COLUNAS:
        valor = "" if valores[campo] is None else str(valores[campo]).strip()
        if not valor and campo not in OPCIONAIS:
            raise Recusa("ficha_campo_ausente")
        linhas.append((campo, rotulo, valor))
    return tuple(linhas)


def gerar_ficha(linhas: Iterable[tuple[str, str, str]], modelo: bytes | None = None) -> bytes:
    """XLSX (D1): com o modelo, preenche a linha 2 da aba "Formulário" conferindo os 21
    cabeçalhos da linha 1; sem modelo, gera a planilha com os mesmos cabeçalhos."""
    linhas = list(linhas)
    rotulos = [r for _, r, _ in linhas]
    if modelo is None:
        livro = Workbook()
        aba = livro.active
        assert aba is not None
        aba.title = ABA_FICHA
        aba.append(rotulos)
    else:
        try:
            livro = load_workbook(BytesIO(modelo))
            aba = livro[ABA_FICHA]
        except Exception as erro:
            raise Recusa("config_incompleta") from erro
        cabecalhos = [
            str(aba.cell(row=1, column=i).value or "").strip() for i in range(1, len(rotulos) + 1)
        ]
        if cabecalhos != rotulos or aba.cell(row=1, column=len(rotulos) + 1).value:
            raise Recusa("config_incompleta")
    for coluna, (_, _, valor) in enumerate(linhas, start=1):
        celula = aba.cell(row=2, column=coluna)
        celula.value = valor
        # texto puro: "=HYPERLINK(...)" ou "+1" vindos do portal nunca viram fórmula
        celula.data_type = "s"
    saida = BytesIO()
    livro.save(saida)
    return saida.getvalue()


# --- e-mail ---


def montar_pacote(
    snap: Mapping[str, Any], documentos: Mapping[str, bytes], ficha_bytes: bytes, dia: date
) -> Pacote:
    pedido = snap.get("pedido") or {}
    fixos = (snap.get("config") or {}).get("valores_fixos") or {}
    conferir_fixos(fixos)
    cpf = _digitos(fixos["acesso_cpf"])
    corretora = (
        ("razao_social", "RAZÃO SOCIAL", str(pedido.get("razao_social") or "")),
        ("cnpj", "CNPJ", formatar_cnpj(pedido.get("cnpj"))),
        ("susep", "SUSEP", str(pedido.get("susep") or "")),
    )
    acesso = (
        ("acesso_nome", "NOME", fixos["acesso_nome"]),
        ("acesso_cpf", "CPF", formatar_cpf(cpf)),
        ("acesso_email", "E-MAIL", fixos["acesso_email"]),
        ("acesso_telefone", "TELEFONE", fixos["acesso_telefone"]),
    )
    for _, _, valor in (*corretora, *acesso):
        if not valor.strip() or len(valor.splitlines()) != 1:
            raise Recusa("ficha_campo_ausente")
    titulo = str(fixos.get("titulo_acesso") or TITULO_ACESSO).strip()
    corpo = "\n".join(
        [
            fixos["saudacao"].strip(),
            "",
            "Tudo bom?",
            "",
            "Solicito cadastro da corretora abaixo.",
            "",
            *(f"{rotulo}: {valor.strip()}" for _, rotulo, valor in corretora),
            "",
            titulo,
            "",
            *(f"{rotulo}: {valor.strip()}" for _, rotulo, valor in acesso),
        ]
    )
    linhas = linhas_ficha(snap, dia)
    anexos = ((FICHA, XLSX, ficha_bytes), *((n, PDF, documentos[n]) for n in ANEXOS[1:]))
    total = sum(len(dados) for _, _, dados in anexos)
    limite = fixos.get("anexos_max_mb") or LIMITE_MB_PADRAO
    if not isinstance(limite, int | float):
        raise Recusa("config_incompleta")
    if total > min(limite, LIMITE_MB_TETO) * 1024 * 1024:
        raise Recusa("anexos_grandes")
    return Pacote(
        de=fixos["remetente"].strip(),
        para=fixos["destinatario"].strip(),
        cc=str(fixos.get("cc") or "").strip(),
        assunto=fixos["assunto"].strip(),
        corpo=corpo,
        campos=tuple((c, v.strip()) for c, _, v in (*corretora, *acesso)),
        ficha=linhas,
        anexos=anexos,
    )


def message_id(execucao_id: object) -> str:
    return f"<mapfre.{execucao_id}@{DOMINIO_MESSAGE_ID}>"


def montar_mensagem(pacote: Pacote, execucao_id: object) -> bytes:
    """O .eml do envio. Message-ID, X-CRM-Execucao e Date não entram no hash (regra 4)."""
    mensagem = EmailMessage(policy=policy.SMTP)
    mensagem["From"] = pacote.de
    mensagem["To"] = pacote.para
    if pacote.cc:
        mensagem["Cc"] = pacote.cc
    mensagem["Subject"] = pacote.assunto
    mensagem["Date"] = formatdate(localtime=True)
    mensagem["Message-ID"] = message_id(execucao_id)
    mensagem["X-CRM-Execucao"] = str(execucao_id)
    mensagem.set_content(pacote.corpo)
    for nome, mime, dados in pacote.anexos:
        principal, _, sub = mime.partition("/")
        mensagem.add_attachment(dados, maintype=principal, subtype=sub, filename=nome)
    return mensagem.as_bytes()


# --- prints (HTML local, fotografado pelo worker sem rede) ---

_ESTILO = (
    "<style>body{font:14px sans-serif;margin:24px;color:#111}table{border-collapse:collapse}"
    "td,th{border:1px solid #999;padding:4px 8px;text-align:left}pre{white-space:pre-wrap;"
    "border:1px solid #ccc;padding:12px;background:#fafafa}</style>"
)


def html_email(pacote: Pacote) -> str:
    e = html.escape
    cabecalhos = [("De", pacote.de), ("Para", pacote.para)]
    if pacote.cc:
        cabecalhos.append(("Cc", pacote.cc))
    cabecalhos.append(("Assunto", pacote.assunto))
    linhas = "".join(f"<tr><th>{e(r)}</th><td>{e(v)}</td></tr>" for r, v in cabecalhos)
    anexos = "".join(
        f"<tr><td>{e(nome)}</td><td>{len(dados):,} bytes</td>"
        f"<td>{hashlib.sha256(dados).hexdigest()[:16]}…</td></tr>".replace(",", ".")
        for nome, _, dados in pacote.anexos
    )
    return (
        f"<!doctype html><meta charset='utf-8'>{_ESTILO}<h1>E-mail para a MAPFRE</h1>"
        f"<table>{linhas}</table><pre>{e(pacote.corpo)}</pre><h2>Anexos</h2>"
        f"<table><tr><th>Arquivo</th><th>Tamanho</th><th>SHA-256</th></tr>{anexos}</table>"
    )


def html_ficha(pacote: Pacote) -> str:
    e = html.escape
    linhas = "".join(f"<tr><th>{e(r)}</th><td>{e(v)}</td></tr>" for _, r, v in pacote.ficha)
    return (
        f"<!doctype html><meta charset='utf-8'>{_ESTILO}<h1>Ficha MAPFRE ({ABA_FICHA})</h1>"
        f"<table>{linhas}</table>"
    )
