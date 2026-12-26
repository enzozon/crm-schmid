"""Configuração por variável de ambiente (prefixo YOUSE_). Não há usuário nem senha."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Config(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="YOUSE_", extra="ignore", hide_input_in_errors=True
    )

    pasta_dados: Path
