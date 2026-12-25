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

# (chave na prévia, cabeçalho no modelo da MAPFRE), emenda 2 da spec 025; as chaves também
# definem o que a prévia mascara (previa.SENSIVEIS)
COLUNAS = (
    ("razao_social", "nomeCorretora"),
    ("cnpj", "cnpjCorretora"),
    ("susep", "susep"),
    ("cep", "cep"),
    ("logradouro", "endereco"),
    ("numero", "numeroEndereco"),
    ("bairro", "bairroEndereco"),
    ("cidade", "cidadeEndereco"),
    ("complemento", "complementoEndereco"),
    ("uf", "ufEndereco"),
    ("telefone", "telefone"),
    ("email", "email"),
    ("agencia_cadastro", "agenciaCadastro"),
    ("banco_codigo", "banco"),
    ("agencia", "agencia"),
    ("conta", "numero_conta"),
    ("assessoria_documento", "cnpjAssessoria"),
    ("assessoria_nome", "nomeAssessoria"),
    ("descricao_solicitacao", "descricaoSolicitacao"),
    ("deseja_email_contato", "desejaEmailContato"),
    ("email_adicional_contato", "emailAdicionalContato"),
)
OPCIONAIS = frozenset({"complemento", "email_adicional_contato"})
# valores_fixos obrigatórios da config `mapfre`
FIXOS = (
    "remetente",
    "destinatario",
    "saudacao",
    "assunto",
    "assessoria_nome",
    "assessoria_documento",
    "agencia_cadastro",
    "descricao_solicitacao",
    "deseja_email_contato",
)
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class Recusa(Exception):
    """Para o preparo com um motivo do catálogo (mapfre.<motivo>)."""

    def __init__(self, motivo: str, campos: list[str] | None = None) -> None:
        super().__init__(motivo)
        self.motivo = motivo
        self.campos = campos or []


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
    faltas = []
    for chave in FIXOS:
        valor = fixos.get(chave)
        if not isinstance(valor, str) or not valor.strip() or len(valor.splitlines()) != 1:
            faltas.append(chave)
    for chave in ("remetente", "destinatario"):
        if chave not in faltas and not EMAIL.match(fixos[chave].strip()):
            faltas.append(chave)
    for chave in ("cc", "email_adicional_contato"):
        valor = fixos.get(chave)
        if valor is not None and (
            not isinstance(valor, str) or (valor and not EMAIL.match(valor.strip()))
        ):
            faltas.append(chave)
    if faltas:
        raise Recusa("config_incompleta", faltas)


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
    pdfs = list(dict.fromkeys(pdfs))  # cópia repetida no pedido entra uma vez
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
    # sem repetidos antes de converter: a mesma foto pode virar PDFs com bytes diferentes
    for doc in dict.fromkeys(documentos):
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


def linhas_ficha(snap: Mapping[str, Any]) -> tuple[tuple[str, str, str], ...]:
    """As 21 colunas (campo, rótulo, valor); valor sem dado no CRM nunca é inventado."""
    pedido = snap.get("pedido") or {}
    bancario = snap.get("bancario") or {}
    fixos = (snap.get("config") or {}).get("valores_fixos") or {}
    conta, digito = bancario.get("conta"), bancario.get("digito")
    valores: dict[str, Any] = {
        **{c: pedido.get(c) for c, _ in COLUNAS},
        "cnpj": formatar_cnpj(pedido.get("cnpj")),
        "telefone": pedido.get("telefone") or pedido.get("whatsapp"),
        "banco_codigo": bancario.get("banco_codigo"),
        "agencia": bancario.get("agencia"),
        "conta": f"{conta}-{digito}" if conta and digito else conta,
        **{
            c: fixos.get(c)
            for c in (
                "agencia_cadastro",
                "assessoria_nome",
                "descricao_solicitacao",
                "deseja_email_contato",
                "email_adicional_contato",
            )
        },
        "assessoria_documento": formatar_cnpj(fixos.get("assessoria_documento")),
    }
    linhas = []
    faltas = []
    for campo, rotulo in COLUNAS:
        valor = "" if valores[campo] is None else str(valores[campo]).strip()
        if not valor and campo not in OPCIONAIS:
            faltas.append(campo)
        linhas.append((campo, rotulo, valor))
    if faltas:
        raise Recusa("ficha_campo_ausente", faltas)
    return tuple(linhas)


