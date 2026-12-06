"""Remove segmentos: o painel não usa mais segmento inferido pelo nome.

Apaga as colunas de segmento do cliente e as tabelas segmento e segmento_regra.
Faça backup do banco antes de rodar em produção.
"""
from alembic import op
import sqlalchemy as sa

revision = 'c9d0e1f2a3b4'
down_revision = 'b8c9d0e1f2a3'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('cliente') as batch_op:
        batch_op.drop_constraint('fk_cliente_segmento', type_='foreignkey')
        for nome in ('segmento_id', 'segmento_status', 'segmento_validado_por', 'segmento_validado_em'):
            batch_op.drop_column(nome)
    op.drop_table('segmento_regra')
    op.drop_table('segmento')


def downgrade():
    # Recria a estrutura vazia. Segmentos e regras apagados não voltam.
    op.create_table(
        'segmento',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('nome', sa.String(100), nullable=False, unique=True),
    )
    op.create_table(
        'segmento_regra',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('termo', sa.String(100), nullable=False, unique=True),
        sa.Column('segmento_id', sa.Integer(), sa.ForeignKey('segmento.id'), nullable=False),
        sa.Column('criado_por', sa.String(100)),
        sa.Column('criado_em', sa.DateTime()),
    )
    with op.batch_alter_table('cliente') as batch_op:
        batch_op.add_column(sa.Column('segmento_id', sa.Integer()))
        batch_op.create_foreign_key('fk_cliente_segmento', 'segmento', ['segmento_id'], ['id'])
        batch_op.add_column(sa.Column('segmento_status', sa.String(10)))
        batch_op.add_column(sa.Column('segmento_validado_por', sa.String(100)))
        batch_op.add_column(sa.Column('segmento_validado_em', sa.DateTime()))
