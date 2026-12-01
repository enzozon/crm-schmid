"""Clientes de consulta. As rotas são fixas e os redirecionamentos são desativados."""

import logging
import re
from collections.abc import Mapping
from typing import TypeVar

import httpx
from pydantic import BaseModel, JsonValue, ValidationError

from .hosts import destino_permitido
from .modelos import (
    ApolicesARenovarResposta,
    CertificadosResposta,
    ConsultarSaldoDceResposta,
    DetalhesDaApoliceResposta,
    DetalhesPropostaResposta,
    HistoricoApolicesResposta,
    ListaEndossosResposta,
    ParcelasCertificadoResposta,
    ParcelasEmAbertoResposta,
    ParcelasEmAtrasoResposta,
    ParcelasPorApoliceResposta,
    PropostasPendentesResposta,
    RecuperarCalculoResposta,
    RespostaTabela,
)

for _nome_logger in ("httpx", "httpcore"):
    _logger = logging.getLogger(_nome_logger)
    _logger.setLevel(max(logging.WARNING, _logger.getEffectiveLevel()))

Resposta = TypeVar("Resposta", bound=BaseModel)

_TABELAS_RE = frozenset(
    {
        "classe-empresarial",
        "contatos",
        "dados-classificacao-produtos",
        "dados-classificacao-risco-produtos",
        "dados-cobranca",
        "dados-pagamento-cobranca",
        "dados-pessoais",
        "dados-pet",
        "dados-socio",
        "documentos",
        "imovel",
        "mensagens",
        "motivo-cancelamento",
        "objeto-segurado",
        "objetos-risco",
        "profissao",
        "renda",
        "status-parcela",
        "status-parcela-cancelamento",
    }
)


