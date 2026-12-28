import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.auth.deps import UsuarioAtual
from app.producao import consultas as q
from app.producao import indicadores as i
from app.producao import schemas as s
from app.producao.importadores.normalizacao import normalizar

from .localizacao import endereco, falta, local
from .municipios import Municipio, carregar_municipios, normalizar_cidade


class FiltrosRegioes(BaseModel):
    referencia: date | None = None
    periodo: s.PeriodoProducao = "mes"
    produto: s.ProdutoProducao | None = None
    responsavel_id: UUID | None = None
    divisao: Literal["micro", "intermediaria"] = "micro"


ZERO = Decimal(0)
CORES = ("#3479CE", "#008B70", "#BD6618", "#995CC7", "#CF476A", "#00859E", "#788626", "#7262DC")
DOCUMENTO = re.compile(r"\d{3}\.?\d{3}\.?\d{3}-?\d{2}|\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}")


def seguro(nome: str) -> str:
    return DOCUMENTO.sub("[oculto]", nome)


def carteira(db: Session, ref: date | None, f: FiltrosRegioes) -> dict[UUID, q.Row]:
    rows = q.linhas(
        db,
        """
 WITH internos AS (
 SELECT tenant_id,id,nome,row_number() OVER (PARTITION BY tenant_id ORDER BY id) AS ordem
 FROM usuarios WHERE papel <> 'corretor'
 ), visiveis AS (
 SELECT c.id,c.nome,c.anonimizado_em,c.responsavel_id,u.nome AS responsavel,
 c.cidade,c.uf,c.municipio_receita,c.uf_receita,
 c.tipo::text AS tipo,c.cep,c.logradouro,c.numero,c.bairro,
 c.bairro_receita,c.logradouro_receita,c.numero_receita,c.cep_receita,
 u.ordem
 FROM corretores c JOIN internos u ON (u.tenant_id,u.id)=(c.tenant_id,c.responsavel_id)
 WHERE app_current_papel() IN ('gestor','administrativo')
 OR c.responsavel_id=app_current_usuario()
 )
 SELECT v.*,h.corretor_id IS NOT NULL AS historico FROM visiveis v
 LEFT JOIN (SELECT DISTINCT corretor_id FROM producao_vigente
 WHERE referencia >= :inicio AND referencia < :fim) h ON h.corretor_id=v.id
 WHERE CAST(:resp AS uuid) IS NULL OR v.responsavel_id=:resp
 ORDER BY v.id
 """,
        inicio=i.mes_anterior(ref, 12) if ref and ref.year > 1 else date.min,
        fim=ref.replace(day=1) if ref else date.min,
        resp=f.responsavel_id,
    )
    return {r["id"]: r for r in rows}


@dataclass
class Linha:
    item: s.CorretorRegiao
    valor: Decimal
    objetivo: Decimal | None


def endereco_visivel(c: q.Row) -> tuple[str | None, str | None]:
    """Endereço (rua, número e bairro da mesma origem, só CNPJ) e bairro."""
    if c["anonimizado_em"]:
        return None, None
    onde = local(c)
    bairro = c["bairro_receita"] if onde.origem == "receita" else c["bairro"]
    partes = [p.strip() for p in (onde.logradouro, onde.numero, bairro) if p and p.strip()]
    return (
        seguro(", ".join(partes)) if c["tipo"] == "pj" and onde.origem else None,
        seguro(onde.bairros[0].strip()) if onde.bairros else None,
    )


def somar(rows: list[q.Row], campo: str) -> Decimal | None:
    valores = [Decimal(r[campo]) for r in rows if r[campo] is not None]
    return sum(valores, ZERO) if valores else None


def arredondar(valor: float | None) -> float | None:
    return round(valor, 4) if valor is not None else None


def percentual(valor: Decimal, objetivo: Decimal | None) -> float | None:
    return round(float(100 * valor / objetivo), 4) if objetivo else None


