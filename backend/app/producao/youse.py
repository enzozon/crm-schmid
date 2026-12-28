"""Produção Youse (spec 055): importa o pacote do coletor, publica os meses e guarda os originais.

O CRM não acessa o portal nem confia no pacote: `ler_pacote` confere os hashes e refaz a
conferência de cada mês. Nada do conteúdo vai para log ou mensagem de erro.
"""

import calendar
import hashlib
import json
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal
from uuid import UUID

from bot_youse_renda.contrato_crm import CARDS, LoteYouse
from bot_youse_renda.pacote import ErroPacote, Pacote, ler_pacote
from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.auth.deps import DbDep, UsuarioAtual, erros_de_negocio, exige_papel
from app.exportacoes import auditar_exportacao

router = APIRouter(prefix="/youse")
MAX_PACOTE = 10 * 1024 * 1024
TOLERANCIA_RELOGIO = timedelta(minutes=5)
ESTOQUE = "apolices_ativas"  # não soma entre meses
GestorDep = Annotated[UsuarioAtual, Depends(exige_papel("gestor"))]
SituacaoYouse = Literal["previa", "ativo", "substituido"]
MOTIVOS = {
    "nao_e_zip": "O arquivo não é um pacote da Youse",
    "lote_ausente": "O arquivo não é um pacote da Youse",
    "lote_invalido": "O lote do pacote não segue o contrato",
    "pacote_grande": "O pacote passa do limite",
    "relatorio_ausente": "Falta um relatório no pacote",
    "relatorio_ilegivel": "Um relatório do pacote não segue o formato esperado",
    "relatorio_diferente": "Um relatório do pacote foi alterado",
    "arquivo_inesperado": "O pacote tem arquivo que não pertence ao lote",
    "conferencia_diferente": "A conferência refeita não bate com a do pacote",
}


class IndicadoresYouse(BaseModel):
    vendas_novas: float
    premio_emitido: float
    premio_liquido: float
    apolices_ativas: int | None
    vendas_realizadas: int
    cotacoes_realizadas: int | None
    renovacoes: int
    cancelamento_valor: float
    cancelamentos_qtd: int


class MesProducaoYouse(IndicadoresYouse):
    id: UUID
    competencia: date
    periodo_fim: date
    fechado: bool
    coletado_em: datetime | None
    origem: Literal["portal", "arquivo"]
    cancelamento_liquido: float | None = None
    avisos: list[str]


class AnoProducaoYouse(IndicadoresYouse):
    ano: int
    meses: int


class PreviaYouse(BaseModel):
    id: UUID
    competencia: date
    periodo_fim: date
    coletado_em: datetime
    regras_falhas: list[str]


class ProducaoYouse(BaseModel):
    coletado_em: datetime | None
    meses: list[MesProducaoYouse]
    anos: list[AnoProducaoYouse]
    previas: list[PreviaYouse]


class MesColetaYouse(BaseModel):
    id: UUID
    competencia: date
    situacao: SituacaoYouse
    regras_falhas: list[str]


class ColetaYouse(BaseModel):
    id: UUID
    coletado_em: datetime
    importado_em: datetime
    importado_por: str
    meses: list[MesColetaYouse]


class ImportacaoYouse(BaseModel):
    repetida: bool
    coletado_em: datetime
    meses: list[MesColetaYouse]


def _linhas(db: Session, consulta: str, **params: Any) -> list[dict[str, Any]]:
    return [dict(r) for r in db.execute(text(consulta), params).mappings()]


def _meses_da_coleta(db: Session, tenant: UUID, coleta: UUID) -> list[MesColetaYouse]:
    return [
        MesColetaYouse.model_validate(r)
        for r in _linhas(
            db,
            "SELECT id, competencia, situacao, regras_falhas FROM producao_youse_mensal"
            " WHERE tenant_id = :t AND coleta_id = :c ORDER BY competencia",
            t=tenant,
            c=coleta,
        )
    ]


