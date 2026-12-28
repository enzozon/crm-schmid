"""Segundo cálculo do Bradesco (spec 058): refaz as somas a partir das linhas guardadas no banco.

Caminho próprio de propósito: não usa os importadores, as consultas da tela nem o robô.
Só códigos e totais saem daqui, nunca nome de corretora ou segurado nem número de apólice.
"""

from collections import defaultdict
from collections.abc import Mapping
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal, get_args
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import text

from app.auth.deps import DbDep
from app.producao.youse import GestorDep

router = APIRouter(prefix="/bradesco")

FonteBradesco = Literal["mapa_pdf", "bi_xlsx", "premio_aceito_xls"]
MedidaBradesco = Literal[
    "producao",
    "metas",
    "premio_aceito",
    "premio_aceito_parcelas",
    "comissao",
    "cancelamento",
]
SituacaoBradesco = Literal["confere", "diverge", "parcial", "sem_prova"]
# Motivos com que a leitura das Metas fica pendente ou é ignorada (migração 0044 e metas/coleta.py).
MotivoLeitura = Literal[
    "sem_vinculo",
    "referencia_futura",
    "competencia_fechada",
    "vinculo_desabilitado",
    "segmentos_incompletos",
    "total_divergente",
    "vendas_individuais",
    "manual_existente",
    "revisao_antiga",
    "falha",
]
MotivoBradesco = Literal[
    "diferente",
    "guardado_diferente",
    "dentro_da_tolerancia_da_importacao",
    "arredondamento_possivel",
    "resumo_nao_cobre",
    "resumo_ausente",
    "metas_em_conferencia",
    "sem_dado",
    "sem_acesso_metas",
    "leitura_ausente",
    "leitura_pendente",
    "acumulado_ausente",
    "fora_do_arquivo",
    MotivoLeitura,
]
PeriodoBradesco = Literal["mes", "ano"]
ProdutoBradesco = Literal["auto", "residencial", "demais_re", "total", "re_sem_classificacao"]

CENTAVO = Decimal("0.01")
FOLGA_MAXIMA = Decimal("0.99")  # lista longa não pode esconder 1 real alterado
# Segmento no banco e o nome dele no jsonb das Metas.
SEGMENTOS: dict[ProdutoBradesco, str] = {
    "auto": "auto",
    "residencial": "residencial",
    "demais_re": "demais re",
}


class MedidaConferidaBradesco(BaseModel):
    medida: MedidaBradesco
    periodo: PeriodoBradesco | None = None
    produto: ProdutoBradesco | None = None
    situacao: SituacaoBradesco
    motivo: MotivoBradesco | None = None
    publicado: Decimal | None = None
    refeito: Decimal | None = None
    diferenca: Decimal | None = None  # refeito menos publicado
    guardado: Decimal | None = None  # terceira ponta: resumo da importação ou leitura das Metas
    diferenca_guardado: Decimal | None = None  # publicado menos guardado


class ImportacaoConferida(BaseModel):
    importacao_id: UUID
    fonte: FonteBradesco
    referencia: date
    confirmado_em: datetime
    medidas: list[MedidaConferidaBradesco]


def comparar(
    publicado: Decimal | None,
    refeito: Decimal | None,
    guardado: Decimal | None,
    *,
    folga: Decimal = CENTAVO,
    folga_guardado: Decimal = CENTAVO,
    tolerancia_importacao: Decimal = Decimal(0),
    arredondamento: Decimal = Decimal(0),
    sem_guardado: MotivoBradesco = "resumo_ausente",
) -> dict[str, Any]:
    """Compara as pontas que existem. Só é "confere" com as três; sem a terceira, "parcial"."""
    saida: dict[str, Any] = {"publicado": publicado, "refeito": refeito, "guardado": guardado}
    if publicado is None or refeito is None:
        return {**saida, "situacao": "sem_prova", "motivo": "sem_dado"}
    diferenca = refeito - publicado
    saida["diferenca"] = diferenca
    fora_guardado = False
    if guardado is not None:
        saida["diferenca_guardado"] = publicado - guardado
        fora_guardado = abs(publicado - guardado) > folga_guardado
    if abs(diferenca) > max(folga, tolerancia_importacao, arredondamento):
        return {**saida, "situacao": "diverge", "motivo": "diferente"}
    if fora_guardado:
        return {**saida, "situacao": "diverge", "motivo": "guardado_diferente"}
    if folga < abs(diferenca) <= arredondamento:
        return {**saida, "situacao": "diverge", "motivo": "arredondamento_possivel"}
    if abs(diferenca) > folga:
        return {**saida, "situacao": "diverge", "motivo": "dentro_da_tolerancia_da_importacao"}
    if guardado is None:
        return {**saida, "situacao": "parcial", "motivo": sem_guardado}
    return {**saida, "situacao": "confere"}


