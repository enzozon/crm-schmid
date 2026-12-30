"""Conferência de valores (spec 062): por seguradora, se o CRM e as Metas mostram o que está no
portal, e quanto falta.

Não faz conta nova: resume as linhas que o fechamento mensal já monta, com a mesma visibilidade.
O que não se sabe sai nulo, com motivo.
"""

import hashlib
import json
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from decimal import ROUND_DOWN, Decimal
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field, PrivateAttr
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.auth.deps import DbDep, UsuarioAtual
from app.base_corretores.dias_uteis import proxima_visita
from app.justos.rotas import abertura_justos, hoje_sp, publicar
from app.metas.contexto import Contexto, Ctx, contexto
from app.producao import bradesco_conferencia
from app.producao.coletas import GestorDep, pedir_coleta
from app.producao.consultas import SEM_VINCULO
from app.producao.fechamento import (
    ACUMULADO_BRADESCO,
    POSICAO_JUSTOS,
    QUANTIDADES,
    InternoDep,
    Mes,
    _bradesco,
    _editor,
    _justos,
    _ler_segunda,
    _Linha,
    _valor,
    _youse,
)
from app.producao.schemas import ColetaBradesco
from app.producao.segunda_fonte import (
    Diferenca,
    ItemSegundaFonte,
    ResumoSegundaFonte,
    detalhar_itens,
)
from app.robos.avisos import manutencao_bradesco

router = APIRouter(prefix="/conferencia")

Estado = Literal["bate", "nao_bate", "falta_conferir", "fora"]
CONFERIDAS = ("justos", "bradesco", "youse")
# Medidas que não provam nem desmentem o valor do mês: a comissão só o editor vê, e as outras não
# existem em nenhum arquivo da seguradora.
SEM_SEGUNDA_FONTE = ("fora_do_arquivo", "indicador_fora_dos_relatorios")


class SeguradoraConferencia(BaseModel):
    seguradora: str
    nome: str
    estado: Estado
    valor: Decimal | None = None
    portal: Decimal | None = None
    crm: Decimal | None = None
    metas: Decimal | None = None
    motivo_metas: str | None = None  # por que `metas` é nulo ou ainda não vale como prova
    onde: Literal["crm", "metas"] | None = None
    falta: Decimal | None = None  # portal menos CRM, ou CRM menos Metas; negativa se sobra
    motivo: str | None = None
    dados_de: datetime | None = None
    dados_ate: date | None = None  # último dia que a leitura do mês cobre
    segunda_fonte: ResumoSegundaFonte = Field(default_factory=ResumoSegundaFonte)
    _itens_segunda_fonte: list[ItemSegundaFonte] = PrivateAttr(default_factory=list)
    nao_enviado_metas: bool = False
    acao: Literal["atualizar_metas", "ler_portal"] | None = None


class ConferenciaValores(BaseModel):
    mes: date
    percentual: Decimal | None
    conferido_em: datetime | None
    valor_total: Decimal | None
    valor_batendo: Decimal | None
    seguradoras: list[SeguradoraConferencia]


class CorretoraConferencia(BaseModel):
    corretor_id: UUID | None
    nome: str
    portal: Decimal | None = None
    crm: Decimal | None = None
    metas: Decimal | None = None
    falta: Decimal


class DetalheConferencia(SeguradoraConferencia):
    diferencas: list[Diferenca]
    corretoras: list[CorretoraConferencia] | None
    corretoras_batem: int | None = None
    motivo_sem_corretoras: str | None = None


class MesMetas(BaseModel):
    mes: date
    antes: Decimal | None  # nulo: o mês ainda não estava nas Metas
    depois: Decimal | None
    fecha: bool  # a publicação passa ao mês seguinte e este não muda mais


class PreviaMetas(BaseModel):
    seguradora: str
    mes: date
    antes: Decimal | None
    depois: Decimal | None
    # A publicação leva a posição inteira: todos os meses que ela muda ou fecha, com o pedido.
    meses: list[MesMetas]
    reativa_automatica: bool  # as próximas coletas voltam a publicar sozinhas
    corretoras: list[CorretoraConferencia] | None = None
    motivo_sem_corretoras: str | None = None
    versao: str


