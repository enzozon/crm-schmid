"""Spec 042, regras 7 e 8: vínculo em todas as referências e comando producao-revincular."""

import json
import uuid
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text

import tests.test_carteira_db as carteira
from app.cadastros.leitura_portais import _revincular_producao
from app.cli import main as cli
from tests.conftest import criar_usuario, novo_cliente
from tests.producao.test_corretoras_db import (
    CNPJ_FILIAL,
    alias,
    publicar_pa,
    publicar_pel,
    vinculo_codigo,
)
from tests.test_producao_api import BASE, entrar
from tests.test_producao_db import Pessoa
from tests.test_producao_db import corretores as corretores
from tests.test_producao_db import equipe as equipe

NOME = "Vixlog Cor Ficticia"
CHAVE = "VIXLOG COR FICTICIA"


def donos(owner_engine: Engine, chave: str = CHAVE) -> dict[uuid.UUID, set[Any]]:
    saida: dict[uuid.UUID, set[Any]] = {}
    with owner_engine.connect() as conn:
        for r in conn.execute(
            text(
                "SELECT importacao_id, corretor_id FROM producao_corretor WHERE chave_origem = :k"
            ),
            {"k": chave},
        ):
            saida.setdefault(r.importacao_id, set()).add(r.corretor_id)
    return saida


def ligar(owner_engine: Engine, importacao: uuid.UUID, corretor: uuid.UUID | None) -> None:
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE producao_corretor SET corretor_id = :c"
                " WHERE importacao_id = :i AND chave_origem = :k"
            ),
            {"c": corretor, "i": importacao, "k": CHAVE},
        )


def test_vinculo_vale_para_todas_as_referencias(
    app_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    corretores: dict[str, uuid.UUID],
) -> None:
    gestor, x = equipe["gestor"], corretores["x"]
    antiga = publicar_pel(app_engine, gestor, "2025-12-30", [(NOME, 1, 10)])
    mapa = publicar_pel(app_engine, gestor, "2026-10-31", [(NOME, 1, 10)], "mapa_pdf")
    repetida = publicar_pel(app_engine, gestor, "2026-11-10", [(NOME, 1, 10), (NOME, 2, 20)])
    atual = publicar_pel(app_engine, gestor, "2026-11-20", [(NOME, 1, 10)])
    with novo_cliente() as cliente:
        entrar(cliente, equipe["administrativo"])
        # o servidor calcula a lista: o que o cliente manda não limita o alcance
        resposta = cliente.put(
            f"{BASE}/vinculos",
            json={"chave_origem": CHAVE, "corretor_id": str(x), "importacoes": [str(atual)]},
        )
        assert resposta.status_code == 200, resposta.text
        assert resposta.json()["linhas_alteradas"] == 6
        de_novo = cliente.put(
            f"{BASE}/vinculos", json={"chave_origem": CHAVE, "corretor_id": str(x)}
        )
        assert de_novo.json()["linhas_alteradas"] == 0
    assert donos(owner_engine) == {antiga: {x}, mapa: {x}, atual: {x}, repetida: {None}}


def test_vinculo_com_linha_de_outro_corretor_exige_gestor_e_total(
    app_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    corretores: dict[str, uuid.UUID],
) -> None:
    gestor, x, y = equipe["gestor"], corretores["x"], corretores["y"]
    antiga = publicar_pel(app_engine, gestor, "2025-12-30", [(NOME, 1, 10)])
    atual = publicar_pel(app_engine, gestor, "2026-11-20", [(NOME, 1, 10)])
    ligar(owner_engine, antiga, y)
    corpo: dict[str, Any] = {"chave_origem": CHAVE, "corretor_id": str(x)}
    with novo_cliente() as cliente:
        entrar(cliente, equipe["administrativo"])
        resposta = cliente.put(f"{BASE}/vinculos", json=corpo)
        assert (resposta.status_code, resposta.json()["linhas_alteradas"]) == (200, 2)
        assert donos(owner_engine) == {antiga: {y}, atual: {x}}
        ligar(owner_engine, atual, None)

        entrar(cliente, gestor)
        recusa = cliente.put(f"{BASE}/vinculos", json=corpo)
        assert recusa.status_code == 409
        assert recusa.json()["detail"] == "confirmar_transferencia:4"
        assert donos(owner_engine) == {antiga: {y}, atual: {None}}
        errado = cliente.put(f"{BASE}/vinculos", json={**corpo, "confirmar_linhas": 2})
        assert errado.status_code == 409
        certo = cliente.put(f"{BASE}/vinculos", json={**corpo, "confirmar_linhas": 4})
        assert (certo.status_code, certo.json()["linhas_alteradas"]) == (200, 4)
    assert donos(owner_engine) == {antiga: {x}, atual: {x}}


