"""Pedido do portal (spec 017f, F2b2): entrada, união dos requisitos (regra 6) e link "completar".

O banco (publico_criar_pedido / publico_completar_pedido) valida tudo de novo; aqui ficam os
limites de tamanho, a obrigatoriedade pela matriz da seguradora e o D7 (ISS só com Simples).
"""

import hashlib
import re
import secrets
from collections.abc import Iterable, Mapping
from datetime import date
from typing import Annotated, Any, Literal
from unicodedata import combining, normalize

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.corretores.schemas import cnpj_valido, cpf_valido

Texto = Annotated[str, StringConstraints(max_length=200)]
Codigo = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_-]{1,40}$")]
Opcao = Annotated[str, StringConstraints(max_length=100)]
# token_urlsafe(32): 256 bits em 43 caracteres base64url
TokenCompletar = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{43}$")]


class Fechado(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Bancario(Fechado):
    """Só conta bancária: o PIX deixou de ser aceito (chave pix_* cai em `extra=forbid` → 422).
    Pedidos antigos com PIX continuam legíveis no CRM (o banco não mudou)."""

    banco_codigo: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=10)
    ]
    agencia: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20)]
    conta: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=30)]
    digito: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5)]
    # spec 026: o Bradesco exige o dígito da agência para 001, 237 e 041
    agencia_digito: (
        Annotated[
            str, StringConstraints(strip_whitespace=True, to_upper=True, pattern=r"^[0-9Xx]$")
        ]
        | None
    ) = None


class Aceite(Fechado):
    termo_versao: Annotated[str, StringConstraints(min_length=1, max_length=40)]
    itens: Annotated[list[Annotated[str, StringConstraints(max_length=40)]], Field(max_length=10)]
    texto_sha256: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    seguradoras_ciencia: Annotated[list[Codigo], Field(max_length=30)]


# --- spec 026: sócios e perguntas novas (o banco valida tudo de novo) ---
Obrigatorio = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Curto = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20)]
Uf = Annotated[
    str, StringConstraints(strip_whitespace=True, to_upper=True, pattern=r"^[A-Za-z]{2}$")
]
Fone = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=30, pattern=r"^\+?[0-9 ()-]+$")
]
Cnpj = Annotated[str, StringConstraints(pattern=r"^\d{14}$")]
TipoSocio = Literal["sem_susep", "com_susep", "responsavel_tecnico"]


class SocioEntrada(Fechado):
    tipo: TipoSocio
    responsavel: bool
    cpf: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9. -]{11,20}$")]
    nome: Obrigatorio
    nascimento: date
    rg: Curto
    rg_orgao: Curto
    rg_uf: Uf
    rg_emissao: date
    quota: Annotated[float, Field(ge=0, lt=1e13, allow_inf_nan=False)]
    celular: Fone
    telefone_fixo: Fone | None = None
    email: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, max_length=200, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
        ),
    ]
    cep: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9.-]{8,10}$")]
    logradouro: Obrigatorio
    numero: Curto
    complemento: Texto | None = None
    bairro: Obrigatorio
    cidade: Obrigatorio
    uf: Uf
    susep: Annotated[str, StringConstraints(strip_whitespace=True, max_length=30)] | None = None


# --- spec 039: perguntas para todas as corretoras ---
Reais = Annotated[float, Field(ge=0, lt=1e13, allow_inf_nan=False)]
RegimeTributario = Literal["Simples Nacional", "Lucro Presumido", "Lucro Real"]
# as 15 opções do portal da Zurich (#368); o banco confere de novo
LinhaNegocioZurich = Literal[
    "Afinidades",
    "Associações",
    "D&O",
    "E&O",
    "Engineering Lines",
    "Linhas Financeiras",
    "Responsabilidade Civil",
    "Vida",
    "Transporte (Marine)",
    "Frota",
    "Automóvel",
    "Outros",
    "Previdência",
    "Patrimonial",
    "Garantia (Surety)",
]


class ItemRanking(Fechado):
    seguradora: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
    ]
    percentual: Annotated[float, Field(gt=0, le=100, allow_inf_nan=False)]