def _reais(texto: str | None) -> Decimal | None:
    """Total do resumo, em centavos. Vem como texto do jsonb: a importação o gravou de um float."""
    return None if texto is None else Decimal(texto).quantize(CENTAVO, ROUND_HALF_UP)


def _folga(linhas: int) -> Decimal:
    return min(CENTAVO * linhas, FOLGA_MAXIMA)


def _producao(imp: Mapping[str, Any], linhas: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    medidas = []
    por_chave = {(li["periodo"], li["produto"]): li for li in linhas}
    sem_centavos = all(li["inteiros"] for li in linhas)
    # Os totais aparecem sempre: importação sem linhas tem de sair "sem prova", não sumir.
    for chave in dict.fromkeys([("mes", "total"), ("ano", "total"), *por_chave]):
        periodo, produto = chave
        linha = por_chave.get(chave, {"publicado": None, "refeito": None, "linhas": 0})
        publicado = linha["publicado"]
        coberto = chave == ("ano", "total")  # única soma do BI e do Mapa que o resumo guarda
        medidas.append(
            {
                "medida": "producao",
                "periodo": periodo,
                "produto": produto,
                **comparar(
                    publicado,
                    linha["refeito"],
                    _reais(imp["soma"]) if coberto else None,
                    folga=_folga(linha["linhas"]),
                    # A importação aceita o maior entre R$ 1,00 e 0,1% do total.
                    tolerancia_importacao=max(Decimal(1), abs(publicado or 0) * Decimal("0.001")),
                    # Arquivo em reais inteiros: até meio real por linha somada e meio pelo total.
                    arredondamento=Decimal(linha["linhas"] + 1) / 2 if sem_centavos else Decimal(0),
                    sem_guardado="resumo_ausente" if coberto else "resumo_nao_cobre",
                ),
            }
        )
    return medidas


def _metas(
    linhas: list[Mapping[str, Any]], leitura: Mapping[str, Any] | None, editor: bool
) -> list[dict[str, Any]]:
    grupo = {li["produto"]: li["publicado"] for li in linhas if li["periodo"] == "mes"}
    motivo: str | None = None
    if not editor:
        motivo = "sem_acesso_metas"
    elif leitura is None:
        motivo = "leitura_ausente"
    elif leitura["situacao"] in ("pendente", "ignorada"):
        conhecido = leitura["motivo"] in get_args(MotivoLeitura)
        motivo = leitura["motivo"] if conhecido else "leitura_pendente"
    elif leitura["acumulado"] is not None and leitura["acumulado_manual"]:
        # O comercial regravou o dia à mão: o número das Metas já não vem desta importação.
        motivo = "manual_existente"

    def reais(produtos: Mapping[str, Any] | None, nome: str) -> Decimal | None:
        centavos = (produtos or {}).get(nome)
        return None if centavos is None else Decimal(centavos) / 100

    medidas = []
    for produto, nome in SEGMENTOS.items():
        base = {"medida": "metas", "periodo": "mes", "produto": produto}
        refeito = grupo.get(produto)
        if motivo is not None or leitura is None:
            medidas.append({**base, "refeito": refeito, "situacao": "sem_prova", "motivo": motivo})
            continue
        lido = reais(leitura["produtos"], nome)
        if leitura["situacao"] == "conferencia":
            # Modo conferência: a leitura não vai para o acumulado, então nada foi publicado.
            situacao = comparar(lido, refeito, None)["situacao"]
            motivos = {"parcial": "metas_em_conferencia", "diverge": "guardado_diferente"}
            medidas.append(
                {
                    **base,
                    "refeito": refeito,
                    "guardado": lido,
                    "situacao": situacao,
                    "motivo": motivos.get(situacao, "sem_dado"),
                }
            )
            continue
        medida = {**base, **comparar(reais(leitura["acumulado"], nome), refeito, lido)}
        if medida["publicado"] is None and refeito is not None:
            medida["motivo"] = "acumulado_ausente"
        medidas.append(medida)
    return medidas


def _premio_aceito(
    imp: Mapping[str, Any], corretores: Mapping[str, Any], parcelas: Mapping[str, Any]
) -> list[dict[str, Any]]:
    quantidade = parcelas.get("parcelas", 0)
    return [
        {
            "medida": "premio_aceito",
            # O resumo somou os prêmios antes do arredondamento de cada parcela. Já o total por
            # corretora é a soma das parcelas gravadas: ali 1 centavo basta.
            **comparar(
                corretores.get("premio"),
                parcelas.get("soma"),
                _reais(imp["soma"]),
                folga_guardado=_folga(quantidade),
            ),
        },
        {
            "medida": "premio_aceito_parcelas",
            **comparar(
                corretores.get("parcelas"),
                quantidade or None,
                None if imp["parcelas"] is None else Decimal(imp["parcelas"]),
                folga=Decimal(0),
                folga_guardado=Decimal(0),
            ),
        },
    ]


IMPORTACOES = """
SELECT id, fonte::text AS fonte, referencia, confirmado_em,
       CASE WHEN jsonb_typeof(resumo->'soma') = 'number' THEN resumo->>'soma' END AS soma,
       CASE WHEN jsonb_typeof(resumo->'parcelas') = 'number' THEN resumo->>'parcelas' END
           AS parcelas
  FROM importacoes_producao
 WHERE tenant_id = :t AND seguradora = 'bradesco' AND situacao = 'ativo'
   AND fonte IN ('mapa_pdf', 'bi_xlsx', 'premio_aceito_xls')
 ORDER BY referencia, fonte
"""
PRODUCAO = """
WITH ativas AS (
    SELECT id FROM importacoes_producao
     WHERE tenant_id = :t AND seguradora = 'bradesco' AND situacao = 'ativo'
       AND fonte IN ('mapa_pdf', 'bi_xlsx')
), corretoras AS (
    SELECT importacao_id, periodo, produto, sum(realizado) AS refeito, count(realizado) AS linhas,
           bool_and(realizado = trunc(realizado)) AS inteiros
      FROM producao_corretor
     WHERE tenant_id = :t AND importacao_id IN (SELECT id FROM ativas)
     GROUP BY importacao_id, periodo, produto
), grupo AS (
    SELECT importacao_id, periodo, produto, realizado, realizado AS publicado
      FROM producao_grupo
     WHERE tenant_id = :t AND importacao_id IN (SELECT id FROM ativas)
)
SELECT importacao_id, periodo::text AS periodo, produto::text AS produto,
       publicado, refeito, coalesce(linhas, 0) AS linhas,
       coalesce(inteiros, true) AND coalesce(realizado = trunc(realizado), true) AS inteiros
  FROM grupo FULL JOIN corretoras USING (importacao_id, periodo, produto)
 ORDER BY importacao_id, periodo, produto
"""
LEITURAS = """
SELECT l.importacao_producao_id, l.situacao, l.motivo, l.produtos, a.produtos AS acumulado,
       a.importacao_producao_id IS DISTINCT FROM l.importacao_producao_id AS acumulado_manual
  FROM metas_leituras_coleta l
  LEFT JOIN metas_acumulados a
    ON (a.tenant_id, a.usuario_id, a.seguradora_codigo, a.data)
     = (l.tenant_id, l.usuario_id, l.seguradora_codigo, l.data)
 WHERE l.tenant_id = :t AND l.seguradora_codigo = 'bradesco'
"""
CORRETORES = """
SELECT importacao_id, sum(premio) AS premio, sum(parcelas)::numeric AS parcelas
  FROM premio_aceito_corretor WHERE tenant_id = :t GROUP BY importacao_id
"""
PARCELAS = """
SELECT importacao_id, soma, parcelas::numeric AS parcelas FROM producao_parcelas_conferir()
"""


@router.get("/conferencia")
def conferencia(db: DbDep, usuario: GestorDep) -> list[ImportacaoConferida]:
    """Importações ativas contra as linhas guardadas. Calculado na hora, sem gravar."""

    def ler(consulta: str) -> list[Mapping[str, Any]]:
        return [dict(r) for r in db.execute(text(consulta), {"t": usuario.tenant_id}).mappings()]

    editor = bool(db.execute(text("SELECT app_current_editor_metas()")).scalar_one())
    producao: dict[UUID, list[Mapping[str, Any]]] = defaultdict(list)
    for linha in ler(PRODUCAO):
        producao[linha["importacao_id"]].append(linha)
    leituras = {li["importacao_producao_id"]: li for li in ler(LEITURAS)} if editor else {}
    corretores = {li["importacao_id"]: li for li in ler(CORRETORES)}
    parcelas = {li["importacao_id"]: li for li in ler(PARCELAS)}

    saida = []
    for imp in ler(IMPORTACOES):
        ident = imp["id"]
        if imp["fonte"] == "premio_aceito_xls":
            medidas = _premio_aceito(imp, corretores.get(ident, {}), parcelas.get(ident, {}))
        else:
            medidas = _producao(imp, producao[ident])
            if imp["fonte"] == "bi_xlsx":  # as Metas só recebem o BI
                medidas += _metas(producao[ident], leituras.get(ident), editor)
        medidas += [
            {"medida": m, "situacao": "sem_prova", "motivo": "fora_do_arquivo"}
            for m in ("comissao", "cancelamento")
        ]
        saida.append(
            ImportacaoConferida.model_validate({**imp, "importacao_id": ident, "medidas": medidas})
        )
    return saida
