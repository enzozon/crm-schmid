import argparse
import json
import sqlite3
from dataclasses import asdict
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError

from metlife_bot.cli_documental import (
    ACOES_DOCUMENTAIS,
    adicionar_argumentos,
    executar_documental,
)
from metlife_bot.cli_envio import ACOES_ENVIO, executar_envio
from metlife_bot.diagnostico import diagnosticar
from metlife_bot.diario import Diario
from metlife_bot.geracao import URL_REAL, PortalGeracao
from metlife_bot.modelos import CadastroPendente, SnapshotMetlife
from metlife_bot.operacoes import gerar
from metlife_bot.portal import PortalMetlife
from metlife_bot.previa import preparar


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Cadastro PJ MetLife")
    parser.add_argument(
        "acao",
        choices=["diagnosticar", "validar", "preparar", "gerar", *ACOES_DOCUMENTAIS, *ACOES_ENVIO],
    )
    parser.add_argument("snapshot", type=Path, nargs="?")
    parser.add_argument("--url-local")
    parser.add_argument("--hash-aprovado")
    parser.add_argument("--confirmar-geracao", action="store_true")
    parser.add_argument("--envio-real-ativo", action="store_true")
    parser.add_argument("--diario", type=Path)
    parser.add_argument("--pasta-pdf", type=Path)
    parser.add_argument("--confirmar-envio-documentos", action="store_true")
    parser.add_argument("--consulta-real-ativa", action="store_true")
    parser.add_argument("--saida-acompanhamento", type=Path)
    adicionar_argumentos(parser)
    args = parser.parse_args(argv)
    try:
        if args.acao == "diagnosticar":
            report = diagnosticar()
            print(json.dumps(report))
            return 0 if report["runtime_pronto"] else 2
        if args.snapshot is None:
            raise ValueError("snapshot_obrigatorio")
        snapshot = SnapshotMetlife.model_validate_json(args.snapshot.read_text(encoding="utf-8"))
        if args.acao in ACOES_ENVIO:
            saida, codigo = executar_envio(args, snapshot)
            print(json.dumps(saida))
            return codigo
        if args.acao in ACOES_DOCUMENTAIS:
            saida, codigo = executar_documental(args, snapshot)
            print(json.dumps(saida))
            return codigo
        if args.acao == "gerar":
            if not (
                args.confirmar_geracao
                and args.hash_aprovado
                and args.diario
                and args.pasta_pdf
                and (args.url_local or args.envio_real_ativo)
            ):
                raise ValueError("configuracao_incompleta")
            if args.url_local and args.envio_real_ativo:
                raise ValueError("modo_ambiguo")
            resultado = gerar(
                snapshot,
                args.hash_aprovado,
                Diario(args.diario),
                PortalGeracao(args.url_local or URL_REAL, envio_real_ativo=args.envio_real_ativo),
                args.pasta_pdf,
            )
            print(json.dumps(asdict(resultado)))
            return 0 if resultado.pdf_disponivel else 2
        if args.acao == "preparar":
            if not args.url_local:
                raise ValueError("url_local_obrigatoria")
            previa = PortalMetlife(args.url_local).preencher(snapshot)
        else:
            previa = preparar(snapshot)
        print(
            json.dumps(
                {
                    "situacao": "validado" if args.acao == "validar" else "previa_pronta",
                    **previa.operacional(),
                }
            )
        )
        return 0
    except CadastroPendente as exc:
        # Nomes provenientes da configuração também podem conter texto pessoal.
        print(json.dumps({"situacao": "pendente", "quantidade": len(exc.pendencias)}))
        return 2
    except (ValueError, OSError, sqlite3.Error, PlaywrightError):
        # Não imprimir ValidationError/Playwright: podem conter valores preenchidos.
        print(json.dumps({"situacao": "erro", "codigo": "entrada_ou_portal_invalido"}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
