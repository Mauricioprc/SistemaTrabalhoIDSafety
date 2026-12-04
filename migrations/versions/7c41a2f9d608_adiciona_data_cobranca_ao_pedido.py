"""Adiciona data de cobrança ao pedido."""

from alembic import op
import sqlalchemy as sa


revision = '7c41a2f9d608'
down_revision = 'bcecf93b3339'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('pedido', sa.Column('data_cobranca', sa.Date(), nullable=True))


def downgrade():
    with op.batch_alter_table('pedido') as batch:
        batch.drop_column('data_cobranca')
