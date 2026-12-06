from datetime import datetime

from app.extensions import db


class PremissaMeta(db.Model):
    """Parâmetro editável das metas, por cenário. `fonte` 'historico' acompanha o valor calculado
    dos dados (referencia_historica); 'premissa' é decisão de alguém (atualizado_por). Valor vazio
    = premissa pendente: o balde que depende dela vale zero e a meta mostra o aviso."""
    __tablename__ = 'premissa_meta'

    id = db.Column(db.Integer, primary_key=True)
    chave = db.Column(db.String(40), nullable=False)
    cenario = db.Column(db.String(12), nullable=False)
    valor = db.Column(db.Float)
    unidade = db.Column(db.String(10), nullable=False)       # fracao (0 a 1), qtd, centavos
    fonte = db.Column(db.String(10), nullable=False, default='premissa')   # historico / premissa
    referencia_historica = db.Column(db.Float)
    descricao = db.Column(db.String(300))
    atualizado_por = db.Column(db.String(100))
    atualizado_em = db.Column(db.DateTime, default=datetime.utcnow)

    __table_args__ = (db.UniqueConstraint('chave', 'cenario', name='uq_premissa_meta_chave_cenario'),)


class MetaAprovada(db.Model):
    """Versão congelada de uma meta (ano + cenário): o acompanhamento compara o realizado com ela,
    então mudar uma premissa depois não reescreve a meta de meses já passados."""
    __tablename__ = 'meta_aprovada'

    id = db.Column(db.Integer, primary_key=True)
    ano = db.Column(db.Integer, nullable=False)
    cenario = db.Column(db.String(12), nullable=False)
    versao = db.Column(db.Integer, nullable=False)
    aprovada_por = db.Column(db.String(100), nullable=False)
    aprovada_em = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    corte = db.Column(db.Date, nullable=False)
    meta_total_centavos = db.Column(db.Integer, nullable=False)
    dados = db.Column(db.JSON, nullable=False)

    __table_args__ = (db.UniqueConstraint('ano', 'cenario', 'versao', name='uq_meta_aprovada_versao'),)
