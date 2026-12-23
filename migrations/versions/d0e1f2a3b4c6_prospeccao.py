"""Prospecção: alvos (empresas que ainda não compram) e o histórico de cada um."""
from alembic import op
import sqlalchemy as sa

revision = 'd0e1f2a3b4c6'
down_revision = 'c9d0e1f2a3b5'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'alvo_prospeccao',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('empresa', sa.String(150), nullable=False),
        sa.Column('cnpj', sa.String(14)),
        sa.Column('segmento', sa.String(40)),
        sa.Column('cidade', sa.String(80)),
        sa.Column('origem', sa.String(15), nullable=False),
        sa.Column('grupo_id', sa.Integer(), sa.ForeignKey('grupo_economico.id')),
        sa.Column('funcionarios', sa.Integer()),
        sa.Column('potencial_centavos', sa.Integer()),
        sa.Column('responsavel', sa.String(100)),
        sa.Column('contato', sa.String(200)),
        sa.Column('etapa', sa.String(10), nullable=False),
        sa.Column('etapa_desde', sa.Date(), nullable=False),
        sa.Column('proximo_passo', sa.String(200)),
        sa.Column('proximo_prazo', sa.Date()),
        sa.Column('descartado_em', sa.Date()),
        sa.Column('motivo_descarte', sa.String(200)),
        sa.Column('cliente_id', sa.Integer(), sa.ForeignKey('cliente.id')),
        sa.Column('primeiro_pedido', sa.Date()),
        sa.Column('criado_por', sa.String(100), nullable=False),
        sa.Column('criado_em', sa.DateTime(), nullable=False),
        sa.Column('atualizado_por', sa.String(100)),
        sa.Column('atualizado_em', sa.DateTime()),
    )
    op.create_index('ix_alvo_prospeccao_cnpj', 'alvo_prospeccao', ['cnpj'])
    op.create_table(
        'alvo_registro',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('alvo_id', sa.Integer(), sa.ForeignKey('alvo_prospeccao.id', ondelete='CASCADE'), nullable=False),
        sa.Column('em', sa.DateTime(), nullable=False),
        sa.Column('usuario', sa.String(100), nullable=False),
        sa.Column('texto', sa.String(500), nullable=False),
    )
    op.create_index('ix_alvo_registro_alvo_id', 'alvo_registro', ['alvo_id'])


def downgrade():
    op.drop_index('ix_alvo_registro_alvo_id', 'alvo_registro')
    op.drop_table('alvo_registro')
    op.drop_index('ix_alvo_prospeccao_cnpj', 'alvo_prospeccao')
    op.drop_table('alvo_prospeccao')
