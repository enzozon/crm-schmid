"""Coleta automática da Justos gravada no CRM (spec 046) e atualização dos meses já publicados.

Roda no comando leitura-portais, com a trava do Chrome já nas mãos do chamador. Banco, registro e
aviso levam só somas, contagens e código do motivo.
"""

import hashlib
import json
import math
from contextlib import suppress
from dataclasses import replace
from datetime import UTC, date, datetime
from types import SimpleNamespace
from typing import Any, cast
from uuid import UUID

from fastapi import HTTPException
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.cadastros import codigo_email, listas
from app.cadastros.leitura_arquivo import LOGIN_NECESSARIO
from app.cadastros.leitura_gravador import avisar_login_unico
from app.cadastros.leitura_portais import (
    ROBO,
    SEM_TEMPO,
    _cabe,
    entrar_pelo_filho,
    pular,
    situacao_da_falha,
)
from app.cadastros.listas import FalhaLista, _reservar_login
from app.justos import apolices, conferencia, prova, segunda_fonte
from app.justos.coletor import FUSO, METAS_DESDE, Apuracao, Extrato, apurar, ler_extratos
from app.justos.configuracao import com_defeito, texto_falha
from app.justos.corretoras import FORA_DO_OFICIAL, Detalhe, detalhar, gravar_detalhes
from app.justos.rotas import CONFIGURACAO_MUDOU, abertura_justos, gravar
from app.justos.schemas import DiaJustos, MesJustos, PacoteJustos, PendenciasJustos
from app.metas.contexto import Contexto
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
        anuais_com_estorno=apuracao.anuais_com_estorno,
        estornos_sem_cobranca=apuracao.estornos_sem_cobranca,
        dia_fora_do_extrato=apuracao.dia_fora_do_extrato,
        provisorios_antigos=sum(
            m.commission_provisional and m.month < mes_passado for m in apuracao.meses
        ),
        meses_com_defeito=len(apuracao.defeitos),
        mensais_a_conferir=apuracao.mensais_a_conferir,
    )


Leitura = tuple[list[Extrato], apolices.Lista | None, prova.Situacoes | None]


def _ler_lista(pagina: Page, hoje: date) -> tuple[apolices.Lista | None, prova.Situacoes | None]:
    """A lista de apólices e, da mesma resposta, a situação e a vigência cruas para a prova."""
    respostas: list[dict[str, Any]] = []

    def evaluate(*args: Any) -> Any:
        respostas.append(pagina.evaluate(*args))
        return respostas[-1]

    lista = apolices.ler_lista(cast(Page, SimpleNamespace(evaluate=evaluate)), hoje)
    if lista is None:
        return None, None
    return lista, {
        li["apolice"]: (li["situacao"], li["inicio"], li["fim"]) for li in respostas[-1]["linhas"]
    }


def _ler_portal(
    engine: Engine,
    tenant: UUID,
    hoje: date,
    com_lista: bool,
    abertura: date | None = None,
    prazo: float = math.inf,
) -> Leitura:
    """Extratos e, com `com_lista`, a situação das apólices: sem ela a coleta segue (spec 052)."""
    tela: list[str] = []

    def leitor(pagina: Page) -> Leitura:
        tela.append(pagina.url)
        extratos = ler_extratos(pagina, hoje, abertura)
        lista, situacoes = _ler_lista(pagina, hoje) if com_lista else (None, None)
        if pagina.url != tela[0]:
            # O login troca a tela; a lista de corretoras lê a que estava aberta.
            with suppress(PlaywrightError):
                pagina.goto(tela[0], wait_until="domcontentloaded")
        return extratos, lista, situacoes

    def voltar(pagina: Page) -> None:
        try:
            listas._sessao(pagina)
        except FalhaLista as sessao:
            if str(sessao) == "captcha_no_portal":
                return
        if pagina.url != tela[0]:
            pagina.goto(tela[0], wait_until="domcontentloaded")

    def reservar() -> None:
        _reservar_login(engine, tenant, "justos")

    def pedir_login() -> None:
        raise FalhaLista(LOGIN_NECESSARIO)

    try:
        if not codigo_email.ligado():
            return listas.ler_na_aba("justos", leitor, reservar_login=reservar)
        # Este processo tem o banco: quem entra, com o código do e-mail, é o filho.
        try:
            return listas.ler_na_aba("justos", leitor, reservar_login=pedir_login)
        except FalhaLista as falha:
            if str(falha) != LOGIN_NECESSARIO:
                raise
        if not _cabe(prazo):  # antes da reserva: o login do dia fica para a próxima rodada
            raise FalhaLista(SEM_TEMPO)
        reservar()
        entrar_pelo_filho(tenant, "justos", prazo)
        # a reserva do dia já saiu: outra queda da sessão vira login_bloqueado
        return listas.ler_na_aba("justos", leitor, reservar_login=reservar)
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


