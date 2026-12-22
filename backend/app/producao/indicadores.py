"""Indicadores calculados sobre o conjunto visível e filtrado."""

from calendar import isleap, monthrange
from collections import Counter, defaultdict
from datetime import date, timedelta
from functools import cache, partial
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.base_corretores.dias_uteis import _NACIONAIS_FIXOS, _pascoa
from app.producao import consultas as q
from app.producao import schemas as s
from app.producao.ritmo import ritmo_meta

REAL = ("realizado", "pct_cresc_real")
ITENS = ("itens", "pct_cresc_itens")
JANELA_ALERTA = 3
MEDIA_MINIMA_ALERTA = 5000
FRACAO_ALERTA = 0.7


def _pct_br(valor: float) -> str:
    return f"{valor:.1f}%".replace(".", ",")


def _brl(valor: float) -> str:
    # 1234567.8 -> "R$ 1.234.567,80"
    return "R$ " + f"{valor:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


def mes_anterior(comp: date, n: int = 1) -> date:
    ano, mes = divmod(comp.year * 12 + comp.month - 1 - n, 12)
    return date(ano, mes + 1, 1)


def variacao(atual: float | None, base: float | None) -> float | None:
    return 100 * (atual - base) / base if atual is not None and base else None


def visao(
    db: Session,
    periodo: s.PeriodoProducao,
    ref: date | None,
    comp: date | None,
    produto: s.ProdutoProducao | None,
    busca: str | None,
    escopo: s.EscopoProducao,
) -> s.VisaoGeralProducao:
    lido = q.contexto(db, ref, comp)
    ref, comp = lido[:2]
    vistos = q.nomes(db, ref)
    filtro = vistos.filtro(busca)
    pel_de = cache(partial(q.pel, db))  # só nesta requisição
    todos_premios = q.pa(db)
    tabela = q.tabela(
        db,
        ref,
        comp,
        periodo,
        produto,
        busca,
        "total:desc",
        vistos=vistos,
        lido=lido,
        ler_pel=pel_de,
        premios_lidos=todos_premios,
    )
    itens = tabela.itens
    # os totais somam todas as linhas do recorte, não só as de quem aparece (spec 042, regra 3)
    rows = [r for r in pel_de(ref, periodo) if not filtro or filtro(r)]
    principais = [r for grupo in q.agrupar(rows).values() for r in q.principais(grupo, produto)]
    pel = [i for i in itens if i.total is not None]
    positivos = [i for i in pel if (i.total or 0) > 0]
    negativos = [i for i in pel if (i.total or 0) < 0]
    soma_positivos = sum(i.total or 0 for i in positivos)
    acumulado = 0.0
    pontos = []
    n80 = 0
    for ordem, i in enumerate(positivos, 1):
        acumulado += i.total or 0
        pct = 100 * acumulado / soma_positivos
        pontos.append(
            s.ParetoPonto(
                ordem=ordem,
                corretor_id=i.corretor_id,
                nome=i.nome,
                acumulado_pct=pct,
            )
        )
        if n80 == 0 and pct >= 80:
            n80 = ordem
    mix = []
    treemap = []
    for p in q.PRODUTOS:
        if produto and p != produto:
            continue
        produtos = [r for r in rows if r["produto"] == p]
        valor = q.soma(produtos, "realizado")
        if valor is None:
            continue
        mix.append(
            s.MixProdutoItem(produto=p, valor=valor, pct=0, fonte=q.fonte(produtos, "realizado"))
        )
        elementos = [
            s.TreemapCorretoraItem(corretor_id=i.corretor_id, nome=i.nome, valor=v)
            for i in pel
            if (v := getattr(i, p)) is not None and v > 0
        ]
        treemap.append(
            s.TreemapProdutoGrupo(
                produto=p,
                total=sum(e.valor for e in elementos),
                itens=elementos,
            )
        )
    soma_mix = sum(m.valor for m in mix)
    if soma_mix:
        for m in mix:
            m.pct = 100 * m.valor / soma_mix
    premios = [r for r in q.filtrar_pa(todos_premios, produto) if not filtro or filtro(r)]
    anterior = mes_anterior(comp) if comp and comp.year > 1 else None
    pa_atual = [r for r in premios if r["competencia"] == comp]
    pa_anterior = [r for r in premios if r["competencia"] == anterior]
    valor_pa, base_pa = q.soma(pa_atual, "premio"), q.soma(pa_anterior, "premio")
    premio_por_corretor = q.agrupar(premios)
    alertas = [
        s.AlertaProducao(
            corretor_id=i.corretor_id,
            chave_origem=i.chave_origem,
            nome=i.nome,
            tipo="producao_negativa",
            valor=i.total or 0,
            detalhe="Produção negativa no período",
            severidade="bad",
        )
        for i in negativos
    ]
    if comp and comp.year > 1:
        meses = {mes_anterior(comp, i) for i in range(1, JANELA_ALERTA + 1)}
        for grupo in premio_por_corretor.values():
            r = grupo[0]
            media = (
                sum(float(p["premio"]) for p in grupo if p["competencia"] in meses) / JANELA_ALERTA
            )
            atual = sum(float(p["premio"]) for p in grupo if p["competencia"] == comp)
            if media > MEDIA_MINIMA_ALERTA and atual < FRACAO_ALERTA * media:
                alertas.append(
                    s.AlertaProducao(
                        corretor_id=r["corretor_id"],
                        chave_origem=f"pa:{r['linha']}",
                        nome=r["nome"] or q.SEM_VINCULO,
                        tipo="queda_premio_aceito",
                        valor=atual,
                        detalhe="Prêmio abaixo de 70% da média dos três meses anteriores",
                        severidade="warn",
                    )
                )
    insights = []
    if positivos:
        lider = positivos[0]
        pct = 100 * (lider.total or 0) / soma_positivos
        insights.append(
            s.InsightProducao(
                codigo="lider",
                icone="trofeu",
                texto=f"{lider.nome} lidera com {_pct_br(pct)} do PEL positivo",
            )
        )
        top5 = 100 * sum(i.total or 0 for i in positivos[:5]) / soma_positivos
        insights.append(
            s.InsightProducao(
                codigo="top5",
                icone="grafico",
                texto=f"As cinco maiores concentram {_pct_br(top5)} do PEL positivo",
            )
        )
    sinais = [
        (
            len(negativos),
            "negativas",
            f"corretoras com PEL negativo ({_brl(sum(i.total or 0 for i in negativos))})",
        ),
        (
            sum(bool(i.auto) and not (i.residencial or i.demais_re) for i in pel),
            "so_auto",
            "corretoras com produção apenas em Auto",
        ),
        (
            len(q.agrupar(pa_anterior).keys() - q.agrupar(pa_atual).keys()),
            "pa_zerado",
            "corretoras com prêmio anterior e sem prêmio no mês atual",
        ),
        (
            sum(i.status == "fora_pel" for i in itens),
            "fora_pel",
            "corretoras com prêmio aceito e sem PEL",
        ),
    ]
    insights.extend(
        s.InsightProducao(codigo=codigo, icone="grafico", texto=f"{n} {descricao}")
        for n, codigo, descricao in sinais
        if n
    )
    meta = principais
    if escopo == "grupo" and not filtro:
        oficial = q.grupo(db, ref, periodo, produto)
        if oficial:
            meta = [oficial]

    def indicador(campo: str) -> s.ValorComFonte | None:
        if campo == "pct_real_obj" and len(meta) != 1:
            return None
        valor = q.soma(meta, campo)
        return (
            s.ValorComFonte(valor=valor, fonte=q.fonte(meta, campo)) if valor is not None else None
        )

    realizado, quantidade = indicador("realizado"), indicador("itens")
    return s.VisaoGeralProducao(
        referencia=ref,
        atualizado_ate=ref,
        periodo=periodo,
        competencia_pa=comp,
        escopo=escopo,
        ritmo_meta=ritmo_meta(db, ref),
        tem_pel=tabela.tem_pel,
        tem_pa=tabela.tem_pa,
        kpis=s.VisaoGeralKpis(
            realizado=realizado,
            objetivo=indicador("objetivo"),
            itens=quantidade,
            pct_real_obj=indicador("pct_real_obj"),
            ticket_medio=realizado.valor / quantidade.valor
            if realizado and quantidade and quantidade.valor
            else None,
            corretoras_ativas=len(positivos),
            corretoras_total=len(itens),
            corretoras_negativas=len(negativos),
            premio_aceito=valor_pa,
            premio_aceito_variacao_pct=variacao(valor_pa, base_pa),
            premio_aceito_anterior_competencia=anterior if base_pa is not None else None,
            total_competencias_pa=len({r["competencia"] for r in premios}),
            total_parcelas_pa=sum(r["parcelas"] for r in pa_atual),
        ),
        ranking=[
            s.RankingCorretoraItem(
                corretor_id=i.corretor_id,
                chave_origem=i.chave_origem,
                nome=i.nome,
                vinculado=i.vinculado,
                auto=i.auto or 0,
                residencial=i.residencial or 0,
                demais_re=i.demais_re or 0,
                total=i.total or 0,
                itens=i.itens,
                fonte=i.fonte_pel,
                nome_bradesco=i.nome_bradesco,
                premio_aceito_ano=i.premio_aceito_ano,
            )
            for i in pel
        ],
        mix=mix,
        treemap=treemap,
        heatmap=[
            s.HeatmapLinha(
                corretor_id=i.corretor_id,
                nome=i.nome,
                auto=i.auto,
                residencial=i.residencial,
                demais_re=i.demais_re,
            )
            for i in pel
        ],
        pareto=s.ParetoDados(n80=n80, total_positivas=len(positivos), pontos=pontos),
        insights=insights[:5],
        alertas=alertas,
    )


