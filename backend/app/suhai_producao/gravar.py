"""Gravador da produção da Suhai (spec 061, parte 4): python -m app.cli suhai-gravar <pacote>

Sem navegador e com o papel crm_owner. Confere de novo o pacote do leitor e grava numa transação só.
Só insere: cada mudança é uma linha nova, ligada à coleta que a viu. A saída leva só códigos de
motivo e contagens.
"""

import json
from calendar import monthrange
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal, NamedTuple, Self
from zoneinfo import ZoneInfo

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    TypeAdapter,
    model_validator,
)

from app.corretores.schemas import cnpj_valido

FUSO = ZoneInfo("America/Sao_Paulo")
FOLGA_RELOGIO = timedelta(minutes=5)
INICIO = datetime(2026, 12, 1, tzinfo=UTC)  # não havia coleta antes: data menor é relógio errado
# o que o leitor sabe dizer; outro texto no lugar do código não é repetido na saída
FALHAS_DO_LEITOR = frozenset(
    {
        "captcha_no_portal", "chrome_ocupado", "codigo_repetido", "erro_portal", "falha_na_coleta",
        "formato_novo", "lista_incompleta", "navegador_sem_login", "tempo_esgotado",
        "termo_no_portal", "teto_de_chamadas", "valor_ilegivel",
    }
)  # fmt: skip


class Falha(Exception):
    def __init__(self, codigo: str) -> None:
        super().__init__(codigo)
        self.codigo = codigo


def _agora() -> datetime:
    return datetime.now(UTC)


# --- pacote ---


def _seguidos(meses: list[str]) -> list[str]:
    # a coleta guarda só o início e o fim: um buraco no meio passaria por mês lido
    ordem = sorted(int(m[:4]) * 12 + int(m[5:]) for m in meses)
    if ordem != list(range(ordem[0], ordem[0] + len(ordem))):
        raise ValueError("meses repetidos ou com buraco")
    return sorted(meses)


def _cnpj(valor: str) -> str:
    if not cnpj_valido(valor):
        raise ValueError("cnpj inválido")
    return valor


Mes = Annotated[str, StringConstraints(pattern=r"^20[0-9]{2}-(0[1-9]|1[0-2])$")]
Meses = Annotated[list[Mes], Field(min_length=1), AfterValidator(_seguidos)]
Documento = Literal["apolice", "endosso"]
Codigo = Annotated[str, StringConstraints(pattern=r"^[0-9]{1,40}$")]
Cnpj = Annotated[str, StringConstraints(pattern=r"^[0-9]{14}$"), AfterValidator(_cnpj)]
Pf = Annotated[str, StringConstraints(pattern=r"^pf-[0-9a-f]{12}$")]
Quantidade = Annotated[int, Field(ge=-(2**31), lt=2**31)]
Centavos = Annotated[int, Field(ge=-(2**63), lt=2**63)]
NomeContagem = Annotated[str, StringConstraints(pattern=r"^[a-z_]{1,40}$")]
Contagem = Annotated[int, Field(ge=0, le=1_000_000)]  # o teto não deixa passar documento


class _Modelo(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class Status(_Modelo):
    mes: Mes
    documento: Documento
    quantidade: Quantidade
    valor_centavos: Centavos


class Total(Status):
    codigo: Codigo


class Corretor(_Modelo):
    codigo: Codigo
    cnpj: Cnpj | None = None
    pf: Pf | None = None

    @model_validator(mode="after")
    def _um_documento(self) -> Self:
        if self.cnpj and self.pf:
            raise ValueError("cnpj e pf juntos")
        return self


class _Cabecalho(_Modelo):
    versao: Literal[1]
    coletada_em: AwareDatetime
    meses: Meses

    @model_validator(mode="after")
    def _sem_mes_futuro(self) -> Self:
        if self.meses[-1] > _mes_de(self.coletada_em):
            raise ValueError("mês depois da coleta")
        return self


class PacoteFalha(_Cabecalho):
    tipo: Literal["coleta", "canario"]
    falha: str


class PacoteCanario(_Cabecalho):
    tipo: Literal["canario"]
    falha: None
    contagens: dict[NomeContagem, Contagem]


class PacoteColeta(_Cabecalho):
    tipo: Literal["coleta"]
    falha: None
    totais: list[Total]
    status: list[Status]
    corretores: list[Corretor]

    @model_validator(mode="after")
    def _sem_repetir_nem_faltar(self) -> Self:
        pedidos = sorted((m, d) for m in self.meses for d in ("apolice", "endosso"))
        if (
            sorted((s.mes, s.documento) for s in self.status) != pedidos
            or any(t.mes not in self.meses for t in self.totais)
            or len({(t.mes, t.documento, t.codigo) for t in self.totais}) != len(self.totais)
            or len({c.codigo for c in self.corretores}) != len(self.corretores)
        ):
            raise ValueError("linha repetida, faltando ou de mês não pedido")
        return self


class _ComData(BaseModel):
    model_config = ConfigDict(strict=True, hide_input_in_errors=True)
    coletada_em: AwareDatetime


class Recebido(NamedTuple):
    tipo: str
    coletada_em: datetime
    meses: list[str]
    pacote: PacoteColeta | PacoteCanario | PacoteFalha | None  # None: não segue o modelo


def _mes_de(quando: datetime) -> str:
    return f"{quando.astimezone(FUSO):%Y-%m}"


def _sem_repetir(pares: list[tuple[str, Any]]) -> dict[str, Any]:
    if len({chave for chave, _ in pares}) != len(pares):
        raise ValueError("chave repetida")  # o JSON ficaria calado com a última
    return dict(pares)


def _abrir(dados: bytes) -> Recebido:
    """Sem JSON ou sem data confiável é Falha; com data, o que foge do modelo volta sem pacote."""
    try:
        bruto = json.loads(dados, object_pairs_hook=_sem_repetir)
        quando = _ComData.model_validate_json(dados).coletada_em
    except (ValueError, RecursionError):  # inclui ValidationError e texto que não é UTF-8
        raise Falha("pacote_ilegivel") from None
    if not INICIO <= quando <= _agora() + FOLGA_RELOGIO:
        raise Falha("pacote_ilegivel")
    canario = bruto.get("tipo") == "canario"
    modelo: type[PacoteColeta | PacoteCanario | PacoteFalha]
    if bruto.get("falha") is not None:
        modelo = PacoteFalha
    else:
        modelo = PacoteCanario if canario else PacoteColeta
    tipo = "canario" if canario else "coleta"
    try:
        pacote = modelo.model_validate_json(dados)
    except ValueError:
        try:
            meses = TypeAdapter(Meses).validate_python(bruto.get("meses"), strict=True)
        except ValueError:
            meses = [_mes_de(quando)]  # a coleta exige um período; o do pacote não se lê
        return Recebido(tipo, quando, meses, None)
    return Recebido(tipo, quando, pacote.meses, pacote)


def _periodo(meses: list[str]) -> tuple[date, date]:
    fim = _dia_1(meses[-1])
    return _dia_1(meses[0]), fim.replace(day=monthrange(fim.year, fim.month)[1])


def _dia_1(mes: str) -> date:
    return date.fromisoformat(f"{mes}-01")
