import logging


def configurar_logs() -> None:
    logging.basicConfig(level=logging.WARNING)
    log = logging.getLogger("app.robos")
    log.setLevel(logging.INFO)
    # Com python -m o módulo do worker usa o nome __main__.
    logging.getLogger("__main__").setLevel(logging.INFO)
