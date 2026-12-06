"""Cache das métricas do planejamento, plano por cliente e cronograma."""
from alembic import op
import sqlalchemy as sa

revision = 'c8d9e0f1a2b3'
down_revision = 'a6b7c8d9e0f1'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'planejamento_cache',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('chave', sa.String(40), nullable=False, unique=True),
        sa.Column('corte', sa.Date(), nullable=False),
        sa.Column('assinatura', sa.String(64), nullable=False),
        sa.Column('calculado_em', sa.DateTime(), nullable=False),
        sa.Column('calculado_por', sa.String(100)),
        sa.Column('dados', sa.JSON(), nullable=False),
    )
    op.create_table(
        'plano_cliente',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('ano', sa.Integer(), nullable=False),
        sa.Column('entidade', sa.String(20), nullable=False),
        sa.Column('tipo', sa.String(20), nullable=False),
        sa.Column('descricao', sa.String(500), nullable=False),
        sa.Column('responsavel', sa.String(100)),
        sa.Column('prazo', sa.Date()),
        sa.Column('status', sa.String(15), nullable=False),
        sa.Column('criado_por', sa.String(100), nullable=False),
        sa.Column('criado_em', sa.DateTime(), nullable=False),
        sa.Column('atualizado_por', sa.String(100)),
        sa.Column('atualizado_em', sa.DateTime()),
    )
    op.create_index('ix_plano_cliente_ano', 'plano_cliente', ['ano'])
    op.create_index('ix_plano_cliente_entidade', 'plano_cliente', ['entidade'])
    op.create_table(
        'cronograma_item',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('ano', sa.Integer(), nullable=False),
        sa.Column('mes', sa.Integer(), nullable=False),
        sa.Column('titulo', sa.String(150), nullable=False),
        sa.Column('descricao', sa.String(500)),
        sa.Column('responsavel', sa.String(100)),
        sa.Column('status', sa.String(15), nullable=False),
        sa.Column('criado_por', sa.String(100), nullable=False),
        sa.Column('criado_em', sa.DateTime(), nullable=False),
        sa.Column('atualizado_por', sa.String(100)),
        sa.Column('atualizado_em', sa.DateTime()),
    )
    op.create_index('ix_cronograma_item_ano', 'cronograma_item', ['ano'])


def downgrade():
    op.drop_index('ix_cronograma_item_ano', table_name='cronograma_item')
    op.drop_table('cronograma_item')
    op.drop_index('ix_plano_cliente_entidade', table_name='plano_cliente')
    op.drop_index('ix_plano_cliente_ano', table_name='plano_cliente')
    op.drop_table('plano_cliente')
    op.drop_table('planejamento_cache')