class EnvioMetas(BaseModel):
    mes: Mes
    versao: str = Field(pattern=r"^[0-9a-f]{64}$")


@dataclass
class _Leitura:
    """O que o fechamento montou de uma seguradora, reduzido ao que decide o estado."""

    linhas: list[_Linha]
    cabeca: _Linha  # a linha cujo valor é o da seguradora
    dados_ate: date | None
    completo: bool
    vai_para_metas: bool = True
    base: str | None = None


def _proximo_mes(mes: date) -> date:
    return (mes + timedelta(days=32)).replace(day=1)


def _medidas_justos(m: dict[str, Any]) -> dict[str, int]:
    return {
        "emitida": m["premium_cents"],
        "cancelada": -m["adjustment_cents"],
        "liquida": m["premium_cents"] + m["adjustment_cents"],
        "emissoes": m["documents"],
        "movimento": m["movement_cents"],
        "linhas": m["movement_rows"],
    }


def _ler_justos(
    db: Session,
    tenant: UUID,
    mes: date,
    editor: bool,
    linhas: list[_Linha] | None = None,
) -> _Leitura:
    if linhas is None:
        linhas = _justos(db, tenant, mes, editor)
    linhas = [replace(li) for li in linhas if li.medida != "comissao"]
    posicao = db.execute(text(POSICAO_JUSTOS), {"t": tenant, "m": mes}).first()
    valores = _medidas_justos(posicao.mes) if posicao else {}
    for li in linhas:
        if posicao is None and li.posicao is not None:
            # Sem posição visível, a conferência é de outro titular ou de uma posição que já saiu.
            li.situacao, li.motivo = "sem_prova", "sem_dado"
            li.crm = li.portal = li.segundo_calculo = None
            li.metas_divergem = False
        # Também a de outro titular, que `antiga` não vê.
        outra = li.antiga or (posicao is not None and li.posicao not in (None, posicao.id))
        if li.medida in valores and (outra or li.crm is None):
            # A conferência gravada é de outra posição: vale o que o CRM mostra agora, sem prova.
            li.situacao, li.motivo = "sem_prova", "conferencia_antiga" if outra else li.motivo
            li.portal = li.segundo_calculo = None
            li.crm = _valor(valores[li.medida], li.medida)
            li.metas_divergem = None not in (li.crm, li.metas) and li.crm != li.metas
    ate = min(posicao.fim, posicao.lida) if posicao else None
    return _Leitura(
        linhas,
        next(li for li in linhas if li.medida == "liquida"),
        ate,
        # A leitura feita no próprio último dia ainda não viu o dia inteiro.
        posicao is None or min(posicao.lida, posicao.fim + timedelta(1)) >= _proximo_mes(mes),
        base=str(posicao.id) if posicao else None,
    )


def _leitura_bradesco(todas: list[_Linha], ate: date | None, mes: date) -> _Leitura:
    linhas = [replace(li) for li in todas if (li.medida, li.periodo) == ("producao", "mes")]
    segmentos = [li for li in linhas if li.produto in bradesco_conferencia.SEGMENTOS]
    total = next((li for li in linhas if li.produto == "total"), None)
    if total is None:
        total = _Linha("producao", "sem_prova", "sem_arquivo", periodo="mes", produto="total")
        linhas.append(total)
    metas = [li.metas for li in segmentos if li.metas is not None]
    total.metas = sum(metas, Decimal(0)) if segmentos and len(metas) == len(segmentos) else None
    total.sem_metas = next((li.sem_metas for li in segmentos if li.sem_metas), None)
    # Terminou sem corte no último dia útil: o acumulado que existe não é o do mês inteiro.
    seguinte = proxima_visita(ate, 1)
    return _Leitura(
        linhas,
        total,
        ate,
        seguinte is None or seguinte >= _proximo_mes(mes),
        base=str(total.posicao) if total.posicao else None,
    )


