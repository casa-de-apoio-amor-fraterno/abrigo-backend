from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.shared.email import Email


class ParametrosUpdate(BaseModel):
    emails_diretoria: list[Email] = Field(max_length=10)

    @field_validator("emails_diretoria")
    @classmethod
    def _sem_repetidos(cls, emails: list[str]) -> list[str]:
        return list({email.lower(): email for email in reversed(emails)}.values())[::-1]


class ParametrosResponse(BaseModel):
    emails_diretoria: list[str]
    # Só diz se o servidor de e-mail está nas variáveis de ambiente.
    envio_configurado: bool
    atualizado_em: datetime | None
    atualizado_por: str | None
