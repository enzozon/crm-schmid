from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class Entrada(BaseModel):
    model_config = ConfigDict(extra="forbid")


class VinculoOcorrencia(Entrada):
    linha_origem: int = Field(ge=1)
    corretor_id: UUID


FonteProducao = Literal["mapa_pdf", "bi_xlsx", "premio_aceito_xls", "api_bradesco"]

PeriodoProducao = Literal["mes", "ano"]

ProdutoProducao = Literal["auto", "residencial", "demais_re"]

ProdutoRamoInterno = ProdutoProducao | Literal["re_sem_classificacao"]

SituacaoImportacao = Literal["previa", "ativo", "substituido", "descartado"]

ModoComparativo = Literal["proporcional", "ano_cheio"]
BaseFonteComparativo = Literal[
    "crescimento_oficial", "corte_equivalente", "estimativa", "ultima_oficial", "ano_cheio"
]

StatusComparativo = Literal["cresceu", "caiu", "nova", "parou", "indisponivel"]

EscopoProducao = Literal["grupo", "carteira"]

StatusLinhaCorretora = Literal["normal", "negativa", "fora_pel", "sem_mes", "nao_vinculada"]


class ReferenciaItem(BaseModel):
    referencia: date
    fonte: FonteProducao
    importado_em: datetime


class CompetenciaItem(BaseModel):
    competencia: date
    importado_em: datetime


class ReferenciasProducao(BaseModel):
    mapa: list[ReferenciaItem]
    bi: list[ReferenciaItem]
    premio: list[CompetenciaItem]
    atual: ReferenciaItem | None


class ValorComFonte(BaseModel):
    valor: float
    fonte: FonteProducao | None


class VisaoGeralKpis(BaseModel):
    realizado: ValorComFonte | None
    objetivo: ValorComFonte | None
    pct_real_obj: ValorComFonte | None
    itens: ValorComFonte | None
    ticket_medio: float | None
    corretoras_ativas: int
    corretoras_total: int
    corretoras_negativas: int
    premio_aceito: float | None
    premio_aceito_variacao_pct: float | None
    premio_aceito_anterior_competencia: date | None
    total_competencias_pa: int
    total_parcelas_pa: int


class RankingCorretoraItem(BaseModel):
    corretor_id: UUID | None
    chave_origem: str
    nome: str
    vinculado: bool
    auto: float
    residencial: float
    demais_re: float
    total: float
    itens: int | None
    fonte: FonteProducao | None
    nome_bradesco: str | None
    premio_aceito_ano: float | None


class MixProdutoItem(BaseModel):
    produto: ProdutoProducao
    valor: float
    pct: float
    fonte: FonteProducao | None


class ParetoPonto(BaseModel):
    ordem: int
    corretor_id: UUID | None
    nome: str
    acumulado_pct: float


class ParetoDados(BaseModel):
    n80: int
    total_positivas: int
    pontos: list[ParetoPonto]


class HeatmapLinha(BaseModel):
    corretor_id: UUID | None
    nome: str
    auto: float | None
    residencial: float | None
    demais_re: float | None


class TreemapCorretoraItem(BaseModel):
    corretor_id: UUID | None
    nome: str
    valor: float


class TreemapProdutoGrupo(BaseModel):
    produto: ProdutoProducao
    total: float
    itens: list[TreemapCorretoraItem]


class InsightProducao(BaseModel):
    codigo: str
    icone: str
    texto: str


class AlertaProducao(BaseModel):
    corretor_id: UUID | None
    chave_origem: str
    nome: str
    tipo: Literal["producao_negativa", "queda_premio_aceito"]
    valor: float
    detalhe: str
    severidade: Literal["bad", "warn"]


ProdutoRitmo = Literal["total", "auto", "residencial", "demais_re"]
SeloRitmo = Literal["a_frente", "atras", "meta_atingida", "sem_base"]


class RitmoSemana(BaseModel):
    inicio: date
    fim: date
    dias_uteis: int
    valor: float


class RitmoLinha(BaseModel):
    produto: ProdutoRitmo
    realizado: float
    objetivo: float
    pct_atingido: float
    esperado: float
    diferenca: float
    diferenca_pct: float
    selo: SeloRitmo
    falta_por_dia: float | None
    semanas: list[RitmoSemana]


