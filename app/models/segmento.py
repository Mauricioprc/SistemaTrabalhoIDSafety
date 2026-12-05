from datetime import datetime

from app.extensions import db


class Segmento(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nome = db.Column(db.String(100), unique=True, nullable=False)


class SegmentoRegra(db.Model):
    """Dicionário editável marca/grupo -> segmento (termo normalizado, sem acento)."""
    id = db.Column(db.Integer, primary_key=True)
    termo = db.Column(db.String(100), unique=True, nullable=False)
    segmento_id = db.Column(db.Integer, db.ForeignKey('segmento.id'), nullable=False)
    criado_por = db.Column(db.String(100))
    criado_em = db.Column(db.DateTime, default=datetime.utcnow)
    segmento = db.relationship('Segmento')
