"""Coleta automática da Justos gravada no CRM (spec 046) e atualização dos meses já publicados.

Roda no comando leitura-portais, com a trava do Chrome já nas mãos do chamador. Banco, registro e
aviso levam só somas, contagens e código do motivo.
"""

import hashlib
import json
from contextlib import suppress
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.cadastros import listas
from app.cadastros.leitura_portais import ROBO, pular, situacao_da_falha
from app.cadastros.listas import FalhaLista, _reservar_login
from app.justos.coletor import FUSO, METAS_DESDE, Apuracao, Extrato, apurar, ler_extratos
from app.justos.configuracao import texto_falha
from app.justos.corretoras import FORA_DO_OFICIAL, Detalhe, detalhar, gravar_detalhes
from app.justos.rotas import CONFIGURACAO_MUDOU, gravar
from app.justos.schemas import PacoteJustos, PendenciasJustos
from app.metas.contexto import Contexto
from app.metas.motor import janela_venda
from app.robos.avisos import avisar

_RESOLVE_NA_TELA = {"login_captcha", "captcha_no_portal", "login_codigo"}


def ligada(engine: Engine, tenant: UUID) -> bool:
    with engine.begin() as conn:
        return bool(
            conn.scalar(
                text("SELECT ligada FROM justos_coleta_config WHERE tenant_id=:t"), {"t": tenant}
            )
        )


def montar_pacote(apuracao: Apuracao, hoje: date, agora: datetime) -> PacoteJustos:
    """Pacote v1 da spec 045. A conferência da regra 6 já passou: nasce homologado."""
    dias = [d.model_dump(mode="json") for d in apuracao.dias]
    meses = [m.model_dump(mode="json") for m in apuracao.meses]

    def sha(valor: Any) -> str:
        return hashlib.sha256(json.dumps(valor, sort_keys=True).encode()).hexdigest()

    return PacoteJustos.model_validate(
        {
            "schema_version": 1,
            "insurer": "justos",
            "unit": "BRL_cent",
            "concept": "premio_liquido_por_emissao",
            "generated_at": agora.isoformat(),
            "start": METAS_DESDE,
            "end": hoje,
            "manifest_sha256": sha(dias),
            "financial_snapshot_sha256": sha(meses),
            "state": "homologado",
            "coverage": "homologada",
            "blockers": {
                "documents": 0,
                "unlinked_movements": 0,
                "source_absences": 0,
                "technical_errors": 0,
            },
            "days": dias,
            "months": meses,
        }
    )


def pendencias(apuracao: Apuracao, hoje: date) -> PendenciasJustos:
    mes_passado = date(hoje.year - (hoje.month == 1), (hoje.month - 2) % 12 + 1, 1)
    return PendenciasJustos(
        anuais_sem_parcela_1=apuracao.anuais_sem_parcela_1,
        mensais_sem_cobranca=apuracao.mensais_sem_cobranca,
        mensais_com_duas_cobrancas=apuracao.mensais_com_duas_cobrancas,
        dia_fora_do_extrato=apuracao.dia_fora_do_extrato,
        provisorios_antigos=sum(
            m.commission_provisional and m.month < mes_passado for m in apuracao.meses
        ),
    )


def _ler_portal(engine: Engine, tenant: UUID, hoje: date) -> list[Extrato]:
    tela: list[str] = []

    def leitor(pagina: Page) -> list[Extrato]:
        tela.append(pagina.url)
        extratos = ler_extratos(pagina, hoje)
        if pagina.url != tela[0]:
            # O login troca a tela; a lista de corretoras lê a que estava aberta.
            with suppress(PlaywrightError):
                pagina.goto(tela[0], wait_until="domcontentloaded")
        return extratos

    def voltar(pagina: Page) -> None:
        try:
            listas._sessao(pagina)
        except FalhaLista as sessao:
            if str(sessao) == "captcha_no_portal":
                return
        if pagina.url != tela[0]:
            pagina.goto(tela[0], wait_until="domcontentloaded")

    try:
        return listas.ler_na_aba(
            "justos", leitor, reservar_login=lambda: _reservar_login(engine, tenant, "justos")
        )
    except Exception as falha:
        # Captcha e código ficam na tela para uma pessoa resolver.
        if tela and str(falha) not in _RESOLVE_NA_TELA:
            with suppress(FalhaLista, PlaywrightError):
                listas.ler_na_aba("justos", voltar)
        raise


