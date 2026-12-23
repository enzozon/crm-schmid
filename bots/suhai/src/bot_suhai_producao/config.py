"""Configuração por variáveis de ambiente (prefixo SUHAI_PRODUCAO_) e arquivo de segredos.

A senha é `SecretStr` e o usuário fica fora do repr: nenhum dos dois aparece em
repr, str, log nem em erro de validação.
"""

import os
from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PREFIXO = "SUHAI_PRODUCAO_"


def _pasta_local(nome: str) -> Path:
    return Path.home() / ".local" / "share" / "bot-suhai" / nome


def _expandir(caminho: str | Path) -> Path:
    """`~` vira a pasta pessoal; num arquivo de segredos não há shell que faça isso."""
    return Path(os.path.expanduser(caminho))


class Config(BaseSettings):
    model_config = SettingsConfigDict(env_prefix=PREFIXO, extra="ignore", hide_input_in_errors=True)

    usuario: str = Field(repr=False, min_length=1)
    senha: SecretStr = Field(min_length=1)  # espaços contam: a senha é literal
    url_base: str = "https://suhaiseguradoracotacao.com.br"
    pasta_dados: Path = Field(default_factory=lambda: _pasta_local("dados"))
    perfil: Path = Field(default_factory=lambda: _pasta_local("perfil"))
    navegador: Path | None = None  # executável do Chrome/Chromium; nulo = o do Playwright
    headless: bool = True
    timeout_ms: int = 60_000

    @field_validator("pasta_dados", "perfil", "navegador")
    @classmethod
    def _sem_til(cls, caminho: Path | None) -> Path | None:
        return None if caminho is None else _expandir(caminho)

    @property
    def segredos(self) -> tuple[str, ...]:
        """Textos que nunca podem sair em mensagem."""
        return (self.senha.get_secret_value(), self.usuario)


def ler_segredos(caminho: Path) -> dict[str, str]:
    """Lê linhas CHAVE=valor com o valor literal: `#`, `$`, aspas e espaços são da senha.

    Arquivo ausente devolve vazio.
    """
    try:
        # utf-8-sig tira o BOM do Bloco de Notas; o modo texto transforma CRLF em LF
        texto: str | None = caminho.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return {}
    except UnicodeDecodeError:
        texto = None
    if texto is None:
        # fora do except: o erro original guarda os bytes do arquivo, com a senha
        raise ValueError("o arquivo de segredos precisa estar salvo em UTF-8")

    segredos: dict[str, str] = {}
    for linha in texto.split("\n"):
        if not linha.strip() or linha.startswith("#"):
            continue
        chave, separador, valor = linha.partition("=")
        if separador:
            segredos[chave.strip()] = valor
    return segredos


def carregar(arquivo: Path | None = None) -> Config:
    """Monta a `Config`; variável de ambiente vence o que está no arquivo."""
    if arquivo is None:
        padrao = Path.home() / ".config" / "secrets" / "suhai-producao.env"
        arquivo = _expandir(os.environ.get(f"{PREFIXO}SEGREDOS") or padrao)

    no_ambiente = {nome.upper() for nome in os.environ}
    do_arquivo = {
        chave.upper().removeprefix(PREFIXO).lower(): valor
        for chave, valor in ler_segredos(arquivo).items()
        if chave.upper().startswith(PREFIXO) and chave.upper() not in no_ambiente
    }
    return Config(**do_arquivo)  # type: ignore[arg-type]