def _leitura_youse(linhas: list[_Linha], ate: date | None, mes: date) -> _Leitura:
    # Líquido, sem o IOF, como nas outras seguradoras; sem arquivo vem só a linha do aviso.
    total = next((li for li in linhas if li.medida == "premio_liquido"), linhas[0])
    return _Leitura(
        linhas,
        total,
        ate,
        ate is None or ate + timedelta(1) >= _proximo_mes(mes),
        vai_para_metas=False,
        base=str(total.posicao) if total.posicao else None,
    )


def _resumir(codigo: str, nome: str, mes: date, lido: _Leitura) -> SeguradoraConferencia:
    c = lido.cabeca
    linhas = [li for li in lido.linhas if li.motivo not in SEM_SEGUNDA_FONTE]
    linhas.sort(key=lambda li: li is not c)  # o motivo da medida principal vem primeiro
    nao_enviado = codigo == "justos" and c.sem_metas == "sem_valor_nas_metas"
    item = SeguradoraConferencia(
        seguradora=codigo,
        nome=nome,
        estado="bate",
        valor=c.crm,
        portal=c.portal if c.portal is not None and c.situacao != "diverge" else c.segundo_calculo,
        crm=c.crm,
        metas=c.metas,
        motivo_metas=c.sem_metas,
        dados_de=c.dados_de,
        dados_ate=lido.dados_ate,
        nao_enviado_metas=nao_enviado,
    )
    if codigo == "bradesco":
        item.portal = None  # o arquivo não traz outro total do mês com que comparar
    no_crm = next((li for li in linhas if li.situacao == "diverge"), None)
    nas_metas = next(
        (li for li in linhas if li.metas_divergem or li.sem_metas == "acumulado_de_dia_anterior"),
        None,
    )
    sem_prova = next((li for li in linhas if li.situacao != "confere"), None)
    if c.crm is None:
        item.estado, item.motivo = "fora", "sem_dado"
    elif not lido.completo and mes < hoje_sp().replace(day=1):
        item.estado, item.motivo = "fora", "mes_incompleto"
    elif no_crm:
        item.estado, item.onde, item.motivo = "nao_bate", "crm", no_crm.motivo
        if item.portal is not None:
            item.valor, item.falta = item.portal, item.portal - c.crm or None
    elif nas_metas:
        item.estado, item.onde = "nao_bate", "metas"
        # Com o valor escondido, só o motivo conta que as Metas divergem.
        item.motivo = (
            "metas_diferente_e_mais_de_um_comercial"
            if nas_metas.sem_metas == "mais_de_um_comercial"
            else nas_metas.sem_metas or "metas_diferente"
        )
        if c.metas is not None:
            item.falta = c.crm - c.metas or None
    elif sem_prova:
        item.estado, item.motivo = "falta_conferir", sem_prova.motivo
    elif lido.vai_para_metas and c.sem_metas and not nao_enviado:
        item.estado, item.motivo = "falta_conferir", c.sem_metas
    return item


# O que falta à prova, com as palavras do fechamento mensal.
FALTA_PROVA = {
    "sem_dado": "O CRM não tem valor deste mês.",
    "mes_incompleto": "A leitura não cobre o mês inteiro.",
    "periodo_incompleto": "A segunda fonte não cobre todo o período.",
    "sem_conferencia": "O mês ainda não foi conferido com o portal.",
    "conferencia_antiga": "Houve coleta depois da última conferência.",
    "so_o_crm_prova": "Só o CRM tem parte do valor; o arquivo não a confirma.",
    "so_o_crm_exclui": "Há cancelamento que só o CRM deixou de fora.",
    "cancelamentos_sem_conferir": "A coleta não conferiu os cancelamentos.",
    "historico_incompleto": "Falta ler um mês do histórico.",
}


