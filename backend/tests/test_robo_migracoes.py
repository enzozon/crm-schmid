"""Migrações do robô (0029/0030) sobre a 0028: preservam o que 0026-0028 definiram.

Descer até 0028 devolve exatamente as funções e a auditoria vigentes antes do robô.
"""

import pytest
from sqlalchemy import Engine, text

from tests.test_cadastro_db import _alembic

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


def test_0051_prints_da_revisao_manual_sobe_e_desce(owner_engine: Engine) -> None:
    def corpo() -> str:
        with owner_engine.connect() as conn:
            return str(conn.execute(text(LER_PRINTS)).scalar_one())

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

    head = corpo()
    assert "revisao_manual" in head and "24 hours" in head and tem_tempos()
    try:
        assert _alembic("downgrade", "0050").returncode == 0
        desceu = corpo()
        assert "revisao_manual" not in desceu and not tem_tempos()
        # a 0050 recriada do zero define a mesma função que a descida da 0051 devolve
        assert _alembic("downgrade", "0049").returncode == 0
        assert _alembic("upgrade", "0050").returncode == 0
        assert corpo() == desceu
    finally:
        sobe = _alembic("upgrade", "head")
        assert sobe.returncode == 0, sobe.stderr
    assert corpo() == head and tem_tempos()
