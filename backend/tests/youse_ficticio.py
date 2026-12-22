"""Pacotes fictícios da Youse, montados com o próprio bot (spec 047)."""

import tempfile
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

from bot_youse_renda.contrato_crm import LoteYouse, MesYouse
from bot_youse_renda.csvs import CABECALHO_CANCELAMENTOS, CABECALHO_VENDAS
from bot_youse_renda.pacote import empacotar, nomes_do_mes

AGORA = datetime.now(UTC).replace(microsecond=0)
OUT, NOV = date(2026, 10, 1), date(2026, 11, 1)


def _csv(cabecalho: tuple[str, ...], *linhas: tuple[str, ...]) -> bytes:
    return "".join(
        ",".join(f'"{c}"' for c in linha) + "\n" for linha in (cabecalho, *linhas)
    ).encode()


def _br(valor: Decimal) -> str:
    return f"{valor:.2f}".replace(".", ",")


def mes(competencia: date, total: int = 1000, *, confere: bool = True) -> tuple[MesYouse, bytes]:
    """Uma venda nova de `total` reais (10% de imposto, 10 parcelas) e nenhum cancelamento."""
    emitido, liquido = Decimal(total), Decimal(total) * 9 / 10
    fim = (competencia + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    dia = f"{competencia:%d/%m/%Y}"
    vendas = _csv(
        CABECALHO_VENDAS,
        ("auto", "9000000000001", "Venda nova", "12", "10 vezes", dia, dia)
        + (_br(emitido / 10), _br(emitido), _br(emitido - liquido), _br(liquido), "0,00"),
    )
    return (
        MesYouse(
            competencia=competencia,
            periodo_fim=fim,
            fechado=True,
            vendas_novas=emitido / 10,
            premio_emitido=emitido,
            premio_liquido=liquido,
            apolices_ativas=competencia.month,
            vendas_realizadas=1,
            cotacoes_realizadas=20,
            renovacoes=0 if confere else 9,
            cancelamento_valor=Decimal(0),
            cancelamentos_qtd=0,
            conferencia="ok" if confere else "nao_confere",
            regras_falhas=[] if confere else ["renovacoes_x_csv"],
            avisos=[],
            csv_vendas_sha256=sha256(vendas).hexdigest(),
            csv_cancelamentos_sha256=sha256(_csv(CABECALHO_CANCELAMENTOS)).hexdigest(),
        ),
        vendas,
    )


def pacote(
    *meses: tuple[MesYouse, bytes], idade: int = 60, assessoria: str = "ASSESSORIA FICTICIA"
) -> bytes:
    """ZIP coletado há `idade` minutos."""
    with tempfile.TemporaryDirectory() as tmp:
        for m, vendas in meses:
            nome_vendas, nome_canc = nomes_do_mes(m)
            (Path(tmp) / nome_vendas).write_bytes(vendas)
            (Path(tmp) / nome_canc).write_bytes(_csv(CABECALHO_CANCELAMENTOS))
        lote = LoteYouse(
            coletado_em=AGORA - timedelta(minutes=idade),
            assessoria=assessoria,
            meses=[m for m, _ in meses],
        )
        return empacotar(lote, Path(tmp))
