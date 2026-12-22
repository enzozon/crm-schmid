"""Regras puras do robô (spec 017i): URL permitida, hash e máscara da prévia.

Sem Playwright nem banco: a API importa daqui sem carregar o navegador.
"""

import hashlib
import json
import os
import re
import shutil
import time
import uuid
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

LOCAIS = frozenset({"127.0.0.1", "localhost", "::1"})
# regra 12: o que o administrativo vê mascarado; o gestor (que confirma o envio) vê inteiro
SENSIVEIS = frozenset(
    {"email", "telefone", "agencia", "conta", "digito", "pix_chave"}
    # MAPFRE (spec 025): dados de acesso da Hevelyn e o corpo do e-mail, que contém o CPF
    | {"acesso_cpf", "acesso_email", "acesso_telefone", "corpo"}
    # Suhai (spec 027): celular da corretora, usuário master (sócio responsável) e o e-mail da
    # assessoria, que é dos valores fixos (só o gestor vê a config)
    | {"celular", "master_cpf", "master_email", "master_celular", "assessoria_email"}
    # Bradesco (spec 028): documento, contato e endereço de cada sócio e o dígito da agência
    | {"agencia_digito", "socio_cpf", "socio_rg", "socio_rg_emissao", "socio_nascimento"}
    | {"socio_telefone", "socio_celular", "socio_email", "socio_cep", "socio_logradouro"}
    | {"socio_numero", "socio_complemento", "socio_bairro"}
    # Zurich (spec 036): contato do solicitante na prévia documental.
    | {"solicitante_telefone"}
    # Youse (spec 038): contatos da corretora e do sócio, e o nome do funcionário da Youse
    | {"administrador_email", "administrador_telefone", "responsavel_email"}
    | {"responsavel_telefone", "relacionamento_nome"}
)
# texto livre com vários dados (o corpo do e-mail): some inteiro, sem sobrar parte do valor
INTEIROS = frozenset({"corpo"})


# Bradesco (spec 028, regra 6): os 6 produtos da proposta de atuação (formControlName do site)
PRODUTOS_BRADESCO = (
    "produtoVida",
    "produtoAuto",
    "produtoPrevidencia",
    "produtoRE",
    "produtoSaude",
    "produtoDental",
)


def fixos_bradesco_validos(fixos: dict[str, Any]) -> bool:
    """Tipos das chaves da config do Bradesco; vazio é aceito (o preparo dá config_incompleta)."""
    textos = ("sucursal_codigo", "sucursal_nome", "sucursal_segmento", "sucursal_uf")
    if any(not isinstance(fixos.get(k, ""), str) for k in (*textos, "sucursal_cidade")):
        return False
    proposta = fixos.get("proposta_por_foco", {})
    duplicados = fixos.get("bancos_duplicados", {})
    hora = fixos.get("sondagem_hora", "10:00")
    maximo = fixos.get("sondagem_max_dia", 30)
    return (
        isinstance(proposta, dict)
        and all(
            isinstance(v, list) and all(p in PRODUTOS_BRADESCO for p in v)
            for v in proposta.values()
        )
        and isinstance(duplicados, dict)
        and all(isinstance(v, str) for v in duplicados.values())
        and isinstance(hora, str)
        and re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", hora) is not None
        and isinstance(maximo, int)
        and not isinstance(maximo, bool)
        and 1 <= maximo <= 500
        and isinstance(fixos.get("sondagem_conclui_sozinha", False), bool)
    )


class UrlRecusada(ValueError):
    pass


def validar_url(url: str, app_env: str) -> str:
    """Fora de produção só a página falsa local (loopback); em produção só https."""
    partes = urlsplit(url)
    if partes.scheme not in {"http", "https"} or not partes.hostname:
        raise UrlRecusada("URL do robô inválida")
    if app_env == "production":
        if partes.scheme != "https":
            raise UrlRecusada("em produção o robô só abre https")
    elif partes.hostname not in LOCAIS:
        raise UrlRecusada(f"fora de produção ({app_env}) o robô só abre a página falsa local")
    return url


def pode_requisitar(url: str, app_env: str) -> bool:
    """Cada requisição da página passa por aqui: fora de produção, nada sai do loopback."""
    partes = urlsplit(url)
    if partes.scheme in {"data", "blob", "about"}:
        return True
    return app_env == "production" or partes.hostname in LOCAIS


