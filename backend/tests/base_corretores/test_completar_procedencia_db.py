import uuid

import pytest
from sqlalchemy import Engine, text

from app.base_corretores.importador import _hash
from scripts.completar_procedencia_corretores import main
from tests.conftest import criar_inquilino, criar_usuario
from tests.test_corretores_api import CNPJ, CPF


def test_cli_preenche_so_campos_ausentes_do_tenant(
    owner_engine: Engine, tenant: uuid.UUID, capsys: pytest.CaptureFixture[str]
) -> None:
    outro = criar_inquilino(owner_engine, "Outro tenant fictício")
    com_receita, sem_procedencia, fora, importado = [uuid.uuid4() for _ in range(4)]
    responsavel = criar_usuario(owner_engine, tenant, "responsavel@exemplo.test")
    outro_responsavel = criar_usuario(owner_engine, outro, "outro@exemplo.test")
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO corretores (id, tenant_id, responsavel_id, documento, tipo, nome,"
                " origem, razao_social_receita) VALUES (:id, :t, :r, :d, 'pj', 'Corretora Ágil',"
                " 'sistema', 'Razão Social da Receita')"
            ),
            [
                {"id": com_receita, "t": tenant, "r": responsavel, "d": CNPJ},
                {"id": fora, "t": outro, "r": outro_responsavel, "d": CNPJ},
            ],
        )
        conn.execute(
            text(
                "INSERT INTO corretores (id, tenant_id, responsavel_id, documento, tipo, nome,"
                " origem) VALUES (:id, :t, :r, :d, 'pf', 'Corretora Ágil', 'sistema'),"
                " (:p, :outro, :or, :d, 'pf', 'Importado', 'planilha')"
            ),
            {
                "id": sem_procedencia,
                "t": tenant,
                "r": responsavel,
                "d": CPF,
                "p": importado,
                "outro": outro,
                "or": outro_responsavel,
            },  # fmt: skip
        )
        conn.execute(
            text(
                "INSERT INTO corretores (tenant_id, responsavel_id, tipo, nome, origem,"
                " anonimizado_em) VALUES (:t, :r, 'pf', 'Corretor anonimizado', 'sistema', now())"
            ),
            {"t": tenant, "r": responsavel},
        )
        conn.execute(
            text(
                "INSERT INTO procedencia_campos (tenant_id, corretor_id, campo, valor_hash, fonte)"
                " VALUES (:t, :c, 'nome', :h, 'receita')"
            ),
            {"t": tenant, "c": com_receita, "h": _hash("Razão Social da Receita")},
        )

    def ler_procedencia() -> list[tuple[uuid.UUID, str, str, str, object]]:
        with owner_engine.connect() as conn:
            return [
                tuple(row)
                for row in conn.execute(
                    text(
                        "SELECT corretor_id, campo, valor_hash, fonte, gravado_em"
                        " FROM procedencia_campos ORDER BY corretor_id, campo"
                    )
                )
            ]

    anterior = ler_procedencia()
    args = ["--tenant", str(tenant)]
    assert main([*args, "--dry-run"]) == 0
    assert capsys.readouterr().out == "Campos pendentes: 3\n"
    assert ler_procedencia() == anterior
    assert main(args) == 0
    assert capsys.readouterr().out == "Campos inseridos: 3\n"
    primeira_execucao = ler_procedencia()
    assert anterior[0] in primeira_execucao
    assert {row[:4] for row in primeira_execucao if row not in anterior} == {
        (com_receita, "documento", _hash(CNPJ), "manual"),
        (sem_procedencia, "documento", _hash(CPF), "manual"),
        (sem_procedencia, "nome", _hash("Corretora Ágil"), "manual"),
    }
    assert main(args) == 0
    assert capsys.readouterr().out == "Campos inseridos: 0\n"
    assert ler_procedencia() == primeira_execucao

    assert main(["--tenant", str(outro), "--dry-run"]) == 0
    assert capsys.readouterr().out == "Campos pendentes: 2\n"
