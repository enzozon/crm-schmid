"""Contratos HTTP das rotas internas de cadastro."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, get_args
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

from app.publico.pedido import Complemento, ItemRanking, SocioEntrada
from app.robos.campos import CampoComErro
from app.robos.diagnostico import Diagnostico

StatusCadastro = Literal[
    "pendente",
    "solicitado",
    "documentacao_incompleta",
    "em_analise",
    "pronto_para_envio",
    "enviado",
    "envio_indeterminado",
    "concluido",
    "recusado",
    "cancelado",
]

GrupoStatus = Literal["concluido", "enviado", "em_analise", "pendente", "recusado", "cancelado"]
# Mesmo agrupamento da legenda do acompanhamento (frontend: GRUPO_DO_STATUS).
STATUS_DO_GRUPO: dict[GrupoStatus, tuple[StatusCadastro, ...]] = {
    "pendente": ("pendente", "solicitado", "documentacao_incompleta"),
    "em_analise": ("em_analise", "pronto_para_envio"),
    "enviado": ("enviado", "envio_indeterminado"),
    "concluido": ("concluido",),
    "recusado": ("recusado",),
    "cancelado": ("cancelado",),
}


MotivoRecusa = Literal[
    "documentacao_incompleta",
    "restricao_cadastral",
    "susep_irregular",
    "fora_do_perfil",
    "ja_cadastrada",
    "outro",
]


class FiltrosPares(BaseModel):
    status: StatusCadastro | None = None
    seguradora: str | None = Field(default=None, max_length=100)
    desde: date | None = None
    ate: date | None = None
    q: str | None = Field(default=None, max_length=200)
    dias_parado: int | None = Field(default=None, ge=1, le=3650)
    pagina: int = Field(default=1, ge=1, le=2**31 - 1)


class FiltrosAcompanhamento(FiltrosPares):
    comercial: UUID | None = None
    grupo: GrupoStatus | None = None
    ja_cadastrado: bool | None = None


class ItemPar(BaseModel):
    par_id: UUID
    pedido_id: UUID
    protocolo: str
    cnpj: str
    razao_social: str
    seguradora: str
    status: StatusCadastro
    atualizado_em: datetime
    corretor_avisado_em: datetime | None
    duplicado: bool


class ListaPares(BaseModel):
    itens: list[ItemPar]
    total: int


class Historico(BaseModel):
    id: int
    par_id: UUID
    de: StatusCadastro | None
    para: StatusCadastro
    usuario_id: UUID | None
    origem: Literal["interno", "portal", "robo", "importacao"]
    observacao: str | None
    criado_em: datetime


class Par(BaseModel):
    id: UUID
    pedido_id: UUID
    seguradora: str
    cnpj: str
    status: StatusCadastro
    responsavel_id: UUID | None
    protocolo_seguradora: str | None
    corretor_avisado_em: datetime | None
    corretor_avisado_obs: str | None
    criado_em: datetime
    atualizado_em: datetime
    sondagem_em: datetime | None = Field(
        default=None, description="Bradesco (spec 028): última sondagem do cadastro no site"
    )
    sondagem_resultado: Literal["em_andamento", "ja_cadastrado", "livre", "falhou"] | None = None


class ParDetalhado(Par):
    motivo_recusa: MotivoRecusa | Literal["outra_assessoria"] | None = None
    motivo_recusa_texto: str | None = None
    # spec 044: por que o par da equipe não pode ir ao robô; None = liberado ou outra origem
    trava: Literal["sem_aceite", "enviado_por_fora", "divergencia_bloqueia"] | None = None
    enviado_por_fora_em: date | None = None
    historico: list[Historico]
    # #550: preenchidos só para gestor e administrativo, em par ainda aberto
    marca_ja_cadastrado: str | None = None
    sondagem_descartada: bool = False
    robo_sem_marca: bool = False


class Aceite(BaseModel):
    id: UUID
    termo_versao: str
    itens: list[str]
    texto_sha256: str
    seguradoras_ciencia: list[str]
    aceito_em: datetime


class Documento(BaseModel):
    id: UUID
    tipo: str
    mime: str
    tamanho: int
    sha256: str
    situacao: Literal["quarentena", "ok", "recusado"]
    excluir_em: datetime | None
    criado_em: datetime
    socio_id: UUID | None = None


class TipoDocumento(BaseModel):
    tipo: str
    max: int
    usados: int


class AnexoCriado(BaseModel):
    id: UUID


class SocioResumo(BaseModel):
    """Spec 026: o que o crm_app lê da tabela (sem CPF, RG, nascimento, contatos e endereço)."""

    id: UUID
    ordem: int
    tipo: Literal["sem_susep", "com_susep", "responsavel_tecnico"]
    responsavel: bool
    nome: str
    quota: Decimal
    susep: str | None


class SocioCompleto(SocioResumo):
    """Leitura completa, só por cadastro_ler_socios (auditada)."""

    cpf: str
    nascimento: date
    rg: str
    rg_orgao: str
    rg_uf: str
    rg_emissao: date
    celular: str
    telefone_fixo: str | None
    email: str
    cep: str
    logradouro: str
    numero: str
    complemento: str | None
    bairro: str
    cidade: str
    uf: str


class Pedido(BaseModel):
    id: UUID
    protocolo: str
    cnpj: str
    razao_social: str
    susep: str | None
    cep: str | None
    logradouro: str | None
    numero: str | None
    complemento: str | None
    bairro: str | None
    cidade: str | None
    uf: str | None
    contato_nome: str | None
    email: str | None
    telefone: str | None
    whatsapp: str | None
    multicalculo: list[str]
    foco: list[str]
    producao_ano: Decimal | None
    simples: bool | None
    aliquota_iss: Decimal | None
    inscricao_municipal: str | None
    origem: Literal["portal", "importado", "equipe"]
    duplicado_de: UUID | None
    autopreenchimento_falhou: bool
    requisitos_versao: dict[str, Any]
    corretor_id: UUID | None
    responsavel_id: UUID | None
    token_expira_em: datetime | None
    token_revogado_em: datetime | None
    criado_em: datetime
    data_fundacao: date | None = None
    capital_social: Decimal | None = None
    nome_fantasia: str | None = None
    retem_inss: bool | None = None
    retem_inss_seguradora: str | None = None
    retem_inss_cnpj: str | None = None
    outra_corretora: bool | None = None
    outras_corretoras_cnpj: list[str] = []
    # spec 039: None = não respondida; ranking [] = declarou que ainda não tem
    relacao_youse: bool | None = None
    relacao_youse_tipo: str | None = None
    relacao_youse_nome: str | None = None
    relacao_youse_area: str | None = None
    producao_zurich: Decimal | None = None
    linha_negocio_zurich: str | None = None
    pep: bool | None = None
    regime_tributario: str | None = None
    ranking_seguradoras: list[ItemRanking] | None = None
    patrimonio_liquido: Decimal | None = None
    pares: list[ParDetalhado]
    aceite: Aceite | None
    documentos: list[Documento] | None
    # spec 026: None para o comercial (como aceite e documentos)
    socios: list[SocioResumo] | None = None


class Bancarios(BaseModel):
    banco_codigo: str | None
    agencia: str | None
    conta: str | None
    digito: str | None
    pix_tipo: str | None
    pix_chave: str | None
    agencia_digito: str | None = None


class EditarBancarios(BaseModel):
    model_config = ConfigDict(extra="forbid")

    banco_codigo: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=10)
    ] = Field(default_factory=str)
    agencia: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20)
    ] = Field(default_factory=str)
    conta: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=30)] = (
        Field(default_factory=str)
    )
    digito: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5)] = (
        Field(default_factory=str)
    )
    agencia_digito: (
        Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9Xx]$")] | None
    ) = None


class AlterarStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    para: StatusCadastro
    observacao: str | None = Field(default=None, max_length=2000, pattern=r"^[^\u0000]*$")

    motivo_recusa: MotivoRecusa | None = None
    motivo_recusa_texto: str | None = Field(default=None, max_length=200, pattern=r"^[^\u0000]*$")


class StatusAlterado(BaseModel):
    par: Par
    historico: Historico


class TransicaoInvalida(BaseModel):
    # spec 044: os três últimos só saem para pedido criado pela equipe
    codigo: Literal[
        "transicao_invalida", "sem_aceite", "enviado_por_fora", "divergencia_bloqueia"
    ] = "transicao_invalida"


class RegistrarAviso(BaseModel):
    model_config = ConfigDict(extra="forbid")

    em: AwareDatetime
    observacao: str | None = Field(default=None, max_length=2000, pattern=r"^[^\u0000]*$")


class Config(BaseModel):
    seguradora: str
    requisitos: dict[str, Any]
    versao: int
    disparo_automatico: bool
    envio_real_ativo: bool


class ConfigGestor(Config):
    valores_fixos: dict[str, Any]


class SalvarConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    valores_fixos: dict[str, Any]
    requisitos: dict[str, Any]


class NovaVersao(BaseModel):
    versao: int


class TotalStatus(BaseModel):
    seguradora: str
    status: StatusCadastro
    total: int


class PontoRobo(BaseModel):
    situacao: Literal["pendente", "rodando", "previa_pronta", "revisao_manual", "erro", "enviado"]
    motivo: str | None


class CelulaAcompanhamento(BaseModel):
    robo: PontoRobo | None
    par_id: UUID
    status: StatusCadastro
    dias_no_status: int


class LinhaAcompanhamento(BaseModel):
    pedido_id: UUID
    razao_social: str
    cnpj: str
    comercial: str | None
    sem_producao: bool
    pares: dict[str, CelulaAcompanhamento]


class ComercialAcompanhamento(BaseModel):
    id: UUID
    nome: str


class ItemJaCadastrado(BaseModel):
    par_id: UUID
    pedido_id: UUID
    protocolo: str
    razao_social: str
    cnpj: str
    seguradora: str
    status: StatusCadastro
    origem_sinal: Literal["sondagem", "robo"]
    detectado_em: datetime


class DescartarJaCadastrado(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # a marca que o usuário viu (`marca_ja_cadastrado` do par), devolvida sem interpretar
    marca: Annotated[str, StringConstraints(max_length=200)]

    motivo: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=5, max_length=300, pattern=r"^[^\u0000]*$"
        ),
    ]


class DescarteRecusado(BaseModel):
    detail: Literal["sem_marca_ja_cadastrado", "execucao_em_andamento", "marca_mudou"]


class Acompanhamento(BaseModel):
    itens: list[LinhaAcompanhamento]
    total: int
    seguradoras: list[str]
    totais_por_seguradora: list[TotalStatus]
    comerciais: list[ComercialAcompanhamento]
    ja_cadastrados: list[ItemJaCadastrado] = Field(default_factory=list)


class LinkDocumento(BaseModel):
    """Caminho relativo à API (ex.: /api + caminho); vale `expira_em_segundos`, uso único."""

    caminho: str
    expira_em_segundos: int


class CampoIA(BaseModel):
    campo: str
    valor: str
    confianca: float
    trecho: str
    verificado: bool = False


class DivergenciaIA(BaseModel):
    """motivo: diferente (do digitado), antiga (IM > 180 dias), vencido ou ilegivel."""

    campo: str
    motivo: Literal["diferente", "antiga", "vencido", "ilegivel"]


class ExtracaoIA(BaseModel):
    """Spec 017h: conferência por IA; nunca preenche nada sem revisão humana."""

    id: UUID
    documento_id: UUID
    tipo: str
    situacao: Literal["processando", "concluida", "revisao_manual", "erro"]
    motivo: Literal["teto", "esquema", "recusa", "api", "arquivo"] | None
    modelo: str
    campos: list[CampoIA]
    divergencias: list[DivergenciaIA]
    revisado_por_nome: str | None
    revisado_em: AwareDatetime | None
    criado_em: AwareDatetime


class CampoPrevia(BaseModel):
    etapa: int | str = Field(description="Excelsior e MAPFRE: número; Suhai: seção da página")
    campo: str
    valor: str | bool | list[str]
    rotulo: str | None = Field(default=None, description="MAPFRE: coluna da ficha (etapa 3)")
    mime: str | None = Field(default=None, description="MAPFRE: tipo do anexo (etapa 4)")
    tamanho: int | None = Field(default=None, description="MAPFRE: bytes do anexo (etapa 4)")
    nome: str | None = Field(default=None, description="Suhai: nome enviado do anexo")


SituacaoPrevia = Literal[
    "pendente",
    "rodando",
    "previa_pronta",
    "ja_cadastrado",
    "revisao_manual",
    "bloqueado",
    "erro",
    "cancelada",
]


class ExecucaoRobo(BaseModel):
    """Spec 017i: última execução do robô no par; a prévia vem mascarada conforme o papel."""

    id: UUID
    etapa: Literal["preparar", "finalizar"]
    situacao: SituacaoPrevia
    motivo: str | None
    previa: list[CampoPrevia] | None
    previa_sha256: str | None
    config_versao: int | None
    expira_em: AwareDatetime | None
    expirada: bool
    invalidada: bool
    pedido_por_nome: str | None
    criado_em: AwareDatetime
    concluido_em: AwareDatetime | None
    campos: list[CampoComErro] = Field(default_factory=list)
    prints: list[str] | None = Field(
        default=None,
        description="Etapas fotografadas (spec 024) da prévia ou da revisão"
        " manual (o último, 'falha', é a tela no momento da falha); o print n (1..) sai em"
        " GET /robos/execucoes/{id}/prints/{n}",
    )
    diagnostico: Diagnostico | None = Field(
        default=None, description="Explicação da IA para a revisão manual (spec 022), se houver"
    )


class RoboDisparado(BaseModel):
    id: UUID


class RoboRecusado(BaseModel):
    detail: Literal[
        "robo_indisponivel",
        "status_invalido",
        "sem_aceite",
        "ja_na_fila",
        "robo_pausado",
        "robo_parado",
    ]


class RoboCancelado(BaseModel):
    id: UUID
    situacao: Literal["cancelada", "faltam_documentos"] = Field(
        description="faltam_documentos: o cadastro já existe na Youse e o novo disparo só anexa"
    )


class CancelamentoRecusado(BaseModel):
    detail: Literal["robo_em_execucao", "sem_execucao_pendente"]


# --- spec 017j (F4b): confirmar, finalizar, reconciliar e canário ---

CodigoRecusaEnvio = Literal[
    "hash_divergente",
    "previa_expirada",
    "envio_real_desligado",
    "canario_falhou",
    "sem_aceite_seguradora",
    "execucao_em_andamento",
    "transicao_invalida",
    "robo_pausado",
    "homologacao_zurich_pendente",
    "homologacao_metlife_pendente",
]


class ConfirmarEnvio(BaseModel):
    model_config = ConfigDict(extra="forbid")

    execucao_previa_id: UUID
    previa_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class EnvioConfirmado(BaseModel):
    execucao_id: UUID


class EnvioRecusado(BaseModel):
    # mesmo formato do disparo (RoboRecusado): o cliente do frontend lê `detail`
    detail: CodigoRecusaEnvio


SituacaoEnvio = Literal[
    "pendente",
    "rodando",
    "enviado",
    "envio_indeterminado",
    "abortada",
    "cancelada",
    "ja_cadastrado",
    "revisao_manual",
    "faltam_documentos",  # spec 038: o cadastro existe na Youse; a nova tentativa só anexa
]


class BuscaEnviados(BaseModel):
    em: AwareDatetime
    achado: bool | None


class Finalizacao(BaseModel):
    """Última execução 'finalizar' do par (sem dados do pedido)."""

    id: UUID
    situacao: SituacaoEnvio
    motivo: str | None
    aprovada_em: AwareDatetime
    aprovada_por_nome: str | None
    intencao_clique_em: AwareDatetime | None
    protocolo_seguradora: str | None
    reconciliada_em: AwareDatetime | None
    criado_em: AwareDatetime
    concluido_em: AwareDatetime | None
    reconciliacao_busca: list[BuscaEnviados] | None = Field(
        default=None,
        description="MAPFRE: cada busca do Message-ID em Enviados (achado null = inconclusiva)",
    )


class EnvioRobo(Finalizacao):
    """Uma execução 'finalizar' na lista da aba "Robô" (#109)."""

    par_id: UUID
    pedido_id: UUID
    razao_social: str
    cnpj: str
    seguradora: str


class FiltrosEnvios(BaseModel):
    model_config = ConfigDict(extra="forbid")

    situacao: SituacaoEnvio | None = None
    de: date | None = None
    ate: date | None = None
    cursor: str | None = Field(default=None, max_length=100)


class ContadoresEnvios(BaseModel):
    na_fila: int
    enviando: int
    concluidos: int
    indeterminados: int
    em_revisao: int


class EnviosRobo(BaseModel):
    itens: list[EnvioRobo]
    proximo: str | None
    contadores: ContadoresEnvios


class Reconciliar(BaseModel):
    model_config = ConfigDict(extra="forbid")

    para: Literal["enviado", "pronto_para_envio"]
    observacao: str = Field(min_length=5, max_length=2000, pattern=r"^[^\u0000]*\S[^\u0000]*$")
    protocolo_seguradora: str | None = Field(default=None, max_length=100, pattern=r"^[^\u0000]*$")


class AtivacaoRecusada(BaseModel):
    detail: Literal[
        "homologacao_zurich_pendente",
        "homologacao_metlife_pendente",
        "homologacao_youse_pendente",
    ]


class AlterarRobo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    envio_real_ativo: bool


class RoboAtivacao(BaseModel):
    seguradora: str
    versao: int
    envio_real_ativo: bool
    execucoes_canceladas: int


class CanarioExecucao(BaseModel):
    situacao: Literal["ok", "falha"]
    etapa1_ok: bool
    fixtures_ok: bool
    seletores_falhos: list[str]
    executado_em: AwareDatetime


class Canario(BaseModel):
    seguradora: str
    saudavel: bool
    ultima_execucao: CanarioExecucao | None


class ResumoPreviaRobo(BaseModel):
    """Resumo da última preparação do par sem abrir a prévia nem gravar auditoria (P8, #390)."""

    situacao: SituacaoPrevia
    motivo: str | None = None
    execucao_id: UUID | None = None
    valida: bool | None = None


class ResumoParRobo(BaseModel):
    par_id: UUID
    seguradora: str
    previa: ResumoPreviaRobo | None = None
    finalizacao: Finalizacao | None = None


class ResumoRobosPedido(BaseModel):
    pares: list[ResumoParRobo]
    canarios: dict[str, Canario]


class FiltrosDashboard(BaseModel):
    de: date
    ate: date
    seguradora: str | None
    origem: Literal["portal", "importado", "equipe", "todos"]
    dias_parado: Literal[30] = 30


class TotaisFunil(BaseModel):
    abriu_landing: int = 0
    comecou_cadastro: int = 0
    enviou_cadastro: int = 0


class FunilDia(TotaisFunil):
    dia: date


class TotalUtm(BaseModel):
    tipo: Literal["abriu_landing", "comecou_cadastro", "enviou_cadastro"]
    utm_source: str
    total: int


class TaxasFunil(BaseModel):
    inicio_sobre_landing: float | None
    envio_sobre_inicio: float | None
    envio_sobre_landing: float | None


class FunilPortal(BaseModel):
    totais: TotaisFunil
    taxas: TaxasFunil
    por_utm: list[TotalUtm]
    por_dia: list[FunilDia]


class TotalPedidos(BaseModel):
    total: int
    novos: int
    duplicados: int


class TotalStatusSeguradora(BaseModel):
    seguradora: str
    status: StatusCadastro
    total: int


class DuracaoEtapa(BaseModel):
    amostra: int
    media_horas: float | None
    mediana_horas: float | None


class DuracaoEnvio(DuracaoEtapa):
    p90_horas: float | None


class DuracaoEnvioSeguradora(DuracaoEnvio):
    seguradora: str


class TempoAteEnvio(BaseModel):
    geral: DuracaoEnvio
    por_seguradora: list[DuracaoEnvioSeguradora]


class TempoEtapa(DuracaoEtapa):
    etapa: StatusCadastro


class Parado(TotalStatusSeguradora):
    mais_antigo_em: datetime


class Parados(BaseModel):
    dias_limite: Literal[30] = 30
    total: int
    itens: list[Parado]


class CorretorasSemProducao(BaseModel):
    dias_limite: Literal[30] = 30
    total: int


class TotalMotivoRecusa(BaseModel):
    seguradora: str
    motivo: MotivoRecusa | Literal["nao_informado", "outra_assessoria"]
    total: int


class PendenciaDocumento(BaseModel):
    seguradora: str
    pares_doc_incompleta: int
    docs_recusados: int
    docs_quarentena: int


class CustoIaMes(BaseModel):
    custo: float
    teto_mensal: float
    percentual: float | None
    extracoes: int
    pedidos_sem_ia_por_teto: int


class ConsumoIa(BaseModel):
    custo_total: float
    tokens_total: int
    extracoes: int


class ConsumoIaDiaModelo(ConsumoIa):
    dia: date
    modelo: str


class ConsumoIaPeriodo(ConsumoIa):
    por_dia_modelo: list[ConsumoIaDiaModelo]


class CustoIa(BaseModel):
    mes_atual: CustoIaMes
    periodo: ConsumoIaPeriodo


class DashboardCadastro(BaseModel):
    filtros: FiltrosDashboard
    funil_portal: FunilPortal
    pedidos: TotalPedidos
    por_status_seguradora: list[TotalStatusSeguradora]
    tempo_ate_envio: TempoAteEnvio
    tempo_por_etapa: list[TempoEtapa]
    parados: Parados
    corretoras_sem_producao: CorretorasSemProducao
    motivos_recusa: list[TotalMotivoRecusa]
    pendencias_documento: list[PendenciaDocumento] | None
    custo_ia: CustoIa | None


TextoEditavel = Annotated[str, StringConstraints(max_length=200)] | None
OpcaoPerfil = Annotated[str, StringConstraints(max_length=100)]


class EditarPedido(BaseModel):
    """Spec 017m: campos parciais; ausente não muda, null/vazio apaga. CNPJ e razão social
    ficam travados (extra proibido). O banco valida tudo de novo, como no portal."""

    model_config = ConfigDict(extra="forbid")

    cep: TextoEditavel = None
    logradouro: TextoEditavel = None
    numero: TextoEditavel = None
    complemento: TextoEditavel = None
    bairro: TextoEditavel = None
    cidade: TextoEditavel = None
    uf: TextoEditavel = None
    contato_nome: TextoEditavel = None
    email: TextoEditavel = None
    telefone: TextoEditavel = None
    whatsapp: TextoEditavel = None
    susep: TextoEditavel = None
    inscricao_municipal: TextoEditavel = None
    simples: bool | None = None
    aliquota_iss: Annotated[float, Field(ge=0.01, le=5, allow_inf_nan=False)] | None = None
    # #357: mesmas regras do portal (PedidoEntrada); lista vazia apaga
    foco: Annotated[list[OpcaoPerfil], Field(max_length=20)] | None = None
    multicalculo: Annotated[list[OpcaoPerfil], Field(max_length=20)] | None = None
    producao_ano: Annotated[float, Field(ge=0, allow_inf_nan=False)] | None = None


class SocioEditado(SocioEntrada):
    """Sem `id` = sócio novo; com `id`, mantém o sócio e os documentos dele."""

    id: UUID | None = None


class EditarComplemento(Complemento):
    """Spec 026: a equipe substitui sócios e perguntas e corrige os dados da Receita.
    Spec 039: sem sócios, `retem_inss` e `outra_corretora`, só as perguntas novas mudam."""

    socios: Annotated[list[SocioEditado], Field(min_length=1, max_length=10)] | None = None  # type: ignore[assignment]
    retem_inss: bool | None = None  # type: ignore[assignment]
    outra_corretora: bool | None = None  # type: ignore[assignment]
    data_fundacao: date | None = None
    capital_social: Annotated[float, Field(ge=0, lt=1e13, allow_inf_nan=False)] | None = None
    nome_fantasia: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] | None
    ) = None