def _emissoes_guardadas(
    db: Session, tenant: UUID, extratos: list[Extrato]
) -> tuple[dict[str, date] | None, bool]:
    """Emissão das apólices do extrato que o CRM já conhece (None sem o segredo) e se nenhuma foi
    reconhecida, havendo apólices guardadas e no extrato: sinal de segredo trocado."""
    chave = apolices.segredo()
    if chave is None:
        return None, False
    emissoes: dict[str, date] = {
        r.codigo: r.emissao
        for r in db.execute(
            text("SELECT codigo,emissao FROM justos_apolices WHERE tenant_id=:t"), {"t": tenant}
        )
    }
    codigos = {
        li.apolice: apolices._codigo(chave, tenant, li.apolice) for e in extratos for li in e.linhas
    }
    conhecidas = {a: emissoes[codigo] for a, codigo in codigos.items() if codigo in emissoes}
    return conhecidas, bool(emissoes and codigos and not conhecidas)


def _a_conferir(
    db: Session, tenant: UUID, extratos: list[Extrato], apuracao: Apuracao, abertura: date
) -> dict[str, list[str]]:
    """Código das mensais em conferência, por competência. Nos meses abertos vale esta leitura. No
    mês que fechou sem a venda ela continua registrada, mesmo com o portal corrigido, até um mês
    lido inteiro mostrar que a apólice é mais antiga; até lá não entra em outro mês."""
    guardado: dict[str, list[str]] = (
        db.scalar(
            text("SELECT pendencias->'a_conferir' FROM justos_coleta_config WHERE tenant_id=:t"),
            {"t": tenant},
        )
        or {}
    )
    por_mes = {mes: set(c) for mes, c in guardado.items() if mes < str(abertura)}
    if chave := apolices.segredo():
        for mes, codigos in por_mes.items():
            codigos -= {
                apolices._codigo(chave, tenant, li.apolice)
                for e in extratos
                for li in e.linhas
                if str(e.mes) < mes and e.mes not in apuracao.defeitos and li.premio > 0
            }
        ja_fechados = set().union(*por_mes.values())
        for apolice, dia in apuracao.a_conferir.items():
            codigo = apolices._codigo(chave, tenant, apolice)
            if codigo not in ja_fechados:
                por_mes.setdefault(str(dia), set()).add(codigo)
    return {mes: sorted(codigos) for mes, codigos in sorted(por_mes.items()) if codigos}


def _instaveis(
    db: Session, tenant: UUID, falhas: list[str], conferida: bool, abertura: date
) -> list[str]:
    """Meses abertos com estorno instável (spec 052, regra 2), pelo código da conferência. Se ela
    não rodou até o fim, valem os da última coleta: a falha não pode soltar o mês."""
    for codigo in falhas:
        if codigo.startswith(conferencia.ESTORNO_INSTAVEL):
            return [f"{mes}-01" for mes in codigo.split()[1:]]
    if conferida and "conferencia_falhou" not in falhas:
        return []
    guardados = db.scalar(
        text("SELECT pendencias->:c FROM justos_coleta_config WHERE tenant_id=:t"),
        {"t": tenant, "c": conferencia.ESTORNO_INSTAVEL},
    )
    return [mes for mes in guardados or [] if mes >= str(abertura)]


def _manter_fechados(
    db: Session, tenant: UUID, apuracao: Apuracao, fechados: set[date]
) -> Apuracao:
    """Junta à apuração, que só tem os meses abertos, os fechados com os números que já estão no
    banco: os oficiais ou, sem publicação, os da posição vigente do portal. Sem nenhum dos dois não
    há o que manter, e a coleta recusa."""
    dias, meses = list(apuracao.dias), list(apuracao.meses)
    for mes in sorted(fechados):
        payload = db.scalar(
            text("""
            SELECT i.payload FROM justos_renda_importacoes i
              LEFT JOIN justos_renda_competencias c ON c.tenant_id=i.tenant_id
                   AND c.importacao_id=i.id AND c.competencia=:m
             WHERE i.tenant_id=:t AND i.payload->'months' @> CAST(:tem AS jsonb)
               AND (c.importacao_id IS NOT NULL OR i.ativa AND i.origem='portal')
             ORDER BY c.importacao_id IS NULL LIMIT 1"""),
            {"t": tenant, "m": mes, "tem": json.dumps([{"month": str(mes)}])},
        )
        if payload is None:
            raise FalhaLista(next(iter(apuracao.defeitos.values())))
        meses += [MesJustos(**m) for m in payload["months"] if m["month"] == str(mes)]
        dias += [DiaJustos(**d) for d in payload["days"] if d["date"][:7] == f"{mes:%Y-%m}"]
    return replace(
        apuracao,
        dias=sorted(dias, key=lambda d: d.date),
        meses=sorted(meses, key=lambda m: m.month),
    )


