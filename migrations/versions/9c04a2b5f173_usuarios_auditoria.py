from alembic import op
import sqlalchemy as sa

revision = '9c04a2b5f173'
down_revision = '2a441d1c38d9'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'usuario',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('nome', sa.String(100), nullable=False, unique=True),
        sa.Column('senha_hash', sa.String(255), nullable=False),
        sa.Column('papel', sa.String(12), nullable=False),
        sa.Column('ativo', sa.Boolean(), nullable=False),
        sa.CheckConstraint("papel IN ('admin', 'comercial')", name='ck_usuario_papel'),
    )
    op.create_table(
        'alteracao_operacional',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('usuario_id', sa.Integer(), sa.ForeignKey('usuario.id'), nullable=False),
        sa.Column('entidade', sa.String(20), nullable=False),
        sa.Column('registro_id', sa.Integer(), nullable=False),
        sa.Column('acao', sa.String(20), nullable=False),
        sa.Column('ocorrido_em', sa.DateTime(), nullable=False),
    )


def downgrade():
    op.drop_table('alteracao_operacional')
    op.drop_table('usuario')