def linha(c: q.Row | None, rows: list[q.Row], municipios: dict[str, Municipio]) -> Linha:
    valor = somar(rows, "realizado") or ZERO
    objetivo = somar(rows, "objetivo") if len(rows) == 1 else None
    pct = rows[0]["pct_cresc_real"] if len(rows) == 1 else None
    cidade, uf = endereco(c) if c else ("", "")
    m = municipios.get(normalizar_cidade(cidade)) if uf == "ES" else None
    nome = "Produção não vinculada"
    if c:
        nome = "Corretor anonimizado" if c["anonimizado_em"] else seguro(c["nome"])
    # Dois componentes independentes, com deslocamento máximo de 0,014 grau.
    bits = c["id"].int if c else 0
    item = s.CorretorRegiao(
        fora_es=bool(uf and uf != "ES"),
        id=c["id"] if c else None,
        nome=nome,
        municipio=m.nome if m else None if DOCUMENTO.search(cidade) else cidade or None,
        codigo_ibge=m.codigo_ibge if m else None,
        microrregiao=m.microrregiao if m else None,
        intermediaria=m.intermediaria if m else None,
        lat=round(m.lat + (bits % 20001 - 10000) / 1e6, 6) if m else None,
        lng=round(m.lng + ((bits >> 32) % 20001 - 10000) / 1e6, 6) if m else None,
        responsavel_id=c["responsavel_id"] if c else None,
        responsavel_nome=seguro(c["responsavel"]) if c else None,
        cor=CORES[(c["ordem"] - 1) % len(CORES)] if c else None,
        realizado=float(valor),
        objetivo=float(objetivo) if objetivo is not None else None,
        pct_real_obj=percentual(valor, objetivo),
        cresc=pct,
        alerta="sem_producao"
        if not valor and c and c["historico"]
        else "queda"
        if pct is not None and pct < 0
        else None,
    )
    return Linha(item, valor, objetivo)


def soma(ls: list[Linha]) -> Decimal:
    return sum((entrada.valor for entrada in ls), ZERO)


def crescimento(ls: list[Linha]) -> tuple[float | None, s.CoberturaCrescimento]:
    base = atual = ZERO
    n = 0
    for entrada in ls:
        b = i.base_oficial(entrada.valor, entrada.item.cresc)
        if b is not None:
            base += Decimal(str(b))
            atual += entrada.valor
            n += 1
    return (
        round(float((atual / base - 1) * 100), 4) if base > 0 else None,
        s.CoberturaCrescimento(com_base=n, total=len(ls)),
    )


def responsaveis(ls: list[Linha]) -> list[s.ResponsavelRegiao]:
    grupos = defaultdict(list)
    for entrada in ls:
        if entrada.item.responsavel_id:
            grupos[entrada.item.responsavel_id].append(entrada)
    return [
        s.ResponsavelRegiao(
            id=k,
            nome=g[0].item.responsavel_nome or "",
            cor=g[0].item.cor or "",
            realizado=float(soma(g)),
            n_corretores=len(g),
        )
        for k, g in sorted(grupos.items())
    ]


def regiao(nome: str, ls: list[Linha]) -> s.RegiaoProducao:
    valor = soma(ls)
    cobertos = [entrada for entrada in ls if entrada.objetivo is not None]
    obj = sum((entrada.objetivo or ZERO for entrada in cobertos), ZERO) if cobertos else None
    parcial = soma(cobertos)
    # em módulo: produção negativa sem objetivo não pode levar a cobertura a 1 e esconder o aviso
    bruto = sum((abs(entrada.valor) for entrada in ls), ZERO)
    bruto_coberto = sum((abs(entrada.valor) for entrada in cobertos), ZERO)
    cresc, cobertura = crescimento(ls)
    return s.RegiaoProducao(
        codigo=normalizar(nome).replace(" ", "-"),
        nome=nome,
        realizado=float(valor),
        objetivo=float(obj) if obj is not None else None,
        pct_real_obj=percentual(parcial, obj),
        objetivo_cobertura=round(float(bruto_coberto / bruto), 6)
        if bruto
        else float(len(cobertos) == len(ls)),
        cresc=cresc,
        cobertura_cresc=cobertura,
        n_corretores=len(ls),
        por_responsavel=[
            s.ParcelaResponsavel(responsavel_id=r.id, nome=r.nome, cor=r.cor, realizado=r.realizado)
            for r in responsaveis(ls)
        ],
        top=[entrada.item for entrada in ls[:5]],
    )


