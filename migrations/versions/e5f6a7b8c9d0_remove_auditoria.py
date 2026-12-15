"""Remove a auditoria.

O registro_acao passa a guardar só as importações de relatórios (a tela de
Importação usa para mostrar quando cada relatório foi importado). Apaga o
histórico de auditoria antigo e as travas que impediam apagar linhas.
O downgrade recoloca as travas, mas o histórico apagado não volta.
"""
from alembic import op

revision = 'e5f6a7b8c9d0'
down_revision = 'd4e5f6a7b8c9'
branch_labels = None
depends_on = None

ACOES_MANTIDAS = ('importacao', 'importacao_propostas', 'importacao_vendas')
SQL_TRAVAS = (
    "CREATE TRIGGER IF NOT EXISTS registro_acao_sem_update BEFORE UPDATE ON registro_acao "
    "BEGIN SELECT RAISE(ABORT, 'registro_acao é somente de acréscimo'); END",
    "CREATE TRIGGER IF NOT EXISTS registro_acao_sem_delete BEFORE DELETE ON registro_acao "
    "BEGIN SELECT RAISE(ABORT, 'registro_acao é somente de acréscimo'); END",
)


def upgrade():
    op.execute('DROP TRIGGER IF EXISTS registro_acao_sem_update')
    op.execute('DROP TRIGGER IF EXISTS registro_acao_sem_delete')
    lista = ', '.join(f"'{acao}'" for acao in ACOES_MANTIDAS)
    op.execute(f'DELETE FROM registro_acao WHERE acao NOT IN ({lista})')


def downgrade():
    for sql in SQL_TRAVAS:
        op.execute(sql)
