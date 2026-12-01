import json
import logging
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.integracoes.bradesco.adapters import ConsultasAuto, ConsultasRE

SWAGGERS = Path(__file__).resolve().parents[3] / "docs/specs/008-apis-bradesco/swaggers"
AUTO = "https://sauto.dsv.bradescoseguros.com.br"
RE = "https://parceiros.th.digiseg.com.br"
TOKEN = "token-sintetico"

CASOS = [
    (
        "API-ApolicesARenovar",
        "apolices_a_renovar",
        "/apolicesRenovar",
        "/V2/WSBL-GerenciaCarteiraCsp/service/apolicesRenovar",
        "POST",
    ),
    (
        "API-ParcelasEmAtraso",
        "parcelas_em_atraso",
        "/parcelas",
        "/V2/WSBL-GerenciaCarteiraCsp/service/parcelas",
        "POST",
    ),
    (
        "API-PropostaPendente",
        "propostas_pendentes",
        "/pendentes",
        "/V2/WSBL-GerenciaCarteiraCsp/service/pendentes",
        "POST",
    ),
    (
        "API-ListarApolices-v",
        "historico_apolices",
        "/historicoApolices",
        "/V2/WSBL-CotacaoCSP/service/historicoApolices",
        "POST",
    ),
    (
        "API-ParcelasEmAberto",
        "parcelas_em_aberto",
        "/parcelas-abertas",
        "/V2/WSBL-CotacaoCSP/service/parcelas-abertas",
        "POST",
    ),
    (
        "API-ParcelasPorApolice",
        "parcelas_por_apolice",
        "/listarParcelasApolice",
        "/V2/WSBL-CotacaoCSP/service/listarParcelasApolice",
        "POST",
    ),
    (
        "API-DetalhesDaApolice2",
        "detalhes_da_apolice",
        "/historicoApoliceCompleto",
        "/V2/WSBL-CotacaoCSP/service/historicoApoliceCompleto",
        "POST",
    ),
    (
        "API-ListaEndosso2",
        "lista_endossos",
        "/lista-endossos",
        "/V2/WSBL-GerenciaCarteiraCsp/service/lista-endossos",
        "POST",
    ),
    (
        "API-RecuperaCotacaoCSP-v2",
        "recuperar_calculo",
        "/v2/recuperarCalculo",
        "/V2/WSBL-CotacaoCSP/service/v2/recuperarCalculo",
        "POST",
    ),
    (
        "API-ConsultarSaldoDCE",
        "consultar_saldo_dce",
        "/consultarSaldo",
        "/V2/WSBL-CotacaoCSP/service/consultarSaldo",
        "POST",
    ),
    (
        "API_RE_v2_3_22",
        "certificados",
        "/re/v1/seguro/certificado",
        "/re/v1/seguro/certificado",
        "GET",
    ),
    (
        "API_RE_v2_3_22",
        "parcelas_certificado",
        "/re/v1/seguro/certificado/parcelas",
        "/re/v1/seguro/certificado/parcelas",
        "GET",
    ),
    (
        "API_RE_v2_3_22",
        "detalhes_proposta",
        "/re/v1/seguro/parceiro/{idParceiro}/certificado/idCertificado={idCertificado}/produto/idTipoRisco={idTipoRisco}",
        "/re/v1/seguro/parceiro/1/certificado/idCertificado=2/produto/idTipoRisco=3",
        "GET",
    ),
]


