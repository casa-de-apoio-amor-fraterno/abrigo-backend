"""Usuário do CAAF na tabela usuario

O login passou para o CAAF. Quem entra por lá ganha uma linha em `usuario` só
com o nome e o id do CAAF, para os registros novos terem autor sem mexer nos
antigos. Por isso `login` e `perfil` deixam de ser obrigatórios e `nome`
aceita os 100 caracteres do CAAF. Nenhuma coluna ou linha é apagada.

Revision ID: 0033
Revises: 0032
Create Date: 2026-12-21

"""

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("usuario", sa.Column("caaf_id", sa.Integer(), nullable=True))
    op.create_unique_constraint("usuario_caaf_id_key", "usuario", ["caaf_id"])
    op.alter_column("usuario", "login", existing_type=sa.String(length=60), nullable=True)
    op.alter_column("usuario", "perfil", existing_type=sa.String(length=20), nullable=True)
    op.alter_column(
        "usuario",
        "nome",
        existing_type=sa.String(length=60),
        type_=sa.String(length=100),
        existing_nullable=False,
    )


def downgrade() -> None:
    # As linhas do CAAF podem ter registros apontando para elas, então ficam,
    # desativadas e sem senha: a versão antiga não deixa ninguém entrar com elas.
    op.execute(
        "UPDATE usuario SET login = 'caaf:' || caaf_id, perfil = 'Geral', ativo = false "
        "WHERE caaf_id IS NOT NULL AND login IS NULL"
    )
    op.alter_column(
        "usuario",
        "nome",
        existing_type=sa.String(length=100),
        type_=sa.String(length=60),
        existing_nullable=False,
        postgresql_using="left(nome, 60)",
    )
    op.alter_column("usuario", "perfil", existing_type=sa.String(length=20), nullable=False)
    op.alter_column("usuario", "login", existing_type=sa.String(length=60), nullable=False)
    op.drop_constraint("usuario_caaf_id_key", "usuario", type_="unique")
    op.drop_column("usuario", "caaf_id")
