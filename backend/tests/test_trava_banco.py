import pytest

from tests.conftest import _validar_bancos_de_teste


@pytest.mark.parametrize(
    "var",
    [
        "DATABASE_URL",
        "MIGRATION_DATABASE_URL",
        "AUTH_DATABASE_URL",
        "PUBLICO_DATABASE_URL",
        "ROBO_DATABASE_URL",
        "TEST_ADMIN_DATABASE_URL",
    ],
)
@pytest.mark.parametrize(
    "url",
    [
        "postgresql://teste@localhost/crm_producao",
        "postgresql+psycopg://teste@localhost/crm_producao_aux",
        "postgresql://teste@localhost/crm_restaurado_2026",
        "postgresql://teste@localhost/%63rm_restaurada",
        "postgresql://teste@localhost/teste?dbname=crm_producao",
        "postgresql://teste@localhost/crm_producao?dbname=teste",
        "host=localhost dbname='crm_restaurado' password=senha-ficticia",
    ],
)
def test_recusa_banco_bloqueado(var: str, url: str) -> None:
    with pytest.raises(pytest.UsageError, match=var) as exc:
        _validar_bancos_de_teste({var: url})
    assert url not in str(exc.value)
    assert "senha-ficticia" not in str(exc.value)


def test_recusa_banco_implicitamente_configurado() -> None:
    with pytest.raises(pytest.UsageError, match="DATABASE_URL"):
        _validar_bancos_de_teste(
            {"DATABASE_URL": "postgresql://teste@localhost", "PGDATABASE": "crm_producao"}
        )


def test_recusa_banco_de_admin_implicito() -> None:
    with pytest.raises(pytest.UsageError, match="TEST_ADMIN_DATABASE_URL"):
        _validar_bancos_de_teste({"TEST_ADMIN_DATABASE_URL": "", "PGDATABASE": "crm_restaurado"})


def test_recusa_servico_sem_banco_explicito() -> None:
    with pytest.raises(pytest.UsageError, match="informe o banco de teste explicitamente"):
        _validar_bancos_de_teste({"TEST_ADMIN_DATABASE_URL": "service=teste"})


def test_aceita_urls_de_teste() -> None:
    _validar_bancos_de_teste({})
    _validar_bancos_de_teste(
        {
            "DATABASE_URL": "postgresql://teste:crm_producao@localhost/crm_teste",
            "TEST_ADMIN_DATABASE_URL": "dbname=postgres",
        }
    )