def _exigir_prova(ctx: Contexto, mes: date, posicao: UUID, vai: Decimal | None) -> None:
    """O mês só vai para as Metas, ou fecha, com a líquida desta posição conferida e igual ao que a
    tela mostra. Senão, 409 com o mês e o que falta."""
    lido = _ler_justos(ctx.db, ctx.tenant, mes, ctx.editor)
    item = _resumir("justos", "Justos", mes, lido)
    falta = None
    if item.estado == "nao_bate" and item.onde == "crm":
        falta = "O CRM está diferente do portal."
    elif item.estado in ("fora", "falta_conferir") or lido.cabeca.situacao != "confere":
        motivo = item.motivo if item.estado != "nao_bate" else lido.cabeca.motivo
        falta = FALTA_PROVA.get(motivo or "", "O valor ainda não foi confirmado com o portal.")
    elif lido.cabeca.posicao != posicao:
        falta = "A leitura que iria para as Metas não é a conferida."
    elif vai != item.crm:
        falta = "O valor que ficaria nas Metas não é o que o CRM mostra."
    if falta:
        raise HTTPException(409, f"{mes:%m/%Y}: {falta} Nada foi enviado às Metas")


PUBLICADO_JUSTOS = """
SELECT c.competencia, m.mes
  FROM justos_renda_competencias c
  JOIN justos_renda_importacoes i ON (i.tenant_id, i.id) = (c.tenant_id, c.importacao_id)
 CROSS JOIN LATERAL jsonb_array_elements(i.payload->'months') AS m(mes)
 WHERE c.tenant_id = :t AND c.competencia >= :a
   AND CAST(m.mes->>'month' AS date) = c.competencia
"""


def _previa(ctx: Contexto, mes: date) -> PreviaMetas:
    """O que a publicação que já existe faria agora. Quem decide é ela: roda de verdade dentro de um
    savepoint, que é desfeito. As recusas dela chegam como 409."""
    abertura = abertura_justos(ctx.db, ctx.tenant)
    if mes < abertura:
        raise HTTPException(409, "Mês fechado")
    posicao = ctx.sql(POSICAO_JUSTOS, t=ctx.tenant, m=mes).first()
    if posicao is None:
        raise HTTPException(409, f"{mes:%m/%Y}: {FALTA_PROVA['sem_dado']}")
    # Antes do ensaio: sem prova, a lista nem espera a trava da publicação.
    vai = _valor(_medidas_justos(posicao.mes)["liquida"], "liquida")
    _exigir_prova(ctx, mes, posicao.id, vai)

    def publicado() -> dict[date, dict[str, int]]:
        linhas = ctx.sql(PUBLICADO_JUSTOS, t=ctx.tenant, a=abertura)
        return {r.competencia: _medidas_justos(r.mes) for r in linhas}

    def automatica() -> bool:
        consulta = "SELECT publicar_automatico FROM justos_coleta_config WHERE tenant_id = :t"
        return bool(ctx.sql(consulta, t=ctx.tenant).scalar_one_or_none())

    antes, era_automatica = publicado(), automatica()
    ensaio = ctx.db.begin_nested()
    try:
        publicar(posicao.id, ctx)
        depois, nova_abertura = publicado(), abertura_justos(ctx.db, ctx.tenant)
        reativa = automatica() and not era_automatica
    finally:
        ensaio.rollback()

    def liquida(lado: dict[date, dict[str, int]], m: date) -> Decimal | None:
        return _valor(lado[m]["liquida"], "liquida") if m in lado else None

    afetados = {m for m in antes | depois if antes.get(m) != depois.get(m)}
    if mes not in afetados:
        raise HTTPException(409, "As Metas já têm o valor deste mês, ou ele não pode ser enviado")
    fecha = abertura
    while fecha < nova_abertura:  # fechar também não tem volta, mesmo sem mudar o valor
        afetados.add(fecha)
        fecha = _proximo_mes(fecha)
    for m in sorted(afetados - {mes}):
        _exigir_prova(ctx, m, posicao.id, liquida(depois, m))

    visto = [str(posicao.id), str(mes), str(abertura), str(nova_abertura), str(reativa)]
    visto += [
        json.dumps([str(m), antes.get(m), depois.get(m)], sort_keys=True) for m in sorted(afetados)
    ]
    return PreviaMetas(
        seguradora="justos",
        mes=mes,
        antes=liquida(antes, mes),
        depois=liquida(depois, mes),
        meses=[
            MesMetas(
                mes=m, antes=liquida(antes, m), depois=liquida(depois, m), fecha=m < nova_abertura
            )
            for m in sorted(afetados)
        ],
        reativa_automatica=reativa,
        motivo_sem_corretoras="origem_sem_corretora",  # a posição publicada só tem o mês inteiro
        versao=hashlib.sha256(json.dumps(visto).encode()).hexdigest(),
    )