def evolucao(
    db: Session,
    produto: s.ProdutoProducao | None,
    corretor_id: UUID | None,
) -> s.EvolucaoProducao:
    if corretor_id is not None:
        q.corretor(db, corretor_id)
    meses: dict[date, list[float]] = defaultdict(lambda: [0, 0])
    for r in q.filtrar_pa(q.pa(db), produto):
        if corretor_id is None or r["corretor_id"] == corretor_id:
            meses[r["competencia"]][r["produto"] != "auto"] += float(r["premio"])
    return s.EvolucaoProducao(
        serie=[
            s.EvolucaoPonto(competencia=mes, auto=v[0], re=v[1]) for mes, v in sorted(meses.items())
        ]
    )


def ficha(
    db: Session,
    id: UUID,
    ref: date | None,
    periodo: s.PeriodoProducao,
    comp: date | None,
) -> s.FichaCorretoraProducao:
    c = q.corretor(db, id)
    pel_de = cache(partial(q.pel, db))  # só nesta requisição
    todos_premios = q.pa(db)
    tabela = q.tabela(
        db,
        ref,
        comp,
        periodo,
        None,
        None,
        "total:desc",
        so_quem_produziu=False,
        ler_pel=pel_de,
        premios_lidos=todos_premios,
    )
    ref, comp = tabela.referencia, tabela.competencia_pa
    ranking = [i.corretor_id for i in tabela.itens if i.total is not None]
    mes = [r for r in pel_de(ref, "mes") if r["corretor_id"] == id]
    ano = [r for r in pel_de(ref, "ano") if r["corretor_id"] == id]
    total_mes, total_ano = q.principais(mes, None), q.principais(ano, None)
    premios = [r for r in todos_premios if r["corretor_id"] == id]
    atual = [r for r in premios if r["competencia"] == comp]
    acumulado = [
        r
        for r in premios
        if comp and r["competencia"].year == comp.year and r["competencia"] <= comp
    ]
    por_produto = []
    for p in q.PRODUTOS:
        pm, pa = q.principais(mes, p), q.principais(ano, p)
        if pm or pa:
            por_produto.append(
                s.FichaProdutoLinha(
                    produto=p,
                    mes=q.soma(pm, "realizado"),
                    ano=q.soma(pa, "realizado"),
                    fonte=q.fonte(pm + pa, "realizado"),
                    fonte_mes=q.fonte(pm, "realizado"),
                    fonte_ano=q.fonte(pa, "realizado"),
                )
            )
    return s.FichaCorretoraProducao(
        corretor_id=id,
        nome=c["nome"],
        documento=c["documento"],
        referencia=ref,
        posicao_ranking=ranking.index(id) + 1 if id in ranking else None,
        total_ranking=len(ranking),
        fonte_pel=q.fonte(total_mes if periodo == "mes" else total_ano, "realizado"),
        tem_pel=bool(mes or ano),
        tem_pa=bool(premios),
        kpis=s.FichaCorretoraKpis.model_validate(
            {
                "realizado_mes": q.soma(total_mes, "realizado"),
                "realizado_ano": q.soma(total_ano, "realizado"),
                "itens_mes": q.soma(total_mes, "itens"),
                "itens_ano": q.soma(total_ano, "itens"),
                "pct_real_obj_mes": total_mes[0]["pct_real_obj"] if len(total_mes) == 1 else None,
                "pct_real_obj_ano": total_ano[0]["pct_real_obj"] if len(total_ano) == 1 else None,
                "premio_aceito_atual": q.soma(atual, "premio"),
                "competencia_pa_atual": comp,
                "premio_aceito_acumulado": q.soma(acumulado, "premio"),
                "total_competencias_pa": len({r["competencia"] for r in premios}),
            }
        ),
        por_produto=por_produto,
    )


