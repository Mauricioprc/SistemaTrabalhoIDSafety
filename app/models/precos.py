from datetime import datetime

from app.extensions import db


class PrecoTabela(db.Model):
    """Tabela de preços da ID (Indústrias), sem IPI. tipo 'lente' tem preço por linha (PRIME/SELECT);
    tipo 'tratamento' soma ao preço da lente e vale para as duas linhas (linha vazia)."""
    id = db.Column(db.Integer, primary_key=True)
    tipo = db.Column(db.String(20), nullable=False)          # lente | tratamento
    linha = db.Column(db.String(10))                         # PRIME | SELECT | None (tratamento)
    nome = db.Column(db.String(60), nullable=False)
    centavos = db.Column(db.Integer, nullable=False)
    ordem = db.Column(db.Integer, nullable=False, default=0)

    __table_args__ = (db.UniqueConstraint('tipo', 'linha', 'nome', name='uq_preco_tabela'),)


class LenteConfirmada(db.Model):
    """Qual lente (e tratamento) um preço praticado de um cliente/grupo corresponde, confirmado pela pessoa."""
    id = db.Column(db.Integer, primary_key=True)
    entidade = db.Column(db.String(30), nullable=False)      # 'G:12' ou 'C:7'
    preco_centavos = db.Column(db.Integer, nullable=False)   # preço unitário praticado, sem IPI
    lente = db.Column(db.String(60), nullable=False)
    tratamento = db.Column(db.String(60))
    confirmado_por = db.Column(db.String(100))
    confirmado_em = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    __table_args__ = (db.UniqueConstraint('entidade', 'preco_centavos', name='uq_lente_confirmada'),)


class ReajusteCliente(db.Model):
    """% de reajuste próprio de um cliente/grupo (tela Preços). Vale para todos os navegadores e entra na
    meta: quem tem % próprio usa o dele no lugar do reajuste do cenário. fracao 0.05 = 5%."""
    id = db.Column(db.Integer, primary_key=True)
    entidade = db.Column(db.String(30), nullable=False, unique=True)   # 'G:12' ou 'C:7'
    fracao = db.Column(db.Float, nullable=False)
    atualizado_por = db.Column(db.String(100))
    atualizado_em = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
