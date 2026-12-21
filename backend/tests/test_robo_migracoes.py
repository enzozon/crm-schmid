"""Migrações do robô (0029/0030) sobre a 0028: preservam o que 0026-0028 definiram.

Descer até 0028 devolve exatamente as funções e a auditoria vigentes antes do robô.
"""

from typing import Any

import pytest
from sqlalchemy import Engine, text

from tests.test_cadastro_db import _alembic
from tests.test_producao_db import Pessoa
from tests.test_producao_db import equipe as equipe

# funções que 0026-0028 alteraram (comprovante, importador, dashboard)
FUNCOES = (
    "cadastro_mudar_status(uuid, status_pedido_seguradora, text, text, text)",
    "cadastro_expurgar_documentos(integer)",
    "cadastro_documento_tipos(uuid, uuid)",
    "cadastro_dashboard_ia(date, date, numeric)",
)
ACAO = (
    "SELECT pg_get_constraintdef(oid) FROM pg_constraint"
    " WHERE conname = 'auditoria_cadastro_acao_check'"
)


def _estado(owner_engine: Engine) -> tuple[dict[str, str], str]:
    with owner_engine.connect() as conn:
        funcoes = {
            f: conn.execute(
                text("SELECT pg_get_functiondef(to_regprocedure(:f))"), {"f": f}
            ).scalar_one()
            for f in FUNCOES
        }
        return funcoes, conn.execute(text(ACAO)).scalar_one()


def test_downgrade_ate_0028_devolve_funcoes_e_auditoria(
    owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    funcoes_head, acao_head = _estado(owner_engine)
    assert all(funcoes_head.values())
    assert "importar_historico" in acao_head
    assert "disparar_robo" in acao_head and "confirmar_envio" in acao_head
    monkeypatch.setenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", "1")
    try:
        # 0046 (envio manual, #232) muda cadastro_mudar_status de propósito: compara com a 0045
        desce = _alembic("downgrade", "0045")
        assert desce.returncode == 0, desce.stderr
        funcoes_0045, _ = _estado(owner_engine)
        desce = _alembic("downgrade", "0028")
        assert desce.returncode == 0, desce.stderr
        funcoes_0028, acao_0028 = _estado(owner_engine)
        assert funcoes_0028 == funcoes_0045
        assert "importar_historico" in acao_0028
        assert "disparar_robo" not in acao_0028 and "confirmar_envio" not in acao_0028
    finally:
        sobe = _alembic("upgrade", "head")
        assert sobe.returncode == 0, sobe.stderr
    assert _estado(owner_engine) == (funcoes_head, acao_head)


LER_PRINTS = "SELECT pg_get_functiondef(to_regprocedure('cadastro_ler_prints(uuid)'))"


def _corpo_ler_prints(owner_engine: Engine) -> str:
    with owner_engine.connect() as conn:
        return str(conn.execute(text(LER_PRINTS)).scalar_one())


def test_0051_prints_da_revisao_manual_sobe_e_desce(owner_engine: Engine) -> None:
    def tem_tempos() -> bool:
        with owner_engine.connect() as conn:
            return bool(
                conn.execute(
                    text(
                        "SELECT count(*) FROM information_schema.columns"
                        " WHERE table_name = 'robo_execucoes' AND column_name = 'tempos'"
                    )
                ).scalar_one()
            )

    head = _corpo_ler_prints(owner_engine)
    assert "revisao_manual" in head and "24 hours" in head and tem_tempos()
    try:
        assert _alembic("downgrade", "0050").returncode == 0
        desceu = _corpo_ler_prints(owner_engine)
        assert "revisao_manual" not in desceu and not tem_tempos()
        # a 0050 recriada do zero define a mesma função que a descida da 0051 devolve
        assert _alembic("downgrade", "0049").returncode == 0
        assert _alembic("upgrade", "0050").returncode == 0
        assert _corpo_ler_prints(owner_engine) == desceu
    finally:
        sobe = _alembic("upgrade", "head")
        assert sobe.returncode == 0, sobe.stderr
    assert _corpo_ler_prints(owner_engine) == head and tem_tempos()


def test_0065_prints_de_parada_sobe_e_desce(owner_engine: Engine) -> None:
    papeis = "(public.app_current_papel() IN ('gestor', 'administrativo', 'comercial')) IS NOT TRUE"
    so_gestor = "public.app_current_papel() IS DISTINCT FROM 'gestor'"
    head = _corpo_ler_prints(owner_engine)
    assert papeis in head  # 0066 (#370)
    situacoes = "e.situacao IN ('revisao_manual', 'bloqueado', 'erro', 'ja_cadastrado')"
    assert situacoes in head
    assert "24 hours" in head
    try:
        desce = _alembic("downgrade", "0064")
        assert desce.returncode == 0, desce.stderr
        anterior = _corpo_ler_prints(owner_engine)
        assert anterior == head.replace(papeis, so_gestor).replace(
            situacoes, "e.situacao = 'revisao_manual'"
        )
    finally:
        sobe = _alembic("upgrade", "head")
        assert sobe.returncode == 0, sobe.stderr
    assert _corpo_ler_prints(owner_engine) == head


def test_0066_recusa_descer_com_registro_e_corta_prints(
    owner_engine: Engine, equipe: dict[str, Pessoa], monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = equipe["gestor"].tenant
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO auditoria_cadastro (tenant_id, usuario_id, acao, print_de, print_n)"
                " VALUES (:t, :u, 'ver_print_rodada', gen_random_uuid(), 7)"
            ),
            {"t": tenant, "u": equipe["gestor"].id},
        )
        conn.execute(
            text(
                "SELECT robo_registrar_rodada(gen_random_uuid(), :t, 'suhai', now(), 'ok', 'x',"
                " NULL, '{}', ARRAY['1.png','2.png','3.png','4.png','5.png','6.png','20.png'])"
            ),
            {"t": tenant},
        )
    monkeypatch.delenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", raising=False)
    desce = _alembic("downgrade", "0065")
    assert desce.returncode != 0 and "0066 recusado" in desce.stdout + desce.stderr
    monkeypatch.setenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", "1")
    try:
        desce = _alembic("downgrade", "0065")
        assert desce.returncode == 0, desce.stderr
        with owner_engine.connect() as conn:
            prints = conn.execute(text("SELECT prints FROM robo_rodadas")).scalar_one()
            assert prints == [f"{n}.png" for n in range(1, 6)]
            assert "ver_print" not in conn.execute(text(ACAO)).scalar_one()
    finally:
        sobe = _alembic("upgrade", "head")
        assert sobe.returncode == 0, sobe.stderr