def exemplo(schema: dict[str, Any], componentes: dict[str, Any], refs: tuple[str, ...] = ()) -> Any:
    """Exercita as propriedades do schema sem reutilizar exemplos do fornecedor."""
    if "$ref" in schema:
        nome = schema["$ref"].rsplit("/", 1)[-1]
        if nome in refs:
            return {}
        return exemplo(componentes[nome], componentes, (*refs, nome))
    if "allOf" in schema:
        return {
            chave: valor
            for parte in schema["allOf"]
            for chave, valor in exemplo(parte, componentes, refs).items()
        }
    if schema.get("enum"):
        return schema["enum"][0]
    if "properties" in schema:
        return {
            nome: exemplo(propriedade, componentes, refs)
            for nome, propriedade in schema["properties"].items()
        }
    if schema.get("type") == "array":
        return [exemplo(schema["items"], componentes, refs)]
    return {
        "object": {},
        "string": "sintetico",
        "integer": 1,
        "number": 1.25,
        "boolean": False,
    }.get(schema.get("type", ""), {})


def corpo(operacao: dict[str, Any]) -> dict[str, Any]:
    schema: dict[str, Any] = next(iter(operacao["content"].values())).get("schema", {})
    return schema


@pytest.mark.parametrize(("arquivo", "nome", "path", "rota", "verbo"), CASOS)
def test_consulta(arquivo: str, nome: str, path: str, rota: str, verbo: str) -> None:
    spec = json.loads((SWAGGERS / f"{arquivo}.json").read_text())
    operacao = spec["paths"][path][verbo.lower()]
    componentes = spec["components"]["schemas"]
    resposta = exemplo(corpo(operacao["responses"]["200"]), componentes)
    filtros = (
        exemplo(corpo(operacao["requestBody"]), componentes)
        if verbo == "POST"
        else {
            p["name"]: exemplo(p["schema"], componentes)
            for p in operacao.get("parameters", [])
            if p["in"] == "query"
        }
    )

    def handler(req: httpx.Request) -> httpx.Response:
        assert req.method == verbo
        assert req.url.path == rota
        assert req.headers["Authorization"] == f"Bearer {TOKEN}"
        if verbo == "POST":
            assert json.loads(req.content) == filtros
        else:
            assert dict(req.url.params) == {k: str(v) for k, v in filtros.items()}
        return httpx.Response(200, json=resposta)

    tipo, origem = (ConsultasAuto, AUTO) if verbo == "POST" else (ConsultasRE, RE)
    cliente = tipo(origem, TOKEN, transport=httpx.MockTransport(handler))
    try:
        consultar = getattr(cliente, nome)
        result = consultar("1", "2", "3") if nome == "detalhes_proposta" else consultar(filtros)
        assert result.model_dump(exclude_unset=True) == resposta
    finally:
        cliente.close()


def tabelas_publicadas() -> list[tuple[str, str, Any]]:
    tabelas = {}
    for arquivo in ("Consultas_v2_3_4", "API_RE_v2_3_22"):
        spec = json.loads((SWAGGERS / f"{arquivo}.json").read_text())
        for rota, operacoes in spec["paths"].items():
            if "/seguro/tabelas/" in rota and not rota.endswith("/analise-comercial"):
                nome = rota.rsplit("/", 1)[-1]
                operacao = operacoes["get"]
                payload = exemplo(
                    corpo(operacao["responses"]["200"]), spec["components"]["schemas"]
                )
                tabelas[nome] = rota, payload
    return [(nome, *contrato) for nome, contrato in tabelas.items()]


@pytest.mark.parametrize(("nome", "rota", "payload"), tabelas_publicadas())
def test_consulta_tabela(nome: str, rota: str, payload: Any) -> None:
    codigo = "parceiro-sintetico" if nome == "motivo-cancelamento" else None

    def handler(req: httpx.Request) -> httpx.Response:
        assert req.method == "GET"
        assert req.url.path == rota
        assert req.headers["Authorization"] == f"Bearer {TOKEN}"
        assert req.headers.get("codigoParceiro") == codigo
        return httpx.Response(200, json=payload)

    cliente = ConsultasRE(RE, TOKEN, transport=httpx.MockTransport(handler))
    try:
        assert cliente.tabela(nome, codigo_parceiro=codigo).root == payload
    finally:
        cliente.close()