class PedidoEditado(BaseModel):
    """Só os nomes dos campos que mudaram (os mesmos gravados na auditoria)."""

    campos_alterados: list[str]


# --- spec 020: funil do cadastro e leads ---

StatusLead = Literal["a_ligar", "liguei", "retomou", "nao_quer", "sem_resposta"]


class CampoFunil(BaseModel):
    campo: str
    total: int


class EtapaFunil(BaseModel):
    etapa: int
    entrou: int
    concluiu: int
    saiu: int
    taxa_conclusao: float | None = Field(description="% de concluiu sobre entrou, até 100")
    segundos_medio: float | None
    faixas: list[int] = Field(
        description="concluiu por faixa: até 30 s, 2 min, 10 min, 30 min e mais"
    )
    ultimos_campos: list[CampoFunil]


class EstoqueLeads(BaseModel):
    """Leads ainda não expurgados, sem filtro de período."""

    total: int
    por_status: dict[str, int]


class FunilEtapas(BaseModel):
    etapas: list[EtapaFunil]
    leads: EstoqueLeads


class FiltrosLeads(BaseModel):
    status: StatusLead | None = None
    responsavel_id: UUID | None = None
    q: str | None = Field(default=None, max_length=200, description="CNPJ ou razão social")
    pagina: int = Field(default=1, ge=1, le=10_000)


