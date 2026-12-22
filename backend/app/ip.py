"""Chave dos limites por IP."""

import ipaddress


def grupo_ip(ip: str) -> str:
    """IPv6 vale pela faixa /64 (o que um cliente recebe e pode trocar à vontade); IPv4 e o que não
    é IP ficam como estão. IPv4 mapeado em IPv6 conta como IPv4."""
    try:
        endereco = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    if endereco.version == 4:
        return ip
    if endereco.ipv4_mapped:
        return str(endereco.ipv4_mapped)
    return str(ipaddress.ip_network((endereco.packed, 64), strict=False))
