"""Destinos HTTPS publicados para os serviços Bradesco."""

from collections.abc import Mapping
from urllib.parse import urlsplit

_AUTO = {
    "dsv": "sauto.dsv.bradescoseguros.com.br",
    "hml": "sauto.hml.bradescoseguros.com.br",
}
HOSTS: Mapping[str, Mapping[str, str]] = {
    "auto": _AUTO,
    "auth": _AUTO,
    "re": {
        "dsv": "parceiros.tu.digiseg.com.br",
        "hml": "parceiros.th.digiseg.com.br",
    },
}


def destino_permitido(url: str, servico: str, ambiente: str | None = None) -> bool:
    hosts = HOSTS.get(servico, {})
    permitidos = hosts.values() if ambiente is None else (hosts.get(ambiente),)
    partes = urlsplit(url)
    host = partes.hostname
    return (
        partes.scheme == "https"
        and host is not None
        and host in permitidos
        and partes.port in (None, 443)
        and partes.username is None
        and partes.password is None
    )