# rastreadores de outro host: abortados no guarda sem contar como falha do site
RASTREADORES = (
    "google-analytics.com",
    "googletagmanager.com",
    "doubleclick.net",
    "clarity.ms",
    "bing.com",
    "mixpanel.com",
    "grafana.net",  # coletor do Faro
)
GOOGLE_ANUNCIOS = ("/rmkt", "/pagead")
# telemetria no próprio host do site (Pipefy): bloqueada mesmo sendo do mesmo host
CAMINHOS_RASTREIO = ("/analytics/track_event",)


def _do_dominio(host: str, dominio: str) -> bool:
    return host == dominio or host.endswith("." + dominio)


def rastreador(url: str, host_do_site: str | None) -> bool:
    """Requisição de rastreador conhecido de outro host (do próprio host, só os caminhos de
    telemetria de CAMINHOS_RASTREIO)."""
    partes = urlsplit(url)
    host = (partes.hostname or "").lower()
    if partes.path.rstrip("/").endswith(CAMINHOS_RASTREIO):
        return True
    if not host or host == (host_do_site or "").lower():
        return False
    if any(_do_dominio(host, d) for d in RASTREADORES):
        return True
    if any(rotulo.startswith("faro") for rotulo in host.split(".")):
        return True
    google = host == "google.com" or host.startswith("www.google.")
    return google and partes.path.startswith(GOOGLE_ANUNCIOS)


def canonico(valor: Any) -> bytes:
    return json.dumps(valor, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def previa_sha256(dados_sha256: bytes, previa: list[dict[str, Any]]) -> bytes:
    """Hash imutável do conjunto: dados + documentos + config + aceite (dados_sha256, calculado
    no banco) mais os campos exatamente como seriam enviados."""
    return hashlib.sha256(dados_sha256 + canonico(previa)).digest()


def mascarar(valor: Any) -> Any:
    if not isinstance(valor, str) or not valor:
        return valor
    if "@" in valor:
        usuario, _, dominio = valor.partition("@")
        return f"{usuario[:1]}•••@{dominio}"
    return "•••" + valor[-2:] if len(valor) > 2 else "•••"


def previa_para(papel: str, previa: list[dict[str, Any]] | None) -> list[dict[str, Any]] | None:
    if previa is None or papel == "gestor":
        return previa
    return [
        c | {"valor": "•••" if c.get("campo") in INTEIROS else mascarar(c.get("valor"))}
        if c.get("campo") in SENSIVEIS
        else c
        for c in previa
    ]


# prints da prévia (spec 024): valem o mesmo que a prévia (24 h; expira_em no banco)
VALIDADE_PRINTS_SEGUNDOS = 24 * 3600
VALIDADE_HISTORICO_SEGUNDOS = 30 * 24 * 3600  # robo-historico/ (spec 031)


def raiz_estado() -> Path:
    """$CRM_RAIZ (mesmo padrão de raiz_uploads e do deploy/local/comum.sh)."""
    return Path(os.environ.get("CRM_RAIZ") or Path.home() / ".local/state/crm")


def raiz_prints() -> Path:
    """$CRM_RAIZ/robo-prints: o worker grava, a API lê."""
    return raiz_estado() / "robo-prints"


def pasta_prints(execucao_id: uuid.UUID) -> Path:
    return raiz_prints() / str(execucao_id)


def caminho_print(execucao_id: uuid.UUID, n: int) -> Path:
    """<raiz>/<uuid>/<n>.png; uuid e int já validados: nenhum caminho vem do usuário."""
    return pasta_prints(execucao_id) / f"{int(n)}.png"


def caminhos_prints(execucao_id: uuid.UUID, prints: Sequence[str]) -> list[Path]:
    return [caminho_print(execucao_id, n) for n in range(1, len(prints) + 1)]


def limpar_prints(agora: float | None = None) -> int:
    """Apaga os prints de prévia com mais de 24 h e os do histórico (spec 031) com mais de 30
    dias; devolve quantas pastas saíram."""
    apagadas = 0
    for pasta in pastas_vencidas(agora):
        shutil.rmtree(pasta, ignore_errors=True)
        apagadas += 1
    return apagadas


def pastas_vencidas(agora: float | None = None) -> Iterator[Path]:
    agora = agora if agora is not None else time.time()
    for raiz, padrao, validade in (
        (raiz_prints(), "*", VALIDADE_PRINTS_SEGUNDOS),
        (raiz_estado() / "robo-historico", "*/*", VALIDADE_HISTORICO_SEGUNDOS),
    ):
        for pasta in raiz.glob(padrao) if raiz.is_dir() else []:
            try:  # outro processo pode apagar a pasta entre o glob e o stat
                velha = pasta.is_dir() and pasta.stat().st_mtime < agora - validade
            except FileNotFoundError:
                continue
            if velha:
                yield pasta
