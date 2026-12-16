"""Comandos locais sem acesso a dados reais ou navegação de produção."""
import argparse
import json

from sqlalchemy import create_engine

from .journal import Journal


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="comando", required=True)
    schema = sub.add_parser("criar-journal", help="Somente SQLite de desenvolvimento")
    schema.add_argument("--arquivo", required=True)
    sub.add_parser("versao")
    args = parser.parse_args()
    if args.comando == "criar-journal":
        engine = create_engine("sqlite:///" + args.arquivo)
        try:
            Journal(engine).criar_schema()
        finally:
            engine.dispose()
        print(json.dumps({"situacao": "journal_criado"}))
    else:
        print("bot-zurich 0.1.0")


if __name__ == "__main__":
    main()