class Perguntas(Fechado):
    """Opcionais porque o portal e a API sobem separados. None = não respondida (nunca "não")."""

    relacao_youse: bool | None = None
    relacao_youse_tipo: Texto | None = None
    relacao_youse_nome: Texto | None = None
    relacao_youse_area: Texto | None = None
    producao_zurich: Reais | None = None
    linha_negocio_zurich: LinhaNegocioZurich | None = None
    # PEP (#368): a corretora ou algum sócio é pessoa politicamente exposta
    pep: bool | None = None
    # #368: Simples Nacional => simples=true, os outros => false (gatilho do banco)
    regime_tributario: RegimeTributario | None = None
    # [] = a corretora declarou que ainda não tem ranking
    ranking_seguradoras: Annotated[list[ItemRanking], Field(max_length=10)] | None = None
    patrimonio_liquido: Reais | None = None


def campo_regime_tributario(simples: bool | None, regime: RegimeTributario | None) -> str | None:
    if simples is not None and regime is not None and simples != (regime == "Simples Nacional"):
        return "regime_tributario"
    return None


def campo_perguntas(p: Perguntas) -> str | None:
    """Primeiro campo inválido das perguntas da spec 039 (só o nome); None = ok."""
    for nome in ("relacao_youse_tipo", "relacao_youse_nome", "relacao_youse_area"):
        if p.relacao_youse and not (getattr(p, nome) or "").strip():
            return nome
    nomes: set[str] = set()
    for i, item in enumerate(p.ranking_seguradoras or []):
        # mesmo nome com outra caixa, acento ou espaço é repetição
        sem_acento = "".join(c for c in normalize("NFKD", item.seguradora) if not combining(c))
        nome = " ".join(sem_acento.lower().split())
        if nome in nomes:
            return f"ranking_seguradoras.{i}.seguradora"
        nomes.add(nome)
        if round(item.percentual, 2) == 0:
            return f"ranking_seguradoras.{i}.percentual"
    if p.ranking_seguradoras:
        soma = sum(round(item.percentual, 2) for item in p.ranking_seguradoras)
        if round(soma, 2) != 100:
            return "ranking_seguradoras"
    return None


class Complemento(Perguntas):
    """Perguntas novas e sócios: obrigatórios no pedido novo e no link "completar"."""

    socios: Annotated[list[SocioEntrada], Field(min_length=1, max_length=10)]
    retem_inss: bool
    retem_inss_seguradora: Texto | None = None
    retem_inss_cnpj: Cnpj | None = None
    outra_corretora: bool
    outras_corretoras_cnpj: Annotated[list[Cnpj], Field(max_length=3)] = []


def _digitos(valor: str | None) -> str:
    return re.sub(r"\D", "", valor or "")


def campo_inss_e_outra(
    c: "Complemento | CompletarPerguntas", *, cnpj: str | None = None
) -> str | None:
    if c.retem_inss and not (c.retem_inss_seguradora or "").strip():
        return "retem_inss_seguradora"
    if c.retem_inss and not cnpj_valido(c.retem_inss_cnpj or ""):
        return "retem_inss_cnpj"
    lista = c.outras_corretoras_cnpj
    if c.outra_corretora and (
        not lista
        or len(set(lista)) != len(lista)
        or any(not cnpj_valido(x) or x == cnpj for x in lista)
    ):
        return "outras_corretoras_cnpj"
    return None


