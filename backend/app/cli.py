"""uv run python -m app.cli criar-gestor --email ... --nome ...  (senha pedida via getpass).

Atômico e único: auth_criar_primeiro_gestor usa pg_advisory_xact_lock e recusa se já existir
qualquer gestor; cria o inquilino Schmid se faltar.
"""

import argparse
import getpass
import re
import sys

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.auth.seguranca import EMAIL_PADRAO, canonizar_email, gerar_hash_senha
from app.db import get_engine


def criar_gestor(email: str, nome: str) -> int:
    email = canonizar_email(email)
    if not re.match(EMAIL_PADRAO, email) or not nome.strip():
        print("E-mail ou nome inválido.", file=sys.stderr)
        return 2
    senha = getpass.getpass("Senha (12 a 256 caracteres): ")
    if not 12 <= len(senha) <= 256:
        print("A senha precisa ter entre 12 e 256 caracteres.", file=sys.stderr)
        return 2
    if getpass.getpass("Confirme a senha: ") != senha:
        print("As senhas não conferem.", file=sys.stderr)
        return 2
    try:
        with Session(get_engine()) as session, session.begin():
            session.execute(
                text("SELECT auth_criar_primeiro_gestor(:e, :n, :h)"),
                {"e": email, "n": nome.strip(), "h": gerar_hash_senha(senha)},
            )
    except DBAPIError as erro:
        if getattr(erro.orig, "sqlstate", None) == "CR409":
            print(
                "Recusado: já existe um gestor (ou o e-mail já está cadastrado).", file=sys.stderr
            )
            return 1
        raise
    print("Gestor criado.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    comandos = parser.add_subparsers(dest="comando", required=True)
    gestor = comandos.add_parser("criar-gestor", help="cria o primeiro gestor (uma única vez)")
    gestor.add_argument("--email", required=True)
    gestor.add_argument("--nome", required=True)
    args = parser.parse_args(argv)
    return criar_gestor(args.email, args.nome)


if __name__ == "__main__":
    sys.exit(main())
