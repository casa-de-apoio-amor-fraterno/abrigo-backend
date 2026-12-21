from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

USUARIO_ANTIGO = "Usuário antigo"


class Usuario(Base):
    """Autor dos registros do Abrigo. O login, a senha e o perfil são do CAAF.

    Há dois tipos de linha:
    - antigas, do sistema legado (`caaf_id` vazio): ficam só porque os
      registros apontam para elas. Aparecem como "Usuário antigo";
    - do CAAF (`caaf_id` preenchido): criadas no primeiro acesso, só com o nome.

    `login`, `perfil`, `ativo`, `senha`, `senha_hash` e `trocar_senha` são das
    linhas antigas e não dão acesso a nada. Ver `usuario.legacy.md`.
    """

    __tablename__ = "usuario"

    id: Mapped[int] = mapped_column("id_usuario", primary_key=True)
    caaf_id: Mapped[int | None] = mapped_column(unique=True)
    nome: Mapped[str] = mapped_column(String(100))

    login: Mapped[str | None] = mapped_column(String(60), unique=True)
    perfil: Mapped[str | None] = mapped_column(String(20))
    ativo: Mapped[bool] = mapped_column(default=True)
    senha: Mapped[str | None] = mapped_column(String(60), nullable=True)
    senha_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    trocar_senha: Mapped[bool] = mapped_column(default=False, server_default="false")

    @property
    def nome_exibido(self) -> str:
        """O nome de quem é do sistema legado não sai na API (decisão de 21/12/2026)."""
        return USUARIO_ANTIGO if self.caaf_id is None else self.nome
