"""Clientes de consulta. As rotas são fixas e os redirecionamentos são desativados."""

import re
from collections.abc import Mapping
from typing import TypeVar

import httpx
from pydantic import BaseModel, JsonValue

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

Resposta = TypeVar("Resposta", bound=BaseModel)

_HOSTS_AUTO = frozenset(
    {
        "sauto.dsv.bradescoseguros.com.br",
        "sauto.hml.bradescoseguros.com.br",
    }
)
_HOSTS_RE = frozenset(
    {
        "parceiros.dsv.digiseg.com.br",
        "parceiros.hml.digiseg.com.br",
        "parceiros.tu.digiseg.com.br",
        "parceiros.th.digiseg.com.br",
    }
)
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
    _hosts: frozenset[str]

    def __init__(
        self, base_url: str, token: str, *, transport: httpx.BaseTransport | None = None
    ) -> None:
        url = httpx.URL(base_url)
        if (
            url.scheme != "https"
            or url.host not in self._hosts
            or url.port not in (None, 443)
            or url.userinfo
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
        resposta = self._client.request(metodo, caminho, json=json, params=params, headers=headers)
        resposta.raise_for_status()
        return modelo.model_validate_json(resposta.content)


class ConsultasAuto(_Consultas):
    _hosts = _HOSTS_AUTO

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
    _hosts = _HOSTS_RE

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