# 0052 (robô MAPFRE, spec 025): a descida devolve as funções e restrições da 0051 sem mudança
FUNCOES_0052 = (
    "cadastro_disparar_robo(uuid)",
    "cadastro_mudar_status(uuid, status_pedido_seguradora, text, text, text)",
    "cadastro_ler_finalizacao(uuid)",
    "robos_eventos()",
)
RESTRICOES_0052 = (
    "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint"
    " WHERE conname IN ('robo_batimentos_robo_check', 'robo_avisos_robo_check') ORDER BY conname"
)


def _estado_0052(owner_engine: Engine) -> tuple[Any, ...]:
    with owner_engine.connect() as conn:
        funcoes = tuple(
            conn.execute(
                text("SELECT pg_get_functiondef(to_regprocedure(:f))"), {"f": f}
            ).scalar_one()
            for f in FUNCOES_0052
        )
        restricoes = tuple(tuple(r) for r in conn.execute(text(RESTRICOES_0052)))
        extras = conn.execute(
            text(
                "SELECT to_regprocedure('seguradora_tem_robo(text)') IS NOT NULL,"
                " to_regprocedure('robo_reconciliar_automatico(uuid, text)') IS NOT NULL,"
                " (SELECT count(*) FROM information_schema.columns"
                "   WHERE table_name = 'robo_execucoes'"
                "   AND column_name IN ('provedor_rascunho_id', 'reconciliacao_busca'))"
            )
        ).one()
        return funcoes, restricoes, tuple(extras)


