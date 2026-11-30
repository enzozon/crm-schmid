"""Modelos dos envelopes de sucesso publicados no portal.

Objetos internos preservam os campos do fornecedor em JSON. A extração de
campos do CRM depende da confirmação do contrato em homologação.
"""

from pydantic import BaseModel, ConfigDict, JsonValue, RootModel


class RespostaBradesco(BaseModel):
    model_config = ConfigDict(extra="allow", strict=True, hide_input_in_errors=True)


class RespostaTabela(RootModel[JsonValue]):
    """O portal declara JSON sem schema para a maioria das tabelas RE."""


class ApolicesARenovarResposta(RespostaBradesco):
    cpfCnpjCorretor: int | None = None
    apolices: list[dict[str, JsonValue]] | None = None
    mensagemErro: list[dict[str, JsonValue]] | None = None


class ParcelasEmAtrasoResposta(RespostaBradesco):
    parcelas: list[dict[str, JsonValue]] | None = None
    qtdeParcelas: int | None = None
    situacaoSistemas: dict[str, JsonValue] | None = None
    mensagemErro: list[dict[str, JsonValue]] | None = None


class PropostasPendentesResposta(RespostaBradesco):
    propostas: list[dict[str, JsonValue]] | None = None
    mensagemErro: dict[str, JsonValue] | None = None


class HistoricoApolicesResposta(RespostaBradesco):
    qtdApolices: dict[str, JsonValue] | None = None
    historicoApolices: list[dict[str, JsonValue]] | None = None
    mensagemErro: list[dict[str, JsonValue]] | None = None


class ParcelasEmAbertoResposta(RespostaBradesco):
    segurado: dict[str, JsonValue] | None = None
    corretor: dict[str, JsonValue] | None = None
    apolice: dict[str, JsonValue] | None = None
    boletoParcelasAbertas: list[dict[str, JsonValue]] | None = None


class ParcelasPorApoliceResposta(RespostaBradesco):
    segurado: dict[str, JsonValue] | None = None
    corretor: dict[str, JsonValue] | None = None
    apolice: dict[str, JsonValue] | None = None
    boletoParcelas: list[dict[str, JsonValue]] | None = None
    mensagemErro: list[dict[str, JsonValue]] | None = None


class DetalhesDaApoliceResposta(RespostaBradesco):
    apoliceAuto: dict[str, JsonValue] | None = None
    mensagemErro: list[dict[str, JsonValue]] | None = None


class ListaEndossosResposta(RespostaBradesco):
    codSucursal: int | None = None
    numero: int | None = None
    item: int | None = None
    endosso: list[dict[str, JsonValue]] | None = None


class RecuperarCalculoResposta(RespostaBradesco):
    RecuperarCotacaoRetornoVo: dict[str, JsonValue] | None = None


class ConsultarSaldoDceResposta(RespostaBradesco):
    Saldo: dict[str, JsonValue] | None = None


class CertificadosResposta(RespostaBradesco):
    requestStatus: dict[str, JsonValue]
    documentos: list[dict[str, JsonValue]]


class ParcelasCertificadoResposta(RespostaBradesco):
    requestStatus: dict[str, JsonValue]
    parcelas: list[dict[str, JsonValue]]


class DetalhesPropostaResposta(RespostaBradesco):
    requestStatus: JsonValue
    certificado: JsonValue