class ResponsavelLead(BaseModel):
    id: UUID
    nome: str


class ItemLead(BaseModel):
    id: UUID
    cnpj: str
    razao_social: str | None
    contato_nome: str | None
    telefone: str | None
    whatsapp: str | None
    email: str | None
    etapa_concluida: int
    status: StatusLead
    responsavel: ResponsavelLead | None
    tentativas: int
    convertido: bool
    retomado_em: datetime
    expira_em_dias: int = Field(description="Dias até o expurgo (0 = vence hoje)")


class ListaLeads(BaseModel):
    itens: list[ItemLead]
    total: int


class HistoricoLead(BaseModel):
    tipo: Literal["status", "responsavel", "observacao", "link", "retomada", "conversao"]
    autor: ResponsavelLead | None = Field(description="Nulo = portal")
    de: str | None
    para: str | None
    criado_em: datetime


class Lead(ItemLead):
    """Ficha: `dados` nunca tem chave bancária (a tabela recusa por CHECK)."""

    observacao: str | None
    dados: dict[str, Any]
    pedido_id: UUID | None
    historico: list[HistoricoLead]


class AtualizarLead(BaseModel):
    """Chave ausente não muda; `null` em responsavel_id ou observacao limpa."""

    model_config = ConfigDict(extra="forbid")
    status: StatusLead | None = None
    responsavel_id: UUID | None = None
    observacao: Annotated[str, StringConstraints(max_length=1000)] | None = None


