"""Worker MetLife opcional. Preparo e ações locais, sem navegador ou rede externa."""

import argparse
import json
import logging
import time
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session

from app.cadastros import consultas
from app.cadastros.expurgo import MESES_ABANDONO, MESES_RETENCAO
from app.db import sqlalchemy_url
from app.robos import excelsior as base
from app.robos import historico
from app.robos.batimento import bater
from app.robos.metlife import conferir, montar_snapshot
from app.robos.metlife_executor import Executor, LeitorAnexos, pasta_par
from app.robos.metlife_fluxo import EXTERNAS, Complemento, PedidoAcao
from app.robos.metlife_retencao import expurgar
from app.settings import get_settings

log = logging.getLogger(__name__)


def contexto(db: Session, tenant: UUID, par: UUID) -> tuple[Any, Complemento, str, int]:
    s = (
        db.execute(
            text(
                "SELECT pedido_id,status::text,"
                "cadastro_trava_equipe(tenant_id,pedido_id,seguradora,enviado_por_fora_em) "
                "AS trava "
                "FROM pedido_seguradoras "
                "WHERE tenant_id=:t AND id=:p AND seguradora='metlife' "
                "AND EXISTS(SELECT FROM pedidos_cadastro c WHERE c.tenant_id=:t "
                "AND c.id=pedido_seguradoras.pedido_id AND c.documentos_expurgados_em IS NULL "
                "AND c.socios_expurgados_em IS NULL)"
            ),
            {"t": tenant, "p": par},
        )
        .mappings()
        .one_or_none()
    )
    if s is None or s["status"] not in {
        "pronto_para_envio",
        "em_analise",
        "documentacao_incompleta",
    }:
        raise ValueError("status_crm_invalido")
    if s["trava"] is not None:
        raise ValueError(str(s["trava"]))
    pedido = consultas.detalhe(db, s["pedido_id"], pode_ver_aceite=True)
    if pedido is None or pedido.duplicado_de is not None:
        raise ValueError("cadastro_duplicado")
    comp = (
        db.scalar(
            text("SELECT dados FROM metlife_dados WHERE tenant_id=:t AND par_id=:p"),
            {"t": tenant, "p": par},
        )
        or {}
    )
    complemento = Complemento.model_validate(comp)
    fonte = db.scalar(
        text("SELECT encode(robo_dados_sha256(:t,:p),'hex')"), {"t": tenant, "p": par}
    )
    versao = db.scalar(
        text("SELECT versao FROM seguradora_config WHERE tenant_id=:t AND seguradora='metlife'"),
        {"t": tenant},
    )
    return pedido, complemento, str(fonte), int(versao or 0)


def preparar_um(engine: Engine) -> str | None:
    dono = uuid4()
    item = base.reivindicar(engine, dono, seguradora="metlife")
    if item is None:
        return None
    inicio = datetime.now(UTC)
    previa: list[dict[str, Any]] | None = None
    fonte = None
    versao = None
    diagnostico = None
    try:
        with Session(engine) as db:
            pedido, comp, fonte, versao = contexto(db, item.tenant_id, item.par_id)
            relatorio = conferir(pedido, item.tenant_id, comp)
            bloqueios = [
                b
                for b in relatorio.bloqueios
                if b not in {"homologacao_pendente", "documentacao_e_assinaturas_pendentes"}
            ]
            if relatorio.pendencias or bloqueios:
                situacao, motivo = "revisao_manual", "dados_pendentes"
                diagnostico = {
                    "causa": "dado_invalido",
                    "explicacao_pt": "Complete os dados MetLife.",
                    "seletor_sugerido": None,
                    "confianca": 1,
                    "pendencias": [p.model_dump() for p in relatorio.pendencias],
                }
            else:
                situacao, motivo = "previa_pronta", None
                previa = [
                    {"campo": "campos_conferidos", "valor": len(relatorio.campos_mapeados)},
                    {"campo": "homologacao", "valor": "pendente"},
                ]
            # Contexto pode ter mudado durante consultas em READ COMMITTED.
            atual = db.scalar(
                text("SELECT encode(robo_dados_sha256(:t,:p),'hex')"),
                {"t": item.tenant_id, "p": item.par_id},
            )
            if atual != fonte:
                situacao, motivo, previa = "bloqueado", "hash_divergente", None
    except (ValueError, TypeError) as exc:
        trava = str(exc)
        situacao = "bloqueado"
        motivo = (
            trava
            if trava in {"sem_aceite", "enviado_por_fora", "divergencia_bloqueia"}
            else "contexto_invalido"
        )
    if diagnostico is not None:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE robo_execucoes SET diagnostico=CAST(:d AS jsonb) "
                    "WHERE id=:i AND trava_dono=:o AND situacao='rodando'"
                ),
                {"d": json.dumps(diagnostico), "i": item.id, "o": dono},
            )
    ok = base.concluir(
        engine,
        item,
        dono,
        situacao,
        motivo,
        previa,
        bytes.fromhex(fonte) if fonte and previa else None,
        versao,
    )
    historico.registrar_execucao(
        engine, item.tenant_id, "metlife", inicio, "prévia", situacao, motivo
    )
    return situacao if ok else "lease_perdida"


CLAIM = """
 UPDATE metlife_acoes SET situacao='rodando',dono=:d,trava_ate=now()+interval '15 minutes'
 WHERE id=(SELECT id FROM metlife_acoes WHERE situacao='pendente'
 ORDER BY criado_em,id FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING *
"""