def test_vinculo_com_usuario_do_portal_mostra_o_total_das_referencias(
    app_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    corretores: dict[str, uuid.UUID],
) -> None:
    gestor, x = equipe["gestor"], corretores["x"]
    criar_usuario(owner_engine, gestor.tenant, "portal@exemplo.test", "corretor", corretor_id=x)
    for ref in ("2025-12-30", "2026-11-20"):
        publicar_pel(app_engine, gestor, ref, [(NOME, 1, 10)])
    corpo: dict[str, Any] = {"chave_origem": CHAVE, "corretor_id": str(x)}
    with novo_cliente() as cliente:
        entrar(cliente, equipe["administrativo"])
        recusa = cliente.put(f"{BASE}/vinculos", json=corpo)
        assert (recusa.status_code, recusa.json()["detail"]) == (409, "confirmar_transferencia:4")
        assert (
            cliente.put(f"{BASE}/vinculos", json={**corpo, "confirmar_linhas": 4}).status_code
            == 200
        )
    assert {c for ids in donos(owner_engine).values() for c in ids} == {x}


def test_revincular_reaplica_a_regra_e_e_idempotente(
    app_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    corretores: dict[str, uuid.UUID],
    capsys: pytest.CaptureFixture[str],
) -> None:
    gestor, y = equipe["gestor"], corretores["y"]
    antiga = publicar_pel(app_engine, gestor, "2025-12-30", [(NOME, 1, 10)])
    de_outro = publicar_pel(app_engine, gestor, "2026-10-20", [(NOME, 1, 10)])
    repetida = publicar_pel(app_engine, gestor, "2026-11-10", [(NOME, 1, 10), (NOME, 2, 20)])
    ligar(owner_engine, de_outro, y)
    publicar_pel(app_engine, gestor, "2026-11-20", [("Dividida", 1, 10), ("Pessoa Fisica", 1, 2)])
    publicar_pa(
        app_engine,
        gestor,
        [{"nome_corretor": "Filial Ficticia", "documento_corretor": CNPJ_FILIAL}],
        date(2026, 10, 1),
    )
    with owner_engine.begin() as conn:
        pj = carteira.inserir_corretor(
            conn,
            gestor.tenant,
            equipe["comercial"].id,
            "",
            tipo="pj",
            nome="Patria Corretora Ficticia",
            documento=carteira.gerar_cnpj("770000000001"),
        )
        alias(conn, gestor.tenant, pj, NOME, "1")
        alias(conn, gestor.tenant, pj, "Dividida", "2")
        alias(conn, gestor.tenant, y, "Dividida", "3")
        alias(conn, gestor.tenant, corretores["x"], "Pessoa Fisica", "4")
        vinculo_codigo(conn, gestor.tenant, pj, CNPJ_FILIAL)
        auditoria = conn.execute(text("SELECT count(*) FROM auditoria_producao")).scalar_one()
        sessoes = conn.execute(text("SELECT count(*) FROM sessoes")).scalar_one()

    comando = ["producao-revincular", "--tenant", str(gestor.tenant)]
    assert cli([*comando, "--dry-run"]) == 0
    ensaio = json.loads(capsys.readouterr().out)
    assert ensaio["dry_run"] is True
    assert donos(owner_engine)[antiga] == {None}

    assert cli(comando) == 0
    saida = capsys.readouterr().out
    resumo = json.loads(saida)
    assert {**resumo, "dry_run": True} == ensaio
    assert resumo["linhas"] == 4 and resumo["premio_aceito"] == 1
    assert resumo["corretoras_pj"] == ["Patria Corretora Ficticia"]
    assert resumo["corretores_pf"] == 1
    for termo in ("Alfa", "Pessoa", CNPJ_FILIAL):  # nome de pessoa física e documento
        assert termo not in saida
    assert donos(owner_engine) == {antiga: {pj}, de_outro: {y}, repetida: {None}}
    assert list(donos(owner_engine, "DIVIDIDA").values()) == [{None}]
    with owner_engine.connect() as conn:
        for tabela in ("premio_aceito_corretor", "premio_aceito_parcelas"):
            assert conn.execute(text(f"SELECT corretor_id FROM {tabela}")).scalars().all() == [pj]
        depois = conn.execute(text("SELECT count(*) FROM auditoria_producao")).scalar_one()
        assert depois > auditoria
        assert conn.execute(text("SELECT count(*) FROM sessoes")).scalar_one() == sessoes

    assert cli(comando) == 0
    assert json.loads(capsys.readouterr().out)["linhas"] == 0
    with owner_engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM auditoria_producao")).scalar_one() == depois