class LinkContinuar(BaseModel):
    """Único momento em que o token aparece: o anterior deixa de valer."""

    link: str
    expira_em: datetime


# --- spec 044: pedido criado pela equipe ---

CampoDivergencia = Literal["razao_social", "cnpj", "susep", "cep", "cidade", "uf", "situacao"]
CAMPOS_DIVERGENCIA: tuple[CampoDivergencia, ...] = get_args(CampoDivergencia)
CodigoSeguradora = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_-]{1,40}$")]


class FichaNovoPedido(BaseModel):
    id: UUID
    razao_social: str
    nome_fantasia: str | None
    cnpj: str
    susep: str | None
    cep: str | None
    logradouro: str | None
    numero: str | None
    complemento: str | None
    bairro: str | None
    cidade: str | None
    uf: str | None
    email: str | None
    telefone: str | None
    whatsapp: str | None
    responsavel_id: UUID
    responsavel: str | None
    situacao_receita: str | None
    receita_consultada_em: datetime | None


class SeguradoraNovoPedido(BaseModel):
    seguradora: str
    nome: str
    situacao: str = Field(description="Situação do corretor na seguradora (vínculo da ficha)")
    situacao_em: datetime | None
    marcada: bool = Field(description="false = já cadastrado ou em processo: exige `confirmar`")