def processar_acao(engine: Engine, fabrica: Any = Executor) -> str | None:
    dono = uuid4()
    with engine.begin() as conn:
        # Ações locais vencidas exigem novo pedido humano; nunca repetir silenciosamente.
        conn.execute(
            text(
                "WITH vencidas AS (SELECT id FROM metlife_acoes "
                "WHERE situacao='rodando' AND trava_ate<now() FOR UPDATE SKIP LOCKED) "
                "UPDATE metlife_acoes SET situacao='erro',motivo='lease_vencida',"
                "concluido_em=now(),dono=NULL,trava_ate=NULL WHERE id IN (SELECT id FROM vencidas)"
            )
        )
        job = conn.execute(text(CLAIM), {"d": dono}).mappings().one_or_none()
    if job is None:
        return None
    resultado = None
    motivo = None
    situacao = "concluida"
    try:
        if job["acao"] in EXTERNAS:
            raise ValueError("homologacao_metlife_pendente")
        with Session(engine) as db, db.begin():
            # Segura a linha durante toda a ação local: outro worker não pode expirar ou
            # assumir esta execução enquanto o diário/artefato está sendo gravado.
            propria = db.scalar(
                text(
                    "SELECT id FROM metlife_acoes WHERE id=:i AND dono=:d "
                    "AND situacao='rodando' AND trava_ate>now() FOR UPDATE"
                ),
                {"i": job["id"], "d": dono},
            )
            if propria is None:
                return "lease_perdida"
            usuario = (
                db.execute(
                    text(
                        "SELECT papel::text,email,ativo,pendente FROM usuarios "
                        "WHERE tenant_id=:t AND id=:u"
                    ),
                    {"t": job["tenant_id"], "u": job["usuario_id"]},
                )
                .mappings()
                .one_or_none()
            )
            papeis = (
                {"gestor", "administrativo"} if job["acao"] == "validar_documentos" else {"gestor"}
            )
            if (
                usuario is None
                or not usuario["ativo"]
                or usuario["pendente"]
                or usuario["papel"] not in papeis
            ):
                raise ValueError("sem_permissao")
            pedido, comp, fonte, _ = contexto(db, job["tenant_id"], job["par_id"])
            if fonte != job["fonte"]:
                raise ValueError("hash_divergente")
            snap = montar_snapshot(pedido, job["tenant_id"], comp)
            if not snap.aceite_metlife:
                raise ValueError("sem_aceite")
            entrada = PedidoAcao.model_validate(
                {**job["parametros"], "acao": job["acao"], "versao_fonte": snap.versao}
            )
            if entrada.titularidade_bancaria_conferida and usuario["papel"] != "gestor":
                raise ValueError("sem_permissao")
            destinatario = db.scalar(
                text(
                    "SELECT valores_fixos->>'destinatario_provisionamento' "
                    "FROM seguradora_config WHERE tenant_id=:t AND seguradora='metlife'"
                ),
                {"t": job["tenant_id"]},
            )
            pasta = pasta_par(job["tenant_id"], job["par_id"])
            executor = fabrica(pasta, LeitorAnexos(db, job["tenant_id"], pedido.id))
            resultado = executor.executar(
                entrada,
                snap,
                comp,
                pedido.documentos or [],
                job["usuario_id"],
                usuario["email"],
                job["id"],
                destinatario,
            )
            # Mesma transação e mesmo token do lock acima; nem TTL nem outro worker
            # podem abrir uma janela entre a gravação privada e o resultado publicado.
            db.execute(
                text(
                    "UPDATE metlife_acoes SET situacao='concluida',"
                    "resultado=CAST(:r AS jsonb),concluido_em=now(),dono=NULL,trava_ate=NULL "
                    "WHERE id=:i AND dono=:d AND situacao='rodando'"
                ),
                {"r": json.dumps(resultado), "i": job["id"], "d": dono},
            )
            return "concluida"
    except (ValueError, OSError, TypeError) as exc:
        codigos = {
            "homologacao_metlife_pendente",
            "hash_divergente",
            "sem_aceite",
            "enviado_por_fora",
            "divergencia_bloqueia",
            "sem_permissao",
            "formulario_original_pendente",
            "snapshot_divergente",
            "documento_nao_autorizado",
            "signatarios_incompletos",
            "cadastro_pendente",
            "destinatario_provisionamento_pendente",
        }
        motivo = str(exc) if str(exc) in codigos else "metlife.acao_invalida"
        situacao = "bloqueada"
    except Exception:
        # Exceções do PDF/navegador podem conter valores: registrar somente o código fixo.
        motivo, situacao = "metlife.falha_tecnica", "erro"
    with engine.begin() as conn:
        fim = conn.execute(
            text(
                "UPDATE metlife_acoes SET situacao=:s,motivo=:m,"
                "resultado=CAST(:r AS jsonb),concluido_em=now(),dono=NULL,trava_ate=NULL "
                "WHERE id=:i AND dono=:d AND situacao='rodando' AND trava_ate>now() RETURNING id"
            ),
            {
                "s": situacao,
                "m": motivo,
                "r": json.dumps(resultado) if resultado else None,
                "i": job["id"],
                "d": dono,
            },
        ).first()
    return situacao if fim else "lease_perdida"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uma-vez", action="store_true")
    parser.add_argument("--intervalo", type=float, default=30)
    args = parser.parse_args(argv)
    if args.intervalo < 1:
        parser.error("intervalo deve ser positivo")
    settings = get_settings()
    if not settings.migration_database_url:
        print("Configure o papel operador do worker (crm_owner).")
        return 2
    engine = create_engine(sqlalchemy_url(settings.migration_database_url), hide_parameters=True)
    try:
        while True:
            expurgar(engine, MESES_ABANDONO, MESES_RETENCAO)
            bater(engine, "metlife", "ok")
            preparo = preparar_um(engine)
            acao = processar_acao(engine)
            if args.uma_vez and preparo is None and acao is None:
                return 0
            if not args.uma_vez:
                time.sleep(args.intervalo)
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
