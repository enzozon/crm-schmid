"""Funil do cadastro e leads (spec 020, T20-3). Leitura pela RLS do crm_app (gestor e
administrativo do tenant); escrita só pelas funções funil_lead_*."""

from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.cadastros import schemas as s

POR_PAGINA = 50
RETENCAO_DIAS = 90

FUNIL = text(
    """
    SELECT etapa, acao, campo, faixa, sum(total)::bigint AS total,
           sum(segundos_soma)::bigint AS segundos
      FROM funil_etapas_dia
     WHERE dia BETWEEN :de AND :ate
     GROUP BY etapa, acao, campo, faixa
    """
)


def _etapa(etapa: int, linhas: list[Any]) -> s.EtapaFunil:
    def soma(acao: str) -> int:
        return sum(r.total for r in linhas if r.acao == acao)

    entrou, concluiu = soma("entrou"), soma("concluiu")
    segundos = sum(r.segundos for r in linhas if r.acao == "concluiu")
    campos: dict[str, int] = {}
    for r in linhas:
        if r.acao == "saiu" and r.campo:
            campos[r.campo] = campos.get(r.campo, 0) + r.total
    # D-20-7: saiu = entrou − concluiu, nunca negativo (virada do dia); taxa até 100%
    taxa = None if entrou == 0 else min(100.0, round(concluiu * 100 / entrou, 1))
    if entrou == 0 and concluiu:
        taxa = 100.0
    return s.EtapaFunil(
        etapa=etapa,
        entrou=entrou,
        concluiu=concluiu,
        saiu=max(0, entrou - concluiu),
        taxa_conclusao=taxa,
        segundos_medio=round(segundos / concluiu, 1) if concluiu else None,
        faixas=[
            sum(r.total for r in linhas if r.acao == "concluiu" and r.faixa == f)
            for f in range(1, 6)
        ],
        ultimos_campos=[
            s.CampoFunil(campo=c, total=t)
            for c, t in sorted(campos.items(), key=lambda par: (-par[1], par[0]))[:5]
        ],
    )


def funil(db: Session, de: date, ate: date) -> s.FunilEtapas:
    linhas = db.execute(FUNIL, {"de": de, "ate": ate}).all()
    estoque = db.execute(text("SELECT status, count(*) AS n FROM cadastro_leads GROUP BY status"))
    por_status = {r.status: r.n for r in estoque}
    return s.FunilEtapas(
        etapas=[_etapa(e, [r for r in linhas if r.etapa == e]) for e in range(1, 6)],
        leads=s.EstoqueLeads(total=sum(por_status.values()), por_status=por_status),
    )


COLUNAS = f"""
    l.id, l.cnpj, l.razao_social, l.contato_nome, l.telefone, l.whatsapp, l.email,
    l.etapa_concluida, l.status, l.pedido_id IS NOT NULL AS convertido, l.retomado_em,
    l.observacao, l.dados, l.pedido_id,
    count(*) OVER (PARTITION BY l.cnpj) AS tentativas,
    GREATEST(0, {RETENCAO_DIAS} - floor(extract(epoch FROM now() - l.retomado_em) / 86400))::int
        AS expira_em_dias,
    u.id AS responsavel_id, u.nome AS responsavel_nome
"""
BASE = f"""
    SELECT {COLUNAS} FROM cadastro_leads l
      LEFT JOIN usuarios u ON u.tenant_id = l.tenant_id AND u.id = l.responsavel_id
"""


def _responsavel(id_: UUID | None, nome: str | None) -> s.ResponsavelLead | None:
    return s.ResponsavelLead(id=id_, nome=nome or "") if id_ else None


def _item(linha: Any) -> dict[str, Any]:
    dados = dict(linha)
    dados["responsavel"] = _responsavel(dados.pop("responsavel_id"), dados.pop("responsavel_nome"))
    return dados


def listar(db: Session, filtros: s.FiltrosLeads) -> s.ListaLeads:
    # tentativas contam todos os rascunhos do CNPJ, antes dos filtros (D-20-5)
    condicoes: list[str] = []
    params: dict[str, Any] = {}
    if filtros.status:
        condicoes.append("status = :status")
        params["status"] = filtros.status
    if filtros.responsavel_id:
        condicoes.append("responsavel_id = :resp")
        params["resp"] = filtros.responsavel_id
    if filtros.q and (q := filtros.q.strip()):
        digitos = "".join(c for c in q if c.isdigit())
        escapado = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        condicoes.append("(razao_social ILIKE :q" + (" OR cnpj LIKE :cnpj)" if digitos else ")"))
        params["q"] = f"%{escapado}%"
        params["cnpj"] = f"%{digitos}%"
    onde = " AND ".join(condicoes) or "true"
    filtrados = f"WITH todos AS ({BASE}) SELECT * FROM todos WHERE {onde}"
    linhas = db.execute(
        text(f"{filtrados} ORDER BY retomado_em DESC, id LIMIT :limite OFFSET :inicio"),
        params | {"limite": POR_PAGINA, "inicio": (filtros.pagina - 1) * POR_PAGINA},
    ).mappings()
    total = db.execute(text(f"SELECT count(*) FROM ({filtrados}) f"), params).scalar_one()
    return s.ListaLeads(itens=[s.ItemLead.model_validate(_item(r)) for r in linhas], total=total)


def detalhe(db: Session, id_: UUID) -> s.Lead | None:
    linha = (
        db.execute(text(f"WITH todos AS ({BASE}) SELECT * FROM todos WHERE id = :id"), {"id": id_})
        .mappings()
        .one_or_none()
    )
    if linha is None:
        return None
    historico = db.execute(
        text(
            "SELECT h.tipo, h.de, h.para, h.criado_em, u.id AS autor_id, u.nome AS autor_nome"
            " FROM cadastro_lead_historico h"
            " LEFT JOIN usuarios u ON u.tenant_id = h.tenant_id AND u.id = h.autor_id"
            " WHERE h.lead_id = :id ORDER BY h.id"
        ),
        {"id": id_},
    ).mappings()
    return s.Lead.model_validate(
        _item(linha)
        | {
            "historico": [
                {**h, "autor": _responsavel(h["autor_id"], h["autor_nome"])} for h in historico
            ]
        }
    )