def montar_ranking(
    db: Session,
    ref: date | None,
    f: FiltrosRegioes,
    pessoas: dict[UUID, q.Row],
    linhas: list[Linha],
    com_dado: set[UUID],
    municipios: dict[str, Municipio],
) -> list[s.CorretoraRanking]:
    """Todas as corretoras de `pessoas` (já filtradas pela carteira); a posição vem do banco, que é
    o único a ver as vizinhas. Anonimizada só entra com produção, para a soma bater."""
    posicoes = {
        r["corretor_id"]: r
        for r in q.linhas(
            db,
            "SELECT * FROM producao_posicoes(:ref, :periodo, :produto)",
            ref=ref,
            periodo=f.periodo,
            produto=f.produto,
        )
    }
    locais = {
        r["corretor_id"]: r
        for r in q.linhas(
            db,
            "SELECT corretor_id, latitude::float AS lat, longitude::float AS lng, precisao, trecho"
            " FROM corretor_localizacao",
        )
    }
    centros = {m.codigo_ibge: m for m in municipios.values()}
    itens = [entrada.item for entrada in linhas if entrada.item.id]
    presentes = {c.id for c in itens}
    itens.extend(
        linha(c, [], municipios).item
        for k, c in pessoas.items()
        if k not in presentes and not c["anonimizado_em"]
    )
    saida = []
    for c in itens:
        assert c.id and c.responsavel_id
        tem = c.id in com_dado
        posicao = posicoes.get(c.id, {})
        centro = centros.get(c.codigo_ibge) if c.codigo_ibge else None
        lugar = (locais.get(c.id) if centro else None) or {}
        precisao = lugar.get("precisao", 5 if centro else None)
        # o centro do município não é a posição da corretora: vai sem coordenada
        tem_ponto = precisao is not None and precisao < 5
        pessoa = pessoas[c.id]
        endereco_, bairro = endereco_visivel(pessoa)
        exata_ou_fora = c.fora_es or (precisao is not None and precisao <= 2)
        saida.append(
            s.CorretoraRanking(
                id=c.id,
                nome=c.nome,
                responsavel_id=c.responsavel_id,
                responsavel_nome=c.responsavel_nome or "",
                municipio=c.municipio,
                grupo="regiao" if centro else "fora_es" if c.fora_es else "sem_localizacao",
                regiao=c.microrregiao if f.divisao == "micro" else c.intermediaria,
                realizado=c.realizado if tem else None,
                objetivo=c.objetivo,
                pct_real_obj=c.pct_real_obj,
                cresc=c.cresc,
                alerta=c.alerta,
                posicao_geral=posicao.get("geral"),
                posicao_regiao=posicao.get(f.divisao),
                lat=lugar["lat"] if tem_ponto else None,
                lng=lugar["lng"] if tem_ponto else None,
                precisao=precisao,
                trecho=lugar.get("trecho", False),
                endereco=endereco_,
                bairro=bairro,
                falta=None if exata_ou_fora else falta(pessoa, local(pessoa), centro is not None),
            )
        )
    saida.sort(key=lambda c: (c.realizado is None, -(c.realizado or 0), c.nome, c.id))
    return saida