def test_revincular_arquivo_grava_depara_manual(
    app_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    corretores: dict[str, uuid.UUID],
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    gestor, x, y = equipe["gestor"], corretores["x"], corretores["y"]
    antiga = publicar_pel(app_engine, gestor, "2025-12-30", [(NOME, 1, 10)])
    de_outro = publicar_pel(app_engine, gestor, "2026-10-20", [(NOME, 1, 10)])
    ligar(owner_engine, de_outro, y)
    publicar_pel(app_engine, gestor, "2026-11-20", [("Decidida Na Tela", 1, 10)])
    with owner_engine.begin() as conn:
        # portal ativo: a aprovação do arquivo vale como confirmação
        conn.execute(
            text(
                "INSERT INTO vinculos_producao (tenant_id, chave_origem, corretor_id, criado_por)"
                " VALUES (:t, 'DECIDIDA NA TELA', :y, :u)"
            ),
            {"t": gestor.tenant, "y": y, "u": gestor.id},
        )
    criar_usuario(owner_engine, gestor.tenant, "portal@exemplo.test", "corretor", corretor_id=x)
    arquivo = tmp_path / "ligacoes.tsv"
    comando = [
        "producao-revincular",
        "--tenant",
        str(gestor.tenant),
        "--arquivo",
        str(arquivo),
    ]
    cabecalho = "chave_origem\tnome\tcorretor_id\tnome do cadastro\n"
    invalidos = (
        f"{CHAVE}\t{NOME}\t{x}\tOutro Nome\n",
        f"{CHAVE}\t{NOME}\t{uuid.uuid4()}\tCorretora Ficticia Alfa\n",
        f"minuscula\t{NOME}\t{x}\tCorretora Ficticia Alfa\n",
        f"{CHAVE}\t{NOME}\n",
        f"{CHAVE}\t{NOME}\tnao-e-uuid\tCorretora Ficticia Alfa\n",
    )
    for linha in invalidos:
        arquivo.write_text(cabecalho + linha, encoding="utf-8")
        assert cli(comando) == 1
        saida = capsys.readouterr()
        assert saida.out == "" and saida.err == "Arquivo recusado: linha 2 inválida.\n"
    arquivo.write_text(
        cabecalho
        + f"{CHAVE}\t{NOME}\t{x}\tCORRETORA FICTÍCIA ALFA\n"
        + f"DECIDIDA NA TELA\tDecidida Na Tela\t{x}\tCorretora Ficticia Alfa\n",
        encoding="utf-8",
    )
    assert cli([*comando, "--dry-run"]) == 0
    assert donos(owner_engine)[antiga] == {None}
    capsys.readouterr()
    assert cli(comando) == 0
    resumo = json.loads(capsys.readouterr().out)
    assert resumo["deparas"] == 1 and resumo["deparas_em_conflito"] == 1
    assert resumo["linhas_de_outro_corretor"] == 2
    assert donos(owner_engine) == {antiga: {x}, de_outro: {y}}
    with owner_engine.connect() as conn:
        assert {
            r.chave_origem: (r.corretor_id, r.automatico_pa)
            for r in conn.execute(text("SELECT * FROM vinculos_producao"))
        } == {CHAVE: (x, False), "DECIDIDA NA TELA": (y, False)}
        auditoria = conn.execute(text("SELECT count(*) FROM auditoria_producao")).scalar_one()
    assert cli(comando) == 0
    assert json.loads(capsys.readouterr().out)["deparas"] == 0
    with owner_engine.connect() as conn:
        assert (
            conn.execute(text("SELECT count(*) FROM auditoria_producao")).scalar_one() == auditoria
        )


def test_leitura_dos_portais_liga_a_producao_pendente(
    app_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    corretores: dict[str, uuid.UUID],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Spec 043, regra 13: quem a leitura criou ou a revisão ligou recebe a produção pendente."""
    gestor, y = equipe["gestor"], corretores["y"]
    importacao = publicar_pel(app_engine, gestor, "2026-11-20", [(NOME, 1, 10)])
    with owner_engine.begin() as conn:
        alias(conn, gestor.tenant, y, NOME, "1")
        sessoes = conn.execute(text("SELECT count(*) FROM sessoes")).scalar_one()
    assert donos(owner_engine) == {importacao: {None}}

    _revincular_producao(owner_engine, gestor.tenant)
    assert donos(owner_engine) == {importacao: {y}}
    assert capsys.readouterr().out == "revinculo: linhas 2 premio_aceito 0\n"
    with owner_engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM sessoes")).scalar_one() == sessoes
