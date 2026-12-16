from sqlalchemy.exc import DBAPIError

RECUSAS_ROBO = {
    "robo_indisponivel",
    "status_invalido",
    "sem_aceite",
    "ja_na_fila",
    "robo_pausado",
    "robo_parado",
}


def recusa_robo(erro: DBAPIError) -> str | None:
    codigo = getattr(getattr(erro.orig, "diag", None), "message_primary", None)
    if getattr(erro.orig, "sqlstate", None) == "P0001" and codigo in RECUSAS_ROBO:
        return str(codigo)
    return None
