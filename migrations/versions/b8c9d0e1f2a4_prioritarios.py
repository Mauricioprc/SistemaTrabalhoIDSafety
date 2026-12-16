"""Clientes prioritários do ano, escolhidos à mão na tela Oportunidades."""
from alembic import op
import sqlalchemy as sa

revision = 'b8c9d0e1f2a4'
down_revision = 'a7b8c9d0e1f2'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'prioritario',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('ano', sa.Integer(), nullable=False),
        sa.Column('entidade', sa.String(20), nullable=False),
        sa.Column('prioridade', sa.Integer(), nullable=False, server_default='2'),
        sa.Column('criado_por', sa.String(100), nullable=False),
        sa.Column('criado_em', sa.DateTime(), nullable=False),
        sa.UniqueConstraint('ano', 'entidade', name='uq_prioritario_ano_entidade'),
    )
    op.create_index('ix_prioritario_ano', 'prioritario', ['ano'])


def downgrade():
    op.drop_index('ix_prioritario_ano', table_name='prioritario')
    op.drop_table('prioritario')
