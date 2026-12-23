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
FORA_DO_OFICIAL = "corretoras_fora_do_oficial"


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
    fechado: bool = False  # se o mês já estava fechado quando foi gravado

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
        return replace(
            self,
            comissao_vazia=motivo,
            corretoras={d: replace(p, comissao=None) for d, p in self.corretoras.items()},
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
        for e in apuracao.emissoes:
            if e.dia.replace(day=1) == m.month:
                emitido[_chave(e.corretora, m.month)].append(e.centavos)
        linhas = [(_chave(li.corretora, m.month), li.comissao) for li in extrato.linhas]
        provisoria = extrato.provisorio or any(comissao is None for _, comissao in linhas)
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


def gravar_detalhes(
    db: Session, tenant: UUID, detalhes: list[Detalhe], abertura: date, abertura_nova: date
) -> str | None:
    """Mês aberto recebe a última coleta, também o que ela acaba de fechar (`abertura_nova`). Mês
    já fechado grava uma vez, se somar o total oficial.
    Devolve o motivo com os meses que ficaram sem detalhe por não somarem o oficial."""
    for detalhe in detalhes:
        lido = replace(detalhe, fechado=detalhe.mes < abertura_nova)
        novo = _para_mes_fechado(db, tenant, lido) if lido.mes < abertura else lido
        if novo:
            _trocar(db, tenant, novo)
    gravados = set(
        db.scalars(
            text("SELECT competencia FROM justos_corretoras_meses WHERE tenant_id=:t"),
            {"t": tenant},
        )
    )
    faltam = [f"{d.mes:%Y-%m}" for d in detalhes if d.mes not in gravados]
    return " ".join([FORA_DO_OFICIAL, *faltam]) if faltam else None


def _para_mes_fechado(db: Session, tenant: UUID, novo: Detalhe) -> Detalhe | None:
    """O que gravar em um mês fechado, ou None para deixar como está."""
    chave = {"t": tenant, "m": novo.mes}
    oficial = db.execute(
        text("""
        SELECT (m.mes->>'premium_cents')::bigint AS premio,  -- emitida: o desconto não é dividido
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
    # Sem oficial, só vale o que foi gravado já com o mês fechado.
    if atual and (
        atual.fechado if oficial is None else atual.total == (oficial.premio, oficial.quantidade)
    ):
        # A produção não muda mais: só a comissão que falta ou que não é a oficial.
        if atual.comissao is not None and (oficial is None or atual.comissao == oficial.comissao):
            return None
        if novo.comissao is not None and _emissoes(atual) == _emissoes(novo):
            return novo
        if atual.comissao is None and (
            atual.comissao_vazia == "diverge" or novo.comissao_vazia == "provisoria"
        ):
            return None
        return atual.sem_comissao("diverge")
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
            "SELECT comissao_vazia,fechado FROM justos_corretoras_meses"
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
        cabeca.fechado,
    )


def _trocar(db: Session, tenant: UUID, detalhe: Detalhe) -> None:
    chave = {"t": tenant, "m": detalhe.mes}
    db.execute(
        text("DELETE FROM justos_corretoras_meses WHERE tenant_id=:t AND competencia=:m"), chave
    )
    db.execute(
        text(
            "INSERT INTO justos_corretoras_meses(tenant_id,competencia,comissao_vazia,fechado)"
            " VALUES(:t,:m,:v,:f)"
        ),
        chave | {"v": detalhe.comissao_vazia, "f": detalhe.fechado},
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