def _abrir(dados: bytes) -> Pacote:
    if len(dados) > MAX_PACOTE:
        raise HTTPException(413, "O pacote passa do limite de 10 MB")
    try:
        return ler_pacote(dados)
    except ErroPacote as erro:
        codigo, _, detalhe = str(erro).partition(":")
        # o detalhe só é nome de arquivo ou mês do próprio contrato
        alvo = f" ({detalhe})" if detalhe else ""
        raise HTTPException(422, MOTIVOS.get(codigo, "Pacote inválido") + alvo) from None


def _sha_do_lote(lote: LoteYouse) -> str:
    canonico = json.dumps(lote.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonico.encode()).hexdigest()


def importar_pacote(db: Session, tenant: UUID, dados: bytes) -> ImportacaoYouse:
    """Tudo numa transação. Vale para a API (crm_app, RLS) e para o operador (crm_owner), por
    isso toda consulta filtra o tenant."""
    pacote = _abrir(dados)
    lote = pacote.lote
    if lote.coletado_em > datetime.now(UTC) + TOLERANCIA_RELOGIO:
        raise HTTPException(422, "Coleta com data futura")
    if not lote.assessoria.strip():
        raise HTTPException(422, "O pacote não identifica a assessoria")
    sha = _sha_do_lote(lote)
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": f"youse:{tenant}"}
    )
    repetida = db.execute(
        text("SELECT id FROM producao_youse_coletas WHERE tenant_id = :t AND lote_sha256 = :s"),
        {"t": tenant, "s": sha},
    ).scalar_one_or_none()
    if repetida:
        return ImportacaoYouse(
            repetida=True,
            coletado_em=lote.coletado_em,
            meses=_meses_da_coleta(db, tenant, repetida),
        )
    if db.execute(
        text(
            "SELECT 1 FROM producao_youse_coletas WHERE tenant_id = :t AND assessoria <> :a LIMIT 1"
        ),
        {"t": tenant, "a": lote.assessoria},
    ).first():
        raise HTTPException(409, "O pacote é de outra assessoria da Youse")
    coleta = db.execute(
        text(
            "INSERT INTO producao_youse_coletas (tenant_id, lote_sha256, coletado_em, assessoria)"
            " VALUES (:t, :s, :c, :a) RETURNING id"
        ),
        {"t": tenant, "s": sha, "c": lote.coletado_em, "a": lote.assessoria},
    ).scalar_one()
    for conteudo in pacote.relatorios.values():
        db.execute(
            text(
                "INSERT INTO producao_youse_relatorios (tenant_id, coleta_id, sha256, conteudo)"
                " VALUES (:t, :i, :s, :c) ON CONFLICT DO NOTHING"
            ),
            {"t": tenant, "i": coleta, "s": hashlib.sha256(conteudo).hexdigest(), "c": conteudo},
        )
    ativos = {
        r["competencia"]: (r["coletado_em"], (r["periodo_fim"], r["fechado"]))
        for r in _linhas(
            db,
            "SELECT competencia, coletado_em, periodo_fim, fechado FROM producao_youse_mensal"
            " WHERE tenant_id = :t AND situacao = 'ativo'",
            t=tenant,
        )
    }
    do_arquivo = set(
        db.execute(
            text("SELECT competencia FROM producao_youse_arquivo WHERE tenant_id = :t"),
            {"t": tenant},
        ).scalars()
    )
    for mes in lote.meses:
        regras_falhas = list(mes.regras_falhas)
        if mes.competencia in do_arquivo and "mes_ja_veio_do_arquivo" not in regras_falhas:
            regras_falhas.append("mes_ja_veio_do_arquivo")
        atual = ativos.get(mes.competencia)
        situacao: SituacaoYouse = "ativo"
        if regras_falhas:
            situacao = "previa"
        # o parcial que vai menos longe que o ativo, ou até o mesmo dia de um fechado, não o
        # substitui, mesmo coletado depois
        elif atual and (atual[0] > lote.coletado_em or (mes.periodo_fim, mes.fechado) < atual[1]):
            situacao = "substituido"
        elif atual:
            db.execute(
                text(
                    "UPDATE producao_youse_mensal SET situacao = 'substituido'"
                    " WHERE tenant_id = :t AND competencia = :c AND situacao = 'ativo'"
                ),
                {"t": tenant, "c": mes.competencia},
            )
        db.execute(
            text(
                f"INSERT INTO producao_youse_mensal (tenant_id, coleta_id, coletado_em,"
                f" competencia, periodo_fim, fechado, {', '.join(CARDS)}, regras_falhas, avisos,"
                f" vendas_sha256, cancelamentos_sha256, situacao) VALUES (:tenant, :coleta,"
                f" :coletado_em, :competencia, :periodo_fim, :fechado,"
                f" {', '.join(f':{c}' for c in CARDS)}, CAST(:regras AS jsonb),"
                f" CAST(:avisos AS jsonb), :vendas, :cancelamentos, :situacao)"
            ),
            {
                "tenant": tenant,
                "coleta": coleta,
                "coletado_em": lote.coletado_em,
                "competencia": mes.competencia,
                "periodo_fim": mes.periodo_fim,
                "fechado": mes.fechado,
                **mes.cards(),
                "regras": json.dumps(regras_falhas),
                "avisos": json.dumps(mes.avisos),
                "vendas": mes.csv_vendas_sha256,
                "cancelamentos": mes.csv_cancelamentos_sha256,
                "situacao": situacao,
            },
        )
    return ImportacaoYouse(
        repetida=False,
        coletado_em=lote.coletado_em,
        meses=_meses_da_coleta(db, tenant, coleta),
    )