class RitmoMeta(BaseModel):
    referencia: date
    dias_uteis_mes: int
    dias_uteis_ate_ref: int
    dias_uteis_restantes: int
    linhas: list[RitmoLinha]


class VisaoGeralProducao(BaseModel):
    referencia: date | None
    atualizado_ate: date | None
    periodo: PeriodoProducao
    competencia_pa: date | None
    escopo: EscopoProducao
    tem_pel: bool
    tem_pa: bool
    kpis: VisaoGeralKpis
    ranking: list[RankingCorretoraItem]
    mix: list[MixProdutoItem]
    pareto: ParetoDados
    heatmap: list[HeatmapLinha]
    treemap: list[TreemapProdutoGrupo]
    insights: list[InsightProducao]
    alertas: list[AlertaProducao]
    ritmo_meta: RitmoMeta | None = None


class EvolucaoPonto(BaseModel):
    competencia: date
    auto: float
    re: float


class EvolucaoProducao(BaseModel):
    serie: list[EvolucaoPonto]


class LinhaCorretora(BaseModel):
    corretor_id: UUID | None
    chave_origem: str
    nome: str
    nome_bradesco: str | None
    documento_mascarado: str | None
    vinculado: bool
    tem_pel: bool
    auto: float | None
    residencial: float | None
    demais_re: float | None
    total: float | None
    itens: int | None
    pct_real_obj: float | None
    pct_obj_grupo_bi: float | None
    fonte_pel: FonteProducao | None
    premio_aceito: float | None
    premio_aceito_ano: float | None
    sparkline: list[float]
    status: StatusLinhaCorretora
    fontes: dict[str, FonteProducao]


class ListaCorretorasProducao(BaseModel):
    itens: list[LinhaCorretora]
    total: int
    referencia: date | None
    periodo: PeriodoProducao
    competencia_pa: date | None
    tem_pel: bool
    tem_pa: bool
    usa_pct_grupo_bi: bool


class FichaCorretoraKpis(BaseModel):
    realizado_mes: float | None
    realizado_ano: float | None
    itens_mes: int | None
    itens_ano: int | None
    pct_real_obj_mes: float | None
    pct_real_obj_ano: float | None
    premio_aceito_atual: float | None
    competencia_pa_atual: date | None
    premio_aceito_acumulado: float | None
    total_competencias_pa: int


class FichaProdutoLinha(BaseModel):
    fonte_mes: FonteProducao | None
    fonte_ano: FonteProducao | None
    produto: ProdutoProducao
    mes: float | None
    ano: float | None
    fonte: FonteProducao | None


class FichaCorretoraProducao(BaseModel):
    corretor_id: UUID
    nome: str
    documento: str | None
    posicao_ranking: int | None
    total_ranking: int | None
    referencia: date | None
    fonte_pel: FonteProducao | None
    tem_pel: bool
    tem_pa: bool
    kpis: FichaCorretoraKpis
    por_produto: list[FichaProdutoLinha]


class ParcelaAceita(BaseModel):
    id: int
    apolice: str | None
    item: str | None
    endosso: str | None
    ramo: str | None
    ramo_interno: str | None
    parcela: str | None
    segurado_nome: str | None
    premio: float


class ConsultaParcelasRequest(Entrada):
    competencia: date
    busca: str | None = Field(default=None, max_length=200)
    pagina: int = Field(default=1, ge=1, le=100_000)


class ConsultaParcelasResponseResumo(BaseModel):
    parcelas: int
    apolices: int
    premio_total: float


class ConsultaParcelasResponse(BaseModel):
    itens: list[ParcelaAceita]
    total: int
    pagina: int
    por_pagina: int
    resumo: ConsultaParcelasResponseResumo


class ComparativoKpis(BaseModel):
    realizado_atual: float
    realizado_atual_fonte: Literal["grupo", "corretoras"]
    realizado_base: float | None
    variacao_pct: float | None
    variacao_fonte: Literal["grupo", "comparaveis"] | None
    variacao_estimada: bool
    comparaveis_atual: float
    comparaveis_base: float | None
    comparaveis_variacao_pct: float | None
    comparaveis_qtd: int
    realizado_ano_anterior_cheio: float | None
    pct_atingido_ano_anterior: float | None
    realizado_mes_atual: float | None
    variacao_mes_pct: float | None
    itens_atual: int | None
    itens_base: int | None
    variacao_itens_pct: float | None
    pct_real_obj_atual: float | None
    pct_real_obj_mes: float | None
    pct_real_obj_anterior: float | None


