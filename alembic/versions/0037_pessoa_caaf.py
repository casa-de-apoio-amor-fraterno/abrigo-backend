"""Pessoa ligada ao cadastro único do CAAF

Revision ID: 0037
Revises: 0036
Create Date: 2026-12-22

"""

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = "0037"
down_revision = "0036"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("pessoa", sa.Column("caaf_id", sa.Integer(), nullable=True))
    op.create_index("ix_pessoa_caaf_id", "pessoa", ["caaf_id"], unique=True)
    # O nome passa a vir do CAAF, que aceita até 150 letras.
    op.alter_column("pessoa", "nome", existing_type=sa.String(60), type_=sa.String(150))


def downgrade() -> None:
    # Falha se houver nome com mais de 60 letras, em vez de cortar.
    op.alter_column("pessoa", "nome", existing_type=sa.String(150), type_=sa.String(60))
    op.drop_index("ix_pessoa_caaf_id", table_name="pessoa")
    op.drop_column("pessoa", "caaf_id")
