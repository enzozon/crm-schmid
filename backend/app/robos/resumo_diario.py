"""Resumo diário do gestor, com dados agregados e envio no máximo uma vez por dia."""

import logging
import os
import secrets
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path
from uuid import UUID

from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from app.cadastros.consultas import resumo
from app.cadastros.dashboard import FUSO, PARADOS
from app.db import tenant_session
from app.metas.contexto import Contexto
from app.metas.relatorio import equipe
from app.producao.consultas import linhas
from app.producao.ritmo import calcular
from app.robos import avisos
from app.robos.canario import dia_util
from app.robos.rotas import quadro_saude

log = logging.getLogger(__name__)


def _cadastros(db: Session) -> str:
    if not resumo(db):
        return "sem dado"
    parados = sum(r["total"] for r in linhas(db, PARADOS, origem=None, seguradora=None))
    prontos = db.execute(
        text("""
            SELECT count(*) FROM pedido_seguradoras
            WHERE tenant_id = app_current_tenant()
              AND seguradora = 'bradesco'
              AND status NOT IN ('concluido', 'recusado', 'cancelado')
              AND sondagem_resultado = 'ja_cadastrado'
        """)
    ).scalar_one()
    return f"parados há 30 dias ou mais: {parados} · aguardando conclusão no Bradesco: {prontos}"


def _reais(valor: float) -> str:
    return f"R$ {valor:,.2f}".translate(str.maketrans(",.", ".,"))


def _meta(db: Session, hoje: date) -> str:
    tenant, usuario, editor = db.execute(
        text("SELECT app_current_tenant(), app_current_usuario(), app_current_editor_metas()")
    ).one()
    if not editor:
        return "sem dado"
    relatorio = equipe(Contexto(db, tenant, usuario, None, editor, hoje), data=hoje)
    realizado = sum(linha.realizado for linha in relatorio.linhas)
    objetivo = sum(seg.mensal for linha in relatorio.linhas for seg in linha.seguradoras)
    ritmo = calcular({"total": (realizado / 100, objetivo / 100)}, hoje)
    if ritmo is None:
        return "sem dado"
    total = next(linha for linha in ritmo.linhas if linha.produto == "total")
    percentual = f"{total.pct_atingido:.1f}".replace(".", ",")
    return (
        f"{_reais(total.realizado)} realizados · {_reais(total.esperado)} esperados até hoje"
        f" · {percentual}% da meta"
    )


def _robos(db: Session) -> str:
    estados = quadro_saude(db).estados
    ativos = {robo: estado for robo, estado in estados.items() if robo != "backup"}
    if all(estado == "sem_dados" for estado in ativos.values()):
        return "sem dado"
    bem = sum(estado == "no_ar" for estado in ativos.values())
    resultado = f"{bem} bem"
    for status, rotulo in (
        ("parado", "parados"),
        ("com_erro", "com erro"),
        ("sem_dados", "sem dado"),
    ):
        nomes = ", ".join(avisos.NOMES[robo] for robo, estado in ativos.items() if estado == status)
        if nomes:
            resultado += f" · {rotulo}: {nomes}"
    return resultado


def _backup(db: Session) -> str:
    idade = db.execute(
        text("""
            SELECT extract(epoch FROM (now() - ultimo_em)) / 3600
            FROM robos_saude() WHERE robo = 'backup'
        """)
    ).scalar_one_or_none()
    return "sem dado" if idade is None else f"último batimento há {idade:.1f} h".replace(".", ",")


def _secao(db: Session, titulo: str, ler: Callable[[], str]) -> str:
    try:
        with db.begin_nested():
            return f"{titulo}: {ler()}"
    except Exception:  # noqa: BLE001 — isola a seção e omite a exceção, que pode conter dados
        log.warning("Resumo diário: falha na seção %s", titulo)
        return f"{titulo}: não consegui ler"


