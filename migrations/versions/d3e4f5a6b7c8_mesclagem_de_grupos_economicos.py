"""Mesclagem de grupos econômicos (grupo_economico.mesclado_em_id)."""
from alembic import op
import sqlalchemy as sa

revision = 'd3e4f5a6b7c8'
down_revision = 'b7c8d9e0f1a2'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('grupo_economico') as batch_op:
        batch_op.add_column(sa.Column('mesclado_em_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            'fk_grupo_economico_mesclado_em_id', 'grupo_economico', ['mesclado_em_id'], ['id'],
        )


def downgrade():
    with op.batch_alter_table('grupo_economico') as batch_op:
        batch_op.drop_constraint('fk_grupo_economico_mesclado_em_id', type_='foreignkey')
        batch_op.drop_column('mesclado_em_id')