def _fim_do_mes(competencia: date) -> date:
    return competencia.replace(day=calendar.monthrange(competencia.year, competencia.month)[1])


@router.get("")
def consultar(db: DbDep, usuario: GestorDep) -> ProducaoYouse:
    """Meses ativos (portal e arquivo), acumulado por ano e prévias pendentes."""
    meses_portal = [
        m | {"origem": "portal", "cancelamento_liquido": None}
        for m in _linhas(
            db,
            "SELECT * FROM producao_youse_mensal WHERE tenant_id = :t AND situacao = 'ativo'"
            " ORDER BY competencia",
            t=usuario.tenant_id,
        )
    ]
    meses_arquivo = [
        {
            "id": r["id"],
            "competencia": r["competencia"],
            "periodo_fim": _fim_do_mes(r["competencia"]),
            "fechado": True,
            "coletado_em": None,
            "origem": "arquivo",
            "vendas_novas": r["vendas_parcela"],
            "premio_emitido": r["vendas_total"],
            "premio_liquido": r["vendas_liquido"],
            "apolices_ativas": None,
            "vendas_realizadas": r["vendas_qtd"],
            "cotacoes_realizadas": None,
            "renovacoes": r["renovacoes"],
            "cancelamento_valor": r["cancelamento_total"],
            "cancelamento_liquido": r["cancelamento_liquido"],
            "cancelamentos_qtd": r["cancelamentos_qtd"],
            "avisos": [],
        }
        for r in _linhas(
            db,
            "SELECT * FROM producao_youse_arquivo WHERE tenant_id = :t ORDER BY competencia",
            t=usuario.tenant_id,
        )
    ]
    meses = sorted([*meses_portal, *meses_arquivo], key=lambda m: m["competencia"])
    anos = []
    for ano in sorted({m["competencia"].year for m in meses}, reverse=True):
        do_ano = [m for m in meses if m["competencia"].year == ano]
        cotacoes = [
            m["cotacoes_realizadas"] for m in do_ano if m["cotacoes_realizadas"] is not None
        ]
        soma: dict[str, Any] = {
            c: sum(m[c] for m in do_ano) for c in CARDS if c not in (ESTOQUE, "cotacoes_realizadas")
        }
        soma["cotacoes_realizadas"] = sum(cotacoes) if cotacoes else None
        soma[ESTOQUE] = do_ano[-1][ESTOQUE]
        anos.append(AnoProducaoYouse.model_validate({"ano": ano, "meses": len(do_ano)} | soma))
    previas = _linhas(
        db,
        """SELECT DISTINCT ON (p.competencia) p.id, p.competencia, p.periodo_fim, p.coletado_em,
                  p.regras_falhas
             FROM producao_youse_mensal p
            WHERE p.tenant_id = :t AND p.situacao = 'previa'
              AND NOT EXISTS (SELECT 1 FROM producao_youse_mensal a
                   WHERE a.tenant_id = p.tenant_id AND a.competencia = p.competencia
                     AND a.situacao = 'ativo' AND a.coletado_em >= p.coletado_em)
              AND (p.regras_falhas @> '["mes_ja_veio_do_arquivo"]'::jsonb
                   OR NOT EXISTS (SELECT 1 FROM producao_youse_arquivo arq
                        WHERE arq.tenant_id = p.tenant_id AND arq.competencia = p.competencia))
            ORDER BY p.competencia, p.coletado_em DESC""",
        t=usuario.tenant_id,
    )
    return ProducaoYouse(
        coletado_em=max((m["coletado_em"] for m in meses_portal), default=None),
        meses=[MesProducaoYouse.model_validate(m) for m in meses],
        anos=anos,
        previas=[PreviaYouse.model_validate(p) for p in previas],
    )


