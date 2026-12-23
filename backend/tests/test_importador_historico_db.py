# ruff: noqa: F811  (fixture de integração importada de test_cadastro_db)
import json
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app.cadastros.importador_planilha import Linha
from app.cli import main
from app.ia.extracao import _PROXIMO
from tests.conftest import criar_inquilino
from tests.test_cadastro_db import Cad, chamar, criar, dados
from tests.test_cadastro_db import cad as fixture_cad  # noqa: F401
from tests.test_carteira_db import Pessoa, contexto
from tests.test_importador_historico import FORMS, MAPA

TABELAS = (
    "cadastro_importacoes",
    "cadastro_importacao_itens",
    "pedido_documentos_legados",
    "pedidos_cadastro",
    "pedido_seguradoras",
)


def _args(tenant: UUID, relatorio: Path, forms: Path = FORMS) -> list[str]:
    return [
        "cadastros",
        "importar-historico",
        "--tenant",
        str(tenant),
        "--forms",
        str(forms),
        "--mapa",
        str(MAPA),
        "--relatorio",
        str(relatorio),
    ]


def test_simulacao_carga_duplicada_reexecucao_e_relatorio(
    fixture_cad: Cad,
    owner_engine: Engine,
    publico_engine: Engine,
    app_engine: Engine,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    protocolo = criar(publico_engine, dados(seguradoras=("excelsior",)))
    with owner_engine.begin() as conn:
        portal = (
            conn.execute(
                text("SELECT * FROM pedidos_cadastro WHERE protocolo = :p"), {"p": protocolo}
            )
            .mappings()
            .one()
        )
        bancarios = conn.execute(text("SELECT * FROM pedido_dados_bancarios")).mappings().one()
    relatorio = tmp_path / "conferencia.json"
    args = _args(fixture_cad.tenant, relatorio)
    assert main([*args, "--dry-run"]) == 0
    simulado = json.loads(capsys.readouterr().out)
    assert simulado["importacao_id"] is None
    with owner_engine.begin() as conn:
        assert conn.scalar(text("SELECT count(*) FROM pedidos_cadastro")) == 1
        assert conn.scalar(text("SELECT count(*) FROM cadastro_importacoes")) == 0
        assert conn.scalar(text("SELECT count(*) FROM cadastro_importacao_itens")) == 0
    assert main(args) == 0
    captura = capsys.readouterr()
    gravado = json.loads(captura.out)
    for campo, esperado in {
        "lidos_forms": 2,
        "pedidos_criados": 1,
        "pedidos_duplicados": 1,
        "pares_criados": 1,
        "pares_ignorados_par_ativo": 1,
        "rejeitados": 2,
    }.items():
        assert gravado[campo] == simulado[campo] == esperado
    for dado in ("contato@exemplo.test", "Rua Fictícia", "Bradesco", "Consentimento", "12345678"):
        assert dado not in captura.out + captura.err
    rel = json.loads(relatorio.read_text())
    assert rel["conferencia"][0]["seguradoras_citadas"] == ["bradesco", "excelsior"]
    assert rel["conferencia"][0]["retorno_hevelyn"] == "Bradesco e Excelsior em conferência."
    assert {i["motivo"] for i in rel["itens"] if i["situacao"] == "rejeitado"} == {
        "cnpj_invalido",
        "seguradora_desconhecida",
    }
    with owner_engine.begin() as conn:
        assert (
            conn.execute(
                text("SELECT * FROM pedidos_cadastro WHERE protocolo = :p"), {"p": protocolo}
            )
            .mappings()
            .one()
            == portal
        )
        assert conn.execute(text("SELECT * FROM pedido_dados_bancarios")).mappings().one() == (
            bancarios
        )
        pedido = conn.execute(
            text("""
            SELECT id, duplicado_de FROM pedidos_cadastro WHERE origem = 'importado'
        """)
        ).one()
        assert pedido.id == UUID(rel["conferencia"][0]["pedido_id"])
        assert pedido.duplicado_de == portal["id"]
        dados_pedido = {"p": pedido.id}
        assert conn.execute(
            text("""
            SELECT seguradora, status FROM pedido_seguradoras WHERE pedido_id = :p
        """),
            dados_pedido,
        ).one() == ("bradesco", "solicitado")
        assert conn.execute(
            text("""
            SELECT termo_versao, seguradoras_ciencia, aceito_em, texto_sha256
            FROM pedido_aceites WHERE pedido_id = :p
        """),
            dados_pedido,
        ).one() == (
            "forms-legado",
            [],
            datetime(2026, 12, 8, 13, tzinfo=UTC),
            sha256("Consentimento fictício".encode()).digest(),
        )
        assert conn.execute(
            text("""
            SELECT tipo, situacao, url FROM pedido_documentos_legados WHERE pedido_id = :p
        """),
            dados_pedido,
        ).one() == (
            "comprovante_bancario",
            "a_conferir",
            "https://drive.google.com/open?id=ficticio",
        )
        assert conn.execute(
            text("""
            SELECT origem, observacao FROM pedido_historico WHERE pedido_id = :p
        """),
            dados_pedido,
        ).one() == ("importacao", rel["conferencia"][0]["retorno_hevelyn"])
        conn.execute(
            text("UPDATE pedidos_cadastro SET email = 'revisto@exemplo.test' WHERE id = :p"),
            dados_pedido,
        )
    assert main(args) == 0
    repetido = json.loads(capsys.readouterr().out)
    assert repetido["pedidos_criados"] == repetido["pares_criados"] == 0
    assert repetido["ignorados_idempotente"] == 2
    with owner_engine.begin() as conn:
        assert (
            conn.scalar(text("SELECT email FROM pedidos_cadastro WHERE id = :p"), dados_pedido)
            == "revisto@exemplo.test"
        )

        par = conn.scalar(
            text("SELECT id FROM pedido_seguradoras WHERE pedido_id = :p"), dados_pedido
        )
    chamar(
        app_engine,
        fixture_cad.gestor,
        "SELECT cadastro_mudar_status(:par, 'concluido', 'Conferência fictícia')",
        par=par,
    )
    with owner_engine.begin() as conn:
        assert (
            conn.scalar(
                text("""
            SELECT corretor_id FROM pedidos_cadastro WHERE id = :p
        """),
                dados_pedido,
            )
            is not None
        )


def test_rls_do_lote_e_documento(
    owner_engine: Engine,
    app_engine: Engine,
    publico_engine: Engine,
    tenant: UUID,
    tmp_path: Path,
) -> None:
    assert main(_args(tenant, tmp_path / "conferencia.xlsx")) == 0
    tenant_b = criar_inquilino(owner_engine, "Outra assessoria fictícia")
    for i, (papel, alvo, gestao, pedidos) in enumerate(
        [
            ("gestor", tenant, True, True),
            ("administrativo", tenant, True, True),
            ("comercial", tenant, False, True),
            ("gestor", tenant_b, False, False),
        ]
    ):
        pessoa = Pessoa(owner_engine, alvo, f"pessoa-{i}@exemplo.test", papel)
        with app_engine.begin() as conn:
            contexto(conn, alvo, pessoa.token)
            for tabela in TABELAS[:3]:
                assert bool(conn.scalar(text(f"SELECT count(*) FROM {tabela}"))) == gestao
            assert bool(conn.scalar(text("SELECT count(id) FROM pedidos_cadastro"))) == pedidos
            assert bool(conn.scalar(text("SELECT count(*) FROM pedido_seguradoras"))) == pedidos
    for tabela in TABELAS[:3]:
        with pytest.raises(DBAPIError), publico_engine.begin() as conn:
            conn.execute(text(f"SELECT * FROM {tabela}"))
    with pytest.raises(DBAPIError), app_engine.begin() as conn:
        conn.execute(text("DELETE FROM cadastro_importacoes"))


def test_ia_bloqueia_importado_sem_aceite_ate_ciencia_em_completar(
    fixture_cad: Cad,
    owner_engine: Engine,
    publico_engine: Engine,
    tmp_path: Path,
) -> None:
    assert main(_args(fixture_cad.tenant, tmp_path / "conferencia.json")) == 0
    token = sha256(b"token-ficticio").digest()
    with owner_engine.begin() as conn:
        pedido = conn.scalar(
            text("""
            UPDATE pedidos_cadastro SET token_hash = :token,
                token_expira_em = now() + interval '1 day' WHERE origem = 'importado'
            RETURNING id
        """),
            {"token": token},
        )
        conn.execute(
            text("""
            INSERT INTO pedido_documentos (
                tenant_id, pedido_id, tipo, storage_chave, mime, tamanho, sha256, situacao
            ) VALUES (:t, :p, 'contrato_social', 'ficticio', 'application/pdf', 1, :token, 'ok')
        """),
            {"t": fixture_cad.tenant, "p": pedido, "token": token},
        )
        # o aceite do Forms legado já libera a IA (0032); sem ele, só a Ciência do completar
        assert (
            conn.execute(text(_PROXIMO), {"pedidos": None}).mappings().one()["pedido_id"] == pedido
        )
        conn.execute(text("DELETE FROM pedido_aceites WHERE pedido_id = :p"), {"p": pedido})
        assert conn.execute(text(_PROXIMO), {"pedidos": None}).first() is None
    d = dados(seguradoras=("bradesco",))
    with publico_engine.begin() as conn:
        conn.execute(
            text("SELECT publico_completar_pedido(:token, CAST(:d AS jsonb))"),
            {"token": token, "d": json.dumps(d)},
        )
    with owner_engine.begin() as conn:
        assert (
            conn.execute(text(_PROXIMO), {"pedidos": None}).mappings().one()["pedido_id"] == pedido
        )


def test_delta_em_ordem_cronologica_e_falha_de_banco_atomica(
    owner_engine: Engine,
    tenant: UUID,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from app.cadastros.importador import Lote

    forms = tmp_path / "forms.csv"
    cabecalho, linha, _ = FORMS.read_text().splitlines()
    cedo = linha.replace("10:00:00", "08:00:00").replace(
        '"Excelsior, Bradesco, Nome sem catálogo"', "Excelsior"
    )
    tarde = linha.replace('"Excelsior, Bradesco, Nome sem catálogo"', "Bradesco")
    forms.write_text("\n".join((cabecalho, tarde, cedo)) + "\n")
    args = _args(tenant, tmp_path / "conferencia.json", forms)
    par_original = Lote.par

    def falhar_no_segundo(lote: Lote, linha: Linha, pedido: UUID, codigo: str) -> UUID:
        if codigo == "bradesco":
            lote.conn.execute(text("SELECT 1 / 0"))
        return par_original(lote, linha, pedido, codigo)

    with monkeypatch.context() as patch:
        patch.setattr(Lote, "par", falhar_no_segundo)
        assert main(args) == 4
    assert capsys.readouterr().err == "falha_banco\n"
    assert not (tmp_path / "conferencia.json").exists()
    with owner_engine.begin() as conn:
        for tabela in TABELAS:
            assert conn.scalar(text(f"SELECT count(*) FROM {tabela}")) == 0

    assert main(args) == 0
    with owner_engine.begin() as conn:
        pedidos = conn.execute(
            text("""
            SELECT id, duplicado_de FROM pedidos_cadastro ORDER BY criado_em
        """)
        ).all()
        assert len(pedidos) == 2
        assert pedidos[0].duplicado_de is None
        assert pedidos[1].duplicado_de == pedidos[0].id
        assert conn.execute(
            text("""
            SELECT seguradora FROM pedido_seguradoras ORDER BY criado_em
        """)
        ).scalars().all() == ["excelsior", "bradesco"]

    # Reordenar o arquivo preserva os pedidos existentes.
    forms.write_text("\n".join((cabecalho, cedo, tarde)) + "\n")
    capsys.readouterr()
    assert main(args) == 0
    resumo = json.loads(capsys.readouterr().out)
    assert resumo["pedidos_criados"] == 0
    assert resumo["ignorados_idempotente"] == 2

    novo = tarde.replace("10:00:00", "12:00:00")
    forms.write_text("\n".join((cabecalho, novo, cedo, tarde)) + "\n")
    assert main(args) == 0
    resumo = json.loads(capsys.readouterr().out)
    assert resumo["pedidos_criados"] == resumo["pedidos_duplicados"] == 1
    assert resumo["pares_criados"] == 0
    assert resumo["pares_ignorados_par_ativo"] == 1


@pytest.mark.parametrize("para", ["em_analise", "documentacao_incompleta"])
def test_importado_sai_de_solicitado_apos_0028(
    fixture_cad: Cad,
    owner_engine: Engine,
    app_engine: Engine,
    tmp_path: Path,
    para: str,
) -> None:
    assert main(_args(fixture_cad.tenant, tmp_path / "conferencia.json")) == 0
    with owner_engine.begin() as conn:
        par = conn.scalar(
            text("""
            SELECT s.id FROM pedido_seguradoras s
            JOIN pedidos_cadastro p ON p.id = s.pedido_id
            WHERE p.origem = 'importado' AND s.status = 'solicitado'
        """)
        )
    chamar(
        app_engine,
        fixture_cad.gestor,
        "SELECT cadastro_mudar_status(:par, CAST(:para AS status_pedido_seguradora), 'Fictício')",
        par=par,
        para=para,
    )
    with owner_engine.begin() as conn:
        assert (
            conn.scalar(text("SELECT status FROM pedido_seguradoras WHERE id = :p"), {"p": par})
            == para
        )


def test_importacao_vincula_corretor_por_cnpj_nao_anonimizado_do_tenant(
    fixture_cad: Cad,
    owner_engine: Engine,
    tmp_path: Path,
) -> None:
    _, linha, _ = FORMS.read_text().splitlines()
    cnpj_forms = "12345678000195"
    assert "12.345.678/0001-95" in linha
    tenant_b = criar_inquilino(owner_engine, "Outro tenant vinculacao")
    with owner_engine.begin() as conn:
        corretor_t1 = conn.execute(
            text("""
                INSERT INTO corretores (tenant_id, tipo, documento, nome, responsavel_id)
                VALUES (:t, 'pj', :doc, 'Corretora Fictícia T1', :r)
                RETURNING id
            """),
            {"t": fixture_cad.tenant, "doc": cnpj_forms, "r": fixture_cad.com.id},
        ).scalar_one()
        com_t2 = conn.execute(
            text("""
                INSERT INTO usuarios (tenant_id, email, nome, papel, senha_hash, ativo)
                VALUES (:t, 'com2-vinc@exemplo.test', 'Comercial 2', 'comercial', '!sem', true)
                RETURNING id
            """),
            {"t": tenant_b},
        ).scalar_one()
        conn.execute(
            text("""
                INSERT INTO corretores (
                    tenant_id, tipo, documento, nome, responsavel_id, anonimizado_em
                ) VALUES (:t, 'pj', :doc, 'Corretora Anonimizada T2', :r, now())
            """),
            {"t": tenant_b, "doc": cnpj_forms, "r": com_t2},
        )

    assert main(_args(fixture_cad.tenant, tmp_path / "rel1.json")) == 0
    assert main(_args(tenant_b, tmp_path / "rel2.json")) == 0
    with owner_engine.connect() as conn:
        assert (
            conn.scalar(
                text("SELECT corretor_id FROM pedidos_cadastro WHERE tenant_id = :t"),
                {"t": fixture_cad.tenant},
            )
            == corretor_t1
        )
        assert (
            conn.scalar(
                text("SELECT corretor_id FROM pedidos_cadastro WHERE tenant_id = :t"),
                {"t": tenant_b},
            )
            is None
        )
