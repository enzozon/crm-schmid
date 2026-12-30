"""Segundo cálculo da Youse (spec 055): refaz os indicadores a partir dos relatórios guardados.

Caminho próprio de propósito: não usa nada do bot, do leitor de pacote nem de cálculo existente.
Só códigos de motivo saem daqui, nunca número de apólice nem conteúdo do relatório.
"""

import csv
import hashlib
import io
import re
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal
from math import comb
from typing import Any, Literal, NamedTuple
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, PrivateAttr
from sqlalchemy import text

from app.auth.deps import DbDep
from app.producao.youse import GestorDep, _fim_do_mes

router = APIRouter(prefix="/youse")

MedidaYouse = Literal[
    "vendas_novas",
    "premio_emitido",
    "premio_liquido",
    "apolices_ativas",
    "vendas_realizadas",
    "cotacoes_realizadas",
    "renovacoes",
    "cancelamento_valor",
    "cancelamentos_qtd",
]
SituacaoConferencia = Literal["confere", "diverge", "parcial", "sem_prova"]
MotivoConferencia = Literal[
    "diferente",
    "linhas_fora_do_indicador",
    "linhas_fora_sem_explicacao",
    "relatorio_ausente",
    "relatorio_excluido",
    "relatorio_alterado",
    "relatorio_ilegivel",
    "relatorio_de_outro_periodo",
    "indicador_fora_dos_relatorios",
    "sem_segunda_fonte",
]

# Medida de dinheiro e a coluna do relatório que ela soma.
VENDAS: dict[MedidaYouse, str] = {
    "vendas_novas": "Valor da parcela",
    "premio_emitido": "Valor total",
    "premio_liquido": "Prêmio líquido",
}
CANCELAMENTOS: dict[MedidaYouse, str] = {"cancelamento_valor": "Valor total"}
SEM_RELATORIO: tuple[MedidaYouse, ...] = ("apolices_ativas", "cotacoes_realizadas")
APOLICE = "Número da apólice"
TIPO = "Tipo"  # só o relatório de vendas tem
INICIO = "Data de início da vigência"
ZERO = Decimal("0.00")
# Com mais combinações que isso, uma coincidência de valor deixa de ser improvável (spec 055).
MAX_COMBINACOES = 10_000
_VALOR = re.compile(r"-?([0-9]{1,3}(\.[0-9]{3})+|[0-9]+)(,[0-9]+)?")


class MedidaConferida(BaseModel):
    medida: MedidaYouse
    situacao: SituacaoConferencia
    motivo: MotivoConferencia | None = None
    publicado: Decimal
    refeito: Decimal | None = None
    diferenca: Decimal | None = None  # refeito menos publicado


class MesConferido(BaseModel):
    competencia: date
    periodo_fim: date
    fechado: bool
    coletado_em: datetime | None
    medidas: list[MedidaConferida]
    previa_nao_confere: bool = False
    _coleta_id: UUID | None = PrivateAttr(default=None)


class SemProva(Exception):
    def __init__(self, motivo: MotivoConferencia) -> None:
        self.motivo = motivo
        super().__init__(motivo)


class Linha(NamedTuple):
    apolice: str
    tipo: str
    valores: tuple[Decimal, ...]


def _reais(texto: str) -> Decimal:
    limpo = re.sub(r"R\$|\s", "", texto)
    if not _VALOR.fullmatch(limpo):
        raise ValueError
    return Decimal(limpo.replace(".", "").replace(",", "."))


def _ler(
    conteudo: bytes, colunas: Sequence[str], coluna_data: str, inicio: date, fim: date
) -> list[Linha]:
    linhas = []
    try:
        topo, *corpo = csv.reader(io.StringIO(conteudo.decode("utf-8-sig"), newline=""))
        nomes = [c.strip() for c in topo]
        exigidas = {APOLICE, coluna_data, *colunas} | ({TIPO} if coluna_data == INICIO else set())
        if len(set(nomes)) != len(nomes) or not exigidas <= set(nomes):
            raise ValueError
        for campos in corpo:
            if not "".join(campos).strip():
                continue
            linha = dict(zip(nomes, campos, strict=True))
            dia = datetime.strptime(linha[coluna_data].strip(), "%d/%m/%Y").date()
            if not inicio <= dia <= fim:
                raise SemProva("relatorio_de_outro_periodo")
            valores = tuple(_reais(linha[c]) for c in colunas)
            linhas.append(Linha(linha[APOLICE].strip(), linha.get(TIPO, "").strip(), valores))
        if len({li.apolice for li in linhas}) != len(linhas):
            raise ValueError
    except (ValueError, KeyError, csv.Error):
        raise SemProva("relatorio_ilegivel") from None  # o erro original cita o conteúdo
    return linhas


