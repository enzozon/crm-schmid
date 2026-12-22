# ruff: noqa: F811, E402
"""Coleta automática da Justos gravada no CRM (spec 046, entrega 2): portal falso, só dados
fictícios, PostgreSQL com RLS."""

import os
import subprocess
from collections.abc import Callable
from contextlib import nullcontext
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import Engine, text

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from app.cadastros import leitura_portais as lt
from app.cadastros import listas
from app.cadastros.listas import FalhaLista
from app.justos import coleta
from app.justos.coletor import FUSO, Extrato, apurar, extrato, meses_ate
from tests.conftest import criar_sessao
from tests.test_carteira_db import contexto
from tests.test_justos_coletor import bruto
from tests.test_justos_coletor import linha as linha_portal
from tests.test_justos_db import (
    ABERTA,
    FECHADA,
    importar,
    linha,
    montar,
    oficializar,
    publicada,
    sql,
)
from tests.test_metas_c1 import Time, time_a, time_b, vincular  # noqa: F401

APOLICE = "uuid-ficticio-1"


def extratos(
    premio: str = "100.00", *, mes: date = ABERTA, provisorios: tuple[date, ...] = (ABERTA,)
) -> list[Extrato]:
    """Uma anual em 10 parcelas emitida no dia 1 de `mes`; o resto do histórico vazio."""
    hoje = datetime.now(FUSO).date()
    return [
        extrato(
            m,
            bruto(
                f"{m:%Y-%m}",
                [linha_portal(APOLICE, premio, str(mes), (1, 10), "7.77")] if m == mes else [],
                provisorio=m in provisorios,
            ),
        )
        for m in meses_ate(hoje)
    ]


@pytest.fixture
def portal(monkeypatch: pytest.MonkeyPatch) -> Callable[[Any], None]:
    """Troca a leitura da aba: devolve os extratos ou levanta a falha."""
    avisos: list[tuple[str, str]] = []

    def responder(resposta: Any) -> None:
        def ler(*_: Any, **__: Any) -> Any:
            if isinstance(resposta, Exception):
                raise resposta
            return resposta

        monkeypatch.setattr(listas, "ler_na_aba", ler)

    def avisar(_e: Any, _t: Any, _r: str, motivo: str, codigo: str) -> bool:
        avisos.append((motivo, codigo))
        return True

    monkeypatch.setattr(coleta, "avisar", avisar)
    responder.avisos = avisos  # type: ignore[attr-defined]
    return responder


def configurar(time: Time, titular: str = "lia", ligada: bool = True, quem: str = "editor") -> Any:
    corpo = {"titular_id": str(time.ids[titular]), "ligada": ligada}
    return time.cliente(quem).put("/justos/coleta", json=corpo)


def outro_dia(engine: Engine) -> None:
    sql(
        engine,
        "UPDATE justos_coleta_config SET ultima_coleta_em=ultima_coleta_em-interval '2 days',"
        " ultima_tentativa_em=ultima_tentativa_em-interval '2 days'",
    )


def posicoes(engine: Engine, tenant: UUID) -> list[Any]:
    return sql(
        engine,
        "SELECT * FROM justos_renda_importacoes WHERE tenant_id=:t ORDER BY importado_em",
        t=tenant,
    )


def test_so_o_editor_configura_e_audita(time_a: Time, time_b: Time, owner_engine: Engine) -> None:
    editor = time_a.cliente("editor")
    vazia = editor.get("/justos/coleta").json()
    assert vazia["ligada"] is False and vazia["titular_id"] is None
    for quem in ("lia", "davi", "gestor"):
        assert time_a.cliente(quem).get("/justos/coleta").status_code == 403
        assert configurar(time_a, quem=quem).status_code == 403
    assert configurar(time_a, "gestor").status_code == 422  # não é comercial ativo
    alheio = {"titular_id": str(time_b.ids["lia"]), "ligada": True}
    assert editor.put("/justos/coleta", json=alheio).status_code == 422
    sql(owner_engine, "DELETE FROM auditoria_metas")
    r = configurar(time_a)
    assert r.status_code == 200 and r.json()["ligada"] is True
    assert configurar(time_a).status_code == 200  # repetir não audita
    assert configurar(time_a, ligada=False).status_code == 200
    auditoria = sql(owner_engine, "SELECT antes,depois FROM auditoria_metas ORDER BY id")
    dado = {"titular": str(time_a.ids["lia"])}
    assert [tuple(a) for a in auditoria] == [
        (None, {"justos_coleta": dado | {"ligada": True}}),
        ({"justos_coleta": dado | {"ligada": True}}, {"justos_coleta": dado | {"ligada": False}}),
    ]
    assert sql(owner_engine, "SELECT 1 FROM justos_coleta_config WHERE publicar_automatico") == []


