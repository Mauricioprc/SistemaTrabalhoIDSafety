"""Retrato semanal das propostas pendentes (para medir conversão a partir de agora)."""
from alembic import op
import sqlalchemy as sa

revision = 'f5a6b7c8d9e0'
down_revision = 'e4f5a6b7c8d9'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'retrato_propostas',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('semana', sa.String(8), nullable=False, unique=True),
        sa.Column('tirado_em', sa.DateTime(), nullable=False),
        sa.Column('tirado_por', sa.String(100)),
        sa.Column('qtd', sa.Integer(), nullable=False),
        sa.Column('valor_centavos', sa.Integer(), nullable=False),
    )
    op.create_table(
        'retrato_proposta_item',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('retrato_id', sa.Integer(), sa.ForeignKey('retrato_propostas.id'), nullable=False),
        sa.Column('numero_proposta', sa.String(50), nullable=False),
        sa.Column('cliente_id', sa.Integer(), sa.ForeignKey('cliente.id'), nullable=False),
        sa.Column('valor_centavos', sa.Integer(), nullable=False),
        sa.Column('data_criacao_proposta', sa.DateTime()),
        sa.Column('status_cobranca', sa.String(50)),
        sa.UniqueConstraint('retrato_id', 'numero_proposta', name='uq_retrato_proposta_numero'),
    )
    op.create_index('ix_retrato_proposta_item_retrato_id', 'retrato_proposta_item', ['retrato_id'])


def downgrade():
    op.drop_index('ix_retrato_proposta_item_retrato_id', table_name='retrato_proposta_item')
    op.drop_table('retrato_proposta_item')
    op.drop_table('retrato_propostas')
