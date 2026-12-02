import pytest


@pytest.fixture(autouse=True)
def sem_susep_ao_vivo(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nenhum teste fala com a SUSEP de verdade; quem precisa injeta o seu `buscar`."""

    def proibido(*_: object, **__: object) -> None:
        raise AssertionError("busca SUSEP ao vivo em teste")

    monkeypatch.setattr("app.base_corretores.resolver_nome.buscar_susep_nome", proibido)
    monkeypatch.setattr("app.cli.buscar_susep_nome", proibido)
