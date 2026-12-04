"""Registra a janela da Curva ABC e sua data de importação."""

from alembic import op
import sqlalchemy as sa

revision = 'af738ad3dd20'
down_revision = '7c41a2f9d608'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('classe_abc', sa.Column('janela_inicio', sa.Date()))
    op.add_column('classe_abc', sa.Column('janela_fim', sa.Date()))
    op.add_column('classe_abc', sa.Column('importado_em', sa.DateTime()))
    op.add_column('razao_social_alias', sa.Column('janela_inicio_pendente', sa.Date()))
    op.add_column('razao_social_alias', sa.Column('janela_fim_pendente', sa.Date()))
    op.add_column('razao_social_alias', sa.Column('importado_em_pendente', sa.DateTime()))


def downgrade():
    with op.batch_alter_table('razao_social_alias') as tabela:
        tabela.drop_column('importado_em_pendente')
        tabela.drop_column('janela_fim_pendente')
        tabela.drop_column('janela_inicio_pendente')
    with op.batch_alter_table('classe_abc') as tabela:
        tabela.drop_column('importado_em')
        tabela.drop_column('janela_fim')
        tabela.drop_column('janela_inicio')
