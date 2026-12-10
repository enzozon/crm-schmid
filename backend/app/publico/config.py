"""Configuração do portal público (spec 017e). Separada do Settings do CRM de propósito."""

from functools import lru_cache

from pydantic_settings import BaseSettings

# a primeira é a canônica (links enviados às corretoras); www e hero redirecionam (301) para ela,
# mas continuam aceitas na transição (abas abertas, cache do navegador)
ORIGENS_PRODUCAO = (
    "https://tschmid.com.br",
    "https://www.tschmid.com.br",
    "https://hero.tschmid.com.br",
)
# chave de teste oficial da Cloudflare: sempre valida (só fora de produção)
TURNSTILE_TESTE = "1x0000000000000000000000000000000AA"


class PublicoSettings(BaseSettings):
    app_env: str = "development"
    # papel crm_publico: só EXECUTE nas publico_* (spec 017a)
    publico_database_url: str | None = None
    # origem exata do portal (CORS sem credenciais), só em dev/teste; em produção é sempre
    # ORIGENS_PRODUCAO (a variável é ignorada: não abre CORS nem o hostname do Turnstile)
    portal_origin: str | None = None
    turnstile_secret_key: str | None = None

    @property
    def producao(self) -> bool:
        return self.app_env == "production"

    @property
    def origens(self) -> tuple[str, ...]:
        if self.producao:
            return ORIGENS_PRODUCAO
        return (self.portal_origin,) if self.portal_origin else ()

    @property
    def origem(self) -> str | None:
        """Origem canônica do portal (links); para aceitar requisições, use `origens`."""
        return next(iter(self.origens), None)

    @property
    def segredo_turnstile(self) -> str | None:
        return self.turnstile_secret_key or (None if self.producao else TURNSTILE_TESTE)


@lru_cache
def get_publico_settings() -> PublicoSettings:
    return PublicoSettings()
