from datetime import datetime

from app.extensions import db


class RetratoPropostas(db.Model):
    """Foto das propostas pendentes na hora de uma importação. O relatório do ERP só traz as
    pendentes e a importação apaga as que somem; sem estas fotos não há como saber, depois, o
    que estava pendente em cada semana. No máximo uma por semana ISO (a última da semana vale)."""
    __tablename__ = 'retrato_propostas'

    id = db.Column(db.Integer, primary_key=True)
    semana = db.Column(db.String(8), unique=True, nullable=False)  # ex.: 2026-W49
    tirado_em = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    tirado_por = db.Column(db.String(100))
    qtd = db.Column(db.Integer, nullable=False, default=0)
    valor_centavos = db.Column(db.Integer, nullable=False, default=0)
    itens = db.relationship('RetratoPropostaItem', cascade='all, delete-orphan', backref='retrato')


class RetratoPropostaItem(db.Model):
    __tablename__ = 'retrato_proposta_item'

    id = db.Column(db.Integer, primary_key=True)
    retrato_id = db.Column(db.Integer, db.ForeignKey('retrato_propostas.id'), nullable=False, index=True)
    numero_proposta = db.Column(db.String(50), nullable=False)
    cliente_id = db.Column(db.Integer, db.ForeignKey('cliente.id'), nullable=False)
    valor_centavos = db.Column(db.Integer, nullable=False)
    data_criacao_proposta = db.Column(db.DateTime)
    status_cobranca = db.Column(db.String(50))

    __table_args__ = (
        db.UniqueConstraint('retrato_id', 'numero_proposta', name='uq_retrato_proposta_numero'),
    )