def base_oficial(valor: Any, pct: Any) -> float | None:
    """Base do ano anterior pela % de crescimento oficial: realizado / (1 + pct/100)."""
    if valor is None or pct is None or pct <= -100:
        return None
    return float(valor) / (1 + float(pct) / 100)


def base_somente_oficial(rows: list[q.Row], campo: str, crescimento: str) -> float | None:
    """Soma das bases pela % oficial; None se alguma linha com valor não tem % válida."""
    bases = [base_oficial(r[campo], r[crescimento]) for r in rows if r[campo] is not None]
    if not bases or any(b is None for b in bases):
        return None
    return sum(b for b in bases if b is not None)


def dias_uteis(inicio: date, fim: date) -> int:
    """Dias de seg–sex de inicio a fim (inclusive), sem feriados nacionais (Carnaval incluso)."""
    feriados: dict[int, set[date]] = {}
    total = 0
    dia = inicio
    while dia <= fim:
        if dia.year not in feriados:
            p = _pascoa(dia.year)
            feriados[dia.year] = (
                {date(dia.year, m, d) for m, d in _NACIONAIS_FIXOS}
                | {p - timedelta(n) for n in (48, 47, 2)}
                | {p + timedelta(60)}
            )
        total += dia.weekday() < 5 and dia not in feriados[dia.year]
        dia += timedelta(1)
    return total


def um_ano_antes(dia: date) -> date:
    return date(dia.year - 1, dia.month, 28 if (dia.month, dia.day) == (2, 29) else dia.day)