def _coleta_na_fila(db: Session) -> bool:
    return bool(
        db.execute(
            text(
                "SELECT EXISTS (SELECT 1 FROM coletas_bradesco"
                " WHERE situacao IN ('pendente', 'rodando'))"
            )
        ).scalar_one()
    )


# Quem tem meta ou produção e nenhuma conferência: aparece, sem valor.
OUTRAS = """
SELECT s.codigo, s.nome FROM seguradoras s
 WHERE s.codigo <> ALL (:conferidas) AND (
       EXISTS (SELECT 1 FROM metas_vigencias v
                WHERE v.tenant_id = :t AND v.seguradora_codigo = s.codigo
                  AND v.active_from < :fim AND (v.active_until IS NULL OR v.active_until >= :m))
    OR EXISTS (SELECT 1 FROM metas_vendas v
                WHERE v.tenant_id = :t AND v.seguradora_codigo = s.codigo
                  AND v.data >= :m AND v.data < :fim)
    OR EXISTS (SELECT 1 FROM metas_acumulados a
                WHERE a.tenant_id = :t AND a.seguradora_codigo = s.codigo
                  AND a.data >= :m AND a.data < :fim)
    OR EXISTS (SELECT 1 FROM importacoes_producao i
                WHERE i.tenant_id = :t AND i.seguradora = s.codigo AND i.situacao = 'ativo')
    OR s.codigo = 'ezze' AND (
        EXISTS (SELECT 1 FROM ezze_apolices e WHERE e.tenant_id = :t)
        OR EXISTS (SELECT 1 FROM ezze_cotador_apolices e WHERE e.tenant_id = :t)))
 ORDER BY s.ordem NULLS LAST, s.codigo
"""


def _titular(db: Session, usuario: UsuarioAtual) -> bool:
    return bool(
        db.execute(
            text(
                "SELECT EXISTS (SELECT 1 FROM justos_renda_importacoes"
                " WHERE tenant_id = :t AND usuario_id = :u AND ativa)"
            ),
            {"t": usuario.tenant_id, "u": usuario.id},
        ).scalar_one()
    )


def _aplicar_segunda(
    item: SeguradoraConferencia,
    lido: _Leitura,
    resumo: ResumoSegundaFonte,
    itens: list[ItemSegundaFonte],
) -> None:
    atuais = {
        li.medida: int(li.crm if li.medida in QUANTIDADES else li.crm.scaleb(2))
        for li in lido.linhas
        if li.crm is not None and li.produto in (None, "total")
    }
    totais = [i for i in itens if i.item_tipo == "mes"]
    if any(i.medida in atuais and i.valor_crm != atuais[i.medida] for i in totais):
        resumo.situacao, resumo.motivo = "sem_prova", "conferencia_antiga"
        resumo.sem_explicacao, resumo.precisao_reais = 0, False
        itens = []
    item.segunda_fonte = resumo
    item._itens_segunda_fonte = itens
    medida = lido.cabeca.medida
    total = next((i for i in itens if i.item_tipo == "mes" and i.medida == medida), None)
    fonte = _valor(total.valor_fonte, total.medida) if total else None
    if total and total.situacao != "sem_prova" and resumo.motivo != "periodo_incompleto":
        resumo.total = fonte
    if item.estado == "fora" or (item.estado == "nao_bate" and item.onde == "crm"):
        return
    if resumo.situacao == "sem_explicacao":
        resumo.decidiu = True
        item.estado, item.onde = "nao_bate", "crm"
        item.motivo, item.falta = resumo.motivo, None
        if total and fonte is not None and item.crm is not None:
            crm = _valor(total.valor_crm, total.medida)
            if crm is not None:
                # Em reais inteiros (regra 6), o total confere mesmo com centavos diferentes.
                if total.situacao == "confere" or fonte == crm:
                    item.motivo = "itens_se_compensam"
                else:
                    item.falta = fonte - crm
                    item.valor = fonte
    elif resumo.situacao == "sem_prova" and item.estado != "nao_bate":
        if item.estado == "bate" or resumo.motivo in (
            "corte_diferente",
            "conferencia_antiga",
            "periodo_incompleto",
        ):
            item.estado, item.motivo = "falta_conferir", resumo.motivo


