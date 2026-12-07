"""Indicadores calculados sobre o conjunto visível e filtrado."""

from calendar import isleap
from collections import Counter, defaultdict
from datetime import date
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.producao import consultas as q
from app.producao import schemas as s

JANELA_ALERTA = 3
MEDIA_MINIMA_ALERTA = 5000
FRACAO_ALERTA = 0.7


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
    tabela = q.tabela(db, ref, comp, periodo, produto, busca, "total:desc")
    ref, comp = tabela.referencia, tabela.competencia_pa
    itens = tabela.itens
    ids = {i.corretor_id for i in itens if i.corretor_id is not None}
    chaves = {i.chave_origem for i in itens if i.corretor_id is None and i.tem_pel}
    rows = [
        r
        for r in q.pel(db, ref, periodo)
        if r["corretor_id"] in ids or (r["corretor_id"] is None and r["chave_origem"] in chaves)
    ]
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
    premios = [
        r
        for r in q.filtrar_pa(q.pa(db), produto)
        if not busca
        or busca.strip().casefold() in (r["nome"] or "Corretora não vinculada").casefold()
    ]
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
                        nome=r["nome"] or "Corretora não vinculada",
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
                texto=f"{lider.nome} lidera com {pct:.1f}% do PEL positivo",
            )
        )
        top5 = 100 * sum(i.total or 0 for i in positivos[:5]) / soma_positivos
        insights.append(
            s.InsightProducao(
                codigo="top5",
                icone="grafico",
                texto=f"As cinco maiores concentram {top5:.1f}% do PEL positivo",
            )
        )
    sinais = [
        (
            len(negativos),
            "negativas",
            f"corretoras com PEL negativo (R$ {sum(i.total or 0 for i in negativos):.2f})",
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
    if escopo == "grupo" and not (busca and busca.strip()):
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
    tabela = q.tabela(db, ref, comp, periodo, None, None, "total:desc")
    ref, comp = tabela.referencia, tabela.competencia_pa
    ranking = [i.corretor_id for i in tabela.itens if i.total is not None]
    mes = [r for r in q.pel(db, ref, "mes") if r["corretor_id"] == id]
    ano = [r for r in q.pel(db, ref, "ano") if r["corretor_id"] == id]
    total_mes, total_ano = q.principais(mes, None), q.principais(ano, None)
    premios = [r for r in q.pa(db) if r["corretor_id"] == id]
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


def base_proporcional(
    atuais: list[q.Row],
    anterior: float | None,
    fator: float | None,
    campo: str,
    crescimento: str,
) -> tuple[float | None, bool, bool, bool]:
    """(base, estimada, indisponível, oficial). Prioridade: % oficial do Mapa ou do BI; depois o
    corte equivalente real do ano anterior (fator None); por último a estimativa proporcional."""
    valores = [r for r in atuais if r[campo] is not None]
    bases = [base_oficial(r[campo], r[crescimento]) for r in valores]
    oficiais = [base for base in bases if base is not None]
    if bases and len(oficiais) == len(bases):
        return sum(oficiais), False, False, True
    if anterior is None:
        taxa_invalida = any(r[crescimento] is not None and r[crescimento] <= -100 for r in valores)
        return None, False, taxa_invalida, False
    return anterior * (fator or 1), fator is not None, False, False


def linha_comparativa(
    atuais: list[q.Row],
    anteriores: list[q.Row],
    cheios: list[q.Row],
    fator: float | None,
    modo: s.ModoComparativo,
    tem_snapshot_anterior: bool,
) -> tuple[s.LinhaComparativo, bool]:
    r = (atuais or anteriores or cheios)[0]
    atual = q.soma(atuais, "realizado") or 0
    cheio = q.soma(cheios, "realizado")
    if modo == "ano_cheio":
        base, estimada, indisponivel, oficial = cheio, False, False, False
    else:
        base, estimada, indisponivel, oficial = base_proporcional(
            atuais,
            q.soma(anteriores, "realizado"),
            fator,
            "realizado",
            "pct_cresc_real",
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
    ), oficial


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

    termo = busca.strip().casefold() if busca else ""

    def filtrar(rows: list[q.Row]) -> list[q.Row]:
        return [r for r in rows if termo in r["nome"].casefold()] if termo else rows

    atual_ref = q.pel(db, ref, "ano")
    completo_ref = q.pel(db, cheio, "ano")
    ant_ref = q.pel(db, anterior, "ano") if modo == "proporcional" else completo_ref
    atual, ant, completo = map(filtrar, (atual_ref, ant_ref, completo_ref))
    mensal = filtrar(q.pel(db, ref, "mes"))

    def comparar(
        a: list[q.Row],
        b: list[q.Row],
        c: list[q.Row],
        p: s.ProdutoProducao | None,
    ) -> tuple[list[s.LinhaComparativo], int, list[tuple[float | None, float | None]]]:
        ar, br, cr = [q.agrupar(rows) for rows in (a, b, c)]
        resultados = []
        bases_itens = []
        qtd_oficiais = 0
        for k in dict.fromkeys([*ar, *br, *cr]):
            rs, bs, cs = [q.principais(g.get(k, []), p) for g in (ar, br, cr)]
            if not (rs or bs or cs):
                continue
            linha, usou = linha_comparativa(rs, bs, cs, fator, modo, anterior is not None)
            resultados.append(linha)
            qtd_oficiais += usou
            bi = (
                q.soma(cs, "itens")
                if modo == "ano_cheio"
                else base_proporcional(rs, q.soma(bs, "itens"), fator, "itens", "pct_cresc_itens")[
                    0
                ]
            )
            if linha.valor_base is not None:
                bases_itens.append((q.soma(rs, "itens"), bi))
        resultados.sort(
            key=lambda i: (-i.valor_atual, i.nome.casefold(), str(i.corretor_id), i.chave_origem)
        )
        return resultados, qtd_oficiais, bases_itens

    linhas, qtd_oficiais, itens = comparar(atual, ant, completo, produto)
    comparaveis = [linha for linha in linhas if linha.valor_base is not None]
    # spec 007: cartão com o total publicado do grupo e a % de crescimento oficial
    usa_grupo = escopo == "grupo" and not termo
    grupo_ano = q.grupo(db, ref, "ano", produto) if usa_grupo else None
    grupo_mes = q.grupo(db, ref, "mes", produto) if usa_grupo else None
    g_ano, g_mes = grupo_ano or {}, grupo_mes or {}
    base_grupo = (
        base_oficial(g_ano.get("realizado"), g_ano.get("pct_cresc_real"))
        if modo == "proporcional"
        else None
    )
    somente_total_grupo = not linhas and g_ano.get("realizado") is not None
    if (
        modo == "proporcional"
        and not comparaveis
        and base_grupo is None
        and not somente_total_grupo
    ):
        base_referencia = (
            comparar(atual_ref, ant_ref, completo_ref, None)[0] if termo or produto else linhas
        )
        if not any(linha.valor_base is not None for linha in base_referencia):
            raise HTTPException(409, "Base do comparativo indisponível")
        # recorte sem base, mas a referência tem: as linhas do recorte seguem como indisponíveis
    cont = Counter(linha.status for linha in linhas)
    total_base = sum(linha.valor_base or 0 for linha in comparaveis) if comparaveis else None
    total_atual = sum(linha.valor_atual for linha in comparaveis)
    realizado_grupo = g_ano.get("realizado")
    cartao_atual = (
        float(realizado_grupo)
        if realizado_grupo is not None
        else sum(linha.valor_atual for linha in linhas)
    )
    estimada = any(linha.base_estimada for linha in comparaveis)
    base_fonte: s.BaseFonteComparativo | None
    cartao_base: float | None
    if base_grupo is not None:
        cartao_base, base_fonte = base_grupo, "crescimento_oficial"
    elif total_base is None:
        cartao_base, base_fonte = None, None
    else:
        cartao_base = total_base
        base_fonte = (
            "ano_cheio"
            if modo == "ano_cheio"
            else "estimativa"
            if estimada
            else "crescimento_oficial"
            if qtd_oficiais == len(comparaveis)
            else "corte_equivalente"
        )
    cheio_valores = [
        linha.valor_anterior_cheio for linha in linhas if linha.valor_anterior_cheio is not None
    ]
    valor_cheio = sum(cheio_valores) if cheio_valores else None
    mes_atual = {chave: q.principais(rows, produto) for chave, rows in q.agrupar(mensal).items()}
    total_mes = q.soma([r for rows in mes_atual.values() for r in rows], "realizado")
    mes_pares: list[tuple[float, float]] = []
    mes_estimado = False
    variacao_mes = None
    base_grupo_mes = base_oficial(g_mes.get("realizado"), g_mes.get("pct_cresc_real"))
    if base_grupo_mes is not None:
        variacao_mes = variacao(float(g_mes["realizado"]), base_grupo_mes)
    elif total_mes is not None:
        grupos_mes_anterior = q.agrupar(filtrar(q.pel(db, anterior, "mes")))
        for chave in dict.fromkeys([*mes_atual, *grupos_mes_anterior]):
            rs = mes_atual.get(chave, [])
            bs = q.principais(grupos_mes_anterior.get(chave, []), produto)
            base, estimada_mes, _, _ = base_proporcional(
                rs, q.soma(bs, "realizado"), fator, "realizado", "pct_cresc_real"
            )
            if base is not None:
                mes_pares.append((q.soma(rs, "realizado") or 0, base))
                mes_estimado |= estimada_mes
        variacao_mes = variacao(sum(v for v, _ in mes_pares), sum(b for _, b in mes_pares))
    itens_pares = [(v or 0, b) for v, b in itens if b is not None]
    itens_base = sum(b for _, b in itens_pares) if itens_pares else None
    variacao_itens = variacao(sum(v for v, _ in itens_pares), itens_base)
    if (b := base_oficial(g_ano.get("itens"), g_ano.get("pct_cresc_itens"))) is not None and (
        modo == "proporcional"
    ):
        itens_base, variacao_itens = b, variacao(float(g_ano["itens"]), b)
    por_produto = []
    for p in (produto,) if produto else q.PRODUTOS:
        # spec 007: mesma regra do cartão; recorte comparável só quando o grupo não publicou
        g_prod = (q.grupo(db, ref, "ano", p) or {}) if base_grupo is not None else {}
        base_prod = base_oficial(g_prod.get("realizado"), g_prod.get("pct_cresc_real"))
        if base_prod is not None:
            valor_prod = float(g_prod["realizado"])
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
        usa_crescimento_oficial=base_grupo is not None or qtd_oficiais > 0,
        base_fonte=base_fonte,
        base_referencia=(
            anterior
            if base_fonte in ("estimativa", "corte_equivalente")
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
                else "Base pela % de crescimento oficial do Mapa/BI; sem ela, pelo corte"
                " equivalente do ano anterior ou estimada pelos dias decorridos"
                " (rotulada estimativa)"
            )
            + (
                f". Variação mensal com base estimada: corte de {anterior:%d/%m/%Y}"
                f" × {100 * fator:.1f}% do ano decorrido."
                if variacao_mes is not None
                and mes_estimado
                and anterior is not None
                and fator is not None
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
                "realizado_atual_fonte": "grupo" if realizado_grupo is not None else "corretoras",
                "realizado_base": cartao_base,
                "variacao_pct": (
                    variacao(cartao_atual, cartao_base)
                    if base_grupo is not None
                    else variacao(total_atual, total_base)
                ),
                "variacao_fonte": "grupo"
                if base_grupo is not None
                else "comparaveis"
                if total_base is not None
                else None,
                "variacao_estimada": base_fonte == "estimativa",
                "comparaveis_atual": total_atual,
                "comparaveis_base": total_base,
                "comparaveis_variacao_pct": variacao(total_atual, total_base),
                "comparaveis_qtd": len(comparaveis),
                "realizado_ano_anterior_cheio": valor_cheio,
                "pct_atingido_ano_anterior": (
                    100
                    * sum(
                        linha.valor_atual
                        for linha in linhas
                        if linha.valor_anterior_cheio is not None
                    )
                    / valor_cheio
                    if valor_cheio
                    else None
                ),
                "realizado_mes_atual": (
                    float(g_mes["realizado"]) if g_mes.get("realizado") is not None else total_mes
                ),
                "variacao_mes_pct": variacao_mes,
                "itens_atual": (
                    g_ano["itens"]
                    if g_ano.get("itens") is not None
                    else q.soma(
                        [
                            r
                            for grupo in q.agrupar(atual).values()
                            for r in q.principais(grupo, produto)
                        ],
                        "itens",
                    )
                ),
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