def _iniciar(engine: Engine, tenant: UUID) -> tuple[UUID, UUID, bool] | str:
    """(titular, quem configurou, titular ativo) ou o motivo de não coletar agora. A tentativa já
    conta aqui, para uma queda no meio não repetir sem limite."""
    with engine.begin() as conn:
        c = conn.execute(
            text("""
            SELECT c.titular_id, c.atualizado_por, c.falha, c.tentativas_dia,
                   coalesce((c.ultima_coleta_em AT TIME ZONE 'America/Sao_Paulo')::date
                       = d.hoje, false) AS lida,
                   coalesce((c.ultima_tentativa_em AT TIME ZONE 'America/Sao_Paulo')::date
                       = d.hoje, false) AS tentou,
                   EXISTS (SELECT 1 FROM metas_usuarios m WHERE m.tenant_id = c.tenant_id
                       AND m.usuario_id = c.titular_id AND m.comercial_ativo) AS ativo
              FROM justos_coleta_config c
              CROSS JOIN (SELECT (now() AT TIME ZONE 'America/Sao_Paulo')::date AS hoje) d
             WHERE c.tenant_id = :t AND c.ligada FOR UPDATE OF c"""),
            {"t": tenant},
        ).first()
        if c is None:
            return "desligada"
        tentativas = c.tentativas_dia if c.tentou else 0
        historico: list[tuple[str, str | None]] = [
            (situacao_da_falha(c.falha or ""), c.falha)
        ] * tentativas
        if motivo := pular([("concluida", None)] if c.lida else historico):
            return motivo
        conn.execute(
            text(
                "UPDATE justos_coleta_config SET ultima_tentativa_em=now(), tentativas_dia=:n,"
                " falha='interrompida' WHERE tenant_id=:t"
            ),
            {"t": tenant, "n": tentativas + 1},
        )
        return c.titular_id, c.atualizado_por, c.ativo


def _gravar(
    engine: Engine, tenant: UUID, titular: UUID, por: UUID, pacote: PacoteJustos,
    contagens: PendenciasJustos, detalhes: list[Detalhe] | str,
) -> tuple[int, str | None]:  # fmt: skip
    """Grava e, com a automática ativa, publica: tudo ou nada. O detalhe por corretora é à parte:
    se falhar, ou se um mês fechado não somar o oficial, fica o motivo. Devolve
    quantos meses pulou e a falha do detalhe."""
    with Session(engine) as db, db.begin():
        try:
            ident = gravar(
                Contexto(db, tenant, por, None, True, pacote.end), titular, pacote, "portal"
            )
        except HTTPException as recusa:
            mudou = recusa.detail == CONFIGURACAO_MUDOU
            raise FalhaLista("configuracao_mudou" if mudou else "posicao_recusada") from None
        try:
            puladas = db.scalar(
                text("SELECT justos_renda_publicar_meses(:t,:u,:i,true)"),
                {"t": tenant, "u": por, "i": ident},
            )
        except SQLAlchemyError:
            raise FalhaLista("publicacao_falhou") from None
        falha_detalhe = detalhes if isinstance(detalhes, str) else None
        if not isinstance(detalhes, str):
            try:
                with db.begin_nested():
                    falha_detalhe = gravar_detalhes(
                        db, tenant, detalhes, janela_venda(pacote.end).replace(day=1)
                    )
            except SQLAlchemyError:
                falha_detalhe = "falha_banco"
            except Exception:  # noqa: BLE001 — o detalhe nunca derruba a coleta total
                falha_detalhe = "falha_no_detalhe"
        db.execute(
            text(
                "UPDATE justos_coleta_config SET ultima_coleta_em=now(), falha=NULL,"
                " pendencias=CAST(:p AS jsonb), meses_pulados=CAST(:m AS jsonb),"
                " corretoras_falha=:d"
                " WHERE tenant_id=:t"
            ),
            {
                "t": tenant,
                "p": contagens.model_dump_json(),
                "d": falha_detalhe,
                "m": None if puladas is None else json.dumps(puladas),
            },
        )
    return len(puladas or {}), falha_detalhe


