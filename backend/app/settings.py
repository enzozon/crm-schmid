from functools import lru_cache

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    app_env: str = "development"
    database_url: str | None = None
    # Papel crm_auth (spec 009): só as rotas que criam sessão, convite ou mudam usuário.
    auth_database_url: str | None = None
    # Só a CLI (bootstrap do operador, crm_owner); o app nunca usa.
    migration_database_url: str | None = None
    # Chave do HMAC do limite de tentativas (nunca versionada).
    auth_secret: str | None = None
    # Origem exata do frontend: CSRF (Origin) e CORS com credenciais.
    frontend_origin: str | None = None
    # IP do proxy reverso confiável; só com ele o X-Forwarded-For é lido.
    trusted_proxy: str | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()