def campo_complemento(
    c: Complemento,
    *,
    cnpj: str | None = None,
    capital: float | None = None,
    parcial: bool = False,
) -> str | None:
    """Primeiro campo inválido das regras 3 a 5 da spec 026 (só o nome); None = ok.
    No pedido do portal o complemento pode faltar inteiro (portal antigo): aí não há o que
    conferir; veio uma parte, o resto é obrigatório, salvo `parcial` (spec 044: a equipe deixa
    a pergunta em aberto para o link)."""
    if campo := campo_perguntas(c):
        return campo
    partes = {"socios": c.socios, "retem_inss": c.retem_inss, "outra_corretora": c.outra_corretora}
    if all(v is None for v in partes.values()):
        return None
    for nome, valor in partes.items():
        if valor is None and not parcial:
            return nome
    if campo := campo_inss_e_outra(c, cnpj=cnpj):
        return campo
    if not c.socios:
        return None
    hoje = date.today()
    cpfs: set[str] = set()
    for i, s in enumerate(c.socios):
        p = f"socios.{i}."
        cpf = _digitos(s.cpf)
        if len(cpf) != 11 or not cpf_valido(cpf) or cpf in cpfs:
            return p + "cpf"
        cpfs.add(cpf)
        if not date(1900, 1, 1) <= s.nascimento < hoje:
            return p + "nascimento"
        if not s.nascimento <= s.rg_emissao <= hoje:
            return p + "rg_emissao"
        if s.quota == 0 and s.tipo != "responsavel_tecnico":
            return p + "quota"
        for nome in ("celular", "telefone_fixo"):
            valor = getattr(s, nome)
            if valor is not None and not 10 <= len(_digitos(valor)) <= 13:
                return p + nome
        if len(_digitos(s.cep)) != 8:
            return p + "cep"
        if s.tipo != "sem_susep" and not s.susep:
            return p + "susep"
    if all(s.tipo == "sem_susep" for s in c.socios):
        return "socios"
    if sum(s.responsavel for s in c.socios) != 1:
        return "socios.responsavel"
    if capital is not None and abs(round(sum(s.quota for s in c.socios), 2) - capital) > 0.005:
        return "socios.quota"
    return None


# Chaves do complemento: no pedido, as que vierem nulas não vão ao banco (portal antigo).
CHAVES_COMPLEMENTO = frozenset(Complemento.model_fields)


class PedidoEntrada(Complemento):
    # spec 026: opcional aqui porque o portal (Pages) e a API sobem separados; sem sócios o
    # pedido fica com faltam_dados e o link "completar" pede depois
    socios: Annotated[list[SocioEntrada], Field(min_length=1, max_length=10)] | None = None  # type: ignore[assignment]
    retem_inss: bool | None = None  # type: ignore[assignment]
    outra_corretora: bool | None = None  # type: ignore[assignment]
    cnpj: Annotated[str, StringConstraints(pattern=r"^\d{14}$")]
    razao_social: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    susep: Texto | None = None
    cep: Texto | None = None
    logradouro: Texto | None = None
    numero: Texto | None = None
    complemento: Texto | None = None
    bairro: Texto | None = None
    cidade: Texto | None = None
    uf: Texto | None = None
    contato_nome: Texto | None = None
    email: Texto | None = None
    telefone: Texto | None = None
    whatsapp: Texto | None = None
    inscricao_municipal: Texto | None = None
    multicalculo: Annotated[list[Opcao], Field(max_length=20)] = []
    foco: Annotated[list[Opcao], Field(max_length=20)] = []
    producao_ano: Annotated[float, Field(ge=0, allow_inf_nan=False)] | None = None
    simples: bool | None = None
    aliquota_iss: Annotated[float, Field(ge=0.01, le=5, allow_inf_nan=False)] | None = None
    autopreenchimento_falhou: bool = False
    seguradoras: Annotated[list[Codigo], Field(min_length=1, max_length=30)]
    bancario: Bancario
    aceite: Aceite
    # spec 020, regra 7: string livre; token corrompido não pode falhar o pedido
    rascunho_token: str | None = None


class PedidoCriado(BaseModel):
    """Sempre o mesmo formato, com ou sem duplicado (regra 4). O token só sai aqui (D8)."""

    protocolo: str
    token: str


class CompletarLer(Fechado):
    token: TokenCompletar


class CompletarEntrada(Fechado):
    """Spec 044: `erro_apontado` vale sozinho ou junto do aceite, só em pedido da equipe."""

    token: TokenCompletar
    seguradoras: Annotated[list[Codigo], Field(max_length=30)] = []
    aceite: Aceite | None = None
    erro_apontado: (
        Annotated[
            str,
            StringConstraints(
                strip_whitespace=True, min_length=1, max_length=1000, pattern=r"^[^\u0000]*$"
            ),
        ]
        | None
    ) = None


class DocumentoExigido(BaseModel):
    tipo: str
    max: int


class DadosMascarados(BaseModel):
    cnpj: str
    razao_social: str
    susep: str | None
    cep: str | None
    logradouro: str | None
    bairro: str | None
    cidade: str | None
    uf: str | None
    contato_nome: str | None
    email: str | None
    telefone: str | None
    whatsapp: str | None