def _gravar(
    engine: Engine, tenant: UUID, titular: UUID, por: UUID, extratos: list[Extrato],
    apuracao: Apuracao, lista: apolices.Lista | None,
    situacoes: prova.Situacoes | None, contagens: PendenciasJustos,
    a_conferir: dict[str, list[str]], segura: str | None, agora: datetime,
) -> tuple[int, str | None, str | None, list[str]]:  # fmt: skip
    """Grava e, com a automática ativa, publica: tudo ou nada. O detalhe por corretora é à parte:
    se falhar, ou se um mês fechado não somar o oficial, fica o motivo. Devolve
    quantos meses pulou, a falha do detalhe, a dos cancelamentos e as da prova e da conferência. De
    `segura` em diante nenhum mês fecha com esta leitura."""
    hoje = agora.astimezone(FUSO).date()
    with Session(engine) as db, db.begin():
        db.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:k,0))"), {"k": f"justos:{tenant}"}
        )
        abertura = abertura_justos(db, tenant)
        # Com defeito em mês antigo, nenhum mês fechado sai desta leitura (regra 15).
        fechados = {
            e.mes for e in extratos if apuracao.defeitos and METAS_DESDE <= e.mes < abertura
        }
        abertos = [e for e in extratos if e.mes not in fechados]
        apuracao, falha_apolices, conferida = apolices.aplicar(
            db, tenant, titular, extratos, apuracao, lista, agora, abertura, fechados
        )
        detalhes = _detalhar(abertos, apuracao)
        if fechados:
            apuracao = _manter_fechados(db, tenant, apuracao, fechados)
        pacote = montar_pacote(apuracao, hoje, agora)
        try:
            ident = gravar(
                Contexto(db, tenant, por, None, True, pacote.end), titular, pacote, "portal"
            )
        except HTTPException as recusa:
            mudou = recusa.detail == CONFIGURACAO_MUDOU
            raise FalhaLista("configuracao_mudou" if mudou else "posicao_recusada") from None
        if conferida:
            db.execute(
                text(
                    "UPDATE justos_renda_importacoes SET com_apolices=true"
                    " WHERE tenant_id=:t AND id=:i"
                ),
                {"t": tenant, "i": ident},
            )
        # Antes de publicar: a prova é o que o segundo cálculo lê. Nenhum dos dois muda valor.
        falhas_prova = prova.guardar(
            db, tenant, ident, extratos, apuracao.defeitos, agora, falha_apolices, situacoes
        )
        falhas_prova += conferencia.conferir(
            db, tenant, ident, agora, conferida, lambda: _ativas(tenant, lista), a_conferir
        )
        instaveis = _instaveis(db, tenant, falhas_prova, conferida, abertura)
        segura = min(filter(None, (segura, *instaveis)), default=None)
        db.execute(
            # A leitura repetida volta com o mesmo id: grava também quando nada mais segura.
            text(
                "UPDATE justos_renda_importacoes SET segura_desde=:s WHERE tenant_id=:t AND id=:i"
            ),
            {"t": tenant, "i": ident, "s": segura},
        )
        try:
            puladas = db.scalar(
                text("SELECT justos_renda_publicar_meses(:t,:u,:i,true)"),
                {"t": tenant, "u": por, "i": ident},
            )
        except SQLAlchemyError:
            raise FalhaLista("publicacao_falhou") from None
        segunda_fonte.comparar(
            db, tenant, ident, agora, extratos, apuracao, situacoes, pacote.months
        )
        falha_detalhe = detalhes if isinstance(detalhes, str) else None
        if not isinstance(detalhes, str):
            try:
                with db.begin_nested():
                    falha_detalhe = gravar_detalhes(
                        db, tenant, detalhes, abertura, abertura_justos(db, tenant)
                    )
            except SQLAlchemyError:
                falha_detalhe = "falha_banco"
            except Exception:  # noqa: BLE001 — o detalhe nunca derruba a coleta total
                falha_detalhe = "falha_no_detalhe"
        db.execute(
            text(
                "UPDATE justos_coleta_config SET ultima_coleta_em=now(), falha=NULL,"
                " pendencias=CAST(:p AS jsonb), meses_pulados=CAST(:m AS jsonb),"
                " corretoras_falha=:d,apolices_falha=:a"
                " WHERE tenant_id=:t"
            ),
            {
                "t": tenant,
                "p": json.dumps(
                    contagens.model_dump()
                    | {"defeitos": {str(m): c for m, c in apuracao.defeitos.items()}}
                    | {"a_conferir": a_conferir, "segura_desde": segura}
                    | {conferencia.ESTORNO_INSTAVEL: instaveis}
                    | {"ilegiveis": [str(m) for m in apuracao.ilegiveis]}
                ),
                "d": falha_detalhe,
                "a": falha_apolices,
                "m": None if puladas is None else json.dumps(puladas),
            },
        )
    return len(puladas or {}), falha_detalhe, falha_apolices, falhas_prova