@router.get("/coletas")
def coletas(db: DbDep, usuario: GestorDep) -> list[ColetaYouse]:
    """Catálogo: toda coleta importada, da mais nova para a mais antiga."""
    itens = _linhas(
        db,
        """SELECT c.id, c.coletado_em, c.importado_em, u.nome AS importado_por,
                  jsonb_agg(jsonb_build_object('id', m.id, 'competencia', m.competencia,
                      'situacao', m.situacao, 'regras_falhas', m.regras_falhas)
                      ORDER BY m.competencia) AS meses
             FROM producao_youse_coletas c
             JOIN usuarios u ON (u.tenant_id, u.id) = (c.tenant_id, c.importado_por)
             JOIN producao_youse_mensal m ON (m.tenant_id, m.coleta_id) = (c.tenant_id, c.id)
            WHERE c.tenant_id = :t
            GROUP BY c.id, u.nome ORDER BY c.coletado_em DESC, c.id""",
        t=usuario.tenant_id,
    )
    return [ColetaYouse.model_validate(i) for i in itens]


@router.post(
    "/coletas",
    max_body_size=MAX_PACOTE + 64 * 1024,
    form_limits={"max_files": 1, "max_fields": 1},
    responses={409: {}, 413: {}, 422: {}},
)
def importar(
    arquivo: Annotated[UploadFile, File()], db: DbDep, usuario: GestorDep
) -> ImportacaoYouse:
    dados = arquivo.file.read(MAX_PACOTE + 1)
    with erros_de_negocio():
        return importar_pacote(db, usuario.tenant_id, dados)


@router.get(
    "/meses/{ident}/{tipo}.csv",
    response_class=Response,
    responses={200: {"content": {"text/csv": {"schema": {"type": "string"}}}}, 404: {}},
)
def relatorio(
    ident: UUID, tipo: Literal["vendas", "cancelamentos"], db: DbDep, usuario: GestorDep
) -> Response:
    """O CSV original do portal, byte a byte."""
    linha = db.execute(
        text(
            f"""SELECT m.competencia, r.conteudo FROM producao_youse_mensal m
                  JOIN producao_youse_relatorios r
                    ON (r.tenant_id, r.coleta_id, r.sha256)
                     = (m.tenant_id, m.coleta_id, m.{tipo}_sha256)
                 WHERE m.tenant_id = :t AND m.id = :i"""
        ),
        {"t": usuario.tenant_id, "i": ident},
    ).first()
    if linha is None:
        raise HTTPException(404, "Relatório não encontrado")
    if linha.conteudo is None:
        raise HTTPException(404, "Relatório excluído após o prazo de guarda")
    conteudo = bytes(linha.conteudo)
    mes = f"{linha.competencia:%Y-%m}"
    linhas_do_csv = max(0, len(conteudo.splitlines()) - 1)
    auditar_exportacao(db, "youse", {"competencia": mes, "relatorio": tipo}, linhas_do_csv)
    return Response(
        conteudo,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="youse-{mes}-{tipo}.csv"'},
    )