def test_0052_robo_mapfre_sobe_e_desce(
    owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", "1")
    head = _estado_0052(owner_engine)
    assert head[2] == (True, True, 2)
    assert "seguradora_tem_robo" in head[0][0] and "mapfre" in head[1][0][1]
    try:
        assert _alembic("downgrade", "0051").returncode == 0
        desceu = _estado_0052(owner_engine)
        assert desceu[2] == (False, False, 0)
        assert "'excelsior'" in desceu[0][0] and "mapfre" not in desceu[1][0][1]
        # a 0051 recriada do zero define o mesmo que a descida da 0052 devolve
        assert _alembic("downgrade", "0045").returncode == 0
        assert _alembic("upgrade", "0051").returncode == 0
        assert _estado_0052(owner_engine) == desceu
    finally:
        sobe = _alembic("upgrade", "head")
        assert sobe.returncode == 0, sobe.stderr
    assert _estado_0052(owner_engine) == head


# 0054 (robô Suhai, spec 027): a descida devolve as funções e restrições da 0053 sem mudança
FUNCOES_0054 = (
    "seguradora_tem_robo(text)",
    "robo_snapshot(uuid, uuid)",
    "cadastro_mudar_status(uuid, status_pedido_seguradora, text, text, text)",
)


def _estado_0054(owner_engine: Engine) -> tuple[Any, ...]:
    with owner_engine.connect() as conn:
        funcoes = tuple(
            conn.execute(
                text("SELECT pg_get_functiondef(to_regprocedure(:f))"), {"f": f}
            ).scalar_one()
            for f in FUNCOES_0054
        )
        return funcoes, tuple(tuple(r) for r in conn.execute(text(RESTRICOES_0052)))


def test_0054_robo_suhai_sobe_e_desce(
    owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", "1")
    head = _estado_0054(owner_engine)
    assert "'suhai'" in head[0][0] and "pedido_socios" in head[0][1]
    assert "captcha_desafio" in head[0][2] and "suhai" in head[1][0][1]
    try:
        assert _alembic("downgrade", "0053").returncode == 0
        desceu = _estado_0054(owner_engine)
        assert "suhai" not in desceu[0][0] and "pedido_socios" not in desceu[0][1]
        assert "captcha" not in desceu[0][2] and "suhai" not in desceu[1][0][1]
        # a 0053 recriada do zero define o mesmo que a descida da 0054 devolve
        assert _alembic("downgrade", "0051").returncode == 0
        assert _alembic("upgrade", "0053").returncode == 0
        assert _estado_0054(owner_engine) == desceu
    finally:
        sobe = _alembic("upgrade", "head")
        assert sobe.returncode == 0, sobe.stderr
    assert _estado_0054(owner_engine) == head


# 0055 (robô Bradesco de cadastro, spec 028): a descida devolve funções e restrições da 0054
FUNCOES_0055 = (
    "seguradora_tem_robo(text)",
    "robos_eventos()",
    "carteira_promover_pedido(uuid)",
    "carteira_promover_pedido_como(uuid, uuid, uuid)",
    "robo_bradesco_concluir_sondagem(uuid, uuid, text)",
)
RESTRICOES_0055 = (
    "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint"
    " WHERE conname IN ('robo_batimentos_robo_check', 'robo_avisos_robo_check',"
    " 'robo_execucoes_prints_check') ORDER BY conname"
)
COLUNAS_SONDAGEM = (
    "SELECT column_name FROM information_schema.columns WHERE table_name = 'pedido_seguradoras'"
    " AND column_name LIKE 'sondagem%' ORDER BY 1"
)


def _estado_0055(owner_engine: Engine) -> tuple[Any, ...]:
    with owner_engine.connect() as conn:
        funcoes = tuple(
            conn.execute(
                text("SELECT pg_get_functiondef(to_regprocedure(:f))"), {"f": f}
            ).scalar_one()
            for f in FUNCOES_0055
        )
        restricoes = tuple(tuple(r) for r in conn.execute(text(RESTRICOES_0055)))
        colunas = tuple(conn.execute(text(COLUNAS_SONDAGEM)).scalars())
        return funcoes, restricoes, colunas


def test_0055_robo_bradesco_cadastro_sobe_e_desce(
    owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", "1")
    head = _estado_0055(owner_engine)
    assert "'bradesco'" in head[0][0] and "bradesco_cadastro" in head[0][1]
    assert "bradesco_cadastro" in head[1][0][1] and "<= 20" in head[1][2][1]
    assert head[2] == ("sondagem_em", "sondagem_resultado")
    assert "carteira_promover_pedido_como" in head[0][2] and head[0][3] and head[0][4]
    try:
        assert _alembic("downgrade", "0054").returncode == 0
        desceu = _estado_0055(owner_engine)
        assert "carteira_promover_pedido_como" not in desceu[0][2]  # o corpo voltou inteiro
        assert desceu[0][3] is None and desceu[0][4] is None
        assert "'bradesco'" not in desceu[0][0] and "bradesco_cadastro" not in desceu[0][1]
        assert "bradesco_cadastro" not in desceu[1][0][1] and "<= 10" in desceu[1][2][1]
        assert desceu[2] == ()
        # a 0054 recriada do zero define o mesmo que a descida da 0055 devolve
        assert _alembic("downgrade", "0053").returncode == 0
        assert _alembic("upgrade", "0054").returncode == 0
        assert _estado_0055(owner_engine) == desceu
    finally:
        sobe = _alembic("upgrade", "head")
        assert sobe.returncode == 0, sobe.stderr
    assert _estado_0055(owner_engine) == head


def test_0055_recusa_descer_com_dados_sem_a_variavel(
    owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", raising=False)
    # A transação é por revisão: testar a recusa da 0055 partindo da própria 0055,
    # sem incluir a descida (válida) de revisões posteriores, como a 0062.
    prepara = _alembic("downgrade", "0055")
    assert prepara.returncode == 0, prepara.stderr
    head = _estado_0055(owner_engine)
    with owner_engine.begin() as conn:
        conn.execute(text("SELECT robo_bater('bradesco_cadastro', 'ok', NULL, 'ciclo')"))
    try:
        desce = _alembic("downgrade", "0054")
        assert desce.returncode != 0
        assert "CRM_PERMITIR_DOWNGRADE_COM_DADOS" in desce.stderr
        assert _estado_0055(owner_engine) == head  # nada mudou
    finally:
        with owner_engine.begin() as conn:
            conn.execute(text("DELETE FROM robo_batimentos WHERE robo = 'bradesco_cadastro'"))
        assert _alembic("upgrade", "head").returncode == 0