def test_desliga_com_titular_inativo_mas_nao_liga(time_a: Time) -> None:
    configurar(time_a)
    assert vincular(time_a.emails["lia"], "--comercial", "off") == 0
    assert configurar(time_a, ligada=False).status_code == 200
    assert configurar(time_a).status_code == 422


def test_rls_da_configuracao(
    time_a: Time, time_b: Time, app_engine: Engine, owner_engine: Engine
) -> None:
    configurar(time_a)
    assert time_b.cliente("editor").get("/justos/coleta").json()["titular_id"] is None
    for time, quem, esperado in ((time_a, "editor", 1), (time_a, "lia", 0), (time_b, "editor", 0)):
        token = criar_sessao(owner_engine, time.tenant, time.ids[quem])
        with app_engine.begin() as conn:
            contexto(conn, time.tenant, token)
            assert conn.scalar(text("SELECT count(*) FROM justos_coleta_config")) == esperado
    grants = sql(
        owner_engine,
        """SELECT p FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE','TRUNCATE']) p
        WHERE has_table_privilege('crm_app','justos_coleta_config',p)""",
    )
    assert [g.p for g in grants] == ["SELECT"]
    for tabela, coluna in (
        ("justos_coleta_config", "ligada"),
        ("justos_renda_importacoes", "origem"),
    ):
        escrita = "SELECT 1 WHERE has_column_privilege('crm_app',:t,:c,'INSERT,UPDATE')"
        assert sql(owner_engine, escrita, t=tabela, c=coluna) == []


def test_coleta_grava_sem_publicar_e_so_no_tenant(
    time_a: Time, time_b: Time, owner_engine: Engine, portal: Any, capsys: Any
) -> None:
    # B tem posição vigente mais nova que a coleta: não pode interferir nem ser tocada
    futura = montar({ABERTA: 700}, idade=-4)
    antes_b = importar(time_b.cliente("editor"), time_b, futura).json()["id"]
    configurar(time_a)
    portal(extratos())
    assert coleta.rodar(owner_engine, time_a.tenant) is True
    [p] = posicoes(owner_engine, time_a.tenant)
    assert (p.origem, p.usuario_id, p.importado_por) == (
        "portal", time_a.ids["lia"], time_a.ids["editor"],
    )  # fmt: skip
    [b] = posicoes(owner_engine, time_b.tenant)
    assert str(b.id) == antes_b and b.ativa is True and b.origem == "arquivo"
    assert sql(owner_engine, "SELECT 1 FROM justos_renda_competencias") == []
    editor = time_a.cliente("editor")
    assert linha(editor, time_a)["realizado"] == 0
    estado = editor.get("/justos/coleta").json()
    assert estado["ultima_coleta_em"] and estado["falha"] is None
    assert set(estado["pendencias"].values()) == {0}
    # nada da apólice sai para o banco ou para o registro
    guardado = str(sql(owner_engine, "SELECT to_jsonb(i) FROM justos_renda_importacoes i"))
    saida = capsys.readouterr()
    for texto in (guardado, saida.out, saida.err):
        assert APOLICE not in texto
    assert "1000" not in saida.out and "100.00" not in saida.out
    # a publicação manual funciona e o titular não vê a comissão
    r = editor.post(f"/justos/renda/{p.id}/publicar")
    assert r.status_code == 200 and r.json()["origem"] == "portal"
    assert linha(editor, time_a)["realizado"] == 100000
    lia = time_a.cliente("lia").get("/justos/renda").json()
    assert lia["comissao_visivel"] is False
    meses = [*lia["vigente"]["pacote"]["months"], *(o["mes"] for o in lia["oficial"])]
    assert all(m["commission_panel_cents"] is None for m in meses)
    assert linha(time_b.cliente("editor"), time_b)["realizado"] == 0