def _montar(
    db: Session, usuario: UsuarioAtual, mes: date, so: str | None = None
) -> list[SeguradoraConferencia]:
    """As seguradoras que a pessoa pode ver, ou só a pedida."""
    editor, gestor = _editor(db), usuario.papel == "gestor"
    saida = []

    def aplicar(item: SeguradoraConferencia, lido: _Leitura) -> None:
        resumo, itens = _ler_segunda(
            db, usuario.tenant_id, item.seguradora, mes, lido.linhas, lido.dados_ate, lido.base
        )
        _aplicar_segunda(item, lido, resumo, itens)

    if so in (None, "justos") and (editor or _titular(db, usuario)):
        lido = _ler_justos(db, usuario.tenant_id, mes, editor)
        item = _resumir("justos", "Justos", mes, lido)
        if editor and (item.nao_enviado_metas or item.onde == "metas"):
            try:
                _previa(contexto(db), mes)
                item.acao = "atualizar_metas"
            except HTTPException:
                pass  # a publicação recusaria: sem botão
        aplicar(item, lido)
        saida.append(item)
    if so in (None, "bradesco") and gestor:
        lido = _leitura_bradesco(*_bradesco(db, usuario, mes, editor), mes)
        item = _resumir("bradesco", "Bradesco", mes, lido)
        aplicar(item, lido)
        # A coleta lê a posição de hoje: só ajuda o mês corrente.
        ajuda = item.onde == "crm" or item.motivo == "sem_dado"
        if (
            ajuda
            and mes == hoje_sp().replace(day=1)
            and not _coleta_na_fila(db)
            and not manutencao_bradesco(db)
        ):
            item.acao = "ler_portal"
        saida.append(item)
    if so in (None, "youse") and gestor:
        lido = _leitura_youse(*_youse(db, usuario, mes), mes)
        item = _resumir("youse", "Youse", mes, lido)
        aplicar(item, lido)
        saida.append(item)
    if so not in CONFERIDAS and (editor or gestor):
        p = {"t": usuario.tenant_id, "m": mes, "fim": _proximo_mes(mes)}
        saida += [
            SeguradoraConferencia(
                seguradora=r.codigo, nome=r.nome, estado="fora", motivo="sem_dado"
            )
            for r in db.execute(text(OUTRAS), p | {"conferidas": list(CONFERIDAS)})
            if so in (None, r.codigo)
        ]
    return saida


def _uma(db: Session, usuario: UsuarioAtual, codigo: str, mes: date) -> SeguradoraConferencia:
    achadas = _montar(db, usuario, mes, codigo)
    if achadas:
        return achadas[0]
    if codigo in CONFERIDAS:
        raise HTTPException(403, "Sem acesso a esta seguradora")
    raise HTTPException(404, "Seguradora sem conferência")


