"""uv run python -m app.cli criar-gestor --email ... --nome ...  (senha pedida via getpass).
uv run python -m app.cli anonimizar-corretores  (retenção LGPD da carteira, spec 006).
uv run python -m app.cli anonimizar-producao  (segurado do prêmio aceito, 5 anos; spec 007).
uv run python -m app.cli limpar-previas-producao  (prévias expiradas, todos os tenants; spec 007).

Atômico e único: auth_criar_primeiro_gestor usa pg_advisory_xact_lock e recusa se já existir
qualquer gestor; cria o inquilino Schmid se faltar. Só o operador roda: conecta como crm_owner
(MIGRATION_DATABASE_URL); crm_app não tem EXECUTE na função.
"""

import argparse
import getpass
import re
import sys

from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.auth.seguranca import EMAIL_PADRAO, canonizar_email, gerar_hash_senha
from app.db import sqlalchemy_url
from app.settings import get_settings


def criar_gestor(email: str, nome: str) -> int:
    url = get_settings().migration_database_url
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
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
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        with Session(engine) as session, session.begin():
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
    finally:
        engine.dispose()
    print("Gestor criado.")
    return 0


def rotina_do_dono(funcao: str, rotulo: str) -> int:
    """Roda uma rotina sem argumentos como crm_owner; imprime só a contagem."""
    url = get_settings().migration_database_url
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        with Session(engine) as session, session.begin():
            total = session.execute(text(f"SELECT {funcao}()")).scalar_one()
    finally:
        engine.dispose()
    print(f"{rotulo}: {total}")
    return 0


ROTINAS = {
    "anonimizar-corretores": (
        "corretores_anonimizar_vencidos",
        "Corretores anonimizados",
        "anonimiza corretores com retenção vencida (LGPD)",
    ),
    "anonimizar-producao": (
        "producao_anonimizar_vencidos",
        "Parcelas anonimizadas",
        "anula o segurado de parcelas com retenção vencida (LGPD)",
    ),
    "limpar-previas-producao": (
        "producao_limpar_previas",
        "Prévias limpas",
        "descarta prévias de produção expiradas e apaga suas linhas",
    ),
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    comandos = parser.add_subparsers(dest="comando", required=True)
    gestor = comandos.add_parser("criar-gestor", help="cria o primeiro gestor (uma única vez)")
    gestor.add_argument("--email", required=True)
    gestor.add_argument("--nome", required=True)
    for nome, (_, _, ajuda) in ROTINAS.items():
        comandos.add_parser(nome, help=ajuda)
    args = parser.parse_args(argv)
    if args.comando in ROTINAS:
        funcao, rotulo, _ = ROTINAS[args.comando]
        return rotina_do_dono(funcao, rotulo)
    return criar_gestor(args.email, args.nome)


if __name__ == "__main__":
    sys.exit(main())
