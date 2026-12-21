from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.features.usuarios.models import Usuario


class Parametro(Base):
    """Configuração do Abrigo feita pela tela, uma linha por assunto.

    Guarda quem mudou por último porque os e-mails da diretoria recebem
    contratos com dados pessoais. Senha e servidor de e-mail nunca entram aqui:
    vêm do ambiente (ver `app/core/config.py`).
    """

    __tablename__ = "parametro"

    chave: Mapped[str] = mapped_column(String(60), primary_key=True)
    valor: Mapped[Any] = mapped_column(JSON)
    id_usuario: Mapped[int] = mapped_column(ForeignKey("usuario.id_usuario"))
    atualizado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    usuario: Mapped[Usuario] = relationship(viewonly=True)
