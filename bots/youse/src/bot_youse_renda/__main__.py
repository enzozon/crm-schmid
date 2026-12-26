"""CLI do bot: python -m bot_youse_renda empacotar LOTE.json

Monta o pacote do CRM a partir de uma coleta já guardada em YOUSE_PASTA_DADOS. Imprime uma linha
JSON. A coleta no portal é do CRM: `python -m app.producao.youse_coletor`.
"""

import argparse
import json
import sys
from pathlib import Path

from bot_youse_renda.config import Config
from bot_youse_renda.contrato_crm import FUSO, LoteYouse
from bot_youse_renda.pacote import ErroPacote
from bot_youse_renda.rodada import gravar_pacote


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="bot_youse_renda")
    sub = p.add_subparsers(dest="comando", required=True)
    emp = sub.add_parser("empacotar", help="pacote do CRM a partir de um lote já guardado")
    emp.add_argument("lote", type=Path)
    args = p.parse_args(argv)
    try:
        pasta = Config().pasta_dados  # type: ignore[call-arg,unused-ignore]
        lote = LoteYouse.model_validate_json(args.lote.read_text("utf-8"))
        carimbo = f"{lote.coletado_em.astimezone(FUSO):%Y%m%d-%H%M%S}"
        pacote = gravar_pacote(pasta / "pacotes", lote, pasta / "downloads" / carimbo)
    except (OSError, ValueError) as erro:
        # o texto dos outros erros pode citar o conteúdo do lote
        motivo = str(erro) if isinstance(erro, ErroPacote) else type(erro).__name__
        print(json.dumps({"situacao": "erro", "motivo": motivo}))
        return 1
    print(json.dumps({"situacao": "ok", "meses": len(lote.meses), "pacote": str(pacote)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
