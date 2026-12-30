"""Persistência da prévia e operações administrativas."""

import hashlib
import json
import logging
import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
from pathlib import PurePath
from typing import Annotated, Any, Literal
from uuid import UUID
from zipfile import BadZipFile

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.auth.deps import DbDep, UsuarioAtual, erros_de_negocio, exige_papel
from app.corretores.schemas import mascarar_documento
from app.producao import schemas as s
from app.producao import segunda_fonte_bradesco
from app.producao.consultas import (
    SEM_VINCULO,
    contexto,
    importacoes_da_chave,
    linhas,
    nomes,
    pa,
    pel,
    principais,
)
from app.producao.importadores import ErroImportacao, LoteNormalizado, ler_arquivo
from app.producao.importadores.bi_xlsx import conferir_tamanho
from app.producao.importadores.modelos import Parcela
from app.producao.indicadores import _brl

AdmDep = Annotated[UsuarioAtual, Depends(exige_papel("gestor", "administrativo"))]
GestorDep = Annotated[UsuarioAtual, Depends(exige_papel("gestor"))]
router = APIRouter()
MAX_ARQUIVO = 20 * 1024 * 1024
POR_PAGINA = 25
logger = logging.getLogger(__name__)


@contextmanager
def erros_producao() -> Iterator[None]:
    with erros_de_negocio():
        try:
            yield
        except DBAPIError as erro:
            codigo = getattr(erro.orig, "sqlstate", None)
            if codigo in {"CR404", "CR409", "CR422", "42501"}:
                raise
            if codigo in {"22001", "22003", "23502", "23514"}:
                raise HTTPException(422, "Dados de produção inválidos") from None
            if codigo == "23505":
                raise HTTPException(409, "Conflito na produção") from None
            logger.error("Falha de banco na operação de produção")
            raise HTTPException(500, "Falha na operação de produção") from None


def inserir(db: Session, tabela: str, dados: list[dict[str, Any]]) -> None:
    if dados:
        campos = ", ".join(dados[0])
        valores = ", ".join(f":{c}" for c in dados[0])
        db.execute(text(f"INSERT INTO {tabela} ({campos}) VALUES ({valores})"), dados)


def totais(lote: LoteNormalizado) -> list[s.TotalConfereItem] | Literal["nao_aplicavel"]:
    if lote.total_confere == "nao_aplicavel":
        return lote.total_confere
    return [
        s.TotalConfereItem(
            periodo=g.periodo,
            produto=g.produto,
            total_grupo=float(g.realizado or 0),
            soma_corretores=float(
                sum(
                    x.realizado or 0
                    for x in lote.producao
                    if (x.periodo, x.produto) == (g.periodo, g.produto)
                )
            ),
            confere=lote.total_confere[g.periodo, g.produto],
        )
        for g in lote.grupo
        if (g.periodo, g.produto) in lote.total_confere
    ]


_CAMPOS_POSICAO = frozenset({"linha_origem", "linha_origem_corretor"})


def _valor_impressao(valor: object) -> object:
    if isinstance(valor, Decimal):
        return "0" if valor == 0 else str(valor.normalize())
    if isinstance(valor, float):
        return "0" if valor == 0 else str(Decimal(str(valor)).normalize())
    return valor


def _linha_impressao(registro: Any, ignorar: frozenset[str] = frozenset()) -> str:
    dados = {k: _valor_impressao(v) for k, v in asdict(registro).items() if k not in ignorar}
    return json.dumps(dados, sort_keys=True, default=str)


def impressao_conteudo(lote: LoteNormalizado) -> str:
    """SHA-256 do conteúdo lido: o xlsx do Power BI muda de bytes sem mudar de dados."""
    por_corretor: dict[int, list[str]] = {}
    for linha in lote.producao:
        por_corretor.setdefault(linha.linha_origem_corretor, []).append(
            _linha_impressao(linha, _CAMPOS_POSICAO)
        )
    conteudo = [
        sorted(_linha_impressao(x) for x in lote.grupo),
        sorted(sorted(bloco) for bloco in por_corretor.values()),
        sorted(_linha_impressao(x, _CAMPOS_POSICAO) for x in lote.parcelas),
    ]
    return hashlib.sha256(json.dumps([lote.fonte, conteudo]).encode()).hexdigest()


