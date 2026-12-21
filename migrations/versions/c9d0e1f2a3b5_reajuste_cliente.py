"""% de reajuste próprio por cliente/grupo, salvo no banco (antes ficava só no navegador)."""
from alembic import op
import sqlalchemy as sa

revision = 'c9d0e1f2a3b5'
down_revision = 'b8c9d0e1f2a4'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'reajuste_cliente',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('entidade', sa.String(30), nullable=False, unique=True),
        sa.Column('fracao', sa.Float(), nullable=False),
        sa.Column('atualizado_por', sa.String(100)),
        sa.Column('atualizado_em', sa.DateTime(), nullable=False),
    )


def downgrade():
    op.drop_table('reajuste_cliente')