def _original(mes: Mapping[str, Any], tipo: str) -> bytes:
    """O relatório guardado, só se ainda for o mesmo que o mês cita."""
    if not mes[f"{tipo}_guardado"]:
        raise SemProva("relatorio_ausente")
    if mes[f"{tipo}_conteudo"] is None:
        raise SemProva("relatorio_excluido")
    conteudo = bytes(mes[f"{tipo}_conteudo"])
    if hashlib.sha256(conteudo).hexdigest() != mes[f"{tipo}_sha256"]:
        raise SemProva("relatorio_alterado")
    return conteudo


def _somar(linhas: Sequence[Linha], colunas: int) -> tuple[Decimal, ...]:
    return tuple(sum((li.valores[i] for li in linhas), ZERO) for i in range(colunas))


def _explica(podem_sair: Sequence[Linha], fora: int, falta: tuple[Decimal, ...]) -> bool:
    """Existem `fora` linhas inteiras que somam exatamente a diferença, em todas as colunas?"""
    if fora > len(podem_sair) or comb(len(podem_sair), fora) > MAX_COMBINACOES:
        return False
    if fora > len(podem_sair) - fora:  # procurar as que ficam dá o mesmo, com menos somas
        fora = len(podem_sair) - fora
        total = _somar(podem_sair, len(falta))
        falta = tuple(t - f for t, f in zip(total, falta, strict=True))
    # somas[n]: tudo o que n das linhas já vistas podem somar
    somas: list[set[tuple[Decimal, ...]]] = [{(ZERO,) * len(falta)}, *(set() for _ in range(fora))]
    for linha in podem_sair:
        for n in range(fora, 0, -1):
            somas[n] |= {
                tuple(a + b for a, b in zip(s, linha.valores, strict=True)) for s in somas[n - 1]
            }
    return falta in somas[fora]


def _sem_prova(
    mes: Mapping[str, Any], medidas: Sequence[MedidaYouse], motivo: MotivoConferencia
) -> list[MedidaConferida]:
    return [
        MedidaConferida(medida=m, situacao="sem_prova", motivo=motivo, publicado=mes[m])
        for m in medidas
    ]


def _comparar(
    mes: Mapping[str, Any],
    contagem: MedidaYouse,
    dinheiro: Sequence[MedidaYouse],
    linhas: Sequence[Linha],
    podem_sair: Sequence[Linha] | SemProva,
) -> list[MedidaConferida]:
    """Uma contagem e as somas das mesmas linhas. `podem_sair`: as que o portal pode não contar."""
    refeitos = dict(zip(dinheiro, _somar(linhas, len(dinheiro)), strict=True))
    falta = tuple(refeitos[m] - mes[m] for m in dinheiro)
    fora = len(linhas) - mes[contagem]
    situacao: SituacaoConferencia = "diverge"
    motivo: MotivoConferencia = "diferente"
    if fora > 0:
        if isinstance(podem_sair, SemProva):
            situacao, motivo = "sem_prova", podem_sair.motivo
        elif _explica(podem_sair, fora, falta):
            situacao, motivo = "parcial", "linhas_fora_do_indicador"
        else:
            motivo = "linhas_fora_sem_explicacao"

    def medida(nome: MedidaYouse, refeito: Decimal) -> MedidaConferida:
        diferenca = refeito - mes[nome]
        bate = diferenca == 0  # sem folga: a importação já exige igualdade exata
        return MedidaConferida(
            medida=nome,
            situacao="confere" if bate else situacao,
            motivo=None if bate else motivo,
            publicado=mes[nome],
            refeito=refeito,
            diferenca=diferenca,
        )

    return [
        *(medida(m, refeitos[m]) for m in dinheiro),
        medida(contagem, Decimal(len(linhas))),
    ]


