"""Produção da Justos por corretora e mês (spec 051): conta, conferência e gravação.

Nunca derruba a coleta total: quem chama trata a falha à parte.
"""

from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.cadastros.listas import FalhaLista
from app.justos.coletor import PESSOA_FISICA, Apuracao, Extrato, _centavos

ZERO = Decimal(0)


@dataclass(frozen=True)
class Producao:
    premio: int
    quantidade: int
    comissao: int | None


@dataclass(frozen=True)
class Detalhe:
    """Um mês que já bate com o total. `documento` None soma as corretoras pessoa física."""

    mes: date
    comissao_vazia: Literal["provisoria", "diverge"] | None
    corretoras: dict[str | None, Producao] = field(repr=False)

    @property
    def total(self) -> tuple[int, int]:
        linhas = self.corretoras.values()
        return sum(p.premio for p in linhas), sum(p.quantidade for p in linhas)

    @property
    def comissao(self) -> int | None:
        if self.comissao_vazia:
            return None
        return sum(p.comissao or 0 for p in self.corretoras.values())

    def sem_comissao(self, motivo: Literal["provisoria", "diverge"]) -> "Detalhe":
        return Detalhe(
            self.mes, motivo, {d: replace(p, comissao=None) for d, p in self.corretoras.items()}
        )


def _chave(documento: str | None, mes: date) -> str | None:
    if documento is None:
        raise FalhaLista(f"corretora_sem_documento {mes:%Y-%m}")
    return None if documento == PESSOA_FISICA else documento


def detalhar(extratos: list[Extrato], apuracao: Apuracao) -> list[Detalhe]:
    """Divide cada mês da apuração por corretora. Prêmio e quantidade batem exato ou nada sai."""
    por_mes = {e.mes: e for e in extratos}
    detalhes = []
    for m in apuracao.meses:
        extrato = por_mes[m.month]
        emitido: dict[str | None, list[int]] = defaultdict(list)
        for documento, dia, centavos in apuracao.emissoes:
            if dia.replace(day=1) == m.month:
                emitido[_chave(documento, m.month)].append(centavos)
        linhas = [(_chave(li.corretora, m.month), li.comissao) for li in extrato.linhas]
        provisoria = any(comissao is None for _, comissao in linhas)
        detalhe = Detalhe(
            m.month,
            None,
            {
                doc: Producao(
                    premio=sum(emitido.get(doc, [])),
                    quantidade=len(emitido.get(doc, [])),
                    comissao=_centavos(sum((c or ZERO for d, c in linhas if d == doc), ZERO)),
                )
                for doc in {*emitido, *(d for d, _ in linhas)}
            },
        )
        if detalhe.total != (m.premium_cents, m.documents):
            raise FalhaLista(f"corretoras_divergem {m.month:%Y-%m}")
        if provisoria:
            detalhe = detalhe.sem_comissao("provisoria")
        elif detalhe.comissao != m.commission_panel_cents:
            detalhe = detalhe.sem_comissao("diverge")
        detalhes.append(detalhe)
    return detalhes


def gravar_detalhes(db: Session, tenant: UUID, detalhes: list[Detalhe], abertura: date) -> None:
    """Mês aberto recebe a última coleta. Mês fechado grava uma vez, se somar o total oficial."""
    for detalhe in detalhes:
        novo = _para_mes_fechado(db, tenant, detalhe) if detalhe.mes < abertura else detalhe
        if novo:
            _trocar(db, tenant, novo)


def _para_mes_fechado(db: Session, tenant: UUID, novo: Detalhe) -> Detalhe | None:
    """O que gravar em um mês fechado, ou None para deixar como está."""
    chave = {"t": tenant, "m": novo.mes}
    oficial = db.execute(
        text("""
        SELECT (m.mes->>'premium_cents')::bigint + (m.mes->>'adjustment_cents')::bigint AS premio,
               (m.mes->>'documents')::int AS quantidade,
               (m.mes->>'commission_panel_cents')::bigint AS comissao
          FROM justos_renda_competencias c
          JOIN justos_renda_importacoes i
            ON i.tenant_id = c.tenant_id AND i.id = c.importacao_id
         CROSS JOIN LATERAL jsonb_array_elements(i.payload->'months') AS m(mes)
         WHERE c.tenant_id = :t AND c.competencia = :m
           AND (m.mes->>'month')::date = c.competencia"""),
        chave,
    ).first()
    if oficial and novo.comissao is not None and novo.comissao != oficial.comissao:
        novo = novo.sem_comissao("diverge")
    atual = _ler(db, tenant, novo.mes)
    if atual and (oficial is None or atual.total == (oficial.premio, oficial.quantidade)):
        # Já fechado e certo: só falta a comissão que o portal ainda não tinha preenchido.
        completa = atual.comissao is None and novo.comissao is not None
        return novo if completa and _emissoes(atual) == _emissoes(novo) else None
    if oficial is None or novo.total == (oficial.premio, oficial.quantidade):
        return novo
    if atual:  # sobra de quando o mês estava aberto: não soma o total que vale
        db.execute(
            text("DELETE FROM justos_corretoras_meses WHERE tenant_id=:t AND competencia=:m"),
            chave,
        )
    return None


def _emissoes(detalhe: Detalhe) -> dict[str | None, tuple[int, int]]:
    return {d: (p.premio, p.quantidade) for d, p in detalhe.corretoras.items() if p.quantidade}


def _ler(db: Session, tenant: UUID, mes: date) -> Detalhe | None:
    chave = {"t": tenant, "m": mes}
    cabeca = db.execute(
        text(
            "SELECT comissao_vazia FROM justos_corretoras_meses"
            " WHERE tenant_id=:t AND competencia=:m"
        ),
        chave,
    ).first()
    if cabeca is None:
        return None
    linhas = db.execute(
        text(
            "SELECT documento,premio_centavos,quantidade,comissao_centavos"
            " FROM justos_corretoras WHERE tenant_id=:t AND competencia=:m"
        ),
        chave,
    )
    return Detalhe(
        mes,
        cabeca.comissao_vazia,
        {r.documento: Producao(*r[1:]) for r in linhas},
    )


def _trocar(db: Session, tenant: UUID, detalhe: Detalhe) -> None:
    chave = {"t": tenant, "m": detalhe.mes}
    db.execute(
        text("DELETE FROM justos_corretoras_meses WHERE tenant_id=:t AND competencia=:m"), chave
    )
    db.execute(
        text(
            "INSERT INTO justos_corretoras_meses(tenant_id,competencia,comissao_vazia)"
            " VALUES(:t,:m,:v)"
        ),
        chave | {"v": detalhe.comissao_vazia},
    )
    if detalhe.corretoras:
        db.execute(
            text(
                "INSERT INTO justos_corretoras(tenant_id,competencia,documento,premio_centavos,"
                "quantidade,comissao_centavos) VALUES(:t,:m,:d,:p,:q,:c)"
            ),
            [
                chave | {"d": d, "p": p.premio, "q": p.quantidade, "c": p.comissao}
                for d, p in detalhe.corretoras.items()
            ],
        )
