"""Total próprio do grupo e grupo do bloco do CSV (base da mesclagem reimportável).

- grupo_economico.total_proprio_centavos: total que o CSV da Curva ABC traz para o grupo,
  sem as origens mescladas. total_vendas_centavos passa a ser calculado a partir dele.
- cliente.grupo_abc_id: grupo em que o CSV colocou o cliente, antes do redirecionamento
  de grupos mesclados. Permite reimportar e desfazer mesclagem sem perder vínculos.
"""
from alembic import op
import sqlalchemy as sa

revision = 'e4f5a6b7c8d9'
down_revision = 'd3e4f5a6b7c8'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('grupo_economico') as batch_op:
        batch_op.add_column(sa.Column('total_proprio_centavos', sa.Integer(), nullable=True))
    with op.batch_alter_table('cliente') as batch_op:
        batch_op.add_column(sa.Column('grupo_abc_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key('fk_cliente_grupo_abc_id', 'grupo_economico', ['grupo_abc_id'], ['id'])

    # Grupos já mesclados guardam a soma no destino e o valor original na origem
    # (que nunca foi zerada); então próprio = total - total das origens diretas.
    op.execute("""
        UPDATE grupo_economico
        SET total_proprio_centavos = total_vendas_centavos - COALESCE((
            SELECT SUM(COALESCE(o.total_vendas_centavos, 0)) FROM grupo_economico o
            WHERE o.mesclado_em_id = grupo_economico.id), 0)
        WHERE total_vendas_centavos IS NOT NULL
    """)
    op.execute("UPDATE cliente SET grupo_abc_id = grupo_id WHERE origem_vinculo = 'abc_explicito'")


def downgrade():
    with op.batch_alter_table('cliente') as batch_op:
        batch_op.drop_constraint('fk_cliente_grupo_abc_id', type_='foreignkey')
        batch_op.drop_column('grupo_abc_id')
    with op.batch_alter_table('grupo_economico') as batch_op:
        batch_op.drop_column('total_proprio_centavos')
