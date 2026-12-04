from alembic import op
import sqlalchemy as sa

revision = '18a624b107c3'
down_revision = '9c04a2b5f173'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'tentativa_login',
        sa.Column('chave', sa.String(64), primary_key=True),
        sa.Column('janela', sa.Integer(), nullable=False),
        sa.Column('quantidade', sa.Integer(), nullable=False),
    )


def downgrade():
    op.drop_table('tentativa_login')