def aviso_ramos(db: Session, tenant_id: UUID, parcelas: list[Parcela]) -> str | None:
    """Parcelas que o banco classificaria como re_sem_classificacao (PRODUTO_PA, alembic 0007)."""
    de_para = set(
        db.execute(
            text("SELECT codigo FROM ramos_internos WHERE tenant_id = :tenant"),
            {"tenant": tenant_id},
        ).scalars()
    )
    quantas, premio = 0, Decimal(0)
    codigos: set[int] = set()
    outros: set[str] = set()
    for p in parcelas:
        if (p.ramo or "").strip().upper() == "AUT":
            continue
        codigo = p.ramo_interno
        if codigo is None:
            outros.add("sem código")
        elif not re.fullmatch(r"[0-9]{1,9}", codigo):
            outros.add("código ilegível")  # nunca repetir: pode ser dado pessoal
        elif int(codigo) in de_para:
            continue
        else:
            codigos.add(int(codigo))
        quantas += 1
        premio += p.premio
    if not quantas:
        return None
    lista = [str(c) for c in sorted(codigos)] + sorted(outros)
    resto = f" e mais {len(lista) - 10}" if len(lista) > 10 else ""
    return (
        f"{quantas} parcela(s) de ramo sem classificação, prêmio de {_brl(float(premio))}"
        f" (ramo interno: {', '.join(lista[:10])}{resto})."
        " Entram como RE sem classificação até o de-para em Ramos internos."
    )


def ramos_sem_classificacao_da_coleta(
    db: Session, desde: datetime
) -> list[tuple[UUID, int, list[str]]]:
    """Conta as parcelas da última publicação recente do Prêmio Aceito por tenant."""
    dados = db.execute(
        text("""
        WITH coletas AS (
            SELECT DISTINCT ON (tenant_id) tenant_id, coalesce(iniciado_em, criado_em) AS inicio,
                   concluido_em,
                   resumo->'premio_aceito_xls' AS publicacoes
              FROM coletas_bradesco
             WHERE concluido_em >= :desde
               AND resumo @> '{"premio_aceito_xls": [{"situacao": "publicada"}]}'
             ORDER BY tenant_id, concluido_em DESC, id DESC
        ), sem_de_para AS (
            SELECT p.tenant_id, ramo.codigo, p.ramo_interno IS NULL AS sem_codigo
              FROM coletas c
              JOIN importacoes_producao i ON i.tenant_id = c.tenant_id
               AND i.confirmado_em BETWEEN c.inicio AND c.concluido_em
               AND i.confirmado_em = i.importado_em
               AND c.publicacoes @> jsonb_build_array(jsonb_build_object(
                   'situacao', 'publicada', 'referencia', to_char(i.referencia, 'YYYY-MM-DD')))
              JOIN premio_aceito_parcelas p
                ON (p.tenant_id, p.importacao_id) = (i.tenant_id, i.id)
             CROSS JOIN LATERAL (
                 SELECT CASE WHEN p.ramo_interno ~ '^[0-9]{1,9}$'
                             THEN p.ramo_interno::int END AS codigo
             ) ramo
              LEFT JOIN ramos_internos r ON (r.tenant_id, r.codigo) = (p.tenant_id, ramo.codigo)
             WHERE i.seguradora = 'bradesco' AND i.fonte = 'premio_aceito_xls'
               AND i.situacao = 'ativo' AND i.resumo @> '{"automatico": true}'
               AND upper(btrim(p.ramo)) IS DISTINCT FROM 'AUT' AND r.codigo IS NULL
        )
        SELECT tenant_id, count(*) AS parcelas,
               array_agg(DISTINCT codigo ORDER BY codigo)
                   FILTER (WHERE codigo IS NOT NULL) AS codigos,
               bool_or(sem_codigo) AS sem_codigo,
               bool_or(codigo IS NULL AND NOT sem_codigo) AS ilegivel
          FROM sem_de_para GROUP BY tenant_id
        """),
        {"desde": desde},
    )
    achados = []
    for tenant, parcelas, codigos, sem_codigo, ilegivel in dados:
        ramos = [str(codigo) for codigo in codigos or []]
        if sem_codigo:
            ramos.append("sem código")
        if ilegivel:
            ramos.append("código ilegível")
        achados.append((tenant, parcelas, ramos))
    return achados


