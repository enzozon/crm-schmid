"""Consultas de cadastro com o contexto de RLS da sessão HTTP."""

import re
from collections import defaultdict
from datetime import UTC, datetime, time
from typing import Any
from uuid import UUID

from sqlalchemy import RowMapping, text
from sqlalchemy.orm import Session

from app.cadastros import schemas as s

COLUNAS_PAR = """
    id, pedido_id, seguradora, cnpj, status, responsavel_id, protocolo_seguradora,
    corretor_avisado_em, corretor_avisado_obs, criado_em, atualizado_em
"""
COLUNAS_HISTORICO = "id, par_id, de, para, usuario_id, origem, observacao, criado_em"


def par(db: Session, id: UUID) -> RowMapping | None:
    return (
        db.execute(text(f"SELECT {COLUNAS_PAR} FROM pedido_seguradoras WHERE id = :id"), {"id": id})
        .mappings()
        .one_or_none()
    )


def ultimo_historico(db: Session, id: UUID) -> s.Historico:
    linha = (
        db.execute(
            text(f"""
            SELECT {COLUNAS_HISTORICO} FROM pedido_historico
            WHERE par_id = :id ORDER BY id DESC LIMIT 1
        """),
            {"id": id},
        )
        .mappings()
        .one()
    )
    return s.Historico.model_validate(linha)


def listar(db: Session, filtros: s.FiltrosPares) -> s.ListaPares:
    condicoes = []
    params: dict[str, Any] = {"offset": (filtros.pagina - 1) * 50}
    if filtros.status is not None:
        condicoes.append("s.status = CAST(:status AS status_pedido_seguradora)")
        params["status"] = filtros.status
    if filtros.seguradora is not None:
        condicoes.append("s.seguradora = :seguradora")
        params["seguradora"] = filtros.seguradora
    if filtros.desde is not None:
        condicoes.append("s.atualizado_em >= :desde")
        params["desde"] = datetime.combine(filtros.desde, time.min, UTC)
    if filtros.ate is not None:
        condicoes.append("s.atualizado_em <= :ate")
        params["ate"] = datetime.combine(filtros.ate, time.max, UTC)
    if filtros.q and (busca := filtros.q.strip()):
        alternativas = [
            "strpos(lower(p.razao_social), lower(:busca)) > 0",
            "strpos(lower(p.protocolo), lower(:busca)) > 0",
        ]
        params["busca"] = busca
        if (digitos := re.sub(r"[^0-9]", "", busca)) and re.fullmatch(r"[0-9./\s-]+", busca):
            alternativas.append("strpos(s.cnpj, :digitos) > 0")
            params["digitos"] = digitos
        condicoes.append("(" + " OR ".join(alternativas) + ")")
    onde = " AND ".join(condicoes) if condicoes else "true"
    linhas = (
        db.execute(
            text(f"""
            WITH filtrados AS (
                SELECT s.id AS par_id, s.pedido_id, p.protocolo, s.cnpj, p.razao_social,
                       s.seguradora, s.status, s.atualizado_em, s.corretor_avisado_em,
                       p.duplicado_de IS NOT NULL AS duplicado
                FROM pedido_seguradoras s
                JOIN pedidos_cadastro p ON (p.tenant_id, p.id) = (s.tenant_id, s.pedido_id)
                WHERE {onde}
            )
            SELECT pagina.*, contagem.total
            FROM (SELECT count(*) AS total FROM filtrados) contagem
            LEFT JOIN (
                SELECT * FROM filtrados ORDER BY atualizado_em DESC, par_id LIMIT 50 OFFSET :offset
            ) pagina ON true
            ORDER BY pagina.atualizado_em DESC, pagina.par_id
        """),
            params,
        )
        .mappings()
        .all()
    )
    return s.ListaPares(
        itens=[s.ItemPar.model_validate(linha) for linha in linhas if linha["par_id"] is not None],
        total=linhas[0]["total"],
    )


def detalhe(db: Session, id: UUID, *, pode_ver_aceite: bool) -> s.Pedido | None:
    pedido = (
        db.execute(
            text("""
            SELECT id, protocolo, cnpj, razao_social, susep, cep, logradouro, numero,
                   complemento, bairro, cidade, uf, contato_nome, email, telefone, whatsapp,
                   multicalculo, foco, producao_ano, simples, aliquota_iss, inscricao_municipal,
                   origem, duplicado_de, autopreenchimento_falhou, requisitos_versao, corretor_id,
                   responsavel_id, token_expira_em, token_revogado_em, criado_em
            FROM pedidos_cadastro WHERE id = :id
        """),
            {"id": id},
        )
        .mappings()
        .one_or_none()
    )
    if pedido is None:
        return None
    historicos: dict[UUID, list[s.Historico]] = defaultdict(list)
    for linha in db.execute(
        text(f"""
            SELECT {COLUNAS_HISTORICO} FROM pedido_historico
            WHERE par_id IN (SELECT id FROM pedido_seguradoras WHERE pedido_id = :id)
            ORDER BY id
        """),
        {"id": id},
    ).mappings():
        historico = s.Historico.model_validate(linha)
        historicos[historico.par_id].append(historico)
    pares = [
        s.ParDetalhado.model_validate({**linha, "historico": historicos[linha["id"]]})
        for linha in db.execute(
            text(f"""
                SELECT {COLUNAS_PAR} FROM pedido_seguradoras
                WHERE pedido_id = :id ORDER BY seguradora
            """),
            {"id": id},
        ).mappings()
    ]
    aceite, documentos = None, None
    if pode_ver_aceite:
        aceite = (
            db.execute(
                text("""
                SELECT id, termo_versao, itens, encode(texto_sha256, 'hex') AS texto_sha256,
                       seguradoras_ciencia, aceito_em
                FROM pedido_aceites WHERE pedido_id = :id AND termo_versao <> 'forms-legado'
                ORDER BY aceito_em DESC, id DESC LIMIT 1
            """),
                {"id": id},
            )
            .mappings()
            .one_or_none()
        )
        documentos = (
            db.execute(
                text("""
                SELECT id, tipo, mime, tamanho, encode(sha256, 'hex') AS sha256, situacao,
                       excluir_em, criado_em
                FROM pedido_documentos WHERE pedido_id = :id ORDER BY criado_em, id
            """),
                {"id": id},
            )
            .mappings()
            .all()
        )
    return s.Pedido.model_validate(
        {**pedido, "pares": pares, "aceite": aceite, "documentos": documentos}
    )


def config(db: Session, *, gestor: bool) -> list[s.Config | s.ConfigGestor]:
    colunas = "seguradora, requisitos, versao, disparo_automatico, envio_real_ativo"
    if gestor:
        colunas += ", valores_fixos"
    modelo = s.ConfigGestor if gestor else s.Config
    return [
        modelo.model_validate(linha)
        for linha in db.execute(
            text(f"SELECT {colunas} FROM seguradora_config ORDER BY seguradora")
        ).mappings()
    ]


def resumo(db: Session) -> list[s.TotalStatus]:
    return [
        s.TotalStatus.model_validate(linha)
        for linha in db.execute(
            text("""
                SELECT seguradora, status, count(*) AS total
                FROM pedido_seguradoras GROUP BY seguradora, status ORDER BY seguradora, status
            """)
        ).mappings()
    ]