class CompletarEquipe(BaseModel):
    """Pedido criado pela equipe: dados mascarados e seguradoras que aguardam o aceite."""

    dados: DadosMascarados
    seguradoras: list[str]


class CompletarValido(BaseModel):
    """Validade do link e documentos exigidos pelo pedido (regra 5). Dos sócios, só a
    contagem (spec 026): `faltam_dados` = pedido antigo, o link pede as perguntas novas."""

    expira_em: str
    documentos: list[DocumentoExigido]
    socios: int
    faltam_dados: bool
    socios_susep: list[int]  # ordens dos sócios com SUSEP ou RT (pedem a habilitação)
    perguntas: list[str]  # spec 039: nomes das perguntas em aberto (nunca as respostas)
    equipe: CompletarEquipe | None = None  # spec 044


class CompletarDados(Complemento):
    token: TokenCompletar
    simples: bool | None = None


class CompletarPerguntas(Perguntas):
    token: TokenCompletar
    # spec 044: em aberto só no pedido da equipe que já tem sócios; nos outros o banco ignora
    retem_inss: bool | None = None
    retem_inss_seguradora: Texto | None = None
    retem_inss_cnpj: Cnpj | None = None
    outra_corretora: bool | None = None
    outras_corretoras_cnpj: Annotated[list[Cnpj], Field(max_length=3)] = []
    simples: bool | None = None


# campos da matriz `requisitos.campos` que o formulário conhece; nome fora daqui é ignorado
CAMPOS_EXIGIVEIS = frozenset(
    {
        "susep", "cep", "logradouro", "numero", "complemento", "bairro", "cidade", "uf",
        "contato_nome", "email", "telefone", "whatsapp", "inscricao_municipal", "multicalculo",
        "foco", "producao_ano", "simples", "aliquota_iss",
    }
)  # fmt: skip


# a inscrição municipal serve de comprovante de endereço: o requisito da configuração é ignorado
DOCUMENTOS_REMOVIDOS = frozenset({"comprovante_endereco"})


def uniao(
    linhas: Iterable[Mapping[str, Any]], escolhidas: Iterable[str]
) -> tuple[list[str], list[dict[str, Any]]]:
    """Regra 6: união dos campos e documentos das seguradoras escolhidas. Em conflito vale o
    mais exigente: campo exigido por uma é exigido; documento fica com o maior `max`."""
    escolhidas = set(escolhidas)
    campos: set[str] = set()
    documentos: dict[str, int] = {}
    for linha in linhas:
        if linha["seguradora"] not in escolhidas:
            continue
        req = linha["requisitos"] if isinstance(linha["requisitos"], dict) else {}
        campos.update(c for c in req.get("campos") or [] if c in CAMPOS_EXIGIVEIS)
        for doc in req.get("documentos") or []:
            tipo, maximo = (doc, 1) if isinstance(doc, str) else (doc.get("tipo"), doc.get("max"))
            if isinstance(tipo, str) and tipo and tipo not in DOCUMENTOS_REMOVIDOS:
                maximo = maximo if isinstance(maximo, int) and maximo > 0 else 1
                documentos[tipo] = max(documentos.get(tipo, 0), maximo)
    return sorted(campos), [{"tipo": t, "max": m} for t, m in sorted(documentos.items())]


def _vazio(valor: object) -> bool:
    return valor is None or valor == [] or (isinstance(valor, str) and not valor.strip())


def campo_invalido(pedido: PedidoEntrada, campos: Iterable[str]) -> str | None:
    """Valida a situação tributária e os campos exigidos; None = ok."""
    if campo := campo_regime_tributario(pedido.simples, pedido.regime_tributario):
        return campo
    if pedido.aliquota_iss is not None and pedido.simples is not True:
        return "aliquota_iss"
    for campo in sorted(campos):
        if campo == "aliquota_iss" and pedido.simples is not True:
            continue  # D7: ISS só é pedido quando Simples = sim
        if _vazio(getattr(pedido, campo)):
            return campo
    return None


def novo_token() -> tuple[str, bytes]:
    """(token para o corretor, hash guardado no banco). O token nunca é gravado nem logado."""
    token = secrets.token_urlsafe(32)
    return token, hash_token(token)


def hash_token(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()