class _Consultas:
    _servico: str

    def __init__(
        self, base_url: str, token: str, *, transport: httpx.BaseTransport | None = None
    ) -> None:
        url = httpx.URL(base_url)
        if (
            not destino_permitido(base_url, self._servico)
            or not destino_permitido(str(url), self._servico)
            or url.path != "/"
            or url.query
            or url.fragment
        ):
            raise ValueError("Informe a origem HTTPS de desenvolvimento ou homologação.")
        self._client = httpx.Client(
            base_url=url,
            headers={"Authorization": f"Bearer {token}"},
            transport=transport,
            trust_env=False,
            follow_redirects=False,
        )

    def close(self) -> None:
        self._client.close()

    def _consultar(
        self,
        metodo: str,
        caminho: str,
        modelo: type[Resposta],
        *,
        json: JsonValue = None,
        params: Mapping[str, str | int] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> Resposta:
        try:
            resposta = self._client.request(
                metodo, caminho, json=json, params=params, headers=headers
            )
        except httpx.RequestError:
            resposta = None
        if resposta is None:
            raise httpx.RequestError("Falha de transporte na consulta Bradesco.")
        if not resposta.is_success:
            requisicao_redigida = httpx.Request(metodo, "")
            raise httpx.HTTPStatusError(
                f"Consulta Bradesco retornou HTTP {resposta.status_code}.",
                request=requisicao_redigida,
                response=httpx.Response(resposta.status_code, request=requisicao_redigida),
            )
        try:
            return modelo.model_validate_json(resposta.content)
        except ValidationError:
            # o Pydantic ecoa o corpo (pode ter dado pessoal): erro sem conteúdo nem causa
            raise RespostaBradescoInvalida(
                f"Resposta Bradesco fora do contrato ({modelo.__name__})."
            ) from None


class RespostaBradescoInvalida(ValueError):
    """Resposta fora do contrato; a mensagem nunca leva o corpo."""


class ConsultasAuto(_Consultas):
    _servico = "auto"

    def apolices_a_renovar(self, filtros: Mapping[str, JsonValue]) -> ApolicesARenovarResposta:
        return self._consultar(
            "POST",
            "/V2/WSBL-GerenciaCarteiraCsp/service/apolicesRenovar",
            ApolicesARenovarResposta,
            json=dict(filtros),
        )

    def parcelas_em_atraso(self, filtros: Mapping[str, JsonValue]) -> ParcelasEmAtrasoResposta:
        return self._consultar(
            "POST",
            "/V2/WSBL-GerenciaCarteiraCsp/service/parcelas",
            ParcelasEmAtrasoResposta,
            json=dict(filtros),
        )

    def propostas_pendentes(self, filtros: Mapping[str, JsonValue]) -> PropostasPendentesResposta:
        return self._consultar(
            "POST",
            "/V2/WSBL-GerenciaCarteiraCsp/service/pendentes",
            PropostasPendentesResposta,
            json=dict(filtros),
        )

    def historico_apolices(self, filtros: Mapping[str, JsonValue]) -> HistoricoApolicesResposta:
        return self._consultar(
            "POST",
            "/V2/WSBL-CotacaoCSP/service/historicoApolices",
            HistoricoApolicesResposta,
            json=dict(filtros),
        )

    def parcelas_em_aberto(self, filtros: Mapping[str, JsonValue]) -> ParcelasEmAbertoResposta:
        return self._consultar(
            "POST",
            "/V2/WSBL-CotacaoCSP/service/parcelas-abertas",
            ParcelasEmAbertoResposta,
            json=dict(filtros),
        )

    def parcelas_por_apolice(self, filtros: Mapping[str, JsonValue]) -> ParcelasPorApoliceResposta:
        return self._consultar(
            "POST",
            "/V2/WSBL-CotacaoCSP/service/listarParcelasApolice",
            ParcelasPorApoliceResposta,
            json=dict(filtros),
        )

    def detalhes_da_apolice(self, filtros: Mapping[str, JsonValue]) -> DetalhesDaApoliceResposta:
        return self._consultar(
            "POST",
            "/V2/WSBL-CotacaoCSP/service/historicoApoliceCompleto",
            DetalhesDaApoliceResposta,
            json=dict(filtros),
        )

    def lista_endossos(self, filtros: Mapping[str, JsonValue]) -> ListaEndossosResposta:
        return self._consultar(
            "POST",
            "/V2/WSBL-GerenciaCarteiraCsp/service/lista-endossos",
            ListaEndossosResposta,
            json=dict(filtros),
        )

    def recuperar_calculo(self, filtros: Mapping[str, JsonValue]) -> RecuperarCalculoResposta:
        return self._consultar(
            "POST",
            "/V2/WSBL-CotacaoCSP/service/v2/recuperarCalculo",
            RecuperarCalculoResposta,
            json=dict(filtros),
        )

    def consultar_saldo_dce(self, filtros: Mapping[str, JsonValue]) -> ConsultarSaldoDceResposta:
        return self._consultar(
            "POST",
            "/V2/WSBL-CotacaoCSP/service/consultarSaldo",
            ConsultarSaldoDceResposta,
            json=dict(filtros),
        )


class ConsultasRE(_Consultas):
    _servico = "re"

    def certificados(self, filtros: Mapping[str, str | int]) -> CertificadosResposta:
        return self._consultar(
            "GET", "/re/v1/seguro/certificado", CertificadosResposta, params=filtros
        )

    def parcelas_certificado(self, filtros: Mapping[str, str | int]) -> ParcelasCertificadoResposta:
        return self._consultar(
            "GET", "/re/v1/seguro/certificado/parcelas", ParcelasCertificadoResposta, params=filtros
        )

    def detalhes_proposta(
        self, parceiro: str, certificado: str, tipo_risco: str
    ) -> DetalhesPropostaResposta:
        if any(
            not re.fullmatch(r"[A-Za-z0-9_-]+", valor)
            for valor in (parceiro, certificado, tipo_risco)
        ):
            raise ValueError("Identificador RE inválido.")
        caminho = (
            f"/re/v1/seguro/parceiro/{parceiro}/certificado/"
            f"idCertificado={certificado}/produto/idTipoRisco={tipo_risco}"
        )
        return self._consultar("GET", caminho, DetalhesPropostaResposta)

    def tabela(self, nome: str, *, codigo_parceiro: str | None = None) -> RespostaTabela:
        if nome not in _TABELAS_RE:
            raise ValueError("Tabela RE fora do escopo de consulta.")
        if nome == "motivo-cancelamento" and not (codigo_parceiro or "").strip():
            raise ValueError("Informe codigoParceiro para motivo-cancelamento.")
        headers = {"codigoParceiro": codigo_parceiro} if codigo_parceiro is not None else None
        return self._consultar(
            "GET", f"/re/v1/seguro/tabelas/{nome}", RespostaTabela, headers=headers
        )