def _coletar(
    engine: Engine, tenant: UUID, titular: UUID, por: UUID
) -> tuple[PendenciasJustos, int, str | None]:
    agora = datetime.now(UTC)
    hoje = agora.astimezone(FUSO).date()
    extratos = _ler_portal(engine, tenant, hoje)
    apuracao = apurar(extratos, hoje)
    detalhes: list[Detalhe] | str
    try:
        detalhes = detalhar(extratos, apuracao)
    except FalhaLista as falha:
        detalhes = str(falha)
    except Exception:  # noqa: BLE001 — o detalhe nunca derruba a coleta total
        detalhes = "falha_no_detalhe"
    contagens = pendencias(apuracao, hoje)
    pacote = montar_pacote(apuracao, hoje, agora)
    return contagens, *_gravar(engine, tenant, titular, por, pacote, contagens, detalhes)


def rodar(engine: Engine, tenant: UUID) -> bool:
    """Coleta, grava uma versão e atualiza os meses já publicados. Falha não grava nem publica,
    avisa e nunca levanta: devolve False, também quando pula o resto do dia por causa dela."""
    try:
        inicio = _iniciar(engine, tenant)
        if isinstance(inicio, str):
            print(f"justos_renda: pulada {inicio}")
            return inicio not in ("login_bloqueado", "tentativas_esgotadas")
        titular, por, ativo = inicio
        try:
            if not ativo:
                raise FalhaLista("titular_inativo")
            contagens, pulados, sem_detalhe = _coletar(engine, tenant, titular, por)
        except FalhaLista as erro:
            falha = str(erro)
        except SQLAlchemyError:
            falha = "falha_banco"
        except Exception:  # noqa: BLE001 — a mensagem pode trazer dado do portal: só o código
            falha = "falha_na_coleta"
        else:
            print(f"justos_renda: concluida {contagens.model_dump_json()}")
            if pulados:
                print(f"justos_renda: meses pulados na publicação {pulados}")
            if sem_detalhe:
                print(f"justos_renda: por corretora falha {sem_detalhe}")
                texto = texto_falha(sem_detalhe)
                if sem_detalhe.startswith(FORA_DO_OFICIAL):
                    # Mês fechado não volta a bater sozinho: um aviso só por conjunto de meses.
                    avisar(
                        engine, tenant, ROBO, "justos_corretoras", texto,
                        chave=sem_detalhe, desde=datetime.min.replace(tzinfo=UTC),
                    )  # fmt: skip
                else:
                    avisar(engine, tenant, ROBO, "justos_corretoras", texto)
            if n := contagens.provisorios_antigos:
                avisar(engine, tenant, ROBO, "justos_provisorio", f"Meses: {n}")
            return True
        print(f"justos_renda: falha {falha}")
        with engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE justos_coleta_config SET falha=:f WHERE tenant_id=:t AND titular_id=:u"
                ),
                {"t": tenant, "u": titular, "f": falha},
            )
        login = situacao_da_falha(falha) == "precisa_login"
        avisar(
            engine, tenant, ROBO, "justos_login" if login else "justos_falha", texto_falha(falha)
        )
    except SQLAlchemyError:
        print("justos_renda: falha falha_banco")
    return False
