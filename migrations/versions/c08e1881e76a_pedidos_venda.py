"""Cria lotes, pedidos de venda e itens."""

from alembic import op
import sqlalchemy as sa

revision = 'c08e1881e76a'
down_revision = 'af738ad3dd20'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'lote_importacao',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('hash_arquivo', sa.String(64), unique=True, nullable=False),
        sa.Column('nome_arquivo', sa.String(255), nullable=False),
        sa.Column('cobertura_inicio', sa.Date(), nullable=False),
        sa.Column('cobertura_fim', sa.Date(), nullable=False),
        sa.Column('importado_por', sa.String(100), nullable=False),
        sa.Column('importado_em', sa.DateTime(), nullable=False),
        sa.Column('status', sa.String(20), nullable=False),
        sa.Column('erros', sa.JSON(), nullable=False),
        sa.Column('divergencias', sa.JSON(), nullable=False),
        sa.Column('pedidos_ausentes', sa.JSON(), nullable=False),
        sa.Column('qtd_pedidos', sa.Integer(), nullable=False),
    )
    op.create_table(
        'pedido_venda',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('numero_externo', sa.String(50), unique=True, nullable=False),
        sa.Column('cliente_id', sa.Integer(), sa.ForeignKey('cliente.id')),
        sa.Column('documento_origem', sa.String(30)),
        sa.Column('empresa', sa.String(200), nullable=False),
        sa.Column('vendedor', sa.String(100)),
        sa.Column('linhas_pedido', sa.String(100)),
        sa.Column('data_aprovacao', sa.Date(), nullable=False),
        sa.Column('total_com_ipi_centavos', sa.Integer(), nullable=False),
        sa.Column('diferenca_cabecalho_itens_centavos', sa.Integer(), nullable=False),
        sa.Column('lote_id', sa.Integer(), sa.ForeignKey('lote_importacao.id'), nullable=False),
        sa.Column('lote_ausencia_id', sa.Integer(), sa.ForeignKey('lote_importacao.id')),
    )
    op.create_index('ix_pedido_venda_cliente_id', 'pedido_venda', ['cliente_id'])
    op.create_index('ix_pedido_venda_data_aprovacao', 'pedido_venda', ['data_aprovacao'])
    op.create_table(
        'pedido_venda_item',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('pedido_venda_id', sa.Integer(), sa.ForeignKey('pedido_venda.id'), nullable=False),
        sa.Column('numero_externo', sa.String(70), nullable=False),
        sa.Column('item', sa.Text(), nullable=False),
        sa.Column('linha_produto', sa.String(20), nullable=False),
        sa.Column('quantidade', sa.Integer(), nullable=False),
        sa.Column('total_sem_ipi_centavos', sa.Integer(), nullable=False),
        sa.Column('total_com_ipi_centavos', sa.Integer(), nullable=False),
        sa.UniqueConstraint('pedido_venda_id', 'numero_externo', name='uq_pedido_venda_item_numero'),
        sa.CheckConstraint('quantidade > 0', name='ck_pedido_venda_item_quantidade'),
    )


def downgrade():
    op.drop_table('pedido_venda_item')
    op.drop_index('ix_pedido_venda_data_aprovacao', table_name='pedido_venda')
    op.drop_index('ix_pedido_venda_cliente_id', table_name='pedido_venda')
    op.drop_table('pedido_venda')
    op.drop_table('lote_importacao')