class BaseUltimaOficial:
    """Issue #93: sem % oficial na referência R, base = base oficial do último BI com % (A)
    + produção do ano anterior entre A−1 ano e R−1 ano, rateada por dia útil a partir do
    fechamento (BI de 30/12): dezembro pelo mês de dezembro, o resto pelo ano menos dezembro."""

    def __init__(self, ultima: date, ref: date, fechamento: date) -> None:
        self.ultima = ultima
        dez = date(fechamento.year, 12, 1)
        inicio, fim = um_ano_antes(ultima) + timedelta(1), min(um_ano_antes(ref), fechamento)
        self.du_resto = dias_uteis(date(fechamento.year, 1, 1), dez - timedelta(1))
        self.du_dez = dias_uteis(dez, fechamento)
        self.n_resto = dias_uteis(inicio, min(fim, dez - timedelta(1)))
        self.n_dez = dias_uteis(max(inicio, dez), fim)

    def incremento(self, ano: float | None, mes: float | None) -> float:
        if ano is None:
            return 0  # sem linha no fechamento: nada a somar
        dez = mes or 0
        resto = (ano - dez) * self.n_resto / self.du_resto if self.du_resto else 0
        return resto + (dez * self.n_dez / self.du_dez if self.du_dez else 0)

    def base(
        self,
        na_ultima: list[q.Row],
        fechamento_ano: list[q.Row],
        fechamento_mes: list[q.Row],
        campo: str,
        crescimento: str,
    ) -> float | None:
        oficial = base_somente_oficial(na_ultima, campo, crescimento)
        if oficial is None:
            return None
        return oficial + self.incremento(
            q.soma(fechamento_ano, campo), q.soma(fechamento_mes, campo)
        )


def base_proporcional(
    atuais: list[q.Row],
    anterior: float | None,
    fator: float | None,
    campo: str,
    crescimento: str,
    ultima: float | None = None,
) -> tuple[float | None, bool, bool, s.BaseFonteComparativo | None]:
    """(base, estimada, indisponível, origem). Prioridade: % oficial do Mapa ou do BI; depois o
    corte equivalente real do ano anterior (fator None); depois a última % oficial + dias úteis
    (só passada sem corte equivalente); por último a estimativa proporcional."""
    valores = [r for r in atuais if r[campo] is not None]
    oficial = base_somente_oficial(valores, campo, crescimento)
    if oficial is not None:
        return oficial, False, False, "crescimento_oficial"
    if ultima is not None:
        return ultima, True, False, "ultima_oficial"
    if anterior is None:
        taxa_invalida = any(r[crescimento] is not None and r[crescimento] <= -100 for r in valores)
        return None, False, taxa_invalida, None
    if fator is None:
        return anterior, False, False, "corte_equivalente"
    return anterior * fator, True, False, "estimativa"


def linha_comparativa(
    atuais: list[q.Row],
    anteriores: list[q.Row],
    cheios: list[q.Row],
    fator: float | None,
    modo: s.ModoComparativo,
    tem_snapshot_anterior: bool,
    ultima: float | None = None,
) -> tuple[s.LinhaComparativo, s.BaseFonteComparativo | None]:
    r = (atuais or anteriores or cheios)[0]
    atual = q.soma(atuais, "realizado") or 0
    cheio = q.soma(cheios, "realizado")
    if modo == "ano_cheio":
        base, estimada, indisponivel, origem = cheio, False, False, None
    else:
        base, estimada, indisponivel, origem = base_proporcional(
            atuais,
            q.soma(anteriores, "realizado"),
            fator,
            "realizado",
            "pct_cresc_real",
            ultima,
        )
        indisponivel = indisponivel or (base is None and not tem_snapshot_anterior)
    status: s.StatusComparativo | None = None
    if not indisponivel:
        if base is None:
            status = "nova" if atual > 0 else None
        elif base > 0 and atual <= 0:
            status = "parou"
        else:
            status = "cresceu" if atual >= base else "caiu"
    return s.LinhaComparativo.model_validate(
        {
            "corretor_id": r["corretor_id"],
            "nome": r["nome"],
            "nome_bradesco": None,
            "chave_origem": r["chave_origem"],
            "vinculado": r["corretor_id"] is not None,
            "valor_anterior_cheio": cheio,
            "valor_base": base,
            "valor_atual": atual,
            "diferenca": atual - base if base is not None else None,
            "variacao_pct": variacao(atual, base),
            "itens_atual": q.soma(atuais, "itens"),
            "base_estimada": estimada,
            "base_indisponivel": indisponivel,
            "status": status,
        }
    ), origem


