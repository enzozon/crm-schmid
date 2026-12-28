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
    # Chaveiro do segredo TOTP (spec 013): "id:chave_base64url_32_bytes[,id:chave...]" e o id
    # da chave ativa. Vem do cofre do deploy; nunca versionado nem igual ao AUTH_SECRET.
    totp_encryption_keys: str | None = None
    totp_encryption_key_id: str | None = None
    # Origem exata do frontend: CSRF (Origin) e CORS com credenciais.
    frontend_origin: str | None = None
    dominio_email_interno: str = ""
    # IP do proxy reverso confiável; só com ele o X-Forwarded-For é lido.
    trusted_proxy: str | None = None
    # Chave do Google Maps para o navegador (spec 049): pública, restrita por site e API no
    # console do Google. Sem ela, o mapa não abre.
    google_maps_browser_key: str | None = None
    # CSV do CNEFE (IBGE) no computador do CRM (spec 049). Com ele, a conferência semanal da
    # Receita recalcula as posições do mapa; sem a variável, não recalcula.
    cnefe_arquivo: str | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()
