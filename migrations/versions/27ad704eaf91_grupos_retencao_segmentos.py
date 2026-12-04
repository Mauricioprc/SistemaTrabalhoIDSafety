from alembic import op
import sqlalchemy as sa

revision = '27ad704eaf91'
down_revision = '2a441d1c38d9'
branch_labels = None
depends_on = None

COLUNAS_RETENCAO = (
    ('frequencia_compra_dias', sa.Integer),
    ('classificacao_estrelas', sa.Integer),
    ('data_conversao', sa.Date),
    ('primeiro_pedido_ciclo', sa.Date),
    ('segundo_pedido_ciclo', sa.Date),
    ('terceiro_pedido_ciclo', sa.Date),
    ('quarto_pedido_ciclo', sa.Date),
    ('gauge_percentual', lambda: sa.Numeric(8, 2)),
)


def upgrade():
    op.create_table(
        'grupo_economico',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('codigo', sa.String(50), nullable=False, unique=True),
        sa.Column('nome', sa.String(200), nullable=False),
        sa.Column('janela_inicio', sa.Date()),
        sa.Column('janela_fim', sa.Date()),
        sa.Column('classe', sa.String(1)),
        sa.Column('total_vendas_centavos', sa.Integer()),
        sa.Column('percentual_individual', sa.Float()),
        sa.Column('percentual_acumulado', sa.Float()),
    )
    op.create_table(
        'revisao_raiz_cnpj',
        sa.Column('raiz', sa.String(8), primary_key=True),
        sa.Column('grupos_candidatos', sa.JSON(), nullable=False),
        sa.Column('grupo_escolhido_id', sa.Integer(), sa.ForeignKey('grupo_economico.id')),
        sa.Column('revisado_por', sa.String(100)),
    )
    op.create_table(
        'segmento',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('nome', sa.String(100), nullable=False, unique=True),
    )
    op.bulk_insert(sa.table('segmento', sa.column('nome', sa.String())), [
        {'nome': nome} for nome in (
            'Usinas e Bioenergia', 'Papel e Celulose', 'Mineração',
            'Alimentos e Bebidas', 'Metalurgia e Siderurgia', 'Automotivo e Autopeças',
            'Químico e Farmacêutico', 'Embalagens e Plásticos', 'Agro',
            'Energia e Utilities', 'Outros',
        )
    ])
    with op.batch_alter_table('cliente') as tabela:
        tabela.add_column(sa.Column('canal', sa.String(3)))
        tabela.add_column(sa.Column('grupo_id', sa.Integer()))
        tabela.create_foreign_key('fk_cliente_grupo', 'grupo_economico', ['grupo_id'], ['id'])
        tabela.add_column(sa.Column('origem_vinculo', sa.String(25),
                                    server_default='individual_sem_grupo', nullable=False))
        tabela.add_column(sa.Column('segmento_id', sa.Integer()))
        tabela.create_foreign_key('fk_cliente_segmento', 'segmento', ['segmento_id'], ['id'])
        tabela.add_column(sa.Column('segmento_status', sa.String(10)))
        tabela.add_column(sa.Column('segmento_validado_por', sa.String(100)))
        tabela.add_column(sa.Column('segmento_validado_em', sa.DateTime()))
        tabela.create_index('ix_cliente_grupo_id', ['grupo_id'])
    for nome, tipo in COLUNAS_RETENCAO:
        op.add_column('indicador_retencao', sa.Column(nome, tipo()))


def downgrade():
    with op.batch_alter_table('indicador_retencao') as tabela:
        for nome, _ in COLUNAS_RETENCAO:
            tabela.drop_column(nome)
    with op.batch_alter_table('cliente') as tabela:
        tabela.drop_index('ix_cliente_grupo_id')
        tabela.drop_constraint('fk_cliente_segmento', type_='foreignkey')
        tabela.drop_constraint('fk_cliente_grupo', type_='foreignkey')
        for nome in ('canal', 'grupo_id', 'origem_vinculo', 'segmento_id', 'segmento_status',
                     'segmento_validado_por', 'segmento_validado_em'):
            tabela.drop_column(nome)
    op.drop_table('segmento')
    op.drop_table('revisao_raiz_cnpj')
    op.drop_table('grupo_economico')