def test_coleta_repetida_nao_cria_versao(time_a: Time, owner_engine: Engine, portal: Any) -> None:
    configurar(time_a)
    portal(extratos())
    assert coleta.rodar(owner_engine, time_a.tenant)
    portal(RuntimeError("não deveria ler de novo hoje"))
    assert coleta.rodar(owner_engine, time_a.tenant)  # já lida hoje
    portal(extratos())
    outro_dia(owner_engine)
    assert coleta.rodar(owner_engine, time_a.tenant)
    assert len(posicoes(owner_engine, time_a.tenant)) == 1
    recente = "SELECT 1 FROM justos_coleta_config WHERE ultima_coleta_em>now()-interval '1 hour'"
    assert sql(owner_engine, recente)
    portal(extratos("200.00"))
    outro_dia(owner_engine)
    assert coleta.rodar(owner_engine, time_a.tenant)
    assert [p.ativa for p in posicoes(owner_engine, time_a.tenant)] == [False, True]


def test_divergencia_nao_grava_e_avisa(time_a: Time, owner_engine: Engine, portal: Any) -> None:
    configurar(time_a)
    ruins = extratos()
    ultimo = ruins[-1]
    ruins[-1] = Extrato(
        ultimo.mes, ultimo.linhas, ultimo.total, ultimo.premio + 5, ultimo.comissao, True
    )
    portal(ruins)
    assert coleta.rodar(owner_engine, time_a.tenant) is False
    assert posicoes(owner_engine, time_a.tenant) == []
    estado = time_a.cliente("editor").get("/justos/coleta").json()
    esperado = f"A soma dos prêmios não bate com o resumo do portal em {ABERTA:%Y-%m}."
    assert estado["falha"] == esperado and estado["ultima_coleta_em"] is None
    assert portal.avisos == [("justos_falha", esperado)]


def test_falha_desconhecida_nao_vaza_a_mensagem(
    time_a: Time, owner_engine: Engine, portal: Any, capsys: Any
) -> None:
    configurar(time_a)
    portal(ValueError(f"{APOLICE} Segurado Fictício"))
    assert coleta.rodar(owner_engine, time_a.tenant) is False
    estado = time_a.cliente("editor").get("/justos/coleta").text
    for texto in (capsys.readouterr().out, estado, str(portal.avisos)):
        assert APOLICE not in texto and "Segurado" not in texto


def test_tentativas_do_dia(time_a: Time, owner_engine: Engine, portal: Any) -> None:
    configurar(time_a)
    portal(FalhaLista("erro_portal"))
    for esperado in (False, False, True):  # a terceira é pulada
        assert coleta.rodar(owner_engine, time_a.tenant) is esperado
    assert len(portal.avisos) == 2
    outro_dia(owner_engine)
    portal(FalhaLista("login_captcha"))
    assert coleta.rodar(owner_engine, time_a.tenant) is False
    assert portal.avisos[-1][0] == "justos_login"
    portal(extratos())
    assert coleta.rodar(owner_engine, time_a.tenant) is True  # captcha: só amanhã
    assert posicoes(owner_engine, time_a.tenant) == []


def test_mes_fechado_intocado(time_a: Time, owner_engine: Engine, portal: Any) -> None:
    editor = time_a.cliente("editor")
    ident = publicada(editor, time_a, montar({FECHADA: 50000, ABERTA: 10000}))
    oficializar(owner_engine, time_a, ident, FECHADA)
    fechado = linha(editor, time_a, mes=FECHADA)
    assert fechado["realizado"] == 50000
    configurar(time_a)
    portal(extratos("999.00", mes=FECHADA))
    assert coleta.rodar(owner_engine, time_a.tenant)
    nova = posicoes(owner_engine, time_a.tenant)[-1]
    assert nova.origem == "portal" and nova.ativa
    assert editor.post(f"/justos/renda/{nova.id}/publicar").status_code == 200
    assert linha(editor, time_a, mes=FECHADA) == fechado
    assert linha(editor, time_a)["realizado"] == 0


def test_arquivo_recusado_com_a_coleta_ligada(time_a: Time, time_b: Time) -> None:
    editor = time_a.cliente("editor")
    p = montar({ABERTA: 10000})
    assert importar(editor, time_a, p).status_code == 200
    configurar(time_a)
    for pacote in (p, montar({ABERTA: 20000}, idade=30)):  # nem o repetido passa
        r = importar(editor, time_a, pacote)
        assert r.status_code == 409 and "coleta automática" in r.json()["detail"]
    assert importar(time_b.cliente("editor"), time_b, p).status_code == 200
    configurar(time_a, ligada=False)
    assert importar(editor, time_a, montar({ABERTA: 20000}, idade=30)).status_code == 200


