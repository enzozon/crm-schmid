"""Mostra na tela os números do último pacote, e grava a planilha por apólice.

São os únicos lugares em que a produção sai para uma pessoa ler. Nada aqui abre o navegador.
"""

import csv
import io
from collections.abc import Iterable
from decimal import Decimal
from pathlib import Path

from bot_ezze_producao.contrato_crm import LoteEzze, MesEzze, somar_corretoras
from bot_ezze_producao.pacote import ErroPacote, ler_pacote
from bot_ezze_producao.propostas import ler_caderno
from bot_ezze_producao.sessao import gravar

PLANILHA = "ezze-apolices.csv"


def reais(valor: Decimal) -> str:
    """`1234.5` vira `1.234,50`."""
    return f"{valor:,.2f}".translate(str.maketrans(",.", ".,"))


def ultimo_lote(pasta: Path) -> tuple[str, LoteEzze]:
    """O pacote mais novo, conferido como o CRM confere; o nome dele tem a data e a hora."""
    pacotes = sorted((pasta / "pacotes").glob("ezze-*.zip"))
    if not pacotes:
        raise ErroPacote("nenhum_pacote")
    return pacotes[-1].name, ler_pacote(pacotes[-1].read_bytes()).lote


def _linha(nome: str, valor: Decimal, quantidade: int, marca: str = "") -> str:
    return f"{nome:<12}{reais(valor):>16}{quantidade:>10}  {marca}".rstrip()


def _marca(mes: MesEzze) -> str:
    if mes.conferencia != "ok":
        return "NÃO CONFERE"
    return "sem produção: confira no site" if "sem_producao" in mes.avisos else ""


def _por_corretora(meses: Iterable[MesEzze], periodo: str) -> list[str]:
    meses = list(meses)
    partes = [(c.nome, c.valor, c.quantidade) for c in somar_corretoras(meses)]
    sem = [mes.sem_corretora for mes in meses if mes.sem_corretora is not None]
    if sem:
        soma = sum((s.valor for s in sem), Decimal(0))
        partes.append(("(sem corretora clara)", soma, sum(s.quantidade for s in sem)))
    total = sum((valor for _, valor, _ in partes), Decimal(0))
    linhas = [
        f"{reais(valor):>16}{quantidade:>10}"
        f"{reais(100 * valor / total) if total else '0,00':>8}%  {nome}"
        for nome, valor, quantidade in [*partes, ("TOTAL", total, sum(q for _, _, q in partes))]
    ]
    titulo = f"{'Valor (R$)':>16}{'Apólices':>10}{'Parte':>9}  Corretora"
    return ["", f"Por corretora, {periodo}", titulo, *linhas]


def tabela(nome: str, lote: LoteEzze, mes: str | None = None) -> str:
    """Os meses do lote ou, com `mes` (AAAA-MM), os dias dele; depois, as corretoras."""
    if mes is None:
        mostrados = lote.meses
        partes = [(f"{m.competencia:%m/%Y}", m.valor, m.quantidade, _marca(m)) for m in mostrados]
        corretoras = [
            linha
            for ano in lote.anos
            for linha in _por_corretora(
                [m for m in lote.meses if m.competencia.year == ano.ano],
                f"{ano.ano} ({len(ano.meses)} de 12 meses neste pacote)",
            )
        ]
    else:
        mostrados = [m for m in lote.meses if f"{m.competencia:%Y-%m}" == mes]
        if not mostrados:
            raise ErroPacote("mes_fora_do_pacote")
        partes = [(f"{d.data:%d/%m/%Y}", d.valor, d.quantidade, "") for d in mostrados[0].dias]
        corretoras = _por_corretora(mostrados, f"{mostrados[0].competencia:%m/%Y}")
    ressalvas = [f"{m.competencia:%m/%Y} {_marca(m)}" for m in mostrados if _marca(m)]
    total = sum((valor for _, valor, *_ in partes), Decimal(0))
    quantidade = sum(q for _, _, q, _ in partes)
    return "\n".join(
        [
            f"Pacote {nome}",
            "Só apólices Emitidas, pela Data Emissão, em prêmio líquido.",
            "Produção real: não cole em conversas.",
            *(f"ATENÇÃO: {ressalva}" for ressalva in ressalvas),
            "",
            f"{'Dia' if mes else 'Mês':<12}{'Valor (R$)':>16}{'Apólices':>10}",
            *(_linha(*parte) for parte in partes),
            _linha("TOTAL", total, quantidade, "NÃO USE: veja ATENÇÃO" if ressalvas else ""),
            *corretoras,
        ]
    )


def _texto(valor: str | None) -> str:
    """Número comprido fica inteiro no Excel, e nome nenhum vira fórmula."""
    limpo = (valor or "").replace('"', "'")
    if limpo.isdigit():
        return f'="{limpo}"'
    return f"'{limpo}" if limpo[:1] in ("=", "+", "-", "@") else limpo


def gravar_planilha(pasta: Path) -> dict[str, object]:
    """Uma linha por apólice já lida, emitida ou cancelada. O arquivo não sai do computador."""
    registros = [r for r in ler_caderno(pasta).registros.values() if not r.proposta.endosso]
    if not registros:
        raise ErroPacote("nenhuma_proposta")
    texto = io.StringIO()
    escritor = csv.writer(texto, delimiter=";", lineterminator="\r\n")
    escritor.writerow(
        ["apolice", "proposta", "corretora_codigo", "corretora", "emissao", "situacao"]
        + ["premio_liquido"]
    )
    for r in sorted(registros, key=lambda r: (r.emissao, r.proposta.numero)):
        p = r.proposta
        escritor.writerow(
            [_texto(p.apolice), p.numero, _texto(p.codigo), _texto(p.nome)]
            + [f"{r.emissao:%d/%m/%Y}", r.situacao, f"{p.valor:.2f}".replace(".", ",")]
        )
    destino = pasta / "planilhas" / PLANILHA
    gravar(destino, texto.getvalue().encode("utf-8-sig"))
    return {
        "planilha": destino.name,
        "linhas": len(registros),
        "sem_apolice": sum(r.proposta.apolice is None for r in registros),
        "sem_corretora": sum(r.proposta.codigo is None for r in registros),
    }