class PedidoAberto(BaseModel):
    id: UUID
    protocolo: str
    origem: Literal["portal", "importado", "equipe"]
    criado_em: datetime


class NovoPedido(BaseModel):
    ficha: FichaNovoPedido
    seguradoras: list[SeguradoraNovoPedido]
    pedido_aberto: PedidoAberto | None


class EnviadaPorFora(BaseModel):
    model_config = ConfigDict(extra="forbid")

    seguradora: CodigoSeguradora
    protocolo: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^\u0000]*$"
        ),
    ]
    data: date


class CriarPedidoEquipe(BaseModel):
    model_config = ConfigDict(extra="forbid")

    corretor_id: UUID
    seguradoras: Annotated[list[CodigoSeguradora], Field(max_length=30)] = []
    enviadas: Annotated[list[EnviadaPorFora], Field(max_length=30)] = []
    confirmar: Annotated[list[CodigoSeguradora], Field(max_length=30)] = Field(
        default=[], description="Seguradoras já cadastradas que a equipe confirmou incluir"
    )


class PedidoEquipeCriado(BaseModel):
    id: UUID
    protocolo: str


class CampoLido(BaseModel):
    campo: CampoDivergencia
    valor: str
    trecho: str
    pagina: int


class DocumentoLido(BaseModel):
    """Proposta: nada é gravado no pedido; a equipe confere campo a campo e edita."""

    campos: list[CampoLido]


class ValorFonte(BaseModel):
    fonte: Literal["documento", "ficha", "pedido", "receita"]
    valor: str
    documento_id: UUID | None = None
    documento_tipo: str | None = None
    trecho: str | None = None
    pagina: int | None = None


class Divergencia(BaseModel):
    campo: CampoDivergencia
    valores: list[ValorFonte]
    bloqueia: bool = Field(
        description="Impede o preparo. CNPJ e situação de pedido `equipe` nunca são conferíveis"
    )
    conferida_por: str | None
    conferida_em: datetime | None
