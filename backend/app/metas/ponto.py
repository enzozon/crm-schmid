"""/ponto (spec 021c): batidas com teto de 16 h, correção pelo editor, banco de horas encadeado,
exportação XLSX sanitizada e espelho mensal com aceite do titular.

Identidade só pelo banco (app_current_usuario / app_current_editor_metas). A RLS (0039) já
limita tudo a titular ou editor; aqui ficam os 403 de perfil e os 404 por ID. Escritas de um
membro são serializadas por ponto_lock e deduplicadas por (ator, request_id)."""

import calendar
import hashlib
import io
import json
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from openpyxl import Workbook
from pydantic import AwareDatetime, BaseModel, ConfigDict, StringConstraints
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.auth.deps import DbDep, erros_de_negocio, exige_papel
from app.base_corretores.dias_uteis import feriados_nacionais

router = APIRouter(
    prefix="/ponto",
    tags=["ponto"],
    dependencies=[Depends(exige_papel("gestor", "administrativo", "comercial"))],
    responses={401: {}, 403: {}},
)

FUSO = ZoneInfo("America/Sao_Paulo")
TETO = timedelta(hours=16)
VERSAO_PROJECAO = 1
_ERROS_SQL = {
    "23505": (409, "Registro de ponto duplicado"),
    "23514": (422, "Sequência de horários impossível"),
    "23503": (422, "Membro inválido"),
}

