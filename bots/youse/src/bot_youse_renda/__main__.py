"""CLI do bot (design, seção 7.4). Sempre imprime uma linha JSON e sai com o código da rodada.

python -m bot_youse_renda coletar [--meses AAAA-MM,... | --desde AAAA-MM] [--saida ARQ.json]
python -m bot_youse_renda sessao      # canário: só confere a sessão
python -m bot_youse_renda calibrar --meses AAAA-MM,...
python -m bot_youse_renda empacotar LOTE.json   # monta o pacote de uma coleta já guardada
"""

import argparse
import sys
from datetime import date
from pathlib import Path

from pydantic import ValidationError

from bot_youse_renda.config import Config
from bot_youse_renda.contrato_crm import LoteYouse
from bot_youse_renda.navegador import abrir
from bot_youse_renda.rodada import (
    ERRO,
    OK,
    PRECISA_LOGIN,
    JaRodando,
    Resultado,
    calibrar,
    comparar_calibracao,
    gravar_pacote,
    meses_da_rodada,
    meses_explicitos,
    rodar,
    ultimo_dia,
)
from bot_youse_renda.sessao import PrecisaLogin, garantir_sessao, saneado


def _argumentos(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="bot_youse_renda")
    sub = p.add_subparsers(dest="comando", required=True)
    coletar = sub.add_parser("coletar", help="coleta, confere e grava o lote")
    grupo = coletar.add_mutually_exclusive_group()
    grupo.add_argument("--meses", help="lista AAAA-MM separada por vírgula")
    grupo.add_argument("--desde", help="AAAA-MM: todos os meses até o corrente (carga histórica)")
    coletar.add_argument("--saida", type=Path)
    sub.add_parser("sessao", help="canário: confere a sessão sem filtrar nem baixar")
    cal = sub.add_parser("calibrar", help="cards x agregados dos CSVs, só números")
    cal.add_argument("--meses", required=True)
    emp = sub.add_parser("empacotar", help="pacote do CRM a partir de um lote já guardado")
    emp.add_argument("lote", type=Path)
    return p.parse_args(argv)


def _sessao(config: Config) -> Resultado:
    with abrir(config) as (page, guarda):
        garantir_sessao(page, config, guarda)
    return Resultado(OK, "ok")


def executar(argv: list[str] | None = None) -> Resultado:
    args = _argumentos(argv)
    try:
        config = Config()  # type: ignore[call-arg,unused-ignore]
    except ValidationError as erro:
        campos = sorted({str(e["loc"][0]) for e in erro.errors() if e["loc"]})
        return Resultado(ERRO, "erro", motivo=f"configuracao:{','.join(campos)}")
    try:
        if args.comando == "sessao":
            return _sessao(config)
        if args.comando == "calibrar":
            itens = calibrar(config, meses_explicitos(args.meses, ultimo_dia()))
            for item in itens:
                for linha in comparar_calibracao(item):
                    print(linha, file=sys.stderr)
            return Resultado(OK, "ok", extras={"calibracao": itens})
        if args.comando == "empacotar":
            lote = LoteYouse.model_validate_json(args.lote.read_text("utf-8"))
            pacote = gravar_pacote(config.pasta_dados, lote)
            return Resultado(OK, "ok", lote, args.lote, extras={"pacote": str(pacote)})
        ref = ultimo_dia()
        if args.meses:
            meses = meses_explicitos(args.meses, ref)
        elif args.desde:
            meses = meses_da_rodada(ref, date.fromisoformat(f"{args.desde}-01"))
        else:
            meses = meses_da_rodada(ref)
        return rodar(config, meses, args.saida)
    except PrecisaLogin as erro:
        return Resultado(PRECISA_LOGIN, "precisa_login", motivo=erro.motivo)
    except JaRodando:
        return Resultado(ERRO, "erro", motivo="ja_rodando")
    except Exception as erro:  # noqa: BLE001 - última barreira: nunca sai sem a linha JSON
        return Resultado(ERRO, "erro", motivo=saneado(erro, config.segredos))


def main(argv: list[str] | None = None) -> int:
    resultado = executar(argv)
    print(resultado.linha())
    return resultado.codigo


if __name__ == "__main__":
    sys.exit(main())