def _ativas(tenant: UUID, lista: apolices.Lista | None) -> set[str] | None:
    chave = apolices.segredo()
    if lista is None or chave is None:
        return None
    return {apolices._codigo(chave, tenant, a) for a, s in lista.items() if s == "ativa"}


def _detalhar(extratos: list[Extrato], apuracao: Apuracao) -> list[Detalhe] | str:
    try:
        return detalhar(extratos, apuracao)
    except FalhaLista as falha:
        return str(falha)
    except Exception:  # noqa: BLE001 — o detalhe nunca derruba a coleta total
        return "falha_no_detalhe"


def _segue_aberto(engine: Engine, tenant: UUID) -> str:
    """Complemento do aviso quando um mês que já passou espera uma coleta conferida."""
    hoje = datetime.now(UTC).astimezone(FUSO).date()
    with Session(engine) as db:
        aberta = abertura_justos(db, tenant)
    return (
        f" O mês {aberta:%m/%Y} continua aberto até uma coleta conferida."
        if aberta < hoje.replace(day=1)
        else ""
    )


def _avisar_preso(engine: Engine, tenant: UUID) -> None:
    """A coleta concluiu do primeiro dia útil em diante e o mês passado não fechou: falta algo que
    só o editor resolve. Um aviso só por mês preso."""
    hoje = datetime.now(UTC).astimezone(FUSO).date()
    mes = hoje.replace(day=1)
    with Session(engine) as db:
        aberta = abertura_justos(db, tenant)
        util = db.scalar(text("SELECT justos_primeiro_dia_util(:m)"), {"m": mes})
    if aberta < mes and hoje >= util:
        avisar(
            engine, tenant, ROBO, "mes_preso",
            f"Justos: a leitura foi gravada, mas o mês {aberta:%m/%Y} passou do primeiro dia útil "
            "sem fechar. O motivo está na tela da Justos.",
            chave=f"justos_mes_preso {aberta:%Y-%m}", desde=datetime.min.replace(tzinfo=UTC),
        )  # fmt: skip


def _avisar_defeitos(engine: Engine, tenant: UUID, defeitos: dict[str, str]) -> None:
    """Defeito antigo não se resolve sozinho: um aviso só por conjunto de meses e motivos."""
    codigos = " ".join(f"{mes[:7]}:{c.split()[0]}" for mes, c in sorted(defeitos.items()))
    print(f"justos_renda: meses com defeito {codigos}")
    avisar(
        engine, tenant, ROBO, "justos_mes_antigo",
        "\n".join(f"{d.competencia:%m/%Y}: {d.motivo}" for d in com_defeito(defeitos)),
        chave=codigos, desde=datetime.min.replace(tzinfo=UTC),
    )  # fmt: skip


def _avisar_a_conferir(engine: Engine, tenant: UUID, a_conferir: dict[str, int]) -> None:
    """A venda fica fora das Metas até alguém decidir: um aviso só por conjunto de meses."""
    avisar(
        engine, tenant, ROBO, "justos_a_conferir",
        "\n".join(f"{date.fromisoformat(mes):%m/%Y}: {n}" for mes, n in a_conferir.items()),
        chave=" ".join(f"{mes[:7]}:{n}" for mes, n in a_conferir.items()),
        desde=datetime.min.replace(tzinfo=UTC),
    )  # fmt: skip