RequestId = Annotated[str, StringConstraints(min_length=8, max_length=80, pattern=r"^[\w.:-]+$")]
Justificativa = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
]
Competencia = Annotated[str, StringConstraints(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")]
Acao = Literal["entrada", "saida_almoco", "volta_almoco", "saida"]
_COLUNA = {
    "saida_almoco": "almoco_saida_em",
    "volta_almoco": "almoco_volta_em",
    "saida": "saida_em",
}

# Segundos trabalhados de uma jornada fechada (igual a ponto_semanas, 0039).
_SEGUNDOS = (
    "CASE WHEN j.saida_em IS NULL THEN NULL ELSE greatest(0,"
    " extract(epoch FROM j.saida_em - j.entrada_em)::bigint"
    " - CASE WHEN j.almoco_volta_em IS NOT NULL"
    "        THEN extract(epoch FROM j.almoco_volta_em - j.almoco_saida_em)::bigint"
    "        WHEN j.almoco_fallback THEN 3600 ELSE 0 END) END"
)
_JORNADA = (
    "SELECT j.id, j.usuario_id AS membro_id, j.data_trabalho, j.entrada_em, j.almoco_saida_em,"
    " j.almoco_volta_em, j.saida_em, j.versao, j.origem, j.justificativa,"
    " (j.saida_em IS NULL) AS aberta,"
    " (j.saida_em IS NULL AND now() - j.entrada_em > interval '16 hours') AS estourada,"
    f" {_SEGUNDOS} AS segundos FROM ponto_jornadas j"
)


class Jornada(BaseModel):
    id: uuid.UUID
    membro_id: uuid.UUID
    data_trabalho: date
    entrada_em: datetime
    almoco_saida_em: datetime | None
    almoco_volta_em: datetime | None
    saida_em: datetime | None
    versao: int
    origem: str
    justificativa: str | None
    aberta: bool
    estourada: bool  # aberta há mais de 16 h: fechamento pendente de correção do editor
    segundos: int | None


class Referencia(BaseModel):
    data: date
    entrada: str
    almoco_saida: str | None
    almoco_volta: str | None
    saida: str


class Presenca(BaseModel):
    membro_id: uuid.UUID
    jornadas: list[Jornada]
    referencias: list[Referencia]  # só datas sem ponto real; nunca entram no saldo
    pendentes: int


class Dia(BaseModel):
    data: date
    util: bool  # seg-sex, exceto feriado nacional
    vigente: bool
    segundos: int


class Semana(BaseModel):
    semana: date
    fim: date
    trabalhado: int
    esperado: int
    delta: int
    saldo_abertura: int
    saldo_final: int
    dias: list[Dia]


class DiaSemBatida(BaseModel):
    data: date
    decisao: Literal["abonado", "falta"] | None  # None: a justificar, fora do saldo
    motivo: str | None


class Banco(BaseModel):
    membro_id: uuid.UUID
    saldo_atual: int
    semanas: list[Semana]
    a_justificar: int
    sem_batida: list[DiaSemBatida]  # até ontem, desde o início do ponto (não só o período)


class Participante(BaseModel):
    membro_id: uuid.UUID
    nome: str
    active_from: date | None
    active_until: date | None
    ativo: bool
    pendentes: int
    a_justificar: int


class JornadaLonga(BaseModel):
    id: uuid.UUID
    membro_id: uuid.UUID
    nome: str
    data_trabalho: date
    entrada_em: datetime
    saida_em: datetime


class Evento(BaseModel):
    id: int
    jornada_id: uuid.UUID
    data_trabalho: date
    acao: str
    versao: int
    origem: str
    ator_id: uuid.UUID | None
    motivo: str | None
    antes: dict[str, Any] | None
    depois: dict[str, Any] | None
    em: datetime


class Fechamento(BaseModel):
    id: uuid.UUID
    membro_id: uuid.UUID | None
    competencia: str
    revisao: int
    origem: str
    documento: dict[str, Any]
    segundos_trabalhados: int
    saldo_semanal_segundos: int
    solicitado_em: datetime
    assinado_por: uuid.UUID | None
    assinado_em: datetime | None
    reaberto_em: datetime | None
    vigente: bool  # revisão mais recente e não reaberta: é a que o titular aceita


class Marcacao(BaseModel):
    model_config = ConfigDict(extra="forbid")
    acao: Acao
    request_id: RequestId
    versao_esperada: int | None = None  # None na entrada; a versão da jornada aberta nas demais


class Correcao(BaseModel):
    """Lançamento manual (sem jornada_id) ou correção de uma jornada, só pelo editor."""

    model_config = ConfigDict(extra="forbid")
    request_id: RequestId
    membro_id: uuid.UUID
    jornada_id: uuid.UUID | None = None
    versao_esperada: int | None = None
    entrada_em: AwareDatetime
    almoco_saida_em: AwareDatetime | None = None
    almoco_volta_em: AwareDatetime | None = None
    saida_em: AwareDatetime
    justificativa: Justificativa


class DecisaoDia(BaseModel):
    model_config = ConfigDict(extra="forbid")
    membro_id: uuid.UUID
    data: date
    decisao: Literal["abonado", "falta"]
    motivo: Justificativa


class PedidoFechamento(BaseModel):
    model_config = ConfigDict(extra="forbid")
    membro_id: uuid.UUID
    competencia: Competencia


@contextmanager
def _erros_ponto() -> Iterator[None]:
    with erros_de_negocio():
        try:
            yield
        except DBAPIError as erro:
            traducao = _ERROS_SQL.get(getattr(erro.orig, "sqlstate", None) or "")
            if traducao is None:
                raise
            raise HTTPException(*traducao) from None


def _identidade(db: Session) -> tuple[uuid.UUID, uuid.UUID, bool, date]:
    linha = db.execute(
        text(
            "SELECT app_current_tenant() AS tenant, app_current_usuario() AS u,"
            " app_current_editor_metas() AS e,"
            " (now() AT TIME ZONE 'America/Sao_Paulo')::date AS hoje"
        )
    ).one()
    return linha.tenant, linha.u, bool(linha.e), linha.hoje


def _membro(db: Session, eu: uuid.UUID, editor: bool, membro_id: uuid.UUID | None) -> uuid.UUID:
    if membro_id is None or membro_id == eu:
        return eu
    if not editor:
        raise HTTPException(403, detail="Só o editor consulta o ponto de outra pessoa")
    existe = db.execute(
        text("SELECT 1 FROM usuarios WHERE id = :m AND NOT sistema AND papel <> 'corretor'"),
        {"m": membro_id},
    ).first()
    if existe is None:
        raise HTTPException(404, detail="Membro não encontrado")
    return membro_id


def _jornada(db: Session, filtro: str, params: dict[str, Any], lock: bool = False) -> Any:
    sql = f"{_JORNADA} WHERE {filtro}" + (" FOR UPDATE OF j" if lock else "")
    return db.execute(text(sql), params).mappings().first()


def _dump(linha: Any) -> dict[str, Any]:
    return Jornada.model_validate(dict(linha)).model_dump(mode="json")


def _hash(dados: BaseModel) -> str:
    corpo = dados.model_dump(mode="json", exclude={"request_id"})
    return hashlib.sha256(json.dumps(corpo, sort_keys=True).encode()).hexdigest()


def _repetido(db: Session, eu: uuid.UUID, dados: Marcacao | Correcao) -> Jornada | None:
    """Mesmo (ator, request_id): pedido igual devolve o resultado gravado; diferente é 409."""
    anterior = db.execute(
        text(
            "SELECT pedido_hash, depois FROM ponto_eventos WHERE ator_id = :a AND request_id = :r"
        ),
        {"a": eu, "r": dados.request_id},
    ).first()
    if anterior is None:
        return None
    if anterior.pedido_hash != _hash(dados):
        raise HTTPException(409, detail="request_id já usado com outro pedido")
    return Jornada.model_validate(anterior.depois)


def _vigente(db: Session, tenant: uuid.UUID, membro: uuid.UUID, dia: date) -> bool:
    return bool(
        db.execute(
            text(
                "SELECT EXISTS (SELECT 1 FROM ponto_vigencias(:t, :m)"
                " WHERE CAST(:d AS date) BETWEEN de AND ate)"
            ),
            {"t": tenant, "m": membro, "d": dia},
        ).scalar()
    )


def _evento(
    db: Session,
    tenant: uuid.UUID,
    eu: uuid.UUID,
    dados: Marcacao | Correcao,
    acao: str,
    antes: dict[str, Any] | None,
    depois: Any,
    motivo: str | None = None,
) -> Jornada:
    final = _dump(depois)
    db.execute(
        text(
            "INSERT INTO ponto_eventos (tenant_id, usuario_id, jornada_id, data_trabalho, acao,"
            " versao, origem, ator_id, request_id, pedido_hash, motivo, antes, depois)"
            " VALUES (:t, :m, :j, :d, :acao, :v, :o, :a, :r, :h, :motivo,"
            " CAST(:antes AS jsonb), CAST(:depois AS jsonb))"
        ),
        {
            "t": tenant,
            "m": depois["membro_id"],
            "j": depois["id"],
            "d": depois["data_trabalho"],
            "acao": acao,
            "v": depois["versao"],
            "o": depois["origem"],
            "a": eu,
            "r": dados.request_id,
            "h": _hash(dados),
            "motivo": motivo,
            "antes": None if antes is None else json.dumps(antes),
            "depois": json.dumps(final),
        },
    )
    return Jornada.model_validate(final)


def _competencias_afetadas(dia: date) -> set[date]:
    """M_batida e, se a semana ISO de `dia` termina no mês seguinte, M_domingo."""
    domingo = dia + timedelta(days=6 - dia.weekday())
    return {dia.replace(day=1), domingo.replace(day=1)}


def _reabrir(db: Session, membro: uuid.UUID, dias: set[date]) -> None:
    competencias = sorted({c for d in dias for c in _competencias_afetadas(d)})
    db.execute(
        text(
            "UPDATE ponto_fechamentos f SET reaberto_em = now()"
            " WHERE f.usuario_id = :m AND f.competencia = ANY(:c) AND f.reaberto_em IS NULL"
            "   AND f.anonimizado_em IS NULL AND f.revisao = (SELECT max(g.revisao)"
            "     FROM ponto_fechamentos g WHERE g.tenant_id = f.tenant_id"
            "      AND g.usuario_id = f.usuario_id AND g.competencia = f.competencia)"
        ),
        {"m": membro, "c": competencias},
    )


# --- batidas e correções ---


@router.post("/marcacoes", responses={409: {}, 422: {}})
def marcar(dados: Marcacao, db: DbDep) -> Jornada:
    tenant, eu, _editor, hoje = _identidade(db)
    with _erros_ponto():
        db.execute(text("SELECT ponto_lock(:t, :u)"), {"t": tenant, "u": eu})
        repetido = _repetido(db, eu, dados)
        if repetido is not None:
            return repetido
        aberta = _jornada(
            db,
            "j.usuario_id = :u AND j.saida_em IS NULL ORDER BY j.entrada_em DESC LIMIT 1",
            {"u": eu},
            lock=True,
        )
        if dados.acao == "entrada":
            if not _vigente(db, tenant, eu, hoje):
                raise HTTPException(403, detail="Fora da vigência do ponto")
            if dados.versao_esperada is not None:
                raise HTTPException(409, detail="Versão desatualizada")
            if aberta is not None and not (aberta["estourada"] and hoje > aberta["data_trabalho"]):
                raise HTTPException(409, detail="Já existe jornada aberta")
            if _jornada(db, "j.usuario_id = :u AND j.data_trabalho = :d", {"u": eu, "d": hoje}):
                raise HTTPException(409, detail="Já existe jornada nesta data")
            [novo_id] = db.execute(
                text(
                    "INSERT INTO ponto_jornadas (tenant_id, usuario_id, data_trabalho, entrada_em,"
                    " origem, criado_por, atualizado_por)"
                    " VALUES (:t, :u, :d, now(), 'batida', :u, :u) RETURNING id"
                ),
                {"t": tenant, "u": eu, "d": hoje},
            ).one()
            depois = _jornada(db, "j.id = :i", {"i": novo_id})
            return _evento(db, tenant, eu, dados, "entrada", None, depois)

        if aberta is None:
            raise HTTPException(409, detail="Nenhuma jornada aberta")
        if not _vigente(db, tenant, eu, aberta["data_trabalho"]):
            raise HTTPException(403, detail="Fora da vigência do ponto")
        if aberta["estourada"]:
            raise HTTPException(409, detail="Jornada aberta há mais de 16 h: peça correção")
        if dados.versao_esperada != aberta["versao"]:
            raise HTTPException(409, detail="Versão desatualizada")
        sequencia_ok = {
            "saida_almoco": aberta["almoco_saida_em"] is None,
            "volta_almoco": aberta["almoco_saida_em"] is not None
            and aberta["almoco_volta_em"] is None,
            "saida": aberta["almoco_saida_em"] is None or aberta["almoco_volta_em"] is not None,
        }[dados.acao]
        if not sequencia_ok:
            raise HTTPException(409, detail="Batida fora de sequência")
        coluna = _COLUNA[dados.acao]
        db.execute(
            text(
                f"UPDATE ponto_jornadas SET {coluna} = now(), versao = versao + 1,"
                " atualizado_por = :u WHERE id = :i"
            ),
            {"u": eu, "i": aberta["id"]},
        )
        depois = _jornada(db, "j.id = :i", {"i": aberta["id"]})
        return _evento(db, tenant, eu, dados, dados.acao, _dump(aberta), depois)


def _validar_horarios(dados: Correcao, agora: datetime) -> None:
    almoco = (dados.almoco_saida_em, dados.almoco_volta_em)
    if (almoco[0] is None) != (almoco[1] is None):
        raise HTTPException(422, detail="Informe saída e volta do almoço juntas")
    instantes = [dados.entrada_em, *(a for a in almoco if a is not None), dados.saida_em]
    if any(b <= a for a, b in zip(instantes, instantes[1:], strict=False)):
        raise HTTPException(422, detail="Sequência de horários impossível")
    if dados.saida_em > agora:
        raise HTTPException(422, detail="Horário no futuro")
    if dados.saida_em - dados.entrada_em > TETO:
        raise HTTPException(422, detail="Jornada acima de 16 h")


@router.post("/correcoes", responses={404: {}, 409: {}, 422: {}})
def corrigir(dados: Correcao, db: DbDep) -> Jornada:
    tenant, eu, editor, _hoje = _identidade(db)
    if not editor:
        raise HTTPException(403, detail="Só o editor lança ou corrige ponto")
    membro = _membro(db, eu, editor, dados.membro_id)
    agora: datetime = db.execute(text("SELECT now()")).scalar_one()
    _validar_horarios(dados, agora)
    data = dados.entrada_em.astimezone(FUSO).date()
    with _erros_ponto():
        db.execute(text("SELECT ponto_lock(:t, :u)"), {"t": tenant, "u": membro})
        repetido = _repetido(db, eu, dados)
        if repetido is not None:
            return repetido
        desde = db.execute(
            text("SELECT desde FROM ponto_saldo_ancora WHERE usuario_id = :m"), {"m": membro}
        ).scalar()
        if desde is not None and data < desde:
            raise HTTPException(409, detail="Período já consolidado")
        antes = None
        if dados.jornada_id is not None:
            antes = _jornada(db, "j.id = :i", {"i": dados.jornada_id}, lock=True)
            if antes is None:
                raise HTTPException(404, detail="Jornada não encontrada")
            if antes["membro_id"] != membro:
                raise HTTPException(422, detail="Jornada de outro membro")
            if dados.versao_esperada != antes["versao"]:
                raise HTTPException(409, detail="Versão desatualizada")
            if data != antes["data_trabalho"]:
                raise HTTPException(422, detail="Correção não muda a data de trabalho")
            if (
                antes["entrada_em"],
                antes["almoco_saida_em"],
                antes["almoco_volta_em"],
                antes["saida_em"],
            ) == (dados.entrada_em, dados.almoco_saida_em, dados.almoco_volta_em, dados.saida_em):
                raise HTTPException(422, detail="Correção sem mudança")
        elif dados.versao_esperada is not None:
            raise HTTPException(409, detail="Versão desatualizada")
        outra = {"m": membro, "i": dados.jornada_id, "d": data}
        if _jornada(
            db, "j.usuario_id = :m AND j.data_trabalho = :d AND j.id IS DISTINCT FROM :i", outra
        ):
            raise HTTPException(409, detail="Já existe jornada nesta data")
        sobreposta = db.execute(
            text(
                "SELECT 1 FROM ponto_jornadas j WHERE j.usuario_id = :m"
                " AND j.id IS DISTINCT FROM :i AND tstzrange(j.entrada_em,"
                "   coalesce(j.saida_em, j.entrada_em + interval '16 hours'))"
                "   && tstzrange(:e, :s)"
            ),
            {**outra, "e": dados.entrada_em, "s": dados.saida_em},
        ).first()
        if sobreposta is not None:
            raise HTTPException(409, detail="Jornada sobreposta a outra")
        horarios = {
            "e": dados.entrada_em,
            "as": dados.almoco_saida_em,
            "av": dados.almoco_volta_em,
            "s": dados.saida_em,
            "j": dados.justificativa,
            "u": eu,
            "d": data,
        }
        if antes is None:
            [jornada_id] = db.execute(
                text(
                    "INSERT INTO ponto_jornadas (tenant_id, usuario_id, data_trabalho, entrada_em,"
                    " almoco_saida_em, almoco_volta_em, saida_em, origem, justificativa,"
                    " criado_por, atualizado_por) VALUES (:t, :m, :d, :e, :as, :av, :s,"
                    " 'manual', :j, :u, :u) RETURNING id"
                ),
                {**horarios, "t": tenant, "m": membro},
            ).one()
        else:
            jornada_id = antes["id"]
            db.execute(
                text(
                    "UPDATE ponto_jornadas SET entrada_em = :e, almoco_saida_em = :as,"
                    " almoco_volta_em = :av, saida_em = :s, origem = 'correcao',"
                    " justificativa = :j, atualizado_por = :u, versao = versao + 1"
                    " WHERE id = :i"
                ),
                {**horarios, "i": jornada_id},
            )
        _reabrir(db, membro, {data})
        depois = _jornada(db, "j.id = :i", {"i": jornada_id})
        acao = "manual" if antes is None else "correcao"
        return _evento(
            db,
            tenant,
            eu,
            dados,
            acao,
            None if antes is None else _dump(antes),
            depois,
            dados.justificativa,
        )


@router.post("/dias-sem-batida", responses={404: {}, 422: {}})
def decidir_dia(dados: DecisaoDia, db: DbDep) -> DiaSemBatida:
    """Editor decide o dia útil sem batida: abonado não gera hora devida; falta desconta 8h24.
    Cada decisão é uma linha nova; vale a última."""
    tenant, eu, editor, hoje = _identidade(db)
    if not editor:
        raise HTTPException(403, detail="Só o editor decide dia sem batida")
    membro = _membro(db, eu, editor, dados.membro_id)
    with _erros_ponto():
        db.execute(text("SELECT ponto_lock(:t, :u)"), {"t": tenant, "u": membro})
        dias = {d.data: d for d in _sem_batida(db, tenant, membro, hoje - timedelta(days=1))}
        atual = dias.get(dados.data)
        if atual is None:
            raise HTTPException(422, detail="A data não é um dia útil sem batida")
        novo = DiaSemBatida(data=dados.data, decisao=dados.decisao, motivo=dados.motivo)
        if novo == atual:
            return atual
        db.execute(
            text(
                "INSERT INTO ponto_dias_decisoes (tenant_id, usuario_id, data, decisao, motivo,"
                " decidido_por) VALUES (:t, :m, :d, :decisao, :motivo, :u)"
            ),
            {"t": tenant, "m": membro, "u": eu, "d": dados.data, "decisao": dados.decisao,
             "motivo": dados.motivo},
        )  # fmt: skip
        if "falta" in (atual.decisao, novo.decisao) and atual.decisao != novo.decisao:
            _reabrir(db, membro, {dados.data})  # só a falta muda as horas devidas
    return novo


# --- leitura ---


def _periodo(de: date | None, ate: date | None, hoje: date) -> tuple[date, date]:
    ate = ate or hoje
    de = de or ate.replace(day=1)
    if de > ate or (ate - de).days > 400:
        raise HTTPException(422, detail="Período inválido")
    return de, ate


def _referencias(db: Session, membro: uuid.UUID, de: date, ate: date) -> list[Referencia]:
    linhas = db.execute(
        text(
            "SELECT r.data, to_char(r.entrada, 'HH24:MI') AS entrada,"
            " to_char(r.almoco_saida, 'HH24:MI') AS almoco_saida,"
            " to_char(r.almoco_volta, 'HH24:MI') AS almoco_volta,"
            " to_char(r.saida, 'HH24:MI') AS saida FROM ponto_jornadas_referencia r"
            " WHERE r.usuario_id = :m AND r.data BETWEEN :de AND :ate"
            "   AND NOT EXISTS (SELECT 1 FROM ponto_jornadas j"
            "     WHERE j.usuario_id = r.usuario_id AND j.data_trabalho = r.data)"
            " ORDER BY r.data"
        ),
        {"m": membro, "de": de, "ate": ate},
    ).mappings()
    return [Referencia.model_validate(dict(r)) for r in linhas]


@router.get("/presenca", responses={404: {}, 422: {}})
def presenca(
    db: DbDep,
    membro_id: uuid.UUID | None = None,
    de: date | None = None,
    ate: date | None = None,
) -> Presenca:
    _tenant, eu, editor, hoje = _identidade(db)
    membro = _membro(db, eu, editor, membro_id)
    de, ate = _periodo(de, ate, hoje)
    jornadas = [
        Jornada.model_validate(dict(j))
        for j in db.execute(
            text(
                f"{_JORNADA} WHERE j.usuario_id = :m AND j.data_trabalho BETWEEN :de AND :ate"
                " ORDER BY j.data_trabalho"
            ),
            {"m": membro, "de": de, "ate": ate},
        ).mappings()
    ]
    pendentes = db.execute(
        text(
            "SELECT count(*) FROM ponto_jornadas WHERE usuario_id = :m AND saida_em IS NULL"
            " AND now() - entrada_em > interval '16 hours'"
        ),
        {"m": membro},
    ).scalar_one()
    return Presenca(
        membro_id=membro,
        jornadas=jornadas,
        referencias=_referencias(db, membro, de, ate),
        pendentes=pendentes,
    )


def _semanas(db: Session, tenant: uuid.UUID, membro: uuid.UUID, ate: date) -> list[Any]:
    return list(
        db.execute(
            text("SELECT * FROM ponto_semanas(:t, :m, :ate)"),
            {"t": tenant, "m": membro, "ate": ate},
        ).mappings()
    )


def _vigencias(db: Session, tenant: uuid.UUID, membro: uuid.UUID) -> list[tuple[date, date]]:
    return [
        (v.de, v.ate or date.max)  # sem fim: 'infinity' não cabe em date do Python
        for v in db.execute(
            text("SELECT de, nullif(ate, 'infinity') AS ate FROM ponto_vigencias(:t, :m)"),
            {"t": tenant, "m": membro},
        )
    ]


def _sem_batida(db: Session, tenant: uuid.UUID, membro: uuid.UUID, ate: date) -> list[DiaSemBatida]:
    return [
        DiaSemBatida.model_validate(dict(d))
        for d in db.execute(
            text("SELECT * FROM ponto_dias_sem_batida(:t, :m, :ate)"),
            {"t": tenant, "m": membro, "ate": ate},
        ).mappings()
    ]


def _dia_util(dia: date) -> bool:
    return dia.weekday() < 5 and dia not in feriados_nacionais(dia.year)


def _dia_vigente(vigencias: list[tuple[date, date]], dia: date) -> bool:
    return any(de <= dia <= ate for de, ate in vigencias)


def _banco(
    db: Session, tenant: uuid.UUID, membro: uuid.UUID, de: date, ate: date, hoje: date
) -> Banco:
    semanas = _semanas(db, tenant, membro, ate)
    vigencias = _vigencias(db, tenant, membro)
    por_dia: dict[date, int] = {
        r.data_trabalho: int(r.segundos)
        for r in db.execute(
            text(
                f"SELECT j.data_trabalho, {_SEGUNDOS} AS segundos FROM ponto_jornadas j"
                " WHERE j.usuario_id = :m AND j.saida_em IS NOT NULL"
                "   AND j.data_trabalho BETWEEN :de AND :ate"
            ),
            {"m": membro, "de": de - timedelta(days=6), "ate": ate},
        )
    }
    saida = []
    for s in semanas:
        if s["semana"] + timedelta(days=6) < de:
            continue
        dias = [s["semana"] + timedelta(days=k) for k in range(7)]
        saida.append(
            Semana(
                semana=s["semana"],
                fim=dias[-1],
                trabalhado=s["trabalhado"],
                esperado=s["esperado"],
                delta=s["delta"],
                saldo_abertura=s["saldo_abertura"],
                saldo_final=s["saldo_final"],
                dias=[
                    Dia(
                        data=d,
                        util=_dia_util(d),
                        vigente=_dia_vigente(vigencias, d),
                        segundos=por_dia.get(d, 0),
                    )
                    for d in dias
                    if d <= ate
                ],
            )
        )
    saldo = semanas[-1]["saldo_final"] if semanas else 0
    sem_batida = _sem_batida(db, tenant, membro, min(ate, hoje - timedelta(days=1)))
    return Banco(
        membro_id=membro,
        saldo_atual=saldo,
        semanas=saida,
        a_justificar=sum(d.decisao is None for d in sem_batida),
        sem_batida=sem_batida,
    )


@router.get("/banco", responses={404: {}, 422: {}})
def banco(
    db: DbDep,
    membro_id: uuid.UUID | None = None,
    de: date | None = None,
    ate: date | None = None,
) -> Banco:
    tenant, eu, editor, hoje = _identidade(db)
    membro = _membro(db, eu, editor, membro_id)
    de, ate = _periodo(de, ate, hoje)
    return _banco(db, tenant, membro, de, ate, hoje)


@router.get("/participantes")
def participantes(db: DbDep) -> list[Participante]:
    """Editor: ativos e ex-participantes dos últimos 5 anos; demais: só a própria pessoa."""
    tenant, eu, editor, hoje = _identidade(db)
    if editor:
        linhas = db.execute(
            text(
                "SELECT u.id, u.nome FROM usuarios u WHERE EXISTS (SELECT 1 FROM metas_vigencias v"
                " WHERE v.usuario_id = u.id AND v.tipo = 'ponto'"
                "   AND coalesce(v.active_until, 'infinity') >= CAST(:h AS date)"
                "       - interval '5 years') ORDER BY u.nome, u.id"
            ),
            {"h": hoje},
        ).all()
    else:
        linhas = db.execute(text("SELECT id, nome FROM usuarios WHERE id = :u"), {"u": eu}).all()
    saida = []
    for linha in linhas:
        vigencias = _vigencias(db, tenant, linha.id)
        if not vigencias and not editor:
            continue
        pendentes = db.execute(
            text(
                "SELECT count(*) FROM ponto_jornadas WHERE usuario_id = :m AND saida_em IS NULL"
                " AND now() - entrada_em > interval '16 hours'"
            ),
            {"m": linha.id},
        ).scalar_one()
        sem_batida = _sem_batida(db, tenant, linha.id, hoje - timedelta(days=1))
        ultima = vigencias[-1] if vigencias else None
        saida.append(
            Participante(
                membro_id=linha.id,
                nome=linha.nome,
                active_from=vigencias[0][0] if vigencias else None,
                active_until=None if ultima is None or ultima[1] == date.max else ultima[1],
                ativo=_dia_vigente(vigencias, hoje),
                pendentes=pendentes,
                a_justificar=sum(d.decisao is None for d in sem_batida),
            )
        )
    return saida


@router.get("/jornadas-longas")
def jornadas_longas(db: DbDep) -> list[JornadaLonga]:
    """Aviso ao editor: jornadas fechadas com mais de 16 h (só lista; nada é alterado)."""
    _tenant, _eu, editor, _hoje = _identidade(db)
    if not editor:
        raise HTTPException(403, detail="Só o editor vê as jornadas longas da equipe")
    linhas = db.execute(
        text(
            "SELECT j.id, j.usuario_id AS membro_id, u.nome, j.data_trabalho, j.entrada_em,"
            " j.saida_em FROM ponto_jornadas j JOIN usuarios u ON u.id = j.usuario_id"
            " WHERE j.saida_em - j.entrada_em > interval '16 hours' AND j.anonimizado_em IS NULL"
            " ORDER BY j.data_trabalho DESC, u.nome, j.id"
        )
    ).mappings()
    return [JornadaLonga.model_validate(dict(j)) for j in linhas]


@router.get("/eventos", responses={404: {}})
def eventos(
    db: DbDep,
    membro_id: uuid.UUID | None = None,
    jornada_id: uuid.UUID | None = None,
) -> list[Evento]:
    _tenant, eu, editor, _hoje = _identidade(db)
    membro = _membro(db, eu, editor, membro_id)
    linhas = db.execute(
        text(
            "SELECT id, jornada_id, data_trabalho, acao, versao, origem, ator_id, motivo, antes,"
            " depois, em FROM ponto_eventos WHERE usuario_id = :m"
            " AND (CAST(:j AS uuid) IS NULL OR jornada_id = :j) ORDER BY id DESC LIMIT 500"
        ),
        {"m": membro, "j": jornada_id},
    ).mappings()
    return [Evento.model_validate(dict(e)) for e in linhas]


# --- exportação XLSX ---

_PERIGOSOS = ("=", "+", "-", "@", "\t", "\r")


def celula_segura(valor: str) -> str:
    """Anti formula injection: prefixa ' se começar (com ou sem espaços) por = + - @ \\t \\r."""
    return "'" + valor if valor.lstrip(" ").startswith(_PERIGOSOS) else valor


def _hora(instante: datetime | None) -> str:
    return instante.astimezone(FUSO).strftime("%H:%M") if instante else ""


def hhmm(horario: Any) -> str:
    return horario.strftime("%H:%M") if horario else ""


@router.get(
    "/exportacao",
    response_class=Response,
    responses={
        200: {"content": {"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {}}},
        404: {},
        422: {},
    },
)
def exportacao(
    db: DbDep,
    ano: Annotated[int, Query(ge=2000, le=2100)],
    mes: Annotated[int, Query(ge=1, le=12)],
    membro_id: uuid.UUID | None = None,
) -> Response:
    """Em memória (no-store). Sem membro_id: o editor exporta toda a equipe visível."""
    _tenant, eu, editor, _hoje = _identidade(db)
    membros: list[uuid.UUID] | None = None
    if membro_id is not None or not editor:
        membros = [_membro(db, eu, editor, membro_id)]
    inicio = date(ano, mes, 1)
    fim = date(ano, mes, calendar.monthrange(ano, mes)[1])
    filtro = {"de": inicio, "ate": fim, "ms": membros}
    jornadas = db.execute(
        text(
            "SELECT u.nome, m.codigo_comercial, j.data_trabalho AS data, j.origem,"
            " j.entrada_em, j.almoco_saida_em, j.almoco_volta_em, j.saida_em, j.justificativa,"
            f" {_SEGUNDOS} AS segundos FROM ponto_jornadas j JOIN usuarios u ON u.id = j.usuario_id"
            " LEFT JOIN metas_usuarios m ON m.tenant_id = j.tenant_id AND m.usuario_id = u.id"
            " WHERE j.data_trabalho BETWEEN :de AND :ate"
            "   AND (CAST(:ms AS uuid[]) IS NULL OR j.usuario_id = ANY(:ms))"
        ),
        filtro,
    ).mappings()
    referencias = db.execute(
        text(
            "SELECT u.nome, m.codigo_comercial, r.data, r.entrada, r.almoco_saida,"
            " r.almoco_volta, r.saida FROM ponto_jornadas_referencia r"
            " JOIN usuarios u ON u.id = r.usuario_id"
            " LEFT JOIN metas_usuarios m ON m.tenant_id = r.tenant_id AND m.usuario_id = u.id"
            " WHERE r.data BETWEEN :de AND :ate"
            "   AND (CAST(:ms AS uuid[]) IS NULL OR r.usuario_id = ANY(:ms))"
            "   AND NOT EXISTS (SELECT 1 FROM ponto_jornadas j"
            "     WHERE j.usuario_id = r.usuario_id AND j.data_trabalho = r.data)"
        ),
        filtro,
    ).mappings()
    linhas: list[tuple[Any, ...]] = []
    for j in jornadas:
        tipo = "Batida" if j["origem"] == "batida" else "Carga administrativa"
        seg = j["segundos"]
        horas = "" if seg is None else f"{seg // 3600}:{seg % 3600 // 60:02d}"
        linhas.append(
            (
                j["nome"],
                j["codigo_comercial"] or "",
                j["data"],
                tipo,
                _hora(j["entrada_em"]),
                _hora(j["almoco_saida_em"]),
                _hora(j["almoco_volta_em"]),
                _hora(j["saida_em"]),
                horas,
                j["origem"],
                j["justificativa"] or "",
            )
        )
    for r in referencias:
        linhas.append(
            (
                r["nome"],
                r["codigo_comercial"] or "",
                r["data"],
                "Jornada de referência",
                hhmm(r["entrada"]),
                hhmm(r["almoco_saida"]),
                hhmm(r["almoco_volta"]),
                hhmm(r["saida"]),
                "",  # referência nunca entra no saldo
                "referencia",
                "",
            )
        )
    linhas.sort(key=lambda linha: (linha[0], linha[2]))
    livro = Workbook()
    folha = livro.active
    assert folha is not None
    folha.title = f"Ponto {ano}-{mes:02d}"
    cabecalho = (
        "Nome", "Código", "Data", "Tipo", "Entrada", "Saída almoço", "Volta almoço", "Saída",
        "Horas", "Origem", "Justificativa",
    )  # fmt: skip
    for linha_n, valores in enumerate([cabecalho, *linhas], start=1):
        for coluna, valor in enumerate(valores, start=1):
            texto = valor.strftime("%d/%m/%Y") if isinstance(valor, date) else str(valor)
            if not texto:
                continue
            celula = folha.cell(row=linha_n, column=coluna)
            celula.value = celula_segura(texto)
            celula.data_type = "s"
    saida = io.BytesIO()
    livro.save(saida)
    return Response(
        content=saida.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": f'attachment; filename="ponto-{ano}-{mes:02d}.xlsx"',
        },
    )


# --- espelho mensal ---


def _instante(valor: Any) -> int | None:
    if valor in (None, ""):
        return None
    instante = valor if isinstance(valor, datetime) else datetime.fromisoformat(str(valor))
    return int(instante.timestamp())


def _campo(item: dict[str, Any], *nomes: str) -> Any:
    return next((item[n] for n in nomes if n in item), None)


def projecao(documento: dict[str, Any]) -> dict[str, Any]:
    """Campos de negócio de um espelho, comparáveis entre o JSONB nativo e o `snapshot` legado
    da C4: ordem, campos técnicos e chaves desconhecidas não contam.
    shortcut: nomes legados presumidos (work_date, entry_at...); confirmar com o dump na C4."""
    fonte = documento.get("snapshot", documento)
    registros = sorted(
        (
            str(_campo(r, "data_trabalho", "work_date", "date")),
            _instante(_campo(r, "entrada_em", "entry_at", "clock_in")),
            _instante(_campo(r, "almoco_saida_em", "lunch_start_at", "lunch_out")),
            _instante(_campo(r, "almoco_volta_em", "lunch_end_at", "lunch_in")),
            _instante(_campo(r, "saida_em", "exit_at", "clock_out")),
        )
        for r in fonte.get("records", [])
    )
    semanas = sorted(
        (
            str(_campo(w, "semana", "week_start", "start")),
            int(_campo(w, "trabalhado", "worked_seconds") or 0),
            int(_campo(w, "esperado", "expected_seconds") or 0),
        )
        for w in fonte.get("weeks", [])
    )
    return {"records": registros, "weeks": semanas}


def _fechamento(linha: Any, vigente: bool) -> Fechamento:
    return Fechamento(
        id=linha["id"],
        membro_id=linha["usuario_id"],
        competencia=linha["competencia"].strftime("%Y-%m"),
        revisao=linha["revisao"],
        origem=linha["origem"],
        documento=linha["documento"],
        segundos_trabalhados=linha["segundos_trabalhados"],
        saldo_semanal_segundos=linha["saldo_semanal_segundos"],
        solicitado_em=linha["solicitado_em"],
        assinado_por=linha["assinado_por"],
        assinado_em=linha["assinado_em"],
        reaberto_em=linha["reaberto_em"],
        vigente=vigente,
    )


_FECHAMENTO = (
    "SELECT f.*, f.reaberto_em IS NULL AND f.revisao = (SELECT max(g.revisao)"
    " FROM ponto_fechamentos g WHERE g.tenant_id = f.tenant_id"
    " AND g.usuario_id IS NOT DISTINCT FROM f.usuario_id AND g.competencia = f.competencia)"
    " AS vigente FROM ponto_fechamentos f"
)


@router.get("/fechamentos", responses={404: {}, 422: {}})
def listar_fechamentos(
    db: DbDep,
    membro_id: uuid.UUID | None = None,
    competencia: Annotated[str | None, Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")] = None,
) -> list[Fechamento]:
    _tenant, eu, editor, _hoje = _identidade(db)
    membro = _membro(db, eu, editor, membro_id)
    linhas = db.execute(
        text(
            f"{_FECHAMENTO} WHERE f.usuario_id = :m"
            " AND (CAST(:c AS date) IS NULL OR f.competencia = CAST(:c AS date))"
            " ORDER BY f.competencia DESC, f.revisao DESC"
        ),
        {"m": membro, "c": f"{competencia}-01" if competencia else None},
    ).mappings()
    return [_fechamento(f, f["vigente"]) for f in linhas]


@router.post("/fechamentos", responses={404: {}, 409: {}, 422: {}})
def enviar_fechamento(dados: PedidoFechamento, db: DbDep) -> Fechamento:
    """Emite (ou reaproveita, se a projeção não mudou) a revisão do espelho de M."""
    tenant, eu, editor, hoje = _identidade(db)
    if not editor:
        raise HTTPException(403, detail="Só o editor envia o espelho")
    membro = _membro(db, eu, editor, dados.membro_id)
    ano, mes = (int(p) for p in dados.competencia.split("-"))
    inicio = date(ano, mes, 1)
    fim = date(ano, mes, calendar.monthrange(ano, mes)[1])
    if hoje <= fim:
        raise HTTPException(409, detail="O mês ainda não terminou")
    domingos = [d for d in (inicio + timedelta(days=k) for k in range(fim.day)) if d.weekday() == 6]
    segundas = {d - timedelta(days=6) for d in domingos}
    desde = min([inicio, *segundas])
    with _erros_ponto():
        db.execute(text("SELECT ponto_lock(:t, :u)"), {"t": tenant, "u": membro})
        aberta = db.execute(
            text(
                "SELECT 1 FROM ponto_jornadas WHERE usuario_id = :m AND saida_em IS NULL"
                " AND data_trabalho BETWEEN :de AND :ate"
            ),
            {"m": membro, "de": desde, "ate": fim},
        ).first()
        if aberta is not None:
            raise HTTPException(409, detail="Há jornada aberta ou pendente de correção no período")
        registros = [
            dict(j)
            for j in db.execute(
                text(
                    f"{_JORNADA} WHERE j.usuario_id = :m AND j.data_trabalho BETWEEN :de AND :ate"
                    " ORDER BY j.data_trabalho"
                ),
                {"m": membro, "de": inicio, "ate": fim},
            ).mappings()
        ]
        vigencias = _vigencias(db, tenant, membro)
        uteis = sum(
            1
            for k in range(fim.day)
            if _dia_util(d := inicio + timedelta(days=k)) and _dia_vigente(vigencias, d)
        )
        if uteis == 0 and not registros:
            raise HTTPException(422, detail="Sem dia útil vigente nem batida no mês")
        semanas = [s for s in _semanas(db, tenant, membro, fim) if s["semana"] in segundas]
        nome = db.execute(text("SELECT nome FROM usuarios WHERE id = :m"), {"m": membro}).scalar()
        trabalhados = sum(r["segundos"] or 0 for r in registros)
        saldo_semanal = sum(s["delta"] for s in semanas)
        documento = {
            "versao_projecao": VERSAO_PROJECAO,
            "competencia": dados.competencia,
            "membro": {"id": str(membro), "nome": nome},
            "records": [
                {
                    "data_trabalho": r["data_trabalho"].isoformat(),
                    "entrada_em": r["entrada_em"].isoformat(),
                    "almoco_saida_em": r["almoco_saida_em"] and r["almoco_saida_em"].isoformat(),
                    "almoco_volta_em": r["almoco_volta_em"] and r["almoco_volta_em"].isoformat(),
                    "saida_em": r["saida_em"].isoformat(),
                    "origem": r["origem"],
                    "segundos": r["segundos"],
                }
                for r in registros
            ],
            "weeks": [
                {
                    "semana": s["semana"].isoformat(),
                    "fim": (s["semana"] + timedelta(days=6)).isoformat(),
                    "trabalhado": s["trabalhado"],
                    "esperado": s["esperado"],
                    "delta": s["delta"],
                    "saldo_abertura": s["saldo_abertura"],
                    "saldo_final": s["saldo_final"],
                }
                for s in semanas
            ],
            "weekly_balance": saldo_semanal,
            "segundos_trabalhados": trabalhados,
        }
        ultima = (
            db.execute(
                text(
                    f"{_FECHAMENTO} WHERE f.usuario_id = :m AND f.competencia = :c"
                    " ORDER BY f.revisao DESC LIMIT 1"
                ),
                {"m": membro, "c": inicio},
            )
            .mappings()
            .first()
        )
        if ultima is not None and projecao(ultima["documento"]) == projecao(documento):
            if ultima["reaberto_em"] is not None:
                db.execute(
                    text("UPDATE ponto_fechamentos SET reaberto_em = NULL WHERE id = :i"),
                    {"i": ultima["id"]},
                )
            return _fechamento({**ultima, "reaberto_em": None}, True)
        novo = (
            db.execute(
                text(
                    "INSERT INTO ponto_fechamentos (tenant_id, usuario_id, competencia, revisao,"
                    " documento, segundos_trabalhados, saldo_semanal_segundos, solicitado_por)"
                    " VALUES (:t, :m, :c, :r, CAST(:doc AS jsonb), :seg, :saldo, :u) RETURNING *"
                ),
                {
                    "t": tenant,
                    "m": membro,
                    "c": inicio,
                    "r": 1 if ultima is None else ultima["revisao"] + 1,
                    "doc": json.dumps(documento),
                    "seg": trabalhados,
                    "saldo": saldo_semanal,
                    "u": eu,
                },
            )
            .mappings()
            .one()
        )
        return _fechamento(novo, True)


@router.post("/fechamentos/{fechamento_id}/aceite", responses={404: {}, 409: {}})
def aceitar_fechamento(fechamento_id: uuid.UUID, db: DbDep) -> Fechamento:
    """Titular (inclusive ex-participante) aceita a revisão vigente pela sessão do CRM."""
    _tenant, eu, _editor, _hoje = _identidade(db)
    with _erros_ponto():
        linha = (
            db.execute(text(f"{_FECHAMENTO} WHERE f.id = :i FOR UPDATE OF f"), {"i": fechamento_id})
            .mappings()
            .first()
        )
        if linha is None:
            raise HTTPException(404, detail="Espelho não encontrado")
        if linha["usuario_id"] != eu:
            raise HTTPException(403, detail="Só o titular aceita o espelho")
        if not linha["vigente"]:
            raise HTTPException(409, detail="Revisão substituída ou reaberta")
        if linha["assinado_em"] is None:
            linha = (
                db.execute(
                    text(
                        "UPDATE ponto_fechamentos SET assinado_por = :u, assinado_em = now()"
                        " WHERE id = :i RETURNING *"
                    ),
                    {"u": eu, "i": fechamento_id},
                )
                .mappings()
                .one()
            )
        return _fechamento(linha, True)
