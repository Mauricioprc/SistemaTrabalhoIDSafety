"""Tabela de preços da ID e lentes confirmadas por preço praticado.

Cria as tabelas preco_tabela (já com a tabela Indústrias 2026, sem IPI) e lente_confirmada.
"""
from alembic import op
import sqlalchemy as sa

revision = 'd4e5f6a7b8c9'
down_revision = 'c9d0e1f2a3b4'
branch_labels = None
depends_on = None

LENTES = [('All Lux HD', 16800, 21000), ('All Lux Pro HD', 26900, 33600), ('Varilux monofocal', 51200, 64000),
          ('Varilux Liberty', 146700, 183400), ('Varilux Comfort', 204900, 256200),
          ('All Lux HD (diop. acima de 10)', 64800, 69000), ('All Lux Pro HD (diop. acima de 10)', 74900, 81600)]
TRATAMENTOS = [('ID FOG', 6000), ('Coloração', 6000), ('Antirreflexo', 14900), ('Filtro luz azul', 14900),
               ('Fotossensível', 21800), ('Crizal Easy', 48800), ('Transitions', 139700)]


def upgrade():
    tabela = op.create_table(
        'preco_tabela',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('tipo', sa.String(20), nullable=False),
        sa.Column('linha', sa.String(10)),
        sa.Column('nome', sa.String(60), nullable=False),
        sa.Column('centavos', sa.Integer(), nullable=False),
        sa.Column('ordem', sa.Integer(), nullable=False, server_default='0'),
        sa.UniqueConstraint('tipo', 'linha', 'nome', name='uq_preco_tabela'),
    )
    op.create_table(
        'lente_confirmada',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('entidade', sa.String(30), nullable=False),
        sa.Column('preco_centavos', sa.Integer(), nullable=False),
        sa.Column('lente', sa.String(60), nullable=False),
        sa.Column('tratamento', sa.String(60)),
        sa.Column('confirmado_por', sa.String(100)),
        sa.Column('confirmado_em', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint('entidade', 'preco_centavos', name='uq_lente_confirmada'),
    )
    linhas = []
    for ordem, (nome, select, prime) in enumerate(LENTES):
        linhas.append({'tipo': 'lente', 'linha': 'SELECT', 'nome': nome, 'centavos': select, 'ordem': ordem})
        linhas.append({'tipo': 'lente', 'linha': 'PRIME', 'nome': nome, 'centavos': prime, 'ordem': ordem})
    for ordem, (nome, centavos) in enumerate(TRATAMENTOS):
        linhas.append({'tipo': 'tratamento', 'linha': None, 'nome': nome, 'centavos': centavos, 'ordem': ordem})
    op.bulk_insert(tabela, linhas)


def downgrade():
    op.drop_table('lente_confirmada')
    op.drop_table('preco_tabela')
