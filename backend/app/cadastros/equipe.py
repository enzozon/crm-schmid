"""Pedido criado pela equipe (spec 044): preparo, leitura de documento e divergências."""

import json
from collections.abc import Callable
from hashlib import sha256
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import RowMapping, text
from sqlalchemy.orm import Session

from app.cadastros import leitura_pdf as pdf
from app.cadastros import schemas as s
from app.publico.documentos import caminho_da_chave

JA_CADASTRADA = ("cadastrado", "filial", "em_processo")
# Revalida a sessão, confirma a transação aberta e refixa a identidade na seguinte (`usuario_atual`)
Identidade = Callable[[], object]


def novo_pedido(db: Session, corretor: UUID) -> s.NovoPedido | None:
    ficha = (
        db.execute(
            text("""
            SELECT c.id, c.nome AS razao_social, c.nome_fantasia, c.documento AS cnpj, c.susep,
                   c.cep, c.logradouro, c.numero, c.complemento, c.bairro, c.cidade, c.uf,
                   c.email, c.telefone, c.whatsapp, c.responsavel_id, u.nome AS responsavel,
                   c.situacao_receita, c.receita_consultada_em
              FROM corretores c
              LEFT JOIN usuarios u ON (u.tenant_id, u.id) = (c.tenant_id, c.responsavel_id)
             WHERE c.id = :id AND c.tipo = 'pj' AND c.documento IS NOT NULL
               AND c.anonimizado_em IS NULL
        """),
            {"id": corretor},
        )
        .mappings()
        .one_or_none()
    )
    if ficha is None:
        return None
    seguradoras = (
        db.execute(
            text("""
            SELECT g.seguradora, n.nome, v.verificado_em AS situacao_em,
                   coalesce(nullif(v.status_verificado, 'nao_verificado'), v.status_planilha,
                            'nao_verificado')::text AS situacao
              FROM seguradora_config g
              JOIN seguradoras n ON n.codigo = g.seguradora
              LEFT JOIN vinculos_seguradora v ON (v.tenant_id, v.seguradora, v.corretor_id)
                                              = (g.tenant_id, g.seguradora, :id)
             ORDER BY n.ordem NULLS LAST, n.nome
        """),
            {"id": corretor},
        )
        .mappings()
        .all()
    )
    aberto = (
        db.execute(
            text("""
            SELECT p.id, p.protocolo, p.origem, p.criado_em FROM pedidos_cadastro p
             WHERE EXISTS (SELECT 1 FROM pedido_seguradoras s
                            WHERE (s.tenant_id, s.pedido_id) = (p.tenant_id, p.id)
                              AND s.cnpj = :cnpj
                              AND s.status NOT IN ('concluido', 'recusado', 'cancelado'))
             ORDER BY p.criado_em DESC, p.id LIMIT 1
        """),
            {"cnpj": ficha["cnpj"]},
        )
        .mappings()
        .one_or_none()
    )
    return s.NovoPedido.model_validate(
        {
            "ficha": ficha,
            "seguradoras": [
                {**x, "marcada": x["situacao"] not in JA_CADASTRADA} for x in seguradoras
            ],
            "pedido_aberto": aberto,
        }
    )