class ComparativoProdutoItem(BaseModel):
    produto: ProdutoProducao
    valor_base: float | None
    valor_atual: float
    variacao_pct: float | None
    # grupo: total publicado do produto com a % oficial; comparaveis: só corretoras com base
    fonte: Literal["grupo", "comparaveis"] = "comparaveis"


class ComparativoVariacaoItem(BaseModel):
    corretor_id: UUID | None
    nome: str
    valor_base: float | None
    valor_atual: float
    diferenca: float
    variacao_pct: float | None
    base_estimada: bool


class LinhaComparativo(BaseModel):
    corretor_id: UUID | None
    chave_origem: str
    nome: str
    nome_bradesco: str | None
    vinculado: bool
    valor_anterior_cheio: float | None
    valor_base: float | None
    valor_atual: float
    diferenca: float | None
    variacao_pct: float | None
    itens_atual: int | None
    base_estimada: bool
    base_indisponivel: bool
    status: StatusComparativo | None


class ComparativoProducaoContagens(BaseModel):
    cresceu: int
    caiu: int
    nova: int
    parou: int
    indisponivel: int


class ComparativoProducao(BaseModel):
    referencia: date
    ano_anterior: int
    ano_atual: int
    modo: ModoComparativo
    permite_ano_cheio: bool
    usa_crescimento_oficial: bool
    base_fonte: BaseFonteComparativo | None
    base_referencia: date | None
    fator_estimativa: float | None
    nota_metodo: str
    escopo: EscopoProducao
    contagens: ComparativoProducaoContagens
    kpis: ComparativoKpis
    por_produto: list[ComparativoProdutoItem]
    altas_quedas: list[ComparativoVariacaoItem]
    linhas: list[LinhaComparativo]


class TotalConfereItem(BaseModel):
    periodo: PeriodoProducao
    produto: ProdutoProducao | Literal["total"]
    soma_corretores: float
    total_grupo: float
    confere: bool


class CandidatoVinculo(BaseModel):
    corretor_id: UUID
    nome: str


class NaoVinculadoPrevia(BaseModel):
    linha_origem: int
    chave_origem: str
    nome_origem: str
    documento: str | None
    motivo: str
    candidatos: list[CandidatoVinculo]


class SnapshotSubstituidoInfo(BaseModel):
    id: UUID
    referencia: date
    importado_em: datetime
    arquivo_nome: str | None


class PreviaImportacaoContagens(BaseModel):
    corretoras: int
    linhas: int
    parcelas: int


class PreviaImportacao(BaseModel):
    id: UUID
    fonte: FonteProducao
    referencia: date | None
    arquivo_nome: str
    arquivo_bytes: int
    contagens: PreviaImportacaoContagens
    soma: float
    total_confere: Literal["nao_aplicavel"] | list[TotalConfereItem]
    estrutura_completa: bool
    substitui: SnapshotSubstituidoInfo | None
    expira_em: datetime
    nao_vinculados: list[NaoVinculadoPrevia]
    duplicatas: int
    avisos: list[str]


class ConfirmarImportacaoRequest(Entrada):
    referencia: date | None = None
    substitui_esperado: UUID | None
    vinculos: list[VinculoOcorrencia]
    forcar_motivo: str | None = Field(default=None, max_length=1000)


class ImportacaoResumo(BaseModel):
    corretoras: int | None = None
    linhas: int | None = None
    parcelas: int | None = None
    soma: float | None = None
    total_confere: Literal["nao_aplicavel"] | list[TotalConfereItem] | None = None
    avisos: list[str] | None = None
    automatico: bool | None = None


class ImportacaoItem(BaseModel):
    id: UUID
    fonte: FonteProducao
    referencia: date | None
    situacao: SituacaoImportacao
    arquivo_nome: str | None
    arquivo_bytes: int | None
    importado_por_nome: str | None
    importado_em: datetime
    confirmado_em: datetime | None
    forcar_motivo: str | None
    resumo: ImportacaoResumo


