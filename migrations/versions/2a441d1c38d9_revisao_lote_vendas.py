from alembic import op
import sqlalchemy as sa

revision = '2a441d1c38d9'
down_revision = 'c08e1881e76a'
branch_labels = None
depends_on = None

METRICAS = ('qtd_itens', 'qtd_pares', 'total_com_ipi_centavos', 'qtd_arredondamentos')


def upgrade():
    op.add_column('cliente', sa.Column('tipo_documento', sa.String(4)))
    op.add_column('cliente', sa.Column('origem', sa.String(20)))
    op.add_column('cliente', sa.Column('cadastro_validado_em', sa.DateTime()))
    op.execute("UPDATE cliente SET tipo_documento = CASE length(cnpj) WHEN 11 THEN 'CPF' WHEN 14 THEN 'CNPJ' END")
    for nome in METRICAS:
        op.add_column('lote_importacao', sa.Column(nome, sa.Integer()))


def downgrade():
    with op.batch_alter_table('lote_importacao') as tabela:
        for nome in METRICAS:
            tabela.drop_column(nome)
    with op.batch_alter_table('cliente') as tabela:
        for nome in ('cadastro_validado_em', 'origem', 'tipo_documento'):
            tabela.drop_column(nome)