@router.post(
    "/importacoes",
    status_code=201,
    max_body_size=MAX_ARQUIVO + 64 * 1024,
    form_limits={"max_files": 1, "max_fields": 1},
    responses={413: {}, 415: {}, 422: {}},
)
def carregar(
    arquivo: Annotated[UploadFile, File()],
    db: DbDep,
    usuario: AdmDep,
    referencia: Annotated[date | None, Form()] = None,
) -> s.PreviaImportacao:
    with erros_producao():
        db.execute(text("SELECT producao_limpar_previas()"))
    dados = arquivo.file.read(MAX_ARQUIVO + 1)
    nome = PurePath((arquivo.filename or "").replace("\\", "/")).name
    return gravar_previa(db, usuario.tenant_id, nome, dados, referencia)


def gravar_previa(
    db: Session,
    tenant_id: UUID,
    nome: str,
    dados: bytes,
    referencia: date | None,
    automatico: bool = False,
) -> s.PreviaImportacao:
    if len(dados) > MAX_ARQUIVO:
        raise HTTPException(413, "Arquivo excede 20 MB")
    if PurePath(nome).suffix.lower() not in {".pdf", ".xlsx", ".xls"}:
        raise HTTPException(415, "Formato de arquivo não aceito")
    try:
        # antes de detectar a fonte: lá o excesso vira "não reconhecida"
        if PurePath(nome).suffix.lower() == ".xlsx":
            conferir_tamanho(BytesIO(dados))
        lote = ler_arquivo(nome, dados)
    except BadZipFile:
        raise HTTPException(422, "Fonte de produção não reconhecida.") from None
    except ErroImportacao as erro:
        raise HTTPException(422, str(erro)) from None
    if referencia and lote.referencia and referencia != lote.referencia:
        raise HTTPException(422, "Referência diferente da detectada")
    ref = lote.referencia or referencia
    if lote.fonte == "premio_aceito_xls" and ref is not None and ref.day != 1:
        raise HTTPException(422, "Informe a competência no primeiro dia do mês")
    sha = hashlib.sha256(dados).hexdigest()
    confere = totais(lote)
    contagens = s.PreviaImportacaoContagens(
        corretoras=len({x.linha_origem_corretor for x in lote.producao})
        or len({p.documento_corretor for p in lote.parcelas if p.documento_corretor}),
        linhas=len(lote.producao),
        parcelas=len(lote.parcelas),
    )
    valores = [r.realizado or 0 for r in lote.grupo if r.periodo == "ano" and r.produto == "total"]
    soma = float(sum(p.premio for p in lote.parcelas) if lote.parcelas else sum(valores))
    with erros_producao():
        ativos = linhas(
            db,
            "SELECT id, referencia, importado_em, arquivo_nome FROM importacoes_producao"
            " WHERE tenant_id = :tenant AND situacao = 'ativo' AND fonte = :fonte"
            " AND referencia = :ref AND seguradora = 'bradesco'",  # importador é só Bradesco
            tenant=tenant_id,
            fonte=lote.fonte,
            ref=ref,
        )
        substitui = s.SnapshotSubstituidoInfo.model_validate(ativos[0]) if ativos else None
        avisos = lote.avisos.copy()
        if db.execute(
            text(
                "SELECT EXISTS (SELECT 1 FROM importacoes_producao"
                " WHERE tenant_id = :tenant AND situacao = 'ativo' AND arquivo_sha256 = :sha)"
            ),
            {"tenant": tenant_id, "sha": sha},
        ).scalar_one():
            avisos.append("Arquivo já importado")
        if lote.fonte == "premio_aceito_xls" and (
            aviso := aviso_ramos(db, tenant_id, lote.parcelas)
        ):
            avisos.append(aviso)
        if lote.fonte == "mapa_pdf":
            avisos += segunda_fonte_bradesco.comparar_pdf(db, tenant_id, lote, sha)
        resumo = {
            **contagens.model_dump(),
            "conteudo_sha256": impressao_conteudo(lote),
            "soma": soma,
            "avisos": avisos,
            "estrutura_completa": lote.estrutura_completa,
            "total_confere": (
                confere
                if isinstance(confere, str)
                else {f"{c.periodo}:{c.produto}": c.confere for c in confere}
            ),
            "conferencia": (
                confere if isinstance(confere, str) else [c.model_dump() for c in confere]
            ),
        }
        if lote.filtros_bi is not None:
            resumo["filtros_bi"] = lote.filtros_bi
        if automatico:
            resumo["automatico"] = True  # Coleta agendada: o histórico não a atribui ao gestor.
        imp = linhas(
            db,
            """
            INSERT INTO importacoes_producao
             (tenant_id, fonte, referencia, substitui_esperado,
              arquivo_nome, arquivo_sha256, arquivo_bytes, resumo)
            VALUES (:tenant, :fonte, :ref, :sub, :nome, :sha, :bytes, CAST(:resumo AS jsonb))
            RETURNING id, expira_em
            """,
            tenant=tenant_id,
            fonte=lote.fonte,
            ref=ref,
            sub=substitui.id if substitui else None,
            nome=nome,
            sha=sha,
            bytes=len(dados),
            resumo=json.dumps(resumo),
        )[0]
        base = {"tenant_id": tenant_id, "importacao_id": imp["id"]}
        inserir(
            db,
            "producao_grupo",
            [{**base, **asdict(g)} for g in lote.grupo if g.realizado is not None],
        )
        inserir(
            db,
            "producao_corretor",
            [
                {
                    **base,
                    **asdict(
                        p,
                        dict_factory=lambda itens: {
                            k: v for k, v in itens if k not in {"chave_origem", "nome_truncado"}
                        },
                    ),
                    "nome_origem": p.nome_origem[:32] if lote.fonte == "bi_xlsx" else p.nome_origem,
                }
                for p in lote.producao
            ],
        )
        inserir(
            db,
            "premio_aceito_parcelas",
            [
                {
                    **base,
                    **asdict(p),
                    "competencia": ref,
                    "parcela": str(p.parcela) if p.parcela is not None else None,
                }
                for p in lote.parcelas
            ],
        )
        pendentes = linhas(
            db,
            "SELECT * FROM producao_preparar_previa(:id)",
            id=imp["id"],
        )
        ids = {c for p in pendentes for c in p["candidatos"]}
        candidatos = {
            c["id"]: c["nome"]
            for c in linhas(
                db,
                "SELECT id, nome FROM corretores"
                " WHERE tenant_id = :tenant AND id = ANY(CAST(:ids AS uuid[]))",
                tenant=tenant_id,
                ids=list(ids),
            )
        }
    nomes: dict[int, str | None] = {p.linha_origem: p.nome_origem for p in lote.producao}
    nomes.update({p.linha_origem: p.nome_corretor for p in lote.parcelas})
    return s.PreviaImportacao(
        id=imp["id"],
        fonte=lote.fonte,
        referencia=ref,
        arquivo_nome=nome,
        arquivo_bytes=len(dados),
        contagens=contagens,
        soma=soma,
        total_confere=confere,
        estrutura_completa=lote.estrutura_completa,
        substitui=substitui,
        expira_em=imp["expira_em"],
        duplicatas=lote.duplicatas,
        avisos=avisos,
        nao_vinculados=[
            s.NaoVinculadoPrevia(
                linha_origem=p["linha_origem"],
                chave_origem=p["chave_origem"] or f"pa:{p['linha_origem']}",
                nome_origem=nomes.get(p["linha_origem"]) or "Corretora não vinculada",
                documento=mascarar_documento(p["documento"]),
                motivo=p["motivo"],
                candidatos=[
                    s.CandidatoVinculo(corretor_id=c, nome=candidatos[c])
                    for c in p["candidatos"]
                    if c in candidatos
                ],
            )
            for p in pendentes
        ],
    )


