import json

from metlife_bot.cli import main
from metlife_bot.diagnostico import avaliar_runtime, diagnosticar


def test_runtime_incompleto_nao_sinaliza_homologacao():
    report = avaliar_runtime((3, 11), {"pydantic": "2.0"}, False)
    assert report["runtime_pronto"] is False
    assert {"python_incompativel", "dependencias_ausentes", "chromium_ausente"} <= set(
        report["bloqueios"]
    )
    assert report["homologacao_portal"] == "nao_executada"


def test_runtime_pronto_nao_significa_crm_conectado():
    report = avaliar_runtime(
        (3, 12), {"pydantic": "2.0", "playwright": "1.0", "pypdf": "7.0"}, True
    )
    assert report["runtime_pronto"] is True
    assert report["integracao_crm"] == "contrato_sem_transporte"
    assert report["envio_real_habilitado"] is False


def test_diagnostico_nao_abre_navegador(monkeypatch):
    from playwright.sync_api import BrowserType

    def proibido(*args, **kwargs):
        raise AssertionError("diagnostico nao pode abrir navegador")

    monkeypatch.setattr(BrowserType, "launch", proibido)
    report = diagnosticar()
    assert isinstance(report["chromium_instalado"], bool)
    assert "C:\\" not in json.dumps(report)


def test_cli_diagnosticar_sem_snapshot(capsys):
    codigo = main(["diagnosticar"])
    report = json.loads(capsys.readouterr().out)
    assert codigo == (0 if report["runtime_pronto"] else 2)
    assert report["homologacao_portal"] == "nao_executada"
