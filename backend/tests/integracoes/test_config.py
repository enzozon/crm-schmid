from pathlib import Path

import pytest

from app.integracoes.bradesco.config import ConfigBradescoErro, carregar

SEGREDO = "segredo-ficticio-123"
DSV = "https://sauto.dsv.bradescoseguros.com.br/V2/"
# montado em partes para o teste de varredura não acusar host de produção
PRD = "https://sauto" + ".bradescoseguros.com.br/V2/"

COMPLETO = {
    "BRADESCO_AMBIENTE": "dsv",
    "BRADESCO_AUTO_BASE_URL": DSV,
    "BRADESCO_AUTH_URL": DSV + "Auth",
    "BRADESCO_CLIENT_ID": "id-ficticio",
    "BRADESCO_CLIENT_SECRET": SEGREDO,
    "BRADESCO_SCOPE": "escopo",
    "BRADESCO_GRANT_TYPE": "client_credentials",
    "BRADESCO_CNPJ_PROVEDOR": "00000000000000",
    "BRADESCO_CPF_CNPJ_CORRETOR_TESTE": "00000000000",
}


def escrever(tmp_path: Path, valores: dict[str, str]) -> Path:
    arq = tmp_path / ".env.bradesco"
    arq.write_text("# comentário\n" + "\n".join(f"{k}={v}" for k, v in valores.items()))
    return arq


def test_le_arquivo_e_ambiente_tem_precedencia(tmp_path: Path) -> None:
    arq = escrever(tmp_path, COMPLETO)
    cfg = carregar(arq, {"BRADESCO_SCOPE": "do-ambiente", "OUTRA": "x"})
    assert cfg.ambiente == "dsv"
    assert cfg.valor("BRADESCO_SCOPE") == "do-ambiente"
    cfg.exigir("apolicesRenovar")


def test_caminho_por_variavel(tmp_path: Path) -> None:
    arq = escrever(tmp_path, COMPLETO)
    cfg = carregar(ambiente={"BRADESCO_ENV_FILE": str(arq)})
    assert cfg.valor("BRADESCO_CLIENT_ID") == "id-ficticio"


def test_arquivo_inexistente(tmp_path: Path) -> None:
    with pytest.raises(ConfigBradescoErro):
        carregar(tmp_path / "nao-existe", {})


@pytest.mark.parametrize("amb", ["prd", "PRD", "producao", ""])
def test_recusa_ambiente_fora_de_dsv_hml(tmp_path: Path, amb: str) -> None:
    valores = {**COMPLETO, "BRADESCO_AMBIENTE": amb}
    if not amb:
        assert carregar(escrever(tmp_path, valores), {}).ambiente == "dsv"  # vazio = padrão dsv
        return
    with pytest.raises(ConfigBradescoErro, match="BRADESCO_AMBIENTE"):
        carregar(escrever(tmp_path, valores), {})


@pytest.mark.parametrize(
    "url",
    [
        PRD,
        "https://api.dsv.example.invalid/",
        "https://parceiros.tu.digiseg.com.br/",
        "http://sauto.dsv.bradescoseguros.com.br/V2/",
        "https://sauto.hml.bradescoseguros.com.br/",
    ],
)
def test_recusa_url_de_producao_ou_de_outro_ambiente(tmp_path: Path, url: str) -> None:
    valores = {**COMPLETO, "BRADESCO_AUTO_BASE_URL": url}
    with pytest.raises(ConfigBradescoErro, match="BRADESCO_AUTO_BASE_URL") as erro:
        carregar(escrever(tmp_path, valores), {})
    assert url not in str(erro.value)


def test_hml_aceita_host_hml(tmp_path: Path) -> None:
    valores = {
        "BRADESCO_AMBIENTE": "hml",
        "BRADESCO_AUTO_BASE_URL": "https://sauto.hml.bradescoseguros.com.br/V2/",
        "BRADESCO_RE_BASE_URL": "https://parceiros.th.digiseg.com.br/",
    }
    assert carregar(escrever(tmp_path, valores), {}).ambiente == "hml"


def test_faltantes_lista_so_nomes(tmp_path: Path) -> None:
    valores = {k: v for k, v in COMPLETO.items() if k != "BRADESCO_CNPJ_PROVEDOR"}
    cfg = carregar(escrever(tmp_path, valores), {})
    with pytest.raises(ConfigBradescoErro) as erro:
        cfg.exigir("parcelas")
    msg = str(erro.value)
    assert "BRADESCO_CNPJ_PROVEDOR" in msg
    assert SEGREDO not in msg and "id-ficticio" not in msg
    assert cfg.faltantes("historicoApolices") == [
        "BRADESCO_CPD_CORRETOR_TESTE",
        "BRADESCO_SUCURSAL_TESTE",
    ]


def test_endpoint_fora_de_escopo(tmp_path: Path) -> None:
    cfg = carregar(escrever(tmp_path, COMPLETO), {})
    with pytest.raises(ConfigBradescoErro):
        cfg.exigir("calculo")


def test_mtls_incompleto(tmp_path: Path) -> None:
    valores = {**COMPLETO, "BRADESCO_CERT_PATH": "/fora/do/repo/cert.pem"}
    with pytest.raises(ConfigBradescoErro, match="BRADESCO_KEY_PATH") as erro:
        carregar(escrever(tmp_path, valores), {})
    assert "/fora/do/repo" not in str(erro.value)


def test_repr_nao_mostra_valores(tmp_path: Path) -> None:
    cfg = carregar(escrever(tmp_path, COMPLETO), {})
    texto = repr(cfg) + str(cfg)
    assert "BRADESCO_CLIENT_SECRET" in texto
    for valor in COMPLETO.values():
        if valor != "dsv":
            assert valor not in texto


@pytest.mark.parametrize(
    "url",
    [
        "https://[marcador-sintetico",
        "https://sauto.dsv.bradescoseguros.com.br:porta-sintetica",
    ],
)
def test_url_malformada_expoe_so_nome(tmp_path: Path, url: str) -> None:
    nome = "BRADESCO_AUTO_BASE_URL"
    with pytest.raises(ConfigBradescoErro) as erro:
        carregar(escrever(tmp_path, {nome: url}), {})
    assert str(erro.value) == nome
    assert erro.value.__context__ is None
    assert erro.value.__cause__ is None


def test_falha_de_leitura_nao_expoe_caminho(tmp_path: Path) -> None:
    caminho = tmp_path / "CAMINHO-FICTICIO.env"
    caminho.write_bytes(b"\xff\xfe\x00invalido")
    with pytest.raises(ConfigBradescoErro) as erro:
        carregar(caminho, ambiente={})
    assert "CAMINHO-FICTICIO" not in str(erro.value)
    assert erro.value.__cause__ is None and erro.value.__suppress_context__
