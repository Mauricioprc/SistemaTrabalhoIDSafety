"""Data da última cobrança (OK) da proposta.

data_ultima_mudanca_status não serve de histórico: a importação a regrava quando reabre a proposta. As
propostas que estão com OK hoje herdam a data do OK; as que já foram reabertas ficam sem data (ela se perdeu)."""
import sqlalchemy as sa
from alembic import op

revision = 'e1f2a3b4c5d7'
down_revision = 'd0e1f2a3b4c6'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('proposta') as batch:
        batch.add_column(sa.Column('data_ultima_cobranca', sa.DateTime(), nullable=True))
    op.execute("UPDATE proposta SET data_ultima_cobranca = data_ultima_mudanca_status WHERE status_cobranca = 'Ok'")


def downgrade():
    with op.batch_alter_table('proposta') as batch:
        batch.drop_column('data_ultima_cobranca')
