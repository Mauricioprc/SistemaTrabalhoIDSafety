from datetime import datetime

from app.extensions import db

ETAPAS = ('alvo', 'contato', 'amostra', 'proposta', 'cliente')
ROTULOS_ETAPA = {'alvo': 'Alvo', 'contato': 'Contato feito', 'amostra': 'Amostra / visita',
                 'proposta': 'Proposta enviada', 'cliente': 'Cliente'}
SEGMENTOS = ('Usinas / bioenergia', 'Papel e celulose', 'Mineração', 'Alimentos', 'Outros')
ORIGENS = {'grupo': 'Unidade de grupo que já compra', 'indicacao': 'Indicação de cliente', 'lista': 'Lista / pesquisa',
           'chegou': 'Chegou até nós', 'ex_cliente': 'Ex-cliente antigo'}
LIMITE_ANDAMENTO = 30   # alvos não descartados e que ainda não viraram cliente
DIAS_PARADO = 30


class AlvoProspeccao(db.Model):
    """Empresa que ainda não compra e que Reis/Gutierre querem conquistar. Cadastro manual.
    Vira 'cliente' sozinha quando o CNPJ aparece num pedido importado depois do cadastro."""
    __tablename__ = 'alvo_prospeccao'

    id = db.Column(db.Integer, primary_key=True)
    empresa = db.Column(db.String(150), nullable=False)
    cnpj = db.Column(db.String(14), index=True)
    segmento = db.Column(db.String(40))
    cidade = db.Column(db.String(80))
    origem = db.Column(db.String(15), nullable=False, default='lista')
    grupo_id = db.Column(db.Integer, db.ForeignKey('grupo_economico.id'))
    funcionarios = db.Column(db.Integer)
    potencial_centavos = db.Column(db.Integer)
    responsavel = db.Column(db.String(100))
    contato = db.Column(db.String(200))
    etapa = db.Column(db.String(10), nullable=False, default='alvo')
    etapa_desde = db.Column(db.Date, nullable=False)
    proximo_passo = db.Column(db.String(200))
    proximo_prazo = db.Column(db.Date)
    descartado_em = db.Column(db.Date)
    motivo_descarte = db.Column(db.String(200))
    cliente_id = db.Column(db.Integer, db.ForeignKey('cliente.id'))
    primeiro_pedido = db.Column(db.Date)
    criado_por = db.Column(db.String(100), nullable=False)
    criado_em = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    atualizado_por = db.Column(db.String(100))
    atualizado_em = db.Column(db.DateTime)

    grupo = db.relationship('GrupoEconomico')
    historico = db.relationship('AlvoRegistro', backref='alvo', cascade='all, delete-orphan',
                                order_by='AlvoRegistro.id.desc()')


class AlvoRegistro(db.Model):
    """Histórico do alvo: contatos registrados, mudanças de etapa e o que o sistema fez sozinho."""
    __tablename__ = 'alvo_registro'

    id = db.Column(db.Integer, primary_key=True)
    alvo_id = db.Column(db.Integer, db.ForeignKey('alvo_prospeccao.id', ondelete='CASCADE'), nullable=False, index=True)
    em = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    usuario = db.Column(db.String(100), nullable=False)
    texto = db.Column(db.String(500), nullable=False)
