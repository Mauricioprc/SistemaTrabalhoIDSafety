from datetime import datetime

from app.extensions import db


class RegistroAcao(db.Model):
    """Registro das importações de relatórios (usado pela tela de Importação)."""
    __tablename__ = 'registro_acao'

    id = db.Column(db.Integer, primary_key=True)
    usuario = db.Column(db.String(100), nullable=False)
    usuario_id = db.Column(db.Integer)
    momento = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)
    acao = db.Column(db.String(40), nullable=False, index=True)
    entidade = db.Column(db.String(40), index=True)
    entidade_id = db.Column(db.String(40))
    resumo = db.Column(db.String(300))
    antes = db.Column(db.JSON)
    depois = db.Column(db.JSON)
    ip = db.Column(db.String(45))
    resultado = db.Column(db.String(10), nullable=False, default='ok')
    referencia_id = db.Column(db.Integer, index=True)
