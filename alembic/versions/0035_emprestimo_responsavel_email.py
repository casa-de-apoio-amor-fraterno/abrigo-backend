"""Responsável, e-mail e situação do envio no empréstimo

`emprestimo.id_pessoa` continua sendo quem usa o material. As colunas
`responsavel_*` guardam quem retira e assina quando é outra pessoa; vazias, é
a mesma pessoa, como em todos os empréstimos antigos.

Revision ID: 0035
Revises: 0034
Create Date: 2026-12-21

"""

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("emprestimo", sa.Column("responsavel_nome", sa.String(100), nullable=True))
    op.add_column("emprestimo", sa.Column("responsavel_cpf", sa.String(11), nullable=True))
    op.add_column("emprestimo", sa.Column("responsavel_telefone", sa.String(60), nullable=True))
    op.add_column("emprestimo", sa.Column("responsavel_endereco", sa.String(150), nullable=True))
    op.add_column("emprestimo", sa.Column("responsavel_parentesco", sa.String(40), nullable=True))
    op.add_column("emprestimo", sa.Column("email_assinante", sa.String(254), nullable=True))
    op.add_column("emprestimo_contrato", sa.Column("envio_assinante", sa.String(20), nullable=True))
    op.add_column("emprestimo_contrato", sa.Column("envio_diretoria", sa.String(20), nullable=True))


def downgrade() -> None:
    op.drop_column("emprestimo_contrato", "envio_diretoria")
    op.drop_column("emprestimo_contrato", "envio_assinante")
    op.drop_column("emprestimo", "email_assinante")
    op.drop_column("emprestimo", "responsavel_parentesco")
    op.drop_column("emprestimo", "responsavel_endereco")
    op.drop_column("emprestimo", "responsavel_telefone")
    op.drop_column("emprestimo", "responsavel_cpf")
    op.drop_column("emprestimo", "responsavel_nome")
