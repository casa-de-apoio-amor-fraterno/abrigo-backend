"""Troca de senha obrigatória no primeiro login (usuario.trocar_senha)

Pedido do time (2026-12-03): senhas vindas do legado eram texto plano e
várias iguais ao login. Todo usuário já existente quando esta migração roda
(isto é, migrado do legado) passa a ser obrigado a trocar a senha no
próximo login. Usuários criados depois nascem com o valor definido pela
aplicação (redefinição por admin => True).

Revision ID: 0033
Revises: 0032
Create Date: 2026-12-03

"""
import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "usuario",
        sa.Column("trocar_senha", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.execute("UPDATE usuario SET trocar_senha = TRUE")


def downgrade() -> None:
    op.drop_column("usuario", "trocar_senha")
