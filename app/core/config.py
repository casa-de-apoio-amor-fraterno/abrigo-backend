from typing import Literal
from urllib.parse import urlsplit

from pydantic import SecretStr, ValidationInfo, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
        # Um erro de configuração não pode escrever senhas no log.
        hide_input_in_errors=True,
    )

    database_url: str = "postgresql+psycopg://usuario:senha@localhost:5432/abrigo"
    cors_origins: list[str] = ["http://localhost:4200"]

    # Login do CAAF. Sem default: a app deve falhar ao subir, não subir sem
    # saber em quem confiar.
    url_caaf: str  # origem do CAAF, como aparece no navegador
    caaf_jwks_url: str  # chave pública dos tokens, lida pelo backend

    # Envio de e-mail (cópia dos contratos). Opcional: sem servidor e
    # remetente, o sistema funciona e o envio fica desligado.
    smtp_servidor: str = ""
    smtp_porta: int = 587
    smtp_usuario: str = ""
    smtp_senha: SecretStr = SecretStr("")
    smtp_seguranca: Literal["starttls", "ssl", "nenhuma"] = "starttls"
    email_remetente: str = ""

    @property
    def api_caaf(self) -> str:
        """Endereço do backend do CAAF, o mesmo que entrega a chave pública."""
        partes = urlsplit(self.caaf_jwks_url)
        return f"{partes.scheme}://{partes.netloc}"

    @property
    def email_configurado(self) -> bool:
        if not self.smtp_servidor or "@" not in self.email_remetente:
            return False
        if not self.smtp_usuario:
            return True
        # Senha nunca viaja sem criptografia.
        return bool(self.smtp_senha.get_secret_value()) and self.smtp_seguranca != "nenhuma"

    @field_validator("smtp_porta", "smtp_seguranca", mode="before")
    @classmethod
    def _vazio_usa_padrao(cls, valor: object, info: ValidationInfo) -> object:
        # O .env.example traz as variáveis vazias.
        return cls.model_fields[info.field_name].default if valor == "" else valor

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
