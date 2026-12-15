"""Cidade e UF do cliente (vêm do Cadastro de empresas, quando a planilha tiver as colunas)."""
import sqlalchemy as sa
from alembic import op

revision = 'f6a7b8c9d0e1'
down_revision = 'e5f6a7b8c9d0'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('cliente') as batch:
        batch.add_column(sa.Column('cidade', sa.String(length=100), nullable=True))
        batch.add_column(sa.Column('uf', sa.String(length=2), nullable=True))


def downgrade():
    with op.batch_alter_table('cliente') as batch:
        batch.drop_column('uf')
        batch.drop_column('cidade')