_SELECT_IMPORTACAO = """
SELECT i.*, u.nome AS importado_por_nome
  FROM importacoes_producao i LEFT JOIN usuarios u ON (u.tenant_id, u.id) =
       (i.tenant_id, i.importado_por)
"""


def item_importacao(row: dict[str, Any]) -> s.ImportacaoItem:
    resumo = dict(row["resumo"])
    conferencia = resumo.pop("conferencia", None)
    if conferencia is not None:
        resumo["total_confere"] = conferencia
    elif isinstance(resumo.get("total_confere"), dict):
        resumo.pop("total_confere")  # Prévia anterior ao detalhamento da conferência.
    return s.ImportacaoItem.model_validate({**row, "resumo": resumo})


@router.get("/importacoes", response_model_exclude_unset=True)
def historico(
    db: DbDep,
    _usuario: AdmDep,
    fonte: s.FonteProducao | None = None,
    pagina: Annotated[int, Query(ge=1, le=100_000)] = 1,
) -> s.ListaImportacoes:
    filtro = " WHERE (CAST(:fonte AS fonte_producao) IS NULL OR i.fonte = :fonte)"
    with erros_producao():
        total = db.execute(
            text("SELECT count(*) FROM importacoes_producao i" + filtro),
            {"fonte": fonte},
        ).scalar_one()
        rows = linhas(
            db,
            _SELECT_IMPORTACAO
            + filtro
            + " ORDER BY i.importado_em DESC, i.id LIMIT :lim OFFSET :off",
            fonte=fonte,
            lim=POR_PAGINA,
            off=(pagina - 1) * POR_PAGINA,
        )
    return s.ListaImportacoes(
        itens=[item_importacao(r) for r in rows],
        total=total,
        pagina=pagina,
        por_pagina=POR_PAGINA,
    )


