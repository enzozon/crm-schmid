"""Contrato agregado do bot Justos; moedas nunca passam por float."""

import re
from datetime import date, datetime
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    model_validator,
)

from app.justos.corretoras_calculo import Regra, Situacao

TETO = 100_000_000_00  # R$ 100 milhões por dia ou mês: acima disso é erro de digitação


def _so_data(valor: Any) -> Any:
    """O Pydantic converteria número e data com hora; o contrato só aceita AAAA-MM-DD."""
    if type(valor) is date or (
        isinstance(valor, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", valor)
    ):
        return valor
    raise ValueError("Use AAAA-MM-DD")


def _so_texto(valor: Any) -> Any:
    if isinstance(valor, datetime) or (isinstance(valor, str) and "T" in valor):
        return valor
    raise ValueError("Use data e hora ISO 8601 com fuso")


Data = Annotated[date, BeforeValidator(_so_data)]
Instante = Annotated[AwareDatetime, BeforeValidator(_so_texto)]
Centavos = Annotated[int, Field(strict=True, ge=-TETO, le=TETO)]
Premio = Annotated[int, Field(strict=True, ge=0, le=TETO)]
Contagem = Annotated[int, Field(strict=True, ge=0, le=10000000)]
Hash = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class Estrito(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BloqueiosJustos(Estrito):
    documents: Contagem
    unlinked_movements: Contagem
    source_absences: Contagem
    technical_errors: Contagem

    @property
    def total(self) -> int:
        return sum(self.model_dump().values())


class DiaJustos(Estrito):
    date: Data
    premium_cents: Premio
    adjustment_cents: Centavos
    documents: Contagem


class MesJustos(Estrito):
    month: Data
    premium_cents: Premio
    adjustment_cents: Centavos
    documents: Contagem
    movement_cents: Centavos
    movement_rows: Contagem
    commission_csv_cents: Centavos | None
    commission_panel_cents: Centavos | None
    commission_provisional: bool = Field(strict=True)


class PacoteJustos(Estrito):
    schema_version: Literal[1]
    insurer: Literal["justos"]
    unit: Literal["BRL_cent"]
    concept: Literal["premio_liquido_por_emissao"]
    generated_at: Instante
    start: Data
    end: Data
    manifest_sha256: Hash
    financial_snapshot_sha256: Hash
    state: Literal["conferencia", "homologado"]
    coverage: Literal["nao_homologada", "homologada"]
    blockers: BloqueiosJustos
    days: list[DiaJustos] = Field(max_length=2000)
    months: list[MesJustos] = Field(min_length=1, max_length=60)

    @property
    def ready(self) -> bool:
        return (
            self.state == "homologado"
            and self.coverage == "homologada"
            and self.blockers.total == 0
        )

    @model_validator(mode="after")
    def conferir(self) -> Self:
        if self.start < date(2026, 1, 1) or self.end < self.start:
            raise ValueError("Intervalo Justos inválido")
        expected = []
        current = self.start.replace(day=1)
        while current <= self.end:
            expected.append(current)
            if len(expected) > 60:
                raise ValueError("Intervalo Justos excessivo")
            current = date(current.year + (current.month == 12), current.month % 12 + 1, 1)
        if sorted(m.month for m in self.months) != expected:
            raise ValueError("Competências incompletas ou repetidas")
        if len({d.date for d in self.days}) != len(self.days):
            raise ValueError("Data de emissão repetida")
        if any(not self.start <= d.date <= self.end for d in self.days):
            raise ValueError("Emissão fora do corte")
        for month in self.months:
            days = [d for d in self.days if d.date.replace(day=1) == month.month]
            if any(
                sum(getattr(d, key) for d in days) != getattr(month, key)
                for key in ("premium_cents", "adjustment_cents", "documents")
            ):
                raise ValueError("Soma diária diverge da competência")
        if self.state == "homologado" and not self.ready:
            raise ValueError("Homologação com bloqueios ou cobertura incompleta")
        return self


class PacoteLido(PacoteJustos):
    """O pacote na resposta da API. O hash financeiro deriva da comissão: só o editor recebe."""

    financial_snapshot_sha256: Hash | None  # type: ignore[assignment]


class ImportarJustos(Estrito):
    usuario_id: UUID
    pacote: PacoteJustos


class ConfigurarColetaJustos(Estrito):
    titular_id: UUID
    ligada: bool = Field(strict=True)


class PendenciasJustos(BaseModel):
    """Só contagens: não bloqueiam a publicação (spec 046, regra 7)."""

    anuais_sem_parcela_1: int
    mensais_sem_cobranca: int
    mensais_com_duas_cobrancas: int
    dia_fora_do_extrato: int
    provisorios_antigos: int  # meses provisórios anteriores ao mês passado
    # Com padrão: a última coleta guardada pode ser de antes destas contagens.
    anuais_com_estorno: int = 0  # parcela devolvida: a comissão cai, as Metas ficam a conferir
    estornos_sem_cobranca: int = 0  # devolução de anual sem a cobrança dela no extrato
    meses_com_defeito: int = 0  # meses fechados com os números que já tinham
    mensais_a_conferir: int = 0  # soma de `meses_a_conferir`
    # Anuais ativas na lista de apólices e sem nenhuma linha no extrato, na última coleta que leu a
    # lista; nulo se ela nunca foi lida (spec 052).
    anuais_sem_linha: int | None = None


class CompetenciaPulada(BaseModel):
    competencia: date
    motivo: Literal["lancamento_manual", "outro_titular"]


class MesComDefeitoJustos(BaseModel):
    competencia: date
    motivo: str  # em português


class MesAConferirJustos(BaseModel):
    competencia: date
    quantidade: int  # vendas mensais fora das Metas


class FechamentoPendenteJustos(BaseModel):
    competencias: list[date]  # já passaram e seguem abertas até uma coleta conferida
    motivo: str


class ColetaJustos(BaseModel):
    titular_id: UUID | None = None
    ligada: bool = False
    ultima_coleta_em: datetime | None = None
    ultima_tentativa_em: datetime | None = None
    falha: str | None = None  # motivo da última tentativa, em português
    pendencias: PendenciasJustos | None = None
    # Meses fechados que a última coleta não conferiu: seguem com os números que já tinham.
    meses_com_defeito: list[MesComDefeitoJustos] = []
    # Meses com venda mensal em conferência, também os que já fecharam sem ela.
    meses_a_conferir: list[MesAConferirJustos] = []
    publicar_automatico: bool = False
    # Vazio com a automática inativa: falta a primeira publicação do editor.
    suspensa_por: Literal["despublicada", "titular_trocado", "coleta_desligada"] | None = None
    meses_pulados: list[CompetenciaPulada] = []  # na última publicação do titular
    corretoras_falha: str | None = None  # por que a última coleta não gravou o detalhe (spec 051)
    apolices_falha: str | None = None  # por que a última não conferiu cancelamentos (spec 052)
    fechamento_pendente: FechamentoPendenteJustos | None = None  # spec 045, regra 7


class MesCancelamentosJustos(BaseModel):
    competencia: date
    emitida_centavos: int  # pelo número original de parcelas, no mês da emissão
    cancelada_centavos: int  # a parte que não será cobrada, no mês em que apareceu
    liquida_centavos: int
    a_conferir: int  # apólices emitidas no mês que o portal não permite calcular


class CancelamentosJustos(BaseModel):
    ano: int
    atualizado_em: datetime | None  # última conferência com a lista do portal; vazio: nenhuma
    meses: list[MesCancelamentosJustos]
    emitida_centavos: int
    cancelada_centavos: int
    liquida_centavos: int
    a_conferir: int


class ValoresApolicesJustos(BaseModel):
    """Conta das apólices (spec 052). Não é o prêmio do ranking, que congela no mês fechado."""

    emitida_centavos: int
    cancelada_centavos: int
    liquida_centavos: int
    cancelado_bp: int | None  # cancelada / emitida em pontos-base; vazio sem emitida


class CorretoraJustos(BaseModel):
    participacao_bp: int | None = None
    anterior_premio_centavos: int | None = None
    situacao: Situacao | None = None
    variacao_bp: int | None = None
    posicao: int  # entre as corretoras que quem consulta pode ver
    corretor_id: UUID
    nome: str
    premio_centavos: int
    quantidade: int
    comissao_centavos: int | None = None
    apolices: ValoresApolicesJustos | None = None  # ausente para quem não vê cancelamentos


class NaoVinculadaJustos(BaseModel):
    documento: str | None  # CNPJ; vazio na soma das corretoras pessoa física
    premio_centavos: int
    quantidade: int
    comissao_centavos: int | None = None


class ComissaoVaziaJustos(BaseModel):
    competencia: date
    motivo: Literal["provisoria", "diverge"]


class PeriodoCorretorasJustos(BaseModel):
    inicio: date
    fim: date  # competência inicial e final, inclusive
    atualizado_em: datetime | None  # detalhe mais antigo do período
    competencias_sem_detalhe: list[date]
    comissao_visivel: bool
    comissao_vazia: list[ComissaoVaziaJustos]  # meses fora da soma da comissão; só para o editor


class InsightCorretorasJustos(BaseModel):
    regra: Regra
    texto: str


class CorretoraSemProducaoJustos(BaseModel):
    corretor_id: UUID
    nome: str


class RankingJustos(PeriodoCorretorasJustos):
    itens: list[CorretoraJustos]
    total_centavos: int | None = None
    total_quantidade: int | None = None
    mes_atual: date | None = None
    mes_base: date | None = None
    fechado: bool | None = None
    insights: list[InsightCorretorasJustos] | None = None
    sem_producao: list[CorretoraSemProducaoJustos] | None = None
    sem_producao_meses_faltantes: list[date] | None = None  # desde 01/2026, não só o período
    # Ausentes para quem não vê cancelamentos. Itens + sem corretora = total.
    apolices_sem_corretora: ValoresApolicesJustos | None = None
    apolices_total: ValoresApolicesJustos | None = None


class MesCorretoraJustos(BaseModel):
    competencia: date
    premio_centavos: int | None
    quantidade: int | None
    situacao_mes: Literal["ok", "sem_detalhe"]
    fechado: bool
    comissao_centavos: int | None = None
    # Ausentes para quem não vê cancelamentos. O do ano soma de janeiro até este mês.
    apolices: ValoresApolicesJustos | None = None
    apolices_ano: ValoresApolicesJustos | None = None


class NaoVinculadasJustos(PeriodoCorretorasJustos):
    itens: list[NaoVinculadaJustos]


class PosicaoJustos(BaseModel):
    id: UUID
    usuario_id: UUID
    origem: Literal["arquivo", "portal"]
    importado_em: datetime
    ativa: bool
    competencias_publicadas: list[date]
    competencias_pendentes: list[date]  # abertas, ainda sem esta posição
    competencias_fora: list[date]  # fechadas nas Metas: esta posição nunca as altera
    pacote: PacoteLido


class PublicacaoJustos(PosicaoJustos):
    competencias_puladas: list[CompetenciaPulada]  # abertas, mas com conflito: nada mudou nelas


TipoManual = Literal["venda", "acumulado"]


class LancamentoManualJustos(BaseModel):
    id: UUID
    tipo: TipoManual
    titular: str
    data: date
    valor_centavos: int  # no acumulado, a soma dos produtos até a data


class CompetenciaOficial(BaseModel):
    importacao_id: UUID
    publicado_em: datetime
    corte: date
    aberta: bool
    mes: MesJustos


class TitularJustos(BaseModel):
    id: UUID
    nome: str
    codigo_comercial: str | None
    ativo: bool


class LembreteJustos(BaseModel):
    pendentes: int


class ConsultaJustos(BaseModel):
    comissao_visivel: bool
    vigente: PosicaoJustos | None
    oficial: list[CompetenciaOficial]


class ConferenciaJustos(BaseModel):
    importacao_id: UUID
    corte: date
    valor_centavos: int
    bloqueios: int
