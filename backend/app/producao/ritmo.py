"""Ritmo da meta do mês do grupo (spec 023): esperado até a ref, saldo por dia e por semana."""

from calendar import monthrange
from collections import defaultdict
from datetime import date, timedelta
from typing import get_args

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.base_corretores.dias_uteis import feriados
from app.producao import schemas as s


def uteis(inicio: date, fim: date) -> list[date]:
    """Dias seg–sex de inicio a fim (inclusive), sem feriados nacionais, do ES e de Vitória."""
    fer = {d for ano in {inicio.year, fim.year} for d in feriados(ano)}
    dias = (inicio + timedelta(n) for n in range((fim - inicio).days + 1))
    return [d for d in dias if d.weekday() < 5 and d not in fer]


def _semanas(restantes: list[date], falta: float) -> list[s.RitmoSemana]:
    por_semana: dict[tuple[int, int], list[date]] = defaultdict(list)
    for d in restantes:
        por_semana[d.isocalendar()[:2]].append(d)
    return [
        s.RitmoSemana(
            inicio=dias[0],
            fim=dias[-1],
            dias_uteis=len(dias),
            valor=falta * len(dias) / len(restantes),
        )
        for dias in por_semana.values()
    ]


def calcular(valores: dict[str, tuple[float, float]], ref: date) -> s.RitmoMeta | None:
    """`valores`: produto -> (realizado, objetivo) do mês. Sem Total com objetivo > 0, None."""
    mes = uteis(ref.replace(day=1), ref.replace(day=monthrange(ref.year, ref.month)[1]))
    ate_ref = [d for d in mes if d <= ref]
    restantes = [d for d in mes if d > ref]
    linhas = []
    for produto in get_args(s.ProdutoRitmo):
        realizado, objetivo = valores.get(produto, (0.0, 0.0))
        if objetivo <= 0:
            continue
        esperado = objetivo * len(ate_ref) / len(mes)
        diferenca = realizado - esperado
        atingida = realizado >= objetivo
        falta = max(objetivo - realizado, 0.0)
        linhas.append(
            s.RitmoLinha(
                produto=produto,
                realizado=realizado,
                objetivo=objetivo,
                pct_atingido=100 * realizado / objetivo,
                esperado=esperado,
                diferenca=diferenca,
                diferenca_pct=100 * diferenca / esperado if esperado else 0.0,
                selo="meta_atingida" if atingida else "a_frente" if diferenca >= 0 else "atras",
                falta_por_dia=falta / len(restantes) if restantes and not atingida else None,
                semanas=_semanas(restantes, falta) if restantes and not atingida else [],
            )
        )
    if not any(item.produto == "total" for item in linhas):
        return None
    return s.RitmoMeta(
        referencia=ref,
        dias_uteis_mes=len(mes),
        dias_uteis_ate_ref=len(ate_ref),
        dias_uteis_restantes=len(restantes),
        linhas=linhas,
    )


def ritmo_meta(db: Session, ref: date | None) -> s.RitmoMeta | None:
    if ref is None:
        return None
    # Função SECURITY DEFINER: `producao_grupo` é só da gestão, o comercial vê só estes agregados.
    rows = db.execute(text("SELECT * FROM producao_grupo_mes(:ref)"), {"ref": ref}).all()
    valores = {
        r.produto: (float(r.realizado), float(r.objetivo))
        for r in rows
        if r.realizado is not None and r.objetivo is not None
    }
    return calcular(valores, ref)
