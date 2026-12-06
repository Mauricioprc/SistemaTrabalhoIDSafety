"""Remove a mesclagem de grupos e a revisão de raiz de CNPJ: grupos seguem a Curva ABC como vem.

Antes de apagar as colunas, desfaz o efeito das mesclagens nos dados que ficam:
- cliente explícito na Curva ABC volta para o grupo do bloco do CSV (grupo_abc_id);
- total do grupo volta a ser o total do CSV (total_proprio_centavos);
- classe/percentuais de grupos que recebiam mesclagem e de grupos mesclados são limpos
  (eram recalculados pelo sistema; a próxima importação da Curva ABC por grupo os traz do CSV);
- clientes ligados por raiz de CNPJ são desligados (a próxima importação os religa pela regra nova).
Faça backup do banco antes de rodar em produção e reimporte a Curva ABC por grupo em seguida.
"""
from alembic import op
import sqlalchemy as sa

revision = 'b8c9d0e1f2a3'
down_revision = 'c8d9e0f1a2b3'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        UPDATE cliente SET grupo_id = grupo_abc_id
        WHERE origem_vinculo = 'abc_explicito' AND grupo_abc_id IS NOT NULL
    """)
    op.execute("""
        UPDATE cliente SET grupo_id = NULL, origem_vinculo = 'individual_sem_grupo'
        WHERE origem_vinculo = 'raiz_cnpj'
    """)
    op.execute("""
        UPDATE grupo_economico SET classe = NULL, percentual_individual = NULL, percentual_acumulado = NULL
        WHERE mesclado_em_id IS NOT NULL
           OR id IN (SELECT mesclado_em_id FROM grupo_economico WHERE mesclado_em_id IS NOT NULL)
    """)
    op.execute("""
        UPDATE grupo_economico SET total_vendas_centavos = total_proprio_centavos
        WHERE total_proprio_centavos IS NOT NULL
    """)
    op.drop_table('revisao_raiz_cnpj')
    with op.batch_alter_table('cliente') as batch_op:
        batch_op.drop_constraint('fk_cliente_grupo_abc_id', type_='foreignkey')
        batch_op.drop_column('grupo_abc_id')
    with op.batch_alter_table('grupo_economico') as batch_op:
        batch_op.drop_constraint('fk_grupo_economico_mesclado_em_id', type_='foreignkey')
        batch_op.drop_column('mesclado_em_id')
        batch_op.drop_column('total_proprio_centavos')


def downgrade():
    # Recria a estrutura vazia (sem mesclagens). As mesclagens apagadas não voltam.
    with op.batch_alter_table('grupo_economico') as batch_op:
        batch_op.add_column(sa.Column('total_proprio_centavos', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('mesclado_em_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            'fk_grupo_economico_mesclado_em_id', 'grupo_economico', ['mesclado_em_id'], ['id'])
    op.execute('UPDATE grupo_economico SET total_proprio_centavos = total_vendas_centavos')
    with op.batch_alter_table('cliente') as batch_op:
        batch_op.add_column(sa.Column('grupo_abc_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key('fk_cliente_grupo_abc_id', 'grupo_economico', ['grupo_abc_id'], ['id'])
    op.execute("UPDATE cliente SET grupo_abc_id = grupo_id WHERE origem_vinculo = 'abc_explicito'")
    op.create_table(
        'revisao_raiz_cnpj',
        sa.Column('raiz', sa.String(8), primary_key=True),
        sa.Column('grupos_candidatos', sa.JSON(), nullable=False),
        sa.Column('grupo_escolhido_id', sa.Integer(), sa.ForeignKey('grupo_economico.id')),
        sa.Column('revisado_por', sa.String(100)),
    )
