"""Registro de cada proposta que sai da lista de pendentes (base da conversão aproximada)."""
from alembic import op
import sqlalchemy as sa

revision = 'a7b8c9d0e1f2'
down_revision = 'f6a7b8c9d0e1'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'proposta_saida',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('numero_proposta', sa.String(50), nullable=False),
        sa.Column('cliente_id', sa.Integer(), sa.ForeignKey('cliente.id'), nullable=False),
        sa.Column('valor_centavos', sa.Integer(), nullable=False),
        sa.Column('data_criacao_proposta', sa.DateTime()),
        sa.Column('status_cobranca', sa.String(50)),
        sa.Column('saiu_em', sa.DateTime(), nullable=False),
        sa.Column('registrado_por', sa.String(100)),
    )
    op.create_index('ix_proposta_saida_numero_proposta', 'proposta_saida', ['numero_proposta'])
    op.create_index('ix_proposta_saida_cliente_id', 'proposta_saida', ['cliente_id'])


def downgrade():
    op.drop_index('ix_proposta_saida_cliente_id', table_name='proposta_saida')
    op.drop_index('ix_proposta_saida_numero_proposta', table_name='proposta_saida')
    op.drop_table('proposta_saida')