class ListaImportacoes(BaseModel):
    itens: list[ImportacaoItem]
    total: int
    pagina: int
    por_pagina: int


class VinculoProducao(BaseModel):
    chave_origem: str
    corretor_id: UUID
    corretor_nome: str
    criado_em: datetime


class SalvarVinculoRequest(Entrada):
    chave_origem: str
    corretor_id: UUID
    # Aceito e ignorado (spec 042): o vínculo vale para todas as importações ativas.
    importacoes: list[UUID] = []
    # Destino com acesso ao portal ou linha de outro corretor: sem confirmar_linhas igual ao
    # impacto atual (todas as referências), 409 'confirmar_transferencia:<linhas>' (o cliente
    # reenvia com essas linhas).
    confirmar_linhas: int | None = None


class SalvarVinculoResponse(BaseModel):
    vinculo: VinculoProducao
    linhas_alteradas: int


class NaoVinculadoItem(BaseModel):
    chave_origem: str
    linha_origem: int
    nome_origem: str
    nome_bradesco: str | None
    documento: str | None
    realizado_ano: float | None
    premio_pa: float | None


class RamoInternoItem(BaseModel):
    codigo: int
    produto: ProdutoRamoInterno


SituacaoColeta = Literal[
    "pendente", "rodando", "concluida", "parcial", "precisa_login", "manutencao", "erro"
]


class ResumoFonteColeta(Entrada):
    fonte: FonteProducao | None = None
    referencia: date | None = None
    situacao: Literal["publicada", "previa", "sem_novidade", "erro"]
    corretoras: int | None = Field(default=None, ge=0)
    linhas: int | None = Field(default=None, ge=0)
    parcelas: int | None = Field(default=None, ge=0)
    pendencias: int | None = Field(default=None, ge=0)
    filtros_bi_alterados: bool | None = None


# "mapa": aviso de coleta concluída sem o Mapa de Produção (pulado ou com falha)
AvisoMapa = Literal["sem_dados", "erro"]
# um só Literal (não união): o OpenAPI mantém o enum em propertyNames
ChaveResumoColeta = Literal[
    "mapa_pdf", "bi_xlsx", "premio_aceito_xls", "api_bradesco", "mapa", "pa", "manutencao_ate"
]
# "manutencao_ate": fim anunciado da manutenção do portal (#583)
ResumoColeta = dict[
    ChaveResumoColeta, ResumoFonteColeta | list[ResumoFonteColeta] | AvisoMapa | date
]


class ColetaBradesco(BaseModel):
    id: UUID
    situacao: SituacaoColeta
    pedido_por_nome: str | None
    criado_em: datetime | None
    iniciado_em: datetime | None
    concluido_em: datetime | None
    resumo: ResumoColeta | None


class CorretorRegiao(BaseModel):
    fora_es: bool = Field(default=False, exclude=True)
    id: UUID | None
    nome: str
    municipio: str | None
    codigo_ibge: int | None
    microrregiao: str | None
    intermediaria: str | None
    lat: float | None
    lng: float | None
    responsavel_id: UUID | None
    responsavel_nome: str | None
    cor: str | None
    realizado: float
    objetivo: float | None
    pct_real_obj: float | None
    cresc: float | None
    alerta: Literal["queda", "sem_producao"] | None


class ResponsavelRegiao(BaseModel):
    id: UUID
    nome: str
    cor: str
    realizado: float
    n_corretores: int


class ParcelaResponsavel(BaseModel):
    responsavel_id: UUID
    nome: str
    cor: str
    realizado: float


class CoberturaCrescimento(BaseModel):
    com_base: int
    total: int


class RegiaoProducao(BaseModel):
    codigo: str
    nome: str
    realizado: float
    objetivo: float | None
    pct_real_obj: float | None
    objetivo_cobertura: float
    cresc: float | None
    cobertura_cresc: CoberturaCrescimento
    n_corretores: int
    por_responsavel: list[ParcelaResponsavel]
    top: list[CorretorRegiao]


class ForaES(BaseModel):
    realizado: float
    n_corretores: int


class SemLocalizacao(BaseModel):
    nao_vinculado: float
    sem_municipio: float
    n_corretores: int
    cidades_nao_reconhecidas: list[str]