def calcular_regioes(
    db: Session, usuario: UsuarioAtual, filtros: FiltrosRegioes
) -> s.RegioesProducao:
    f = filtros
    ref = q.contexto(db, f.referencia, None)[0]
    grupo = usuario.papel in ("gestor", "administrativo") and f.responsavel_id is None
    municipios = carregar_municipios(db)
    pessoas = carteira(db, ref, f)

    def principais(data: date | None) -> list[list[q.Row]]:
        return [
            rs
            for chave, rows in q.agrupar(q.pel(db, data, f.periodo)).items()
            if (chave[0] in pessoas or (grupo and chave[0] is None))
            and (rs := q.principais(rows, f.produto))
        ]

    atuais = principais(ref)
    linhas = [linha(pessoas.get(rs[0]["corretor_id"]), rs, municipios) for rs in atuais]
    com_dado = {
        rs[0]["corretor_id"]
        for rs in atuais
        if rs[0]["corretor_id"] and somar(rs, "realizado") is not None
    }
    presentes = {entrada.item.id for entrada in linhas}
    linhas.extend(
        linha(c, [], municipios)
        for k, c in pessoas.items()
        if c["historico"] and k not in presentes
    )
    linhas.sort(key=lambda entrada: (-entrada.valor, entrada.item.nome))
    oficial = q.grupo(db, ref, f.periodo, f.produto) if grupo else None
    bruto = soma(linhas)
    total = oficial["realizado"] if oficial else (bruto if atuais else None)
    fonte = q.fonte([oficial] if oficial else [r for rs in atuais for r in rs], "realizado")
    anterior = None
    if ref and ref.year > 1:
        inicio = i.mes_anterior(ref)
        refs = q.referencias(db)
        ultima = max(
            (
                r.referencia
                for r in refs.bi + refs.mapa
                if inicio <= r.referencia < ref.replace(day=1)
            ),
            default=None,
        )
        if ultima:
            meta = q.grupo(db, ultima, f.periodo, f.produto) if grupo else None
            anterior = (
                meta["realizado"]
                if meta
                else somar([r for rs in principais(ultima) for r in rs], "realizado")
            )
    campo = "microrregiao" if f.divisao == "micro" else "intermediaria"
    por_regiao: dict[str, list[Linha]] = {}
    if grupo or linhas:
        por_regiao = {getattr(m, campo): [] for m in municipios.values()}
    fora = []
    sem = []
    livres = []
    for entrada in linhas:
        nome = getattr(entrada.item, campo)
        if nome:
            por_regiao[nome].append(entrada)
        elif entrada.item.fora_es:
            fora.append(entrada)
        elif entrada.item.id:
            sem.append(entrada)
        else:
            livres.append(entrada)
    regioes = sorted(
        (regiao(n, ls) for n, ls in por_regiao.items()), key=lambda a: (-a.realizado, a.nome)
    )
    cresc = oficial["pct_cresc_real"] if oficial else None
    cobertura = None
    if cresc is None:
        cresc, cobertura = crescimento(linhas)
    return s.RegioesProducao(
        responsavel_id=f.responsavel_id,
        referencia=ref,
        periodo=f.periodo,
        produto=f.produto,
        divisao=f.divisao,
        escopo="grupo" if grupo else "carteira",
        kpis=s.KpisRegioes(
            total=s.ValorComFonte(valor=float(total), fonte=fonte) if total is not None else None,
            variacao_mes_anterior=arredondar(
                i.variacao(
                    float(total) if total is not None else None,
                    float(anterior) if anterior is not None else None,
                )
            ),
            corretores_ativos=sum(
                entrada.valor > 0 and entrada.item.id is not None for entrada in linhas
            ),
            regiao_lider=next((a.nome for a in regioes if a.n_corretores), None),
            cresc_total=cresc,
            cobertura_cresc=cobertura,
        ),
        regioes=regioes,
        corretores=[entrada.item for entrada in linhas],
        ranking=montar_ranking(db, ref, f, pessoas, linhas, com_dado, municipios),
        responsaveis=responsaveis(linhas),
        faixas=s.FaixasRegioes(
            fora_es=s.ForaES(realizado=float(soma(fora)), n_corretores=len(fora)),
            sem_localizacao=s.SemLocalizacao(
                nao_vinculado=float(soma(livres)),
                sem_municipio=float(soma(sem)),
                n_corretores=len(sem),
                cidades_nao_reconhecidas=sorted(
                    {entrada.item.municipio for entrada in sem if entrada.item.municipio}
                ),
            ),
            diferenca_nao_discriminada=float(total - bruto)
            if grupo and total is not None
            else None,
        ),
    )
