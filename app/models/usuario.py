from datetime import datetime

from werkzeug.security import check_password_hash, generate_password_hash

from app.extensions import db


class Usuario(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nome = db.Column(db.String(100), nullable=False, unique=True)
    senha_hash = db.Column(db.String(255), nullable=False)
    papel = db.Column(db.String(12), nullable=False)
    ativo = db.Column(db.Boolean, nullable=False, default=True)

    __table_args__ = (db.CheckConstraint("papel IN ('admin', 'comercial')", name='ck_usuario_papel'),)

    def definir_senha(self, senha):
        self.senha_hash = generate_password_hash(senha)

    def verifica_senha(self, senha):
        return check_password_hash(self.senha_hash, senha)


class AlteracaoOperacional(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    usuario_id = db.Column(db.Integer, db.ForeignKey('usuario.id'), nullable=False)
    entidade = db.Column(db.String(20), nullable=False)
    registro_id = db.Column(db.Integer, nullable=False)
    acao = db.Column(db.String(20), nullable=False)
    ocorrido_em = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)


class TentativaLogin(db.Model):
    chave = db.Column(db.String(64), primary_key=True)
    janela = db.Column(db.Integer, nullable=False)
    quantidade = db.Column(db.Integer, nullable=False)