def montar(db: Session, hoje: date) -> str:
    """Monta o resumo a partir de uma sessão válida de gestão sob RLS."""
    return "\n".join(
        [
            _secao(db, "Cadastros", lambda: _cadastros(db)),
            _secao(db, "Meta do mês", lambda: _meta(db, hoje)),
            _secao(db, "Robôs", lambda: _robos(db)),
            _secao(db, "Backup", lambda: _backup(db)),
            avisos.LINK,
        ]
    )


def _montar_como_gestor(engine: Engine, operador: Engine, tenant: UUID, hoje: date) -> str:
    # Sessão curta do operador, no padrão das rotinas da CLI. As consultas rodam como crm_app.
    sessao = secrets.token_bytes(32)
    with operador.begin() as conn:
        gestor = conn.execute(
            text("""
                INSERT INTO sessoes (token_hash, tenant_id, usuario_id, expira_em_absoluto)
                SELECT :hash, tenant_id, id, now() + interval '5 minutes'
                FROM usuarios u WHERE tenant_id = :tenant AND papel = 'gestor'
                    AND ativo AND NOT pendente AND NOT sistema AND senha_hash IS NOT NULL
                    -- mesma regra de app_current_usuario(): esta sessão não passou pelo 2FA
                    AND (mfa_carencia_ate > now() OR auth_mfa_dispensado(tenant_id, id))
                ORDER BY EXISTS (
                    SELECT 1 FROM metas_usuarios m
                    WHERE (m.tenant_id, m.usuario_id) = (u.tenant_id, u.id) AND m.editor_metas_ponto
                ) DESC, id LIMIT 1 RETURNING usuario_id
            """),
            {"hash": sessao, "tenant": tenant},
        ).scalar_one_or_none()
    if gestor is None:
        raise RuntimeError("O resumo diário exige um gestor ativo dispensado do 2FA no tenant.")

    try:
        with tenant_session(tenant, engine) as db:
            db.execute(
                text("SELECT set_config('app.sessao', :sessao, true)"), {"sessao": sessao.hex()}
            )
            # Sem sessão válida o RLS esconde tudo e o resumo sairia "sem dado" sem avisar.
            if db.execute(text("SELECT app_current_usuario()")).scalar_one() is None:
                raise RuntimeError("O resumo diário não conseguiu abrir a sessão de gestor.")
            return montar(db, hoje)
    finally:
        with operador.begin() as conn:
            conn.execute(text("DELETE FROM sessoes WHERE token_hash = :hash"), {"hash": sessao})


def enviar_resumo(
    engine: Engine,
    operador: Engine,
    tenant: UUID,
    *,
    hoje: date | None = None,
    dry_run: bool = False,
    estado: Path | None = None,
) -> int:
    hoje = hoje or datetime.now(FUSO).date()
    if dry_run:
        print(_montar_como_gestor(engine, operador, tenant, hoje))
        return 0
    if not dia_util(hoje):
        return 0
    if avisos.configuracao() is None:
        log.error("Resumo diário: Telegram sem configuração")
        return 2
    if estado is None:
        diretorio = os.environ.get("STATE_DIRECTORY") or os.environ.get("XDG_RUNTIME_DIR")
        if not diretorio:
            log.error("Resumo diário: defina STATE_DIRECTORY ou XDG_RUNTIME_DIR")
            return 2
        estado = Path(diretorio) / "resumo-diario"
    estado.mkdir(mode=0o700, parents=True, exist_ok=True)
    marca = estado / f"{tenant}-{hoje.isoformat()}"
    if marca.exists():
        return 0
    mensagem = _montar_como_gestor(engine, operador, tenant, hoje)
    try:
        with marca.open("x"):
            pass
    except FileExistsError:
        return 0
    # Preserva a marca em falha de rede: a mensagem pode ter sido aceita antes do timeout.
    return 0 if avisos.enviar(mensagem) else 1