# hosts de produção montados por partes: só aparecem aqui para provar a recusa
PROD_AUTO = "https://sauto." + "bradescoseguros.com.br"
PROD_RE_BS = "https://parceiros." + "bradescoseguros.com.br"
PROD_RE_DIGISEG = "https://parceiros." + "digiseg.com.br"


@pytest.mark.parametrize(
    ("tipo", "origem"),
    [
        (ConsultasAuto, PROD_AUTO),
        (ConsultasRE, PROD_RE_BS),
        (ConsultasRE, PROD_RE_DIGISEG),
        (ConsultasAuto, f"{AUTO}.exemplo.test"),
        (ConsultasAuto, AUTO.replace("https:", "http:")),
        (ConsultasRE, f"{RE}/rota"),
    ],
)
def test_recusa_origem(tipo: type[ConsultasAuto] | type[ConsultasRE], origem: str) -> None:
    with pytest.raises(ValueError, match="origem HTTPS"):
        tipo(origem, TOKEN)


def test_nao_segue_redirect_para_producao() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        assert req.url.host == "sauto.dsv.bradescoseguros.com.br"
        return httpx.Response(307, headers={"Location": PROD_AUTO})

    cliente = ConsultasAuto(AUTO, TOKEN, transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(httpx.HTTPStatusError):
            cliente.apolices_a_renovar({})
    finally:
        cliente.close()


@pytest.mark.parametrize("codigo", [None, "", " "])
def test_motivo_cancelamento_exige_codigo_parceiro(codigo: str | None) -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        pytest.fail("A consulta sem codigoParceiro deve falhar antes da chamada.")

    cliente = ConsultasRE(RE, TOKEN, transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(ValueError, match="Informe codigoParceiro"):
            cliente.tabela("motivo-cancelamento", codigo_parceiro=codigo)
    finally:
        cliente.close()


@pytest.mark.parametrize("falha_transporte", [False, True])
def test_consulta_re_redige_erros_e_logs(
    caplog: pytest.LogCaptureFixture, falha_transporte: bool
) -> None:
    documento = "00000000000"

    def handler(req: httpx.Request) -> httpx.Response:
        assert req.url.params["cpfCnpjSegurado"] == documento
        logging.getLogger("httpcore.connection").debug("URL: %s", req.url)
        if falha_transporte:
            raise httpx.ConnectError(str(req.url), request=req)
        return httpx.Response(400, text=documento)

    cliente = ConsultasRE(RE, TOKEN, transport=httpx.MockTransport(handler))
    try:
        with caplog.at_level(logging.DEBUG):
            tipo = httpx.RequestError if falha_transporte else httpx.HTTPStatusError
            with pytest.raises(tipo) as erro:
                cliente.certificados({"cpfCnpjSegurado": documento})
        assert erro.value.__context__ is None
        for trecho in (RE, "cpfCnpjSegurado", documento):
            assert trecho not in str(erro.value)
            assert trecho not in caplog.text
        if isinstance(erro.value, httpx.HTTPStatusError):
            assert erro.value.response.status_code == 400
            assert not str(erro.value.request.url)
            assert not erro.value.response.content
    finally:
        cliente.close()


def test_resposta_fora_do_contrato_nao_ecoa_corpo() -> None:
    from app.integracoes.bradesco.adapters import RespostaBradescoInvalida

    marcador = "MARCADOR-FICTICIO-12345"
    nome = tabelas_publicadas()[0][0]
    corpo = f'{{"x": "{marcador}"'.encode()
    cliente = ConsultasRE(
        RE, TOKEN, transport=httpx.MockTransport(lambda r: httpx.Response(200, content=corpo))
    )
    try:
        with pytest.raises(RespostaBradescoInvalida) as erro:
            cliente.tabela(nome, codigo_parceiro="parceiro-sintetico")
    finally:
        cliente.close()
    assert marcador not in str(erro.value)
    assert erro.value.__cause__ is None and erro.value.__suppress_context__