def comparativo(
    db: Session,
    ref: date | None,
    modo: s.ModoComparativo,
    produto: s.ProdutoProducao | None,
    busca: str | None,
    escopo: s.EscopoProducao,
) -> s.ComparativoProducao:
    refs = q.referencias(db)
    ref = ref or (refs.atual.referencia if refs.atual else None)
    if ref is None or ref.year < 2 or not any(r.referencia == ref for r in refs.mapa + refs.bi):
        raise HTTPException(409, "Produção indisponível na referência")
    fim = date(ref.year - 1, 12, 31)
    # spec 007: Mapa de 31/12 prevalece; sem ele, BI com corte >= 30/12 vale como ano fechado
    cheio_bi = max(
        (r.referencia for r in refs.bi if date(fim.year, 12, 30) <= r.referencia <= fim),
        default=None,
    )
    tem_mapa_fechado = any(r.referencia == fim for r in refs.mapa)
    referencia_bi = None if tem_mapa_fechado else cheio_bi
    cheio = fim if tem_mapa_fechado else referencia_bi
    if modo == "ano_cheio" and cheio is None:
        raise HTTPException(
            409,
            f"Snapshot do ano anterior indisponível: importe o Mapa de 31/12/{fim.year}"
            f" ou um BI com corte a partir de 30/12/{fim.year}",
        )
    cortes = {r.referencia for r in refs.mapa + refs.bi if r.referencia.year == fim.year}
    equivalente = date(fim.year, ref.month, min(ref.day, 28 if ref.month == 2 else ref.day))
    if ref.month == 2 and ref.day == 29 and isleap(fim.year):
        equivalente = date(fim.year, 2, 29)
    fator: float | None = None
    if equivalente in cortes:
        anterior: date | None = equivalente  # corte real do mesmo dia: não é estimativa
    else:
        anterior = max(cortes, default=None)
        fator = ref.timetuple().tm_yday / (366 if isleap(ref.year) else 365)

    # cada leitura uma vez por requisição
    pel_de = cache(partial(q.pel, db))
    pel_bi_de = cache(partial(q.pel_bi, db))

    @cache
    def grupo_lido(
        dia: date | None,
        periodo: s.PeriodoProducao,
        p: s.ProdutoProducao | None,
        somente_bi: bool,
    ) -> q.Row | None:
        return q.grupo(db, dia, periodo, p, somente_bi)

    def grupo(
        dia: date | None,
        periodo: s.PeriodoProducao,
        p: s.ProdutoProducao | None,
        somente_bi: bool = False,
    ) -> q.Row | None:
        return grupo_lido(dia, periodo, p, somente_bi)

    def ancora(campo: str, crescimento: str) -> BaseUltimaOficial | None:
        """Último BI do ano antes de R com realizado e % válidos (grupo ou alguma corretora).
        Só BI: o Mapa, mesmo na mesma data, nunca é âncora; BI inválido não esconde anterior."""
        if modo != "proporcional" or fator is None or cheio is None:
            return None
        for r in refs.bi:
            if r.referencia.year != ref.year or r.referencia >= ref:
                continue
            g = grupo(r.referencia, "ano", None, somente_bi=True)
            linhas_a = [*([g] if g else []), *pel_bi_de(r.referencia, "ano")]
            if any(base_oficial(x[campo], x[crescimento]) is not None for x in linhas_a):
                return BaseUltimaOficial(r.referencia, ref, cheio)
        return None

    # issue #93: sem corte equivalente, a última % oficial do ano + dias úteis do ano anterior;
    # itens têm âncora própria (pct_cresc_itens)
    ancoras = {"realizado": ancora(*REAL), "itens": ancora(*ITENS)}
    est = ancoras["realizado"]
    vistos = q.nomes(db, ref, anterior, cheio, *(a.ultima for a in ancoras.values() if a))
    filtro = vistos.filtro(busca)

    def filtrar(rows: list[q.Row]) -> list[q.Row]:
        return [r for r in rows if filtro(r)] if filtro else rows

    atual_ref = pel_de(ref, "ano")
    completo_ref = pel_de(cheio, "ano")
    ant_ref = pel_de(anterior, "ano") if modo == "proporcional" else completo_ref
    atual, ant, completo = map(filtrar, (atual_ref, ant_ref, completo_ref))
    mensal = filtrar(pel_de(ref, "mes"))
    na_ultima = {
        a.ultima: q.agrupar(filtrar(pel_bi_de(a.ultima, "ano")))
        for a in ancoras.values()
        if a is not None
    }
    fech_ano = q.agrupar(completo) if na_ultima else {}
    fech_mes = q.agrupar(filtrar(pel_de(cheio, "mes"))) if na_ultima else {}

    def estimar(
        k: tuple[Any, ...], p: s.ProdutoProducao | None, campo: str, crescimento: str
    ) -> float | None:
        a = ancoras[campo]
        if a is None:
            return None
        return a.base(
            q.principais(na_ultima[a.ultima].get(k, []), p),
            q.principais(fech_ano.get(k, []), p),
            q.principais(fech_mes.get(k, []), p),
            campo,
            crescimento,
        )

    def base_do_grupo(
        p: s.ProdutoProducao | None, campo: str = "realizado", crescimento: str = "pct_cresc_real"
    ) -> tuple[float | None, bool]:
        """(base, estimada) do total publicado do grupo: ano cheio, % oficial ou issue #93."""
        g = grupo(ref, "ano", p) or {}
        if g.get(campo) is None:
            return None, False
        if modo == "ano_cheio":
            g_c = grupo(cheio, "ano", p) if cheio is not None else None
            if g_c and g_c.get(campo) is not None:
                return float(g_c[campo]), False
            return None, False
        oficial = base_oficial(g.get(campo), g.get(crescimento))
        a = ancoras[campo]
        if oficial is not None or a is None:
            return oficial, False

        def linhas_grupo(
            dia: date | None, periodo: s.PeriodoProducao, somente_bi: bool = False
        ) -> list[q.Row]:
            return [g] if (g := grupo(dia, periodo, p, somente_bi)) else []

        base = a.base(
            linhas_grupo(a.ultima, "ano", somente_bi=True),
            linhas_grupo(cheio, "ano"),
            linhas_grupo(cheio, "mes"),
            campo,
            crescimento,
        )
        return base, base is not None

    def comparar(
        a: list[q.Row],
        b: list[q.Row],
        c: list[q.Row],
        p: s.ProdutoProducao | None,
    ) -> tuple[
        list[s.LinhaComparativo],
        Counter[s.BaseFonteComparativo | None],
        list[tuple[float | None, float | None]],
    ]:
        ar, br, cr = [q.agrupar(rows) for rows in (a, b, c)]
        resultados = []
        bases_itens: list[tuple[float | None, float | None]] = []
        origens: Counter[s.BaseFonteComparativo | None] = Counter()
        for k in dict.fromkeys([*ar, *br, *cr]):
            rs, bs, cs = [q.principais(g.get(k, []), p) for g in (ar, br, cr)]
            if not (rs or bs or cs):
                continue
            linha, origem = linha_comparativa(
                rs, bs, cs, fator, modo, anterior is not None, estimar(k, p, *REAL)
            )
            resultados.append(linha)
            if linha.valor_base is not None:
                origens[origem] += 1
            bi = (
                q.soma(cs, "itens")
                if modo == "ano_cheio"
                else base_proporcional(
                    rs, q.soma(bs, "itens"), fator, *ITENS, estimar(k, p, *ITENS)
                )[0]
            )
            if bi is not None:  # elegibilidade própria de itens
                bases_itens.append((q.soma(rs, "itens"), bi))
        resultados.sort(
            key=lambda i: (-i.valor_atual, i.nome.casefold(), str(i.corretor_id), i.chave_origem)
        )
        return resultados, origens, bases_itens

    linhas, origens, itens = comparar(atual, ant, completo, produto)
    for item in linhas:
        item.nome_bradesco = vistos.no_bradesco(item.corretor_id, item.nome)
    qtd_oficiais = origens["crescimento_oficial"]
    comparaveis = [linha for linha in linhas if linha.valor_base is not None]
    # spec 007: cartão com o total publicado do grupo e a % de crescimento oficial
    usa_grupo = escopo == "grupo" and not filtro
    grupo_ano = grupo(ref, "ano", produto) if usa_grupo else None
    grupo_mes = grupo(ref, "mes", produto) if usa_grupo else None
    g_ano, g_mes = grupo_ano or {}, grupo_mes or {}
    base_grupo, grupo_estimado = base_do_grupo(produto) if usa_grupo else (None, False)
    somente_total_grupo = not linhas and g_ano.get("realizado") is not None
    if (
        modo == "proporcional"
        and not comparaveis
        and base_grupo is None
        and not somente_total_grupo
    ):
        base_referencia = (
            comparar(atual_ref, ant_ref, completo_ref, None)[0] if filtro or produto else linhas
        )
        if not any(linha.valor_base is not None for linha in base_referencia):
            raise HTTPException(409, "Base do comparativo indisponível")
        # recorte sem base, mas a referência tem: as linhas do recorte seguem como indisponíveis
    cont = Counter(linha.status for linha in linhas)
    total_base = sum(linha.valor_base or 0 for linha in comparaveis) if comparaveis else None
    total_atual = sum(linha.valor_atual for linha in comparaveis)
    realizado_grupo = g_ano.get("realizado")
    base_fonte: s.BaseFonteComparativo | None
    cartao_base: float | None
    if base_grupo is not None:
        cartao_base = base_grupo
        base_fonte = (
            "ano_cheio"
            if modo == "ano_cheio"
            else "ultima_oficial"
            if grupo_estimado
            else "crescimento_oficial"
        )
    elif total_base is None:
        cartao_base, base_fonte = None, None
    else:
        cartao_base = total_base
        base_fonte = (
            "ano_cheio"
            if modo == "ano_cheio"
            else "estimativa"
            if origens["estimativa"]
            else "ultima_oficial"
            if origens["ultima_oficial"]
            else "crescimento_oficial"
            if qtd_oficiais == len(comparaveis)
            else "corte_equivalente"
        )
    # issue #93: numerador e denominador do cartão sobre o mesmo conjunto
    cartao_grupo = realizado_grupo is not None and (base_grupo is not None or cartao_base is None)
    cartao_atual = (
        float(realizado_grupo or 0)
        if cartao_grupo
        else total_atual
        if cartao_base is not None
        else sum(linha.valor_atual for linha in linhas)
    )
    # "% do ano cheio" no mesmo conjunto do cartão: com o total do grupo, só o fechamento do grupo
    if cartao_grupo:
        g_cheio = grupo(cheio, "ano", produto) if cheio is not None else None
        valor_cheio = (
            float(g_cheio["realizado"])
            if g_cheio and g_cheio.get("realizado") is not None
            else None
        )
        atual_cheio = cartao_atual
    else:
        cheio_valores = [
            linha.valor_anterior_cheio for linha in linhas if linha.valor_anterior_cheio is not None
        ]
        valor_cheio = sum(cheio_valores) if cheio_valores else None
        atual_cheio = sum(
            linha.valor_atual for linha in linhas if linha.valor_anterior_cheio is not None
        )
    mes_atual = {chave: q.principais(rows, produto) for chave, rows in q.agrupar(mensal).items()}
    total_mes = q.soma([r for rows in mes_atual.values() for r in rows], "realizado")
    mes_pares: list[tuple[float, float]] = []
    mes_estimado = False
    variacao_mes = None
    # issue #93: sem corte equivalente, o mesmo mês do ano anterior × dias úteis decorridos
    # shortcut: usa o último snapshot do mês no ano anterior como mês cheio; refinar se faltar
    mesmo_mes = (
        max(
            (
                r.referencia
                for r in refs.mapa + refs.bi
                if (r.referencia.year, r.referencia.month) == (fim.year, ref.month)
            ),
            default=None,
        )
        if fator is not None
        else None
    )
    inicio_mes = ref.replace(day=1)
    du_mes = (
        dias_uteis(inicio_mes, inicio_mes.replace(day=monthrange(ref.year, ref.month)[1])),
        dias_uteis(inicio_mes, ref),
    )
    # sem corte equivalente: só o mesmo mês do ano anterior; sem ele, sem base mensal
    mes_ref, mes_fator = (
        (anterior, None)
        if fator is None
        else (mesmo_mes, du_mes[1] / du_mes[0])
        if mesmo_mes is not None and du_mes[0]
        else (None, None)
    )
    base_grupo_mes = base_oficial(g_mes.get("realizado"), g_mes.get("pct_cresc_real"))
    g_mesmo_mes = (
        (grupo(mesmo_mes, "mes", produto) or {})
        if mesmo_mes is not None and g_mes.get("realizado") is not None and base_grupo_mes is None
        else {}
    )
    if base_grupo_mes is None and g_mesmo_mes.get("realizado") is not None and mes_fator:
        base_grupo_mes, mes_estimado = float(g_mesmo_mes["realizado"]) * mes_fator, True
    if base_grupo_mes is not None:
        variacao_mes = variacao(float(g_mes["realizado"]), base_grupo_mes)
    elif total_mes is not None:
        grupos_mes_anterior = q.agrupar(filtrar(pel_de(mes_ref, "mes")))
        for chave in dict.fromkeys([*mes_atual, *grupos_mes_anterior]):
            rs = mes_atual.get(chave, [])
            bs = q.principais(grupos_mes_anterior.get(chave, []), produto)
            base, estimada_mes, _, _ = base_proporcional(
                rs, q.soma(bs, "realizado"), mes_fator, "realizado", "pct_cresc_real"
            )
            if base is not None:
                mes_pares.append((q.soma(rs, "realizado") or 0, base))
                mes_estimado |= estimada_mes
        variacao_mes = variacao(sum(v for v, _ in mes_pares), sum(b for _, b in mes_pares))
    # issue #93: itens atual, base e variação sobre o mesmo conjunto (grupo ou corretoras)
    itens_pares = [(v or 0, b) for v, b in itens if b is not None]
    itens_base = sum(b for _, b in itens_pares) if itens_pares else None
    itens_atual = (
        sum(v for v, _ in itens_pares)
        if itens_pares
        else g_ano["itens"]
        if g_ano.get("itens") is not None
        else q.soma(
            [r for grupo in q.agrupar(atual).values() for r in q.principais(grupo, produto)],
            "itens",
        )
    )
    if usa_grupo:
        b, _ = base_do_grupo(produto, *ITENS)
        if b is not None:
            itens_base, itens_atual = b, g_ano["itens"]
    variacao_itens = variacao(itens_atual, itens_base) if itens_base is not None else None
    por_produto = []
    for p in (produto,) if produto else q.PRODUTOS:
        # spec 007: mesma regra do cartão por produto, mesmo sem base do total geral;
        # recorte comparável só quando o produto do grupo não tem base
        base_prod = base_do_grupo(p)[0] if usa_grupo else None
        if base_prod is not None:
            valor_prod = float((grupo(ref, "ano", p) or {})["realizado"])
            por_produto.append(
                s.ComparativoProdutoItem(
                    produto=p,
                    valor_base=base_prod,
                    valor_atual=valor_prod,
                    variacao_pct=variacao(valor_prod, base_prod),
                    fonte="grupo",
                )
            )
            continue
        ls, _, _ = comparar(atual, ant, completo, p)
        if not ls:
            continue
        pares = [linha for linha in ls if linha.valor_base is not None]
        pb = sum(linha.valor_base or 0 for linha in pares) if pares else None
        pv = sum(linha.valor_atual for linha in pares)
        por_produto.append(
            s.ComparativoProdutoItem(
                produto=p,
                valor_base=pb,
                valor_atual=pv,
                variacao_pct=variacao(pv, pb),
            )
        )

    def percentual(rows: list[q.Row]) -> Any:
        filtradas = q.principais(rows, produto)
        return filtradas[0]["pct_real_obj"] if len(filtradas) == 1 else None

    variacoes = sorted(
        (linha for linha in comparaveis if linha.diferenca),
        key=lambda linha: linha.diferenca or 0,
    )
    quedas = [linha for linha in variacoes if (linha.diferenca or 0) < 0][:5]
    altas = [linha for linha in reversed(variacoes) if (linha.diferenca or 0) > 0][:5]
    return s.ComparativoProducao(
        referencia=ref,
        ano_anterior=fim.year,
        ano_atual=ref.year,
        modo=modo,
        permite_ano_cheio=cheio is not None,
        usa_crescimento_oficial=(
            modo == "proporcional" and base_grupo is not None and not grupo_estimado
        )
        or qtd_oficiais > 0,
        base_fonte=base_fonte,
        base_referencia=(
            anterior
            if base_fonte in ("estimativa", "corte_equivalente")
            else est.ultima
            if base_fonte == "ultima_oficial" and est
            else referencia_bi
            if modo == "ano_cheio"
            else None
        ),
        fator_estimativa=fator if base_fonte == "estimativa" else None,
        escopo=escopo,
        nota_metodo=(
            (
                f"Base do BI até {referencia_bi:%d/%m/%Y} (ano anterior fechado)"
                if modo == "ano_cheio" and referencia_bi is not None
                else "Base do Mapa de 31/12 do ano anterior"
                if modo == "ano_cheio"
                else f"Estimada: última % oficial ({est.ultima:%d/%m/%Y}) + dias úteis"
                f" de {fim.year}"
                if base_fonte == "ultima_oficial" and est
                else "Base pela % de crescimento oficial do Mapa/BI; sem ela, pelo corte"
                " equivalente do ano anterior ou estimada pelos dias decorridos"
                " (rotulada estimativa)"
            )
            + (
                ""
                if variacao_mes is None or not mes_estimado
                else f". Variação mensal com base estimada: mesmo mês de {fim.year}"
                f" × {du_mes[1]}/{du_mes[0]} dias úteis decorridos."
                if mesmo_mes is not None
                else ""
            )
        ),
        contagens=s.ComparativoProducaoContagens(
            cresceu=cont["cresceu"],
            caiu=cont["caiu"],
            nova=cont["nova"],
            parou=cont["parou"],
            indisponivel=sum(linha.base_indisponivel for linha in linhas),
        ),
        kpis=s.ComparativoKpis.model_validate(
            {
                "realizado_atual": cartao_atual,
                "realizado_atual_fonte": "grupo" if cartao_grupo else "corretoras",
                "realizado_base": cartao_base,
                "variacao_pct": variacao(cartao_atual, cartao_base),
                "variacao_fonte": "grupo"
                if base_grupo is not None
                else "comparaveis"
                if total_base is not None
                else None,
                "variacao_estimada": base_fonte in ("estimativa", "ultima_oficial"),
                "comparaveis_atual": total_atual,
                "comparaveis_base": total_base,
                "comparaveis_variacao_pct": variacao(total_atual, total_base),
                "comparaveis_qtd": len(comparaveis),
                "realizado_ano_anterior_cheio": valor_cheio,
                "pct_atingido_ano_anterior": (
                    100 * atual_cheio / valor_cheio if valor_cheio else None
                ),
                "realizado_mes_atual": (
                    float(g_mes["realizado"]) if g_mes.get("realizado") is not None else total_mes
                ),
                "variacao_mes_pct": variacao_mes,
                "itens_atual": itens_atual,
                "itens_base": round(itens_base) if itens_base is not None else None,
                "variacao_itens_pct": variacao_itens,
                # regra 8.5: grupo sem busca usa a % publicada do grupo
                "pct_real_obj_atual": (
                    g_ano["pct_real_obj"]
                    if g_ano.get("pct_real_obj") is not None
                    else percentual(atual)
                ),
                "pct_real_obj_mes": (
                    g_mes["pct_real_obj"]
                    if g_mes.get("pct_real_obj") is not None
                    else percentual(mensal)
                ),
                "pct_real_obj_anterior": percentual(completo),
            }
        ),
        por_produto=por_produto,
        linhas=linhas,
        altas_quedas=[
            s.ComparativoVariacaoItem.model_validate(linha.model_dump()) for linha in altas + quedas
        ],
    )