def ler_documento(
    db: Session, documento: UUID, cnpj: str, identidade: Identidade
) -> list[pdf.Lido] | None:
    """Lê pela função auditada e grava só o desfecho e os códigos de bloqueio.

    None = o arquivo não existe ou o documento saiu durante a leitura. O PDF é lido sem transação
    aberta. SemTexto e Ilegivel ficam gravados, para ninguém reler o arquivo a cada chamada.
    """
    linha = (
        db.execute(text("SELECT * FROM cadastro_ler_documento(:id)"), {"id": documento})
        .mappings()
        .one_or_none()
    )
    if linha is None:
        return None
    caminho = caminho_da_chave(linha["storage_chave"])
    if not caminho.is_file():
        return None
    if linha["mime"] != "application/pdf":
        raise pdf.SemTexto
    resumo = db.execute(
        text("SELECT sha256 FROM pedido_documentos WHERE id = :id"), {"id": documento}
    ).scalar_one_or_none()
    if resumo is None:  # removido por outra pessoa depois da leitura auditada
        return None
    db.commit()  # a auditoria vale e a conexão volta ao pool durante a leitura
    lidos: list[pdf.Lido] = []
    leitura, falha = "lido", None
    try:
        lidos = pdf.ler(caminho, linha["tipo"])
    except FileNotFoundError:  # removido enquanto esperava a vaga
        identidade()
        return None
    except (pdf.SemTexto, pdf.Ilegivel) as erro:
        leitura, falha = "sem_texto" if isinstance(erro, pdf.SemTexto) else "ilegivel", erro
    identidade()
    gravada = db.execute(
        text("SELECT cadastro_registrar_leitura(:id, :sha, :leitura, :b)"),
        {
            "id": documento,
            "sha": resumo,
            "leitura": leitura,
            "b": pdf.bloqueios(lidos, cnpj),
        },
    ).scalar_one()
    if not gravada:
        return None
    if falha is not None:
        identidade()  # confirma o desfecho: quem chama pode desfazer a transação
        raise falha
    return lidos


def _lidos(
    db: Session, pedido: UUID, cnpj: str, identidade: Identidade, *, so_novos: bool
) -> list[tuple[RowMapping, list[pdf.Lido]]]:
    saida = []
    for doc in (
        db.execute(
            text("""
            SELECT id, tipo FROM pedido_documentos
             WHERE pedido_id = :p AND situacao = 'ok' AND tipo = ANY(:tipos)
               AND mime = 'application/pdf'
               AND (leitura IS NULL OR (leitura = 'lido' AND NOT :so_novos))
             ORDER BY criado_em, id
        """),
            {"p": pedido, "tipos": list(pdf.TIPOS), "so_novos": so_novos},
        )
        .mappings()
        .all()
    ):
        try:
            saida.append((doc, ler_documento(db, doc["id"], cnpj, identidade) or []))
        except (pdf.SemTexto, pdf.Ilegivel):
            continue  # conferência manual: a leitura não derruba o pedido
    return saida


def _documentos(db: Session, pedido: UUID) -> set[UUID]:
    return set(
        db.execute(
            text("SELECT id FROM pedido_documentos WHERE pedido_id = :p AND situacao = 'ok'"),
            {"p": pedido},
        ).scalars()
    )


def ler_pendentes(db: Session, par: UUID, identidade: Identidade) -> tuple[UUID, set[UUID]] | None:
    """Antes de liberar um par da equipe, lê o que ninguém leu: a trava do banco usa o resultado.

    O que foi lido já sai confirmado: a recusa da liberação não o desfaz. Devolve o pedido e os
    documentos com que quem liberou contava, para `conferir_documentos`."""
    pedido = db.execute(
        text("""
            SELECT p.id, p.cnpj FROM pedido_seguradoras s
              JOIN pedidos_cadastro p ON (p.tenant_id, p.id) = (s.tenant_id, s.pedido_id)
             WHERE s.id = :par AND p.origem = 'equipe'
        """),
        {"par": par},
    ).one_or_none()
    if pedido is None:
        return None
    antes = _documentos(db, pedido.id)
    _lidos(db, pedido.id, pedido.cnpj, identidade, so_novos=True)
    identidade()
    return pedido.id, antes


def conferir_documentos(db: Session, lidos: tuple[UUID, set[UUID]] | None) -> None:
    """Chamar depois de `cadastro_mudar_status`, na mesma transação: só as travas dela impedem
    uma remoção entre a conferência e o commit. O 409 desfaz a liberação."""
    if lidos is not None and lidos[1] - _documentos(db, lidos[0]):
        raise HTTPException(409, detail="documento_removido")


def _hash(campo: str, valores: list[s.ValorFonte]) -> bytes:
    vistos = sorted({(v.fonte, pdf.comparavel(campo, v.valor)) for v in valores})
    return sha256(json.dumps(vistos).encode()).digest()


