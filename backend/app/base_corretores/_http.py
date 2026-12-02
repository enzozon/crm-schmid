import logging


def silenciar_logs_http() -> None:
    """httpx/httpcore logam a URL em INFO e ela carrega CPF/CNPJ: chamar nos CLIs que consultam."""
    for nome in ("httpx", "httpcore"):
        logging.getLogger(nome).setLevel(logging.WARNING)
