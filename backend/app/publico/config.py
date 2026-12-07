"""Configuração do portal público (spec 017e). Separada do Settings do CRM de propósito."""

from functools import lru_cache

from pydantic_settings import BaseSettings

ORIGEM_PRODUCAO = "https://hero.tschmid.com.br"
# chave de teste oficial da Cloudflare: sempre valida (só fora de produção)
TURNSTILE_TESTE = "1x0000000000000000000000000000000AA"


class PublicoSettings(BaseSettings):
    app_env: str = "development"
    # papel crm_publico: só EXECUTE nas publico_* (spec 017a)
    publico_database_url: str | None = None
    # origem exata do portal (CORS sem credenciais); em produção, ORIGEM_PRODUCAO
    portal_origin: str | None = None
    turnstile_secret_key: str | None = None

    @property
    def producao(self) -> bool:
        return self.app_env == "production"

    @property
    def origem(self) -> str | None:
        return self.portal_origin or (ORIGEM_PRODUCAO if self.producao else None)

    @property
    def segredo_turnstile(self) -> str | None:
        return self.turnstile_secret_key or (None if self.producao else TURNSTILE_TESTE)


@lru_cache
def get_publico_settings() -> PublicoSettings:
    return PublicoSettings()