def test_troca_de_titular(time_a: Time, owner_engine: Engine, portal: Any) -> None:
    configurar(time_a)
    portal(extratos())
    assert coleta.rodar(owner_engine, time_a.tenant)
    configurar(time_a, "davi")
    assert time_a.cliente("editor").get("/justos/coleta").json()["ultima_coleta_em"] is None
    assert coleta.rodar(owner_engine, time_a.tenant)
    ativas = {p.usuario_id: p.ativa for p in posicoes(owner_engine, time_a.tenant)}
    assert ativas == {time_a.ids["lia"]: False, time_a.ids["davi"]: True}
    assert vincular(time_a.emails["davi"], "--comercial", "off") == 0
    outro_dia(owner_engine)
    assert coleta.rodar(owner_engine, time_a.tenant) is False
    assert "não está mais ativo" in portal.avisos[-1][1]


def test_desligar_durante_a_leitura_nao_grava(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    configurar(time_a)

    def ler(*_: Any, **__: Any) -> list[Extrato]:
        assert configurar(time_a, ligada=False).status_code == 200
        return extratos()

    monkeypatch.setattr(listas, "ler_na_aba", ler)
    assert coleta.rodar(owner_engine, time_a.tenant) is False
    assert posicoes(owner_engine, time_a.tenant) == []


def test_alerta_de_mes_provisorio_antigo(time_a: Time, owner_engine: Engine, portal: Any) -> None:
    hoje = datetime.now(FUSO).date()
    passado = (ABERTA - timedelta(days=1)).replace(day=1)
    assert coleta.pendencias(
        apurar(extratos(provisorios=(passado, ABERTA)), hoje), hoje
    ).provisorios_antigos == 0  # fmt: skip
    configurar(time_a)
    portal(extratos(provisorios=(FECHADA, passado, ABERTA)))
    assert coleta.rodar(owner_engine, time_a.tenant) is True  # só avisa
    assert portal.avisos == [("justos_provisorio", "Meses: 1")]
    [p] = posicoes(owner_engine, time_a.tenant)
    assert set(p.payload["blockers"].values()) == {0}


def rodar_comando(
    monkeypatch: pytest.MonkeyPatch, time: Time, *segs: str, dry: bool = False
) -> int:
    from app.robos import batimento

    monkeypatch.setattr(listas, "trava_chrome", nullcontext)
    monkeypatch.setattr(batimento, "bater", lambda *_, **__: None)
    monkeypatch.setattr(lt, "Consultas", lambda _http: None)
    return lt.leitura_portais_cli(
        os.environ["MIGRATION_DATABASE_URL"], str(time.tenant), list(segs) or None, dry
    )


def test_comando_roda_a_coleta_so_com_a_chave_ligada(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(lt.CHAVE, raising=False)
    portal(extratos())
    assert rodar_comando(monkeypatch, time_a) == 0  # sem configuração
    configurar(time_a, ligada=False)
    assert rodar_comando(monkeypatch, time_a) == 0
    assert posicoes(owner_engine, time_a.tenant) == []
    configurar(time_a)
    assert rodar_comando(monkeypatch, time_a) == 0
    assert len(posicoes(owner_engine, time_a.tenant)) == 1


def test_falha_da_coleta_nao_derruba_as_outras(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from collections import Counter

    monkeypatch.setenv(lt.CHAVE, "ezze")
    monkeypatch.setattr(lt, "ler_uma", lambda *_: ("concluida", None, 1, Counter()))
    configurar(time_a)
    portal(RuntimeError("x"))
    assert rodar_comando(monkeypatch, time_a, "ezze", dry=True) == 0
    assert portal.avisos == []  # ensaio não coleta
    assert rodar_comando(monkeypatch, time_a) == 1
    [leitura] = sql(owner_engine, "SELECT seguradora,situacao FROM leituras_portal")
    assert tuple(leitura) == ("ezze", "concluida")
    assert [m for m, _ in portal.avisos] == ["justos_falha"]


def test_migracao_desce_e_sobe(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def alembic(*args: str) -> subprocess.CompletedProcess[str]:
        raiz = Path(__file__).resolve().parents[1]
        return subprocess.run(["alembic", *args], cwd=raiz, capture_output=True, text=True)

    importar(time_a.cliente("editor"), time_a, montar({ABERTA: 10000}))
    configurar(time_a)
    monkeypatch.delenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", raising=False)
    recusa = alembic("downgrade", "0083")
    assert recusa.returncode != 0 and "0084 recusado" in recusa.stderr
    configurar(time_a, ligada=False)
    try:
        assert alembic("downgrade", "0083").returncode == 0
    finally:
        assert alembic("upgrade", "head").returncode == 0
    [p] = posicoes(owner_engine, time_a.tenant)
    assert p.origem == "arquivo"  # backfill
