from datetime import date
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from app import cli
from app.robos import avisos, resumo_diario

DIA = date(2026, 12, 22)
NOME = "Corretora Fictícia Resumo"
CNPJ = "11222333000181"


@pytest.fixture(autouse=True)
def mensagens(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    enviadas: list[str] = []

    def enviar(mensagem: str) -> bool:
        enviadas.append(mensagem)
        return True

    monkeypatch.setattr(avisos, "configuracao", lambda: ("token-ficticio", "chat-ficticio"))
    monkeypatch.setattr(avisos, "enviar", enviar)
    return enviadas


@pytest.fixture
def dados(owner_engine: Engine, tenant: UUID, gestor: UUID) -> None:
    with owner_engine.begin() as conn:
        conn.execute(
            text("""
                INSERT INTO metas_usuarios
                    (tenant_id, usuario_id, codigo_comercial, comercial_ativo, editor_metas_ponto)
                VALUES (:t, :u, 'resumo', true, true)
            """),
            {"t": tenant, "u": gestor},
        )
        conn.execute(
            text("""
                INSERT INTO metas_financeiras
                    (tenant_id, usuario_id, seguradora_codigo, competencia, mensal, divisor, week4)
                VALUES (:t, :u, 'bradesco', '2026-12-01', 100000, 22, 100000)
            """),
            {"t": tenant, "u": gestor},
        )
        conn.execute(
            text("""
                INSERT INTO metas_vendas
                    (tenant_id, usuario_id, seguradora_codigo, id_venda, data, valor)
                VALUES (:t, :u, 'bradesco', 'venda-ficticia', :d, 42000)
            """),
            {"t": tenant, "u": gestor, "d": DIA},
        )
        pedido = conn.execute(
            text("""
                INSERT INTO pedidos_cadastro
                    (tenant_id, protocolo, cnpj, razao_social, origem, criado_em)
                VALUES (:t, 'ABCDEF0009', :cnpj, :nome, 'importado', now() - interval '45 days')
                RETURNING id
            """),
            {"t": tenant, "cnpj": CNPJ, "nome": NOME},
        ).scalar_one()
        conn.execute(
            text("""
                INSERT INTO pedido_seguradoras
                    (tenant_id, pedido_id, seguradora, cnpj, status,
                     sondagem_resultado, sondagem_em)
                VALUES (:t, :p, 'bradesco', :cnpj, 'em_analise', 'ja_cadastrado', now())
            """),
            {"t": tenant, "p": pedido, "cnpj": CNPJ},
        )
        conn.execute(
            text("""
                INSERT INTO robo_batimentos (robo, resultado, ultimo_em) VALUES
                    ('excelsior', 'ok', now()), ('canario', 'ok', now() - interval '40 hours'),
                    ('backup', 'ok', now() - interval '8 hours')
            """)
        )


@pytest.mark.usefixtures("dados")
def test_texto_completo(
    app_engine: Engine, owner_engine: Engine, tenant: UUID, tmp_path: Path, mensagens: list[str]
) -> None:
    assert (
        resumo_diario.enviar_resumo(app_engine, owner_engine, tenant, hoje=DIA, estado=tmp_path)
        == 0
    )
    [mensagem] = mensagens
    assert mensagem.splitlines() == [
        "Cadastros: parados há 30 dias ou mais: 1 · aguardando conclusão no Bradesco: 1",
        "Meta do mês: R$ 420,00 realizados · R$ 727,27 esperados até hoje · 42,0% da meta",
        "Robôs: 1 bem · parados: Canário · sem dado: MAPFRE, Suhai, Bradesco (cadastro), "
        "Zurich, MetLife, Youse, Bradesco",
        "Backup: último batimento há 8,0 h",
        avisos.LINK,
    ]


@pytest.mark.usefixtures("dados")
def test_marca_descartada_sai_da_contagem(
    app_engine: Engine,
    owner_engine: Engine,
    tenant: UUID,
    gestor: UUID,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with owner_engine.begin() as conn:
        conn.execute(
            text("""
                INSERT INTO cadastro_marcas_descartadas
                    (tenant_id, par_id, sondagem_em, usuario_id, motivo)
                SELECT tenant_id, id, sondagem_em, :u, 'motivo ficticio' FROM pedido_seguradoras
            """),
            {"u": gestor},
        )
    resumo_diario.enviar_resumo(app_engine, owner_engine, tenant, hoje=DIA, dry_run=True)
    assert "aguardando conclusão no Bradesco: 0" in capsys.readouterr().out


@pytest.mark.usefixtures("dados")
def test_texto_omite_dados_do_cliente(
    app_engine: Engine, owner_engine: Engine, tenant: UUID, capsys: pytest.CaptureFixture[str]
) -> None:
    assert (
        resumo_diario.enviar_resumo(app_engine, owner_engine, tenant, hoje=DIA, dry_run=True) == 0
    )
    texto = capsys.readouterr().out
    assert "aguardando conclusão no Bradesco: 1" in texto
    assert NOME not in texto and CNPJ not in texto


@pytest.mark.usefixtures("gestor")
def test_sem_dado(
    app_engine: Engine, owner_engine: Engine, tenant: UUID, capsys: pytest.CaptureFixture[str]
) -> None:
    assert (
        resumo_diario.enviar_resumo(app_engine, owner_engine, tenant, hoje=DIA, dry_run=True) == 0
    )
    texto = capsys.readouterr().out
    for secao in ("Cadastros", "Meta do mês", "Robôs", "Backup"):
        assert f"{secao}: sem dado" in texto


@pytest.mark.usefixtures("dados")
def test_erro_de_banco_em_uma_secao(
    app_engine: Engine,
    owner_engine: Engine,
    tenant: UUID,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def erro(db: Session) -> str:
        db.execute(text("SELECT 1 / 0"))
        pytest.fail("A divisão por zero deveria falhar")

    monkeypatch.setattr(resumo_diario, "_cadastros", erro)
    assert (
        resumo_diario.enviar_resumo(app_engine, owner_engine, tenant, hoje=DIA, dry_run=True) == 0
    )
    texto = capsys.readouterr().out
    assert "Cadastros: não consegui ler" in texto
    assert "Meta do mês: R$ 420,00 realizados" in texto
    assert "Robôs: 1 bem" in texto
    assert "Backup: último batimento" in texto


@pytest.mark.parametrize("dia", [date(2026, 12, 25), date(2026, 12, 26)])
def test_pula_feriado_e_fim_de_semana(
    dia: date,
    app_engine: Engine,
    owner_engine: Engine,
    tenant: UUID,
    mensagens: list[str],
    tmp_path: Path,
) -> None:
    assert (
        resumo_diario.enviar_resumo(app_engine, owner_engine, tenant, hoje=dia, estado=tmp_path)
        == 0
    )
    assert not mensagens
    assert not list(tmp_path.iterdir())


@pytest.mark.usefixtures("gestor")
@pytest.mark.parametrize("informa_tenant", [True, False])
def test_cli_dry_run(
    informa_tenant: bool,
    tenant: UUID,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    mensagens: list[str],
) -> None:
    monkeypatch.setenv("STATE_DIRECTORY", str(tmp_path))
    alvo = ["--tenant", str(tenant)] if informa_tenant else []
    assert cli.main(["resumo-diario", *alvo, "--dry-run"]) == 0
    assert "Cadastros: sem dado" in capsys.readouterr().out
    assert not mensagens
    assert not list(tmp_path.iterdir())


@pytest.mark.usefixtures("gestor")
def test_nao_repete_envio_no_dia(
    app_engine: Engine, owner_engine: Engine, tenant: UUID, tmp_path: Path, mensagens: list[str]
) -> None:
    for dia in (DIA, DIA, date(2026, 12, 23)):
        assert (
            resumo_diario.enviar_resumo(app_engine, owner_engine, tenant, hoje=dia, estado=tmp_path)
            == 0
        )
    assert len(mensagens) == 2
    with owner_engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM sessoes")).scalar_one() == 0


@pytest.mark.usefixtures("dados")
def test_gestor_sem_carencia_so_vale_com_2fa_dispensado(
    app_engine: Engine, owner_engine: Engine, tenant: UUID, tmp_path: Path, mensagens: list[str]
) -> None:
    def exigir(valor: bool) -> None:
        with owner_engine.begin() as conn:
            conn.execute(text("UPDATE usuarios SET mfa_carencia_ate = NULL"))
            conn.execute(text("UPDATE inquilinos SET mfa_exigido = :v"), {"v": valor})

    exigir(True)
    with pytest.raises(RuntimeError, match="2FA"):
        resumo_diario.enviar_resumo(app_engine, owner_engine, tenant, hoje=DIA, estado=tmp_path)
    assert not mensagens and not list(tmp_path.iterdir())
    exigir(False)
    assert (
        resumo_diario.enviar_resumo(app_engine, owner_engine, tenant, hoje=DIA, estado=tmp_path)
        == 0
    )
    assert "parados há 30 dias ou mais: 1" in mensagens[0]