def percentual(batendo: Decimal, total: Decimal) -> Decimal | None:
    """Uma casa, para baixo: 100 só quando tudo bate. Fora de 0 a 100 não é percentual."""
    if total <= 0 or not 0 <= batendo <= total:
        return None
    return (100 * batendo / total).quantize(Decimal("0.1"), ROUND_DOWN)


@router.get("")
def consultar(db: DbDep, usuario: InternoDep, mes: Mes) -> ConferenciaValores:
    seguradoras = _montar(db, usuario, mes)
    contam = [s for s in seguradoras if s.estado != "fora" and s.valor is not None]
    total = sum((s.valor or Decimal(0) for s in contam), Decimal(0))
    batendo = sum((s.valor or Decimal(0) for s in contam if s.estado == "bate"), Decimal(0))
    return ConferenciaValores(
        mes=mes,
        percentual=percentual(batendo, total),
        conferido_em=min((s.dados_de for s in contam if s.dados_de), default=None),
        valor_total=total if contam else None,
        valor_batendo=batendo if contam else None,
        seguradoras=seguradoras,
    )


# As duas importações do Bradesco: a que o CRM mostra e a que alimentou as Metas. A ligação com o
# cadastro pode ter mudado entre elas, então casa pela origem e só depois agrupa pela corretora.
# Origem repetida com corretoras diferentes casa também pela corretora; se elas mudaram, é ambígua.
CORRETORAS_BRADESCO = """
WITH nova AS (
    SELECT id FROM importacoes_producao
     WHERE tenant_id = :t AND seguradora = 'bradesco' AND situacao = 'ativo'
       AND fonte IN ('bi_xlsx', 'mapa_pdf') AND referencia = :ate
     ORDER BY fonte = 'bi_xlsx' DESC LIMIT 1
), usada AS (
    SELECT importacao_producao_id AS id FROM metas_acumulados
     WHERE tenant_id = :t AND usuario_id = :dono AND seguradora_codigo = 'bradesco'
       AND data = :data
), linhas AS (
    SELECT p.chave_origem, p.corretor_id,
           bool_or(p.importacao_id = nova.id) AS na_nova,
           bool_or(p.importacao_id = usada.id) AS na_usada,
           coalesce(sum(p.realizado) FILTER (WHERE p.importacao_id = nova.id), 0) AS crm,
           coalesce(sum(p.realizado) FILTER (WHERE p.importacao_id = usada.id), 0) AS metas
      FROM producao_corretor p, nova, usada
     WHERE p.tenant_id = :t AND p.importacao_id IN (nova.id, usada.id)
       AND p.periodo = 'mes' AND p.produto = 'total'
     GROUP BY p.chave_origem, p.corretor_id
), chaves AS (
    SELECT chave_origem,
           count(*) FILTER (WHERE na_nova) > 1 OR count(*) FILTER (WHERE na_usada) > 1 AS repetida,
           bool_or(na_nova <> na_usada) AS sem_par,
           coalesce(max(CAST(corretor_id AS text)) FILTER (WHERE na_nova),
                    max(CAST(corretor_id AS text))) AS corretor
      FROM linhas GROUP BY chave_origem
), origem AS (
    SELECT CASE WHEN k.repetida THEN l.corretor_id ELSE CAST(k.corretor AS uuid) END AS corretor,
           l.crm, l.metas, k.repetida AND k.sem_par AS ambigua
      FROM linhas l JOIN chaves k USING (chave_origem)
)
SELECT c.id AS corretor_id, c.nome, sum(o.crm) AS crm, sum(o.metas) AS metas,
       bool_or(o.ambigua) AS ambigua
  FROM origem o LEFT JOIN corretores c ON c.tenant_id = :t AND c.id = o.corretor
 GROUP BY c.id, c.nome
"""


