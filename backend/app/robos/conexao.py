"""Ponto único que escolhe a conexão dos robôs na subida (spec 057, 4.1).

CRM_ROBO_PAPEL ausente ou crm_owner: MIGRATION_DATABASE_URL, como sempre. crm_robo:
ROBO_DATABASE_URL, conferida antes de o serviço subir. Não existe volta automática ao dono.
"""

import os
import sys

from sqlalchemy import Engine, create_engine

from app.db import conferir_conexao, make_robo_engine, sqlalchemy_url


def _engine_crm_robo() -> Engine:
    # o Settings lê o ambiente sem diferenciar maiúsculas; vazia também conta como presente
    if any(nome.upper() == "MIGRATION_DATABASE_URL" for nome in os.environ):
        raise RuntimeError("CRM_ROBO_PAPEL=crm_robo: retire MIGRATION_DATABASE_URL do processo")
    url = os.environ.get("ROBO_DATABASE_URL")
    if not url:
        raise RuntimeError("CRM_ROBO_PAPEL=crm_robo: ROBO_DATABASE_URL não definida")
    conferir_conexao("ROBO_DATABASE_URL", make_robo_engine, url)
    return make_robo_engine(url)


def abrir_engine(url_do_dono: str | None) -> Engine | None:
    """None: caminho do dono sem URL; cada serviço dá a mensagem de sempre. Configuração recusada
    encerra o processo com código 2: nenhum laço de robô a trata como falha passageira."""
    papel = os.environ.get("CRM_ROBO_PAPEL", "crm_owner")
    if papel == "crm_owner":
        if not url_do_dono:
            return None
        return create_engine(sqlalchemy_url(url_do_dono), hide_parameters=True)
    try:
        if papel != "crm_robo":
            raise RuntimeError("CRM_ROBO_PAPEL inválido: use crm_owner ou crm_robo")
        return _engine_crm_robo()
    except RuntimeError as erro:
        print(erro, file=sys.stderr)
    raise SystemExit(2)
