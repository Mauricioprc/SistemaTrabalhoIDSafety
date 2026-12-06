"""Premissas editáveis das metas e versões aprovadas (congeladas) de cada meta."""
from alembic import op
import sqlalchemy as sa

revision = 'a6b7c8d9e0f1'
down_revision = 'f5a6b7c8d9e0'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'premissa_meta',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('chave', sa.String(40), nullable=False),
        sa.Column('cenario', sa.String(12), nullable=False),
        sa.Column('valor', sa.Float()),
        sa.Column('unidade', sa.String(10), nullable=False),
        sa.Column('fonte', sa.String(10), nullable=False),
        sa.Column('referencia_historica', sa.Float()),
        sa.Column('descricao', sa.String(300)),
        sa.Column('atualizado_por', sa.String(100)),
        sa.Column('atualizado_em', sa.DateTime()),
        sa.UniqueConstraint('chave', 'cenario', name='uq_premissa_meta_chave_cenario'),
    )
    op.create_table(
        'meta_aprovada',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('ano', sa.Integer(), nullable=False),
        sa.Column('cenario', sa.String(12), nullable=False),
        sa.Column('versao', sa.Integer(), nullable=False),
        sa.Column('aprovada_por', sa.String(100), nullable=False),
        sa.Column('aprovada_em', sa.DateTime(), nullable=False),
        sa.Column('corte', sa.Date(), nullable=False),
        sa.Column('meta_total_centavos', sa.Integer(), nullable=False),
        sa.Column('dados', sa.JSON(), nullable=False),
        sa.UniqueConstraint('ano', 'cenario', 'versao', name='uq_meta_aprovada_versao'),
    )


def downgrade():
    op.drop_table('meta_aprovada')
    op.drop_table('premissa_meta')
