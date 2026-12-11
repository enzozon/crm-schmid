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


def _semanas(restantes: list[date], falta: int) -> list[s.RitmoSemana]:
    """`falta` em centavos; o resto da divisão vai para a última semana (soma exata)."""
    por_semana: dict[tuple[int, int], list[date]] = defaultdict(list)
    for d in restantes:
        por_semana[d.isocalendar()[:2]].append(d)
    grupos = list(por_semana.values())
    valores = [falta * len(dias) // len(restantes) for dias in grupos[:-1]]
    valores.append(falta - sum(valores))
    return [
        s.RitmoSemana(inicio=dias[0], fim=dias[-1], dias_uteis=len(dias), valor=v / 100)
        for dias, v in zip(grupos, valores, strict=True)
    ]


def calcular(valores: dict[str, tuple[float, float]], ref: date) -> s.RitmoMeta | None:
    """`valores`: produto -> (realizado, objetivo) do mês. Sem Total com objetivo > 0, None."""
    mes = uteis(ref.replace(day=1), ref.replace(day=monthrange(ref.year, ref.month)[1]))
    ate_ref = [d for d in mes if d <= ref]
    restantes = [d for d in mes if d > ref]
    linhas = []
    for produto in get_args(s.ProdutoRitmo):
        realizado, objetivo = valores.get(produto, (0.0, 0.0))
        # contas e comparações em centavos inteiros: sem ruído de float no selo
        real_c, obj_c = round(realizado * 100), round(objetivo * 100)
        if obj_c <= 0:
            continue
        esp_c = round(obj_c * len(ate_ref) / len(mes))
        dif_c = real_c - esp_c
        falta_c = max(obj_c - real_c, 0)
        pendente = bool(restantes) and falta_c > 0
        if falta_c == 0:
            selo: s.SeloRitmo = "meta_atingida"
        elif not ate_ref:  # ref antes do 1º dia útil: ainda não há esperado
            selo = "sem_base"
        else:
            selo = "a_frente" if dif_c >= 0 else "atras"
        linhas.append(
            s.RitmoLinha(
                produto=produto,
                realizado=real_c / 100,
                objetivo=obj_c / 100,
                pct_atingido=100 * real_c / obj_c,
                esperado=esp_c / 100,
                diferenca=dif_c / 100,
                diferenca_pct=100 * dif_c / esp_c if esp_c else 0.0,
                selo=selo,
                falta_por_dia=round(falta_c / len(restantes)) / 100 if pendente else None,
                semanas=_semanas(restantes, falta_c) if pendente else [],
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
