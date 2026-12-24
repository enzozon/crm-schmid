"""Varre o código da integração e os testes atrás de host de produção ou rota de escrita."""

import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
ALVOS = [
    BACKEND / "app" / "integracoes",
    BACKEND / "tests",
    BACKEND / "scripts" / "sondar_bradesco.py",
]
# padrões montados em partes para este arquivo não acusar a si mesmo
PRODUCAO = re.compile(r"(?<![\w.-])(s" r"auto|parceiros)\.(bradescoseguros|digiseg)\.com\.br")
ESCRITA = re.compile(
    r"(?<!/auth/2fa)(?<!/justos(?=/cancelamentos\b))(?<!/robo(?=/cancelar\b))/(v2/)?(calc"
    r"ulo|efetiva\w*|cancela\w*|transmit\w*|reserv\w*|impress\w*|"
    r"pagamento\w*|p"
    r"ix|emitir\w*|endossar\w*)\b",
    re.IGNORECASE,
)


def _arquivos() -> list[Path]:
    saida: list[Path] = []
    for alvo in ALVOS:
        saida.extend([alvo] if alvo.is_file() else sorted(alvo.rglob("*.py")))
    return [p for p in saida if p.resolve() != Path(__file__).resolve()]


def test_varredura_alcanca_os_arquivos() -> None:
    nomes = {p.name for p in _arquivos()}
    assert {"config.py", "sondar_bradesco.py", "test_config.py"} <= nomes


def test_nenhum_host_de_producao_nem_rota_de_escrita() -> None:
    achados = []
    for arq in _arquivos():
        for n, linha in enumerate(arq.read_text(encoding="utf-8").splitlines(), 1):
            if PRODUCAO.search(linha) or ESCRITA.search(linha):
                achados.append(f"{arq.relative_to(BACKEND)}:{n}")
    assert not achados, "produção ou escrita referenciada: " + ", ".join(achados)


def test_padroes_detectam_exemplos() -> None:
    assert PRODUCAO.search("https://sauto.bradescoseguros.com.br/V2/")
    assert not PRODUCAO.search("https://sauto.dsv.bradescoseguros.com.br/V2/")
    assert ESCRITA.search("/V2/calculo")
    assert not ESCRITA.search("/auth/2fa/cancelar")
    assert not ESCRITA.search("/justos/cancelamentos")  # leitura do próprio CRM
    assert ESCRITA.search("/justos/cancelar")
    assert not ESCRITA.search("/robo/cancelar")  # cancela a execução no próprio CRM
    assert ESCRITA.search("/robo/cancelamento")
    assert not ESCRITA.search("/service/lista-endossos")
