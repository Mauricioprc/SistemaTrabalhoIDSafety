from datetime import datetime

from app.extensions import db


class LoteImportacao(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hash_arquivo = db.Column(db.String(64), unique=True, nullable=False)
    nome_arquivo = db.Column(db.String(255), nullable=False)
    cobertura_inicio = db.Column(db.Date, nullable=False)
    cobertura_fim = db.Column(db.Date, nullable=False)
    importado_por = db.Column(db.String(100), nullable=False)
    importado_em = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    status = db.Column(db.String(20), nullable=False)
    erros = db.Column(db.JSON, nullable=False, default=list)
    divergencias = db.Column(db.JSON, nullable=False, default=list)
    pedidos_ausentes = db.Column(db.JSON, nullable=False, default=list)
    qtd_pedidos = db.Column(db.Integer, nullable=False, default=0)

    qtd_itens = db.Column(db.Integer)
    qtd_pares = db.Column(db.Integer)
    total_com_ipi_centavos = db.Column(db.Integer)
    qtd_arredondamentos = db.Column(db.Integer)

    @property
    def divergencias_relevantes(self):
        return [linha for linha in self.divergencias if abs(linha['diferenca']) > 1]

    @property
    def soma_diferencas_centavos(self):
        return sum(linha['diferenca'] for linha in self.divergencias_relevantes)


class PedidoVenda(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    numero_externo = db.Column(db.String(50), unique=True, nullable=False)
    cliente_id = db.Column(db.Integer, db.ForeignKey('cliente.id'), index=True)
    documento_origem = db.Column(db.String(30))
    empresa = db.Column(db.String(200), nullable=False)
    vendedor = db.Column(db.String(100))
    linhas_pedido = db.Column(db.String(100))
    data_aprovacao = db.Column(db.Date, nullable=False, index=True)
    total_com_ipi_centavos = db.Column(db.Integer, nullable=False)
    diferenca_cabecalho_itens_centavos = db.Column(db.Integer, nullable=False)
    lote_id = db.Column(db.Integer, db.ForeignKey('lote_importacao.id'), nullable=False)
    lote_ausencia_id = db.Column(db.Integer, db.ForeignKey('lote_importacao.id'))
    cliente = db.relationship('Cliente')
    itens = db.relationship('PedidoVendaItem', cascade='all, delete-orphan', backref='pedido')

    @property
    def qtd_pares(self):
        return sum(item.quantidade for item in self.itens)


class PedidoVendaItem(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    pedido_venda_id = db.Column(db.Integer, db.ForeignKey('pedido_venda.id'), nullable=False)
    numero_externo = db.Column(db.String(70), nullable=False)
    item = db.Column(db.Text, nullable=False)
    linha_produto = db.Column(db.String(20), nullable=False)
    quantidade = db.Column(db.Integer, nullable=False)
    total_sem_ipi_centavos = db.Column(db.Integer, nullable=False)
    total_com_ipi_centavos = db.Column(db.Integer, nullable=False)

    __table_args__ = (
        db.UniqueConstraint('pedido_venda_id', 'numero_externo', name='uq_pedido_venda_item_numero'),
        db.CheckConstraint('quantidade > 0', name='ck_pedido_venda_item_quantidade'),
    )