def _corretoras(
    db: Session, tenant: UUID, mes: date, item: SeguradoraConferencia
) -> tuple[list[CorretoraConferencia] | None, int | None, str | None]:
    """As que têm diferença, quantas batem e, sem lista, por quê."""
    if item.estado == "bate":
        return [], None, None
    if item.estado != "nao_bate":
        return None, None, item.motivo
    if item.seguradora != "bradesco" or item.onde != "metas" or item.falta is None:
        return None, None, "origem_sem_corretora"  # nada guardado divide esta diferença
    acumulado = db.execute(text(ACUMULADO_BRADESCO), {"t": tenant, "m": mes}).one()
    linhas = db.execute(
        text(CORRETORAS_BRADESCO),
        {"t": tenant, "ate": item.dados_ate, "dono": acumulado.dono, "data": acumulado.data},
    ).all()
    if any(r.ambigua for r in linhas):
        return None, None, "origem_sem_corretora"
    com = [
        CorretoraConferencia(
            corretor_id=r.corretor_id,
            nome=r.nome or SEM_VINCULO,
            crm=r.crm,
            metas=r.metas,
            falta=r.crm - r.metas,
        )
        for r in linhas
        if r.crm != r.metas
    ]
    if sum((c.falta for c in com), Decimal(0)) != item.falta:
        return None, None, "soma_nao_fecha"
    com.sort(key=lambda c: (-abs(c.falta), c.nome))
    return com, len(linhas) - len(com), None


@router.get("/{seguradora}", responses={404: {}})
def detalhar(seguradora: str, db: DbDep, usuario: InternoDep, mes: Mes) -> DetalheConferencia:
    item = _uma(db, usuario, seguradora, mes)
    corretoras, batem, motivo = _corretoras(db, usuario.tenant_id, mes, item)
    return DetalheConferencia(
        **dict(item),
        diferencas=detalhar_itens(item._itens_segunda_fonte),
        corretoras=corretoras,
        corretoras_batem=batem,
        motivo_sem_corretoras=motivo,
    )


def _previa_de(ctx: Contexto, seguradora: str, mes: date) -> PreviaMetas:
    ctx.exige_editor()
    if seguradora != "justos":
        # O acumulado do Bradesco entra nas Metas sozinho, pela importação do BI, e as outras não
        # têm publicação: não há caminho existente que a tela possa chamar.
        raise HTTPException(409, "Esta seguradora não tem envio às Metas por aqui")
    return _previa(ctx, mes)


@router.get("/{seguradora}/metas", responses={409: {}})
def prever_metas(seguradora: str, ctx: Ctx, mes: Mes) -> PreviaMetas:
    return _previa_de(ctx, seguradora, mes)


@router.post("/{seguradora}/metas", responses={409: {}})
def atualizar_metas(
    seguradora: str, entrada: EnvioMetas, ctx: Ctx, usuario: InternoDep
) -> SeguradoraConferencia:
    """Publica pela rota da Justos, só se o resultado for o que a prévia mostrou."""
    ctx.exige_editor()
    # A mesma trava da publicação e da importação: ninguém muda a posição entre conferir e gravar.
    ctx.sql("SELECT pg_advisory_xact_lock(hashtextextended(:k,0))", k=f"justos:{ctx.tenant}")
    if _previa_de(ctx, seguradora, entrada.mes).versao != entrada.versao:
        raise HTTPException(409, "O valor mudou desde a prévia. Confira de novo")
    publicar(ctx.sql(POSICAO_JUSTOS, t=ctx.tenant, m=entrada.mes).one().id, ctx)
    return _uma(ctx.db, usuario, seguradora, entrada.mes)


@router.post("/{seguradora}/leitura", status_code=201, responses={409: {}})
def ler_portal(
    seguradora: str, db: DbDep, usuario: GestorDep, response: Response
) -> ColetaBradesco:
    """Pede a coleta pela fila que já existe. Só o Bradesco tem uma: a da Justos e a da Youse rodam
    por horário, sem pedido."""
    if seguradora != "bradesco":
        raise HTTPException(409, "Esta seguradora não tem leitura do portal sob pedido")
    pedida = pedir_coleta(db, usuario, response)
    if response.status_code == 409:
        raise HTTPException(409, "Já há uma leitura do portal em andamento")
    return pedida
