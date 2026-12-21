from collections import Counter

import pytest
from psycopg.errors import InsufficientPrivilege
from sqlalchemy import Engine, text
from sqlalchemy.exc import ProgrammingError


def test_municipios_es_contagens(app_engine: Engine) -> None:
    with app_engine.connect() as c:
        rows = c.execute(text("SELECT * FROM municipios_es")).all()
    assert len(rows) == 78
    assert Counter(r.microrregiao for r in rows) == {
        "Caparaó": 12,
        "Centro-Oeste": 10,
        "Nordeste": 9,
        "Litoral Sul": 8,
        "Sudoeste Serrana": 7,
        "Central Sul": 7,
        "Noroeste": 7,
        "Metropolitana": 7,
        "Rio Doce": 6,
        "Central Serrana": 5,
    }
    assert Counter(r.intermediaria for r in rows) == {
        "Cachoeiro de Itapemirim": 24,
        "Vitória": 21,
        "Colatina": 18,
        "São Mateus": 15,
    }
    assert all(-21.4 < r.lat < -17.8 and -41.9 < r.lng < -39.6 for r in rows)
    assert {"Nova Venécia", "Mantenópolis"} <= {
        r.nome for r in rows if r.microrregiao == "Noroeste"
    }


def test_municipios_es_somente_leitura_para_app(app_engine: Engine) -> None:
    with app_engine.connect() as c, pytest.raises(ProgrammingError) as e:
        c.execute(text("INSERT INTO municipios_es DEFAULT VALUES"))
    assert isinstance(e.value.orig, InsufficientPrivilege)


@pytest.mark.parametrize(
    ("nome", "esperado"),
    [(n, "vitoria") for n in ["Vitória - ES", "Vitória/ES", "VITORIA", " vitória ", "Vitoria-ES"]]
    + [
        ("Cachoeiro de Itapemirim", "cachoeiro de itapemirim"),
        ("São Domingos do Norte", "sao domingos do norte"),
        ("São   Domingos do Norte com nome longo", "sao domingos do norte com nome longo"),
    ],
)
def test_normalizar_cidade(nome: str, esperado: str) -> None:
    from app.producao.regioes.municipios import normalizar_cidade

    assert normalizar_cidade(nome) == esperado


def test_todo_municipio_casa_consigo(app_engine: Engine) -> None:
    from sqlalchemy.orm import Session

    from app.producao.regioes.municipios import carregar_municipios, normalizar_cidade

    with Session(app_engine) as db:
        municipios = carregar_municipios(db)
    assert len(municipios) == 78
    assert all(normalizar_cidade(m.nome) == k for k, m in municipios.items())
