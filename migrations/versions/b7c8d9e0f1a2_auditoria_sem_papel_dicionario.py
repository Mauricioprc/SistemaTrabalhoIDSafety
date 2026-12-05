"""registro_acao (somente acréscimo), usuários sem papel e dicionário de segmentos."""
from alembic import op
import sqlalchemy as sa

revision = 'b7c8d9e0f1a2'
down_revision = 'a1b2c3d4e5f6'
branch_labels = None
depends_on = None

TRAVAS = (
    "CREATE TRIGGER IF NOT EXISTS registro_acao_sem_update BEFORE UPDATE ON registro_acao "
    "BEGIN SELECT RAISE(ABORT, 'registro_acao é somente de acréscimo'); END",
    "CREATE TRIGGER IF NOT EXISTS registro_acao_sem_delete BEFORE DELETE ON registro_acao "
    "BEGIN SELECT RAISE(ABORT, 'registro_acao é somente de acréscimo'); END",
)


def upgrade():
    op.create_table(
        'registro_acao',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('usuario', sa.String(100), nullable=False),
        sa.Column('usuario_id', sa.Integer()),
        sa.Column('momento', sa.DateTime(), nullable=False),
        sa.Column('acao', sa.String(40), nullable=False),
        sa.Column('entidade', sa.String(40)),
        sa.Column('entidade_id', sa.String(40)),
        sa.Column('resumo', sa.String(300)),
        sa.Column('antes', sa.JSON()),
        sa.Column('depois', sa.JSON()),
        sa.Column('ip', sa.String(45)),
        sa.Column('resultado', sa.String(10), nullable=False),
        sa.Column('referencia_id', sa.Integer()),
    )
    for coluna in ('momento', 'acao', 'entidade', 'referencia_id'):
        op.create_index(f'ix_registro_acao_{coluna}', 'registro_acao', [coluna])
    for sql in TRAVAS:
        op.execute(sql)

    op.create_table(
        'segmento_regra',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('termo', sa.String(100), nullable=False, unique=True),
        sa.Column('segmento_id', sa.Integer(), sa.ForeignKey('segmento.id'), nullable=False),
        sa.Column('criado_por', sa.String(100)),
        sa.Column('criado_em', sa.DateTime()),
    )

    # Usuários passam a ter exatamente os mesmos poderes: remove o papel.
    with op.batch_alter_table('usuario', recreate='always') as lote:
        lote.drop_constraint('ck_usuario_papel', type_='check')
        lote.drop_column('papel')


def downgrade():
    with op.batch_alter_table('usuario', recreate='always') as lote:
        lote.add_column(sa.Column('papel', sa.String(12), nullable=False, server_default='admin'))
    op.drop_table('segmento_regra')
    op.execute('DROP TRIGGER IF EXISTS registro_acao_sem_update')
    op.execute('DROP TRIGGER IF EXISTS registro_acao_sem_delete')
    op.drop_table('registro_acao')
