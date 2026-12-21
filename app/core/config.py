from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://usuario:senha@localhost:5432/abrigo"
    cors_origins: list[str] = ["http://localhost:4200"]

    # Login do CAAF. Sem default: a app deve falhar ao subir, não subir sem
    # saber em quem confiar.
    url_caaf: str  # origem do CAAF, como aparece no navegador
    caaf_jwks_url: str  # chave pública dos tokens, lida pelo backend

    @field_validator("cors_origins")
    @classmethod
    def _rejeitar_wildcard(cls, origins: list[str]) -> list[str]:
        # A API usa allow_credentials=True (auth por Bearer token), então um
        # "*" aqui seria um wildcard efetivamente sem limite de origem para
        # requisições autenticadas — navegadores já bloqueiam
        # "*"+credentials, mas não custa recusar na config em vez de
        # depender só disso.
        if "*" in origins:
            raise ValueError(
                "cors_origins não pode conter '*' (allow_credentials=True está ativo); "
                "liste os domínios de origem explicitamente"
            )
        return origins

    @field_validator("url_caaf")
    @classmethod
    def _limpar_url(cls, url: str) -> str:
        url = url.rstrip("/")
        if not url.startswith(("http://", "https://")) or url.count("/") != 2:
            raise ValueError("Informe só a origem do CAAF (ex.: https://exemplo.org)")
        return url


settings = Settings()