def _coletar(
    engine: Engine, tenant: UUID, titular: UUID, por: UUID, prazo: float
) -> tuple[
    PendenciasJustos, dict[str, str], dict[str, int], int, str | None, str | None, list[str]
]:
    agora = datetime.now(UTC)
    hoje = agora.astimezone(FUSO).date()
    with Session(engine) as db:
        abertura = abertura_justos(db, tenant)
    extratos, lista, situacoes = _ler_portal(
        engine,
        tenant,
        hoje,
        com_lista=apolices.segredo() is not None,
        abertura=abertura,
        prazo=prazo,
    )
    with Session(engine) as db:
        guardadas, nenhuma_conhecida = _emissoes_guardadas(db, tenant, extratos)
        apuracao = apurar(extratos, hoje, abertura, guardadas)
        # Com alguma emissão lida, `apolices.aplicar` percebe a troca e não deixa o mês fechar.
        if nenhuma_conhecida and apuracao.a_conferir and not apuracao.emissoes:
            raise FalhaLista("segredo_mudou")
        a_conferir = _a_conferir(db, tenant, extratos, apuracao, abertura)
    # Fechado sem ela, o mês não a recebe mais, nem com o portal corrigido.
    segura = min((mes for mes in a_conferir if mes >= str(abertura)), default=None)
    quantas = {mes: len(codigos) for mes, codigos in a_conferir.items()}
    contagens = pendencias(apuracao, hoje).model_copy(
        update={"mensais_a_conferir": sum(quantas.values())}
    )
    defeitos = {str(mes): codigo for mes, codigo in apuracao.defeitos.items()}
    return (
        contagens,
        defeitos,
        quantas,
        *_gravar(
            engine,
            tenant,
            titular,
            por,
            extratos,
            apuracao,
            lista,
            situacoes,
            contagens,
            a_conferir,
            segura,
            agora,
        ),
    )


def rodar(engine: Engine, tenant: UUID, prazo: float = math.inf) -> bool:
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
            contagens, defeitos, a_conferir, pulados, sem_detalhe, sem_apolices, sem_prova = (
                _coletar(engine, tenant, titular, por, prazo)
            )
        except FalhaLista as erro:
            falha = str(erro)
        except SQLAlchemyError:
            falha = "falha_banco"
        except Exception:  # noqa: BLE001 — a mensagem pode trazer dado do portal: só o código
            falha = "falha_na_coleta"
        else:
            # A contagem das sem linha não passa por aqui: `apolices.aplicar` a grava à parte.
            resumo = contagens.model_dump_json(exclude={"anuais_sem_linha"})
            print(f"justos_renda: concluida {resumo}")
            if defeitos:
                _avisar_defeitos(engine, tenant, defeitos)
            if a_conferir:
                _avisar_a_conferir(engine, tenant, a_conferir)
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
            if sem_apolices:
                print(f"justos_renda: cancelamentos falha {sem_apolices}")
                avisar(
                    engine, tenant, ROBO, "justos_apolices",
                    texto_falha(sem_apolices) + _segue_aberto(engine, tenant),
                )  # fmt: skip
            else:
                _avisar_preso(engine, tenant)
            for codigo in sem_prova:
                print(f"justos_renda: prova falha {codigo}")
                if codigo.startswith(conferencia.ESTORNO_INSTAVEL):
                    # Espera uma pessoa conferir: um aviso só por conjunto de meses.
                    avisar(
                        engine, tenant, ROBO, "justos_apolices", texto_falha(codigo),
                        chave=codigo, desde=datetime.min.replace(tzinfo=UTC),
                    )  # fmt: skip
                elif codigo.startswith("prova_perdida"):
                    # O arquivo não volta sozinho: um aviso só por conjunto de meses.
                    avisar(
                        engine, tenant, ROBO, "justos_prova", texto_falha(codigo),
                        chave=codigo, desde=datetime.min.replace(tzinfo=UTC),
                    )  # fmt: skip
                else:
                    avisar(engine, tenant, ROBO, "justos_prova", texto_falha(codigo))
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
        texto = texto_falha(falha) + _segue_aberto(engine, tenant)
        if login and codigo_email.ligado():
            avisar_login_unico(engine, tenant, "justos", f"Justos: {texto}")
        else:
            avisar(engine, tenant, ROBO, "justos_login" if login else "justos_falha", texto)
    except SQLAlchemyError:
        print("justos_renda: falha falha_banco")
    return False
