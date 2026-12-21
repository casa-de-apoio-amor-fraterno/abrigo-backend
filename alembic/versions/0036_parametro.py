"""Parâmetros do Abrigo (e-mails da diretoria)

Revision ID: 0036
Revises: 0035
Create Date: 2026-12-21

"""

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = "0036"
down_revision = "0035"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "parametro",
        sa.Column("chave", sa.String(60), primary_key=True),
        sa.Column("valor", sa.JSON(), nullable=False),
        sa.Column("id_usuario", sa.Integer(), sa.ForeignKey("usuario.id_usuario"), nullable=False),
        sa.Column("atualizado_em", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("parametro")