class FaixasRegioes(BaseModel):
    fora_es: ForaES
    sem_localizacao: SemLocalizacao
    diferenca_nao_discriminada: float | None


class KpisRegioes(BaseModel):
    total: ValorComFonte | None
    variacao_mes_anterior: float | None
    corretores_ativos: int
    regiao_lider: str | None
    cresc_total: float | None
    cobertura_cresc: CoberturaCrescimento | None


class CorretoraRanking(BaseModel):
    """Corretora no ranking do mapa (spec 049). Sem produção na referência, os valores são nulos."""

    id: UUID
    nome: str
    responsavel_id: UUID
    responsavel_nome: str
    municipio: str | None
    grupo: Literal["regiao", "fora_es", "sem_localizacao"]
    regiao: str | None  # na divisão pedida
    realizado: float | None
    objetivo: float | None
    pct_real_obj: float | None
    cresc: float | None
    alerta: Literal["queda", "sem_producao"] | None
    # entre todas as corretoras do inquilino; nulas sem produção positiva
    posicao_geral: int | None
    posicao_regiao: int | None
    # nulas quando só se sabe o município (precisão 5)
    lat: float | None
    lng: float | None
    # 1 e 2 exatos; 3 a 5 aproximados (rua, localidade, município)
    precisao: int | None = Field(ge=1, le=5)
    # precisão 3 no trecho da rua: ponto entre os números vizinhos, nunca exato
    trecho: bool
    endereco: str | None  # rua, número e bairro, só de CNPJ
    bairro: str | None
    # o que impede a posição exata; nula na exata e na de fora do ES. "rua_nao_achada": tem rua
    # e número, mas o arquivo do IBGE não confirmou o ponto (ou ele ainda não foi calculado)
    falta: Literal["cidade", "rua", "numero", "rua_nao_achada", "cpf"] | None


class AberturaMapa(BaseModel):
    pode_abrir: bool
    motivo: Literal["limite", "sem_chave", "indisponivel"] | None
    chave: str | None  # só quando pode abrir


class RegioesProducao(BaseModel):
    responsavel_id: UUID | None = Field(default=None, exclude=True)
    referencia: date | None
    periodo: PeriodoProducao
    produto: ProdutoProducao | None
    divisao: Literal["micro", "intermediaria"]
    escopo: EscopoProducao
    kpis: KpisRegioes
    regioes: list[RegiaoProducao]
    corretores: list[CorretorRegiao]
    ranking: list[CorretoraRanking]
    responsaveis: list[ResponsavelRegiao]
    faixas: FaixasRegioes


SituacaoConsultaBradesco = Literal["inteiro", "parcial", "sem_leitura"]
MotivoSemDiferencaBradesco = Literal["sem_consulta", "sem_fonte", "periodo_diferente"]


class MesFontesBradesco(BaseModel):
    mes: date
    consulta: SituacaoConsultaBradesco


class ConsultaFonteBradesco(BaseModel):
    situacao: SituacaoConsultaBradesco
    lida_em: datetime | None
    lida_de: date | None
    lida_ate: date | None
    total: Decimal | None
    soma_crua: Decimal | None
    frota: Decimal | None
    endosso: Decimal | None
    corretoras_fora: Decimal | None
    frotas_sem_item_0: int | None


class MapaFonteBradesco(BaseModel):
    origem: Literal["mapa_pdf", "bi_xlsx"] | None
    corte: date | None
    total: Decimal | None


class PremioAceitoFonteBradesco(BaseModel):
    competencia: date | None
    total: Decimal | None


class CorretoraFontesBradesco(BaseModel):
    nome: str
    fora: bool
    consulta: Decimal | None
    mapa: Decimal | None
    premio_aceito: Decimal | None
    dif_mapa: Decimal | None
    dif_premio_aceito: Decimal | None


class FontesBradesco(BaseModel):
    mes: date
    meses: list[MesFontesBradesco]
    consulta: ConsultaFonteBradesco
    mapa: MapaFonteBradesco
    premio_aceito: PremioAceitoFonteBradesco
    sem_diferenca_mapa: MotivoSemDiferencaBradesco | None
    sem_diferenca_premio_aceito: MotivoSemDiferencaBradesco | None
    corretoras: list[CorretoraFontesBradesco]
