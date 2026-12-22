from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Literal, Protocol

Fonte = Literal["mapa_pdf", "bi_xlsx", "premio_aceito_xls"]
Produto = Literal["total", "auto", "residencial", "demais_re"]
Periodo = Literal["mes", "ano"]
ChaveTotal = tuple[Periodo, Produto]

PRODUTOS: dict[str, Produto] = {
    "auto": "auto",
    "residencial": "residencial",
    "demais re": "demais_re",
}
PERIODOS: tuple[Periodo, Periodo] = ("mes", "ano")


class ErroImportacao(ValueError):
    """Erro de leitura sem conteúdo do arquivo na mensagem."""


@dataclass(frozen=True, kw_only=True)
class LinhaGrupo:
    produto: Produto
    periodo: Periodo
    realizado: Decimal | None
    objetivo: Decimal | None = None
    pct_real_obj: Decimal | None = None
    itens: int | None = None
    pct_cresc_itens: Decimal | None = None
    pct_cresc_real: Decimal | None = None


@dataclass(frozen=True, kw_only=True)
class LinhaProducao(LinhaGrupo):
    linha_origem: int
    linha_origem_corretor: int
    nome_origem: str
    chave_origem: str
    nome_truncado: bool
    pct_obj_grupo_bi: Decimal | None = None


@dataclass(frozen=True, kw_only=True, repr=False)
class Parcela:
    linha_origem: int
    documento_corretor: str | None
    bp_corretor: str | None
    nome_corretor: str | None
    sucursal: str | None
    ramo: str | None
    ramo_interno: str | None
    apolice: str | None
    item: str | None
    sub_fatura: str | None
    endosso: str | None
    endosso_certificado: str | None
    proposta: str | None
    parcela: int | None
    premio: Decimal
    segurado_nome: str | None

    @property
    def identidade(self) -> tuple[str | int | None, ...]:
        return (
            self.sucursal,
            self.apolice,
            self.item,
            self.sub_fatura,
            self.endosso,
            self.endosso_certificado,
            self.parcela,
            self.ramo_interno,
        )


@dataclass(kw_only=True, repr=False)
class LoteNormalizado:
    fonte: Fonte
    referencia: date | None = None
    grupo: list[LinhaGrupo] = field(default_factory=list)
    producao: list[LinhaProducao] = field(default_factory=list)
    parcelas: list[Parcela] = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)
    duplicatas: int = 0
    estrutura_completa: bool = True
    filtros_bi: str | None = None
    total_confere: dict[ChaveTotal, bool] | Literal["nao_aplicavel"] = "nao_aplicavel"


class Importador(Protocol):
    def detectar(self, nome: str, dados: bytes) -> bool: ...
    def ler(self, dados: bytes, *, nome: str = "") -> LoteNormalizado: ...
