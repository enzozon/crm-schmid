"""A engine do app recusa papel privilegiado e não expõe parâmetros SQL em erros."""

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app.db import make_app_engine


def test_engine_do_app_recusa_dono_do_schema(migration_url: str) -> None:
    engine = make_app_engine(migration_url)
    try:
        with pytest.raises(RuntimeError, match="privilegiado"), engine.connect():
            pass
    finally:
        engine.dispose()


def test_engine_do_app_aceita_crm_app(app_engine: Engine) -> None:
    with app_engine.connect() as conn:
        assert conn.execute(text("SELECT current_user")).scalar_one() == "crm_app"


def test_erro_sql_nao_expoe_parametros(app_engine: Engine) -> None:
    segredo = "123.456.789-00"
    with pytest.raises(DBAPIError) as exc, app_engine.connect() as conn:
        conn.execute(text("SELECT * FROM tabela_inexistente WHERE x = :v"), {"v": segredo})
    assert segredo not in str(exc.value)