@router.post(
    "/importacoes/{id}/confirmar",
    responses={404: {}, 409: {}, 422: {}},
    response_model_exclude_unset=True,
)
def confirmar(
    id: UUID,
    dados: s.ConfirmarImportacaoRequest,
    db: DbDep,
    _usuario: AdmDep,
) -> s.ImportacaoItem:
    publicar(db, id, dados)
    with erros_producao():
        return item_importacao(linhas(db, _SELECT_IMPORTACAO + " WHERE i.id = :id", id=id)[0])


def publicar(db: Session, id: UUID, dados: s.ConfirmarImportacaoRequest) -> None:
    if len({v.linha_origem for v in dados.vinculos}) != len(dados.vinculos):
        raise HTTPException(422, "Vínculos repetidos")
    with erros_producao():
        db.execute(
            text("SELECT producao_publicar(:id, :sub, :motivo, :ref, CAST(:vinculos AS jsonb))"),
            {
                "id": id,
                "sub": dados.substitui_esperado,
                "motivo": dados.forcar_motivo,
                "ref": dados.referencia,
                "vinculos": json.dumps([v.model_dump(mode="json") for v in dados.vinculos]),
            },
        )
    segunda_fonte_bradesco.recomparar(db, id)


@router.delete("/importacoes/{id}", status_code=204, responses={404: {}, 409: {}})
def descartar(id: UUID, db: DbDep, _usuario: AdmDep) -> None:
    with erros_producao():
        db.execute(text("SELECT producao_descartar(:id)"), {"id": id})


_VINCULOS = """
SELECT v.chave_origem, v.corretor_id, c.nome AS corretor_nome, v.criado_em
FROM vinculos_producao v JOIN corretores c ON (c.tenant_id, c.id) =
     (v.tenant_id, v.corretor_id)
"""


@router.get("/vinculos")
def vinculos(db: DbDep, _usuario: AdmDep) -> list[s.VinculoProducao]:
    return [
        s.VinculoProducao.model_validate(r)
        for r in linhas(
            db,
            _VINCULOS + " ORDER BY v.chave_origem",
        )
    ]