def _bloqueiam(db: Session, pedido: UUID) -> set[str]:
    """Os campos que travam o pedido da equipe, pelo mesmo critério de cadastro_trava_equipe."""
    return set(
        db.execute(
            text("""
            SELECT unnest(d.bloqueios) FROM pedido_documentos d
             WHERE d.pedido_id = :id AND d.situacao = 'ok'
            UNION SELECT unnest(ARRAY[
                CASE WHEN k.documento IS DISTINCT FROM p.cnpj THEN 'cnpj' END,
                CASE WHEN upper(btrim(k.situacao_receita)) NOT IN ('ATIVA', 'ATIVO')
                     THEN 'situacao' END])
              FROM pedidos_cadastro p
              JOIN corretores k ON (k.tenant_id, k.id) = (p.tenant_id, p.corretor_id)
             WHERE p.id = :id
        """),
            {"id": pedido},
        ).scalars()
    )


def divergencias(
    db: Session, pedido: UUID, identidade: Identidade
) -> list[tuple[s.Divergencia, bytes]] | None:
    linha = (
        db.execute(
            text("""
            SELECT p.cnpj, p.origem,
                   jsonb_build_object('razao_social', p.razao_social, 'cnpj', p.cnpj,
                       'susep', p.susep, 'cep', p.cep, 'cidade', p.cidade, 'uf', p.uf) AS pedido,
                   jsonb_build_object('razao_social', c.nome, 'cnpj', c.documento,
                       'susep', c.susep, 'cep', c.cep, 'cidade', c.cidade, 'uf', c.uf) AS ficha,
                   jsonb_build_object('razao_social', c.razao_social_receita,
                       'cidade', c.municipio_receita, 'uf', c.uf_receita,
                       'situacao', c.situacao_receita) AS receita
              FROM pedidos_cadastro p
              LEFT JOIN corretores c ON (c.tenant_id, c.id) = (p.tenant_id, p.corretor_id)
             WHERE p.id = :id
        """),
            {"id": pedido},
        )
        .mappings()
        .one_or_none()
    )
    if linha is None:
        return None
    valores: dict[str, list[s.ValorFonte]] = {campo: [] for campo in s.CAMPOS_DIVERGENCIA}
    for doc, lidos in _lidos(db, pedido, linha["cnpj"], identidade, so_novos=False):
        for x in lidos:
            valores[x.campo].append(
                s.ValorFonte(
                    fonte="documento",
                    valor=x.valor,
                    documento_id=doc["id"],
                    documento_tipo=doc["tipo"],
                    trecho=x.trecho,
                    pagina=x.pagina,
                )
            )
    for fonte in ("ficha", "pedido", "receita"):
        for campo, valor in linha[fonte].items():
            if valor and valor.strip():
                valores[campo].append(s.ValorFonte(fonte=fonte, valor=valor))
    conferidas: dict[str, Any] = {
        x["campo"]: x
        for x in db.execute(
            text("""
            SELECT d.campo, d.valores_sha256, d.conferida_em, u.nome
              FROM pedido_divergencias_conferidas d
              LEFT JOIN usuarios u ON (u.tenant_id, u.id) = (d.tenant_id, d.conferida_por)
             WHERE d.pedido_id = :id
        """),
            {"id": pedido},
        ).mappings()
    }
    bloqueiam = _bloqueiam(db, pedido) if linha["origem"] == "equipe" else set()
    saida = []
    for campo in s.CAMPOS_DIVERGENCIA:
        vistos = valores[campo]
        distintos = {pdf.comparavel(campo, v.valor) for v in vistos}
        if len(distintos) < 2 and not (campo == "situacao" and distintos - {"ativa"}):
            continue
        resumo = _hash(campo, vistos)
        conferida = conferidas.get(campo)
        if conferida is not None and bytes(conferida["valores_sha256"]) != resumo:
            conferida = None  # os valores mudaram depois da conferência
        saida.append(
            (
                s.Divergencia(
                    campo=campo,
                    valores=vistos,
                    bloqueia=campo in bloqueiam,
                    conferida_por=conferida["nome"] if conferida else None,
                    conferida_em=conferida["conferida_em"] if conferida else None,
                ),
                resumo,
            )
        )
    return saida