def gerar_ficha(linhas: Iterable[tuple[str, str, str]], modelo: bytes | None = None) -> bytes:
    """XLSX (D1): com o modelo, preenche a linha 2 da aba ABA_FICHA conferindo os 21
    cabeçalhos da linha 1 (sem o sufixo " * (id)"); sem modelo, gera a planilha com os nomes."""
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
            str(aba.cell(row=1, column=i).value or "").split(" *")[0].strip()
            for i in range(1, len(rotulos) + 1)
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


def _acesso(snap: Mapping[str, Any]) -> tuple[tuple[str, str, str], ...]:
    """Bloco de acesso: sempre o sócio responsável do pedido, nunca outro."""
    socios: list[Mapping[str, Any]] = snap.get("socios") or []
    posicao, socio = next(
        ((n, s) for n, s in enumerate(socios, 1) if s.get("responsavel")), (0, {})
    )
    if not posicao:
        raise Recusa("socio_responsavel_incompleto", ["socio_responsavel"])
    nome, cpf, email, celular = (
        str(socio.get(c) or "").strip() for c in ("nome", "cpf", "email", "celular")
    )
    candidatos = (
        ("nome", nome, True),
        ("cpf", cpf, cpf_valido(_digitos(cpf))),
        ("email", email, EMAIL.fullmatch(email) is not None),
        ("celular", celular, len(_digitos(celular)) >= 10),
    )
    invalidos = [
        f"socio_{posicao}.{campo}"
        for campo, valor, valido in candidatos
        if not valido or not valor or len(valor.splitlines()) != 1
    ]
    if invalidos:
        raise Recusa("socio_responsavel_incompleto", invalidos)
    return (
        ("acesso_nome", "NOME", nome),
        ("acesso_cpf", "CPF", formatar_cpf(_digitos(cpf))),
        ("acesso_email", "E-MAIL", email),
        ("acesso_telefone", "TELEFONE", celular),
    )


def dados_corretora(snap: Mapping[str, Any]) -> tuple[tuple[str, str, str], ...]:
    pedido = snap.get("pedido") or {}
    corretora = (
        ("razao_social", "RAZÃO SOCIAL", str(pedido.get("razao_social") or "")),
        ("cnpj", "CNPJ", formatar_cnpj(pedido.get("cnpj"))),
        ("susep", "SUSEP", str(pedido.get("susep") or "")),
    )
    invalidos = [c for c, _, v in corretora if not v.strip() or len(v.splitlines()) != 1]
    if invalidos:
        raise Recusa("ficha_campo_ausente", invalidos)
    return corretora


def conferir_tamanho_anexos(fixos: Mapping[str, Any], total: int) -> None:
    limite = fixos.get("anexos_max_mb") or LIMITE_MB_PADRAO
    if not isinstance(limite, int | float):
        raise Recusa("config_incompleta", ["anexos_max_mb"])
    if total > min(limite, LIMITE_MB_TETO) * 1024 * 1024:
        raise Recusa("anexos_grandes")


def montar_pacote(
    snap: Mapping[str, Any], documentos: Mapping[str, bytes], ficha_bytes: bytes
) -> Pacote:
    fixos = (snap.get("config") or {}).get("valores_fixos") or {}
    conferir_fixos(fixos)
    acesso = _acesso(snap)
    corretora = dados_corretora(snap)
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
    linhas = linhas_ficha(snap)
    anexos = ((FICHA, XLSX, ficha_bytes), *((n, PDF, documentos[n]) for n in ANEXOS[1:]))
    total = sum(len(dados) for _, _, dados in anexos)
    conferir_tamanho_anexos(fixos, total)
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
