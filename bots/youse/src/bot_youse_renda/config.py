"""Configuração por variáveis de ambiente (prefixo YOUSE_).

A senha é `SecretStr`: não aparece em repr, str, log nem em erro de validação.
"""

from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Config(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="YOUSE_", extra="ignore", hide_input_in_errors=True
    )

    usuario: str
    senha: SecretStr
    url_base: str = "https://parcerias.youse.com.br"
    pasta_dados: Path
    perfil: Path
    navegador: Path | None = None  # executável do Chrome/Chromium; nulo = o do Playwright
    headless: bool = True
    timeout_ms: int = 60_000

    @property
    def segredos(self) -> tuple[str, ...]:
        """Textos que nunca podem sair em mensagem (usado por `sessao.saneado`)."""
        return (self.senha.get_secret_value(), self.usuario)