@router.put("/vinculos", responses={403: {}, 404: {}, 409: {}, 422: {}})
def vincular(dados: s.SalvarVinculoRequest, db: DbDep, usuario: AdmDep) -> s.SalvarVinculoResponse:
    alvos = importacoes_da_chave(db, dados.chave_origem, dados.corretor_id)
    if usuario.papel == "gestor":
        total = sum(a["livres"] + a["outros"] for a in alvos)
        if any(a["outros"] for a in alvos) and dados.confirmar_linhas != total:
            raise HTTPException(409, f"confirmar_transferencia:{total}")
    else:  # tirar linha de outro corretor é só do gestor
        alvos = [a for a in alvos if not a["outros"]]
    with erros_producao():
        n = db.execute(
            text(
                "SELECT producao_vincular(:chave, :corretor, CAST(:importacoes AS uuid[]),"
                " :confirmar)"
            ),
            {
                "chave": dados.chave_origem,
                "corretor": dados.corretor_id,
                "importacoes": [a["importacao_id"] for a in alvos],
                "confirmar": dados.confirmar_linhas,
            },
        ).scalar_one()
        row = linhas(db, _VINCULOS + " WHERE v.chave_origem = :chave", chave=dados.chave_origem)[0]
    return s.SalvarVinculoResponse(
        vinculo=s.VinculoProducao.model_validate(row), linhas_alteradas=n
    )


class DocumentoRequest(s.Entrada):
    documento: Annotated[str, Field(pattern=r"^(?:[0-9]{11}|[0-9]{14})$")]


class ReprocessarResponse(BaseModel):
    linhas_alteradas: int


@router.post("/vinculos/reprocessar", responses={404: {}, 422: {}})
def reprocessar(dados: DocumentoRequest, db: DbDep, _usuario: AdmDep) -> ReprocessarResponse:
    with erros_producao():
        n = db.execute(
            text("SELECT producao_revincular_documento(:doc)"),
            {"doc": dados.documento},
        ).scalar_one()
    return ReprocessarResponse(linhas_alteradas=n)


@router.get("/nao-vinculados")
def nao_vinculados(
    db: DbDep,
    _usuario: AdmDep,
    referencia: date | None = None,
    competencia_pa: date | None = None,
    busca: Annotated[str | None, Query(max_length=200)] = None,
) -> list[s.NaoVinculadoItem]:
    ref, comp, _, _ = contexto(db, referencia, competencia_pa)
    filtro = nomes(db, ref).filtro(busca) if busca else None
    return [
        s.NaoVinculadoItem(
            chave_origem=r["chave_origem"],
            nome_origem=r["nome_origem"],
            nome_bradesco=None,  # sem cadastro: o nome de origem já é o do Bradesco
            linha_origem=r["linha_origem"],
            documento=None,
            realizado_ano=r["realizado"],
            premio_pa=None,
        )
        for r in principais(pel(db, ref, "ano"), None)
        if r["corretor_id"] is None and (not filtro or filtro(r))
    ] + [
        s.NaoVinculadoItem(
            chave_origem=f"pa:{r['linha']}",
            nome_origem=SEM_VINCULO,
            nome_bradesco=None,
            linha_origem=r["linha"],
            documento=mascarar_documento(r["documento_corretor"]),
            realizado_ano=None,
            premio_pa=r["premio"],
        )
        for r in pa(db)
        if r["corretor_id"] is None and r["competencia"] == comp and (not filtro or filtro(r))
    ]


@router.get("/ramos-internos")
def ramos(db: DbDep) -> list[s.RamoInternoItem]:
    return [
        s.RamoInternoItem.model_validate(r)
        for r in linhas(
            db,
            "SELECT codigo, produto FROM ramos_internos ORDER BY codigo",
        )
    ]


@router.put("/ramos-internos")
def salvar_ramos(
    itens: list[s.RamoInternoItem],
    db: DbDep,
    usuario: GestorDep,
) -> list[s.RamoInternoItem]:
    if any(not 0 <= i.codigo <= 999_999_999 for i in itens):
        raise HTTPException(422, "Código do ramo inválido")
    if len({i.codigo for i in itens}) != len(itens):
        raise HTTPException(422, "Código do ramo repetido")
    with erros_producao():
        if itens:
            db.execute(
                text(
                    "INSERT INTO ramos_internos (tenant_id, codigo, produto)"
                    " VALUES (:tenant, :codigo, :produto)"
                    " ON CONFLICT (tenant_id, codigo) DO UPDATE SET produto = excluded.produto"
                ),
                [{"tenant": usuario.tenant_id, **i.model_dump()} for i in itens],
            )
        return ramos(db)