def conferir_mes(mes: Mapping[str, Any]) -> list[MedidaConferida]:
    inicio, fim = mes["competencia"], mes["periodo_fim"]
    canceladas: list[Linha] | SemProva
    try:
        canceladas = _ler(
            _original(mes, "cancelamentos"),
            list(CANCELAMENTOS.values()),
            "Data do cancelamento",
            inicio,
            fim,
        )
    except SemProva as falha:
        canceladas = falha
    medidas: list[MedidaConferida] = []
    try:
        vendas = _ler(
            _original(mes, "vendas"),
            [*VENDAS.values()],
            INICIO,
            inicio,
            fim,
        )
    except SemProva as falha:
        medidas += _sem_prova(mes, [*VENDAS, "vendas_realizadas", "renovacoes"], falha.motivo)
    else:
        novas = [v for v in vendas if v.tipo == "Venda nova"]
        podem_sair: list[Linha] | SemProva
        if isinstance(canceladas, SemProva):
            podem_sair = canceladas
        else:
            apolices = {c.apolice for c in canceladas}
            podem_sair = [v for v in novas if v.apolice in apolices]
        medidas += _comparar(mes, "vendas_realizadas", list(VENDAS), novas, podem_sair)
        # nenhuma renovação pode ficar fora do indicador
        renovadas = [v for v in vendas if v.tipo == "Renovação"]
        medidas += _comparar(mes, "renovacoes", [], renovadas, [])
    if isinstance(canceladas, SemProva):
        medidas += _sem_prova(mes, [*CANCELAMENTOS, "cancelamentos_qtd"], canceladas.motivo)
    else:
        medidas += _comparar(mes, "cancelamentos_qtd", list(CANCELAMENTOS), canceladas, canceladas)
    return medidas + _sem_prova(mes, SEM_RELATORIO, "indicador_fora_dos_relatorios")


@router.get("/conferencia")
def conferencia(db: DbDep, usuario: GestorDep) -> list[MesConferido]:
    """Meses ativos contra os relatórios guardados. Calculado na hora, sem gravar."""
    meses = db.execute(
        text(
            """SELECT m.*, EXISTS (
                        SELECT 1 FROM producao_youse_mensal p
                         WHERE p.tenant_id = m.tenant_id AND p.competencia = m.competencia
                           AND p.situacao = 'previa' AND p.coletado_em > m.coletado_em
                      ) AS previa_nao_confere, v.sha256 IS NOT NULL AS vendas_guardado,
                      v.conteudo AS vendas_conteudo,
                      c.sha256 IS NOT NULL AS cancelamentos_guardado,
                      c.conteudo AS cancelamentos_conteudo
                 FROM producao_youse_mensal m
                 LEFT JOIN producao_youse_relatorios v ON (v.tenant_id, v.coleta_id, v.sha256)
                        = (m.tenant_id, m.coleta_id, m.vendas_sha256)
                 LEFT JOIN producao_youse_relatorios c ON (c.tenant_id, c.coleta_id, c.sha256)
                        = (m.tenant_id, m.coleta_id, m.cancelamentos_sha256)
                WHERE m.tenant_id = :t AND m.situacao = 'ativo'
                ORDER BY m.competencia"""
        ),
        {"t": usuario.tenant_id},
    ).mappings()
    saida = []
    for m in meses:
        conferido = MesConferido.model_validate({**m, "medidas": conferir_mes(dict(m))})
        conferido._coleta_id = m["coleta_id"]
        saida.append(conferido)
    arquivos = db.execute(
        text(
            "SELECT competencia, vendas_parcela, vendas_total, vendas_liquido, vendas_qtd,"
            " renovacoes, cancelamento_total, cancelamentos_qtd"
            " FROM producao_youse_arquivo WHERE tenant_id = :t"
        ),
        {"t": usuario.tenant_id},
    )
    medidas_arquivo: dict[MedidaYouse, str] = {
        "vendas_novas": "vendas_parcela",
        "premio_emitido": "vendas_total",
        "premio_liquido": "vendas_liquido",
        "vendas_realizadas": "vendas_qtd",
        "renovacoes": "renovacoes",
        "cancelamento_valor": "cancelamento_total",
        "cancelamentos_qtd": "cancelamentos_qtd",
    }
    for arquivo in arquivos.mappings():
        saida.append(
            MesConferido(
                competencia=arquivo["competencia"],
                periodo_fim=_fim_do_mes(arquivo["competencia"]),
                fechado=True,
                coletado_em=None,
                medidas=[
                    MedidaConferida(
                        medida=medida,
                        situacao="sem_prova",
                        motivo="sem_segunda_fonte",
                        publicado=arquivo[coluna],
                    )
                    for medida, coluna in medidas_arquivo.items()
                ],
            )
        )
    return sorted(saida, key=lambda m: m.competencia)
