from datetime import datetime

from app.extensions import db

STATUS_ACAO = ('planejado', 'em_andamento', 'concluido', 'cancelado')
TIPOS_ACAO = ('reter', 'reajustar', 'recuperar', 'expandir_unidades', 'converter_proposta', 'outro')


class PlanejamentoCache(db.Model):
    """Métricas pré-calculadas a cada importação (diagnóstico, oportunidades, prospecção). `assinatura`
    resume o estado dos dados no cálculo: se mudou depois, a tela avisa que está desatualizado."""
    __tablename__ = 'planejamento_cache'

    id = db.Column(db.Integer, primary_key=True)
    chave = db.Column(db.String(40), nullable=False, unique=True)
    corte = db.Column(db.Date, nullable=False)
    assinatura = db.Column(db.String(64), nullable=False)
    calculado_em = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    calculado_por = db.Column(db.String(100))
    dados = db.Column(db.JSON, nullable=False)


class PlanoCliente(db.Model):
    """Ação planejada para um cliente (grupo) no ano do plano. `entidade` é a chave textual
    ('G:12' grupo, 'C:7' cliente sem grupo). Toda criação, edição e exclusão é auditada."""
    __tablename__ = 'plano_cliente'

    id = db.Column(db.Integer, primary_key=True)
    ano = db.Column(db.Integer, nullable=False, index=True)
    entidade = db.Column(db.String(20), nullable=False, index=True)
    tipo = db.Column(db.String(20), nullable=False, default='outro')
    descricao = db.Column(db.String(500), nullable=False)
    responsavel = db.Column(db.String(100))
    prazo = db.Column(db.Date)
    status = db.Column(db.String(15), nullable=False, default='planejado')
    criado_por = db.Column(db.String(100), nullable=False)
    criado_em = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    atualizado_por = db.Column(db.String(100))
    atualizado_em = db.Column(db.DateTime)


class CronogramaItem(db.Model):
    """Marco do cronograma anual (um mês). Toda criação, edição e exclusão é auditada."""
    __tablename__ = 'cronograma_item'

    id = db.Column(db.Integer, primary_key=True)
    ano = db.Column(db.Integer, nullable=False, index=True)
    mes = db.Column(db.Integer, nullable=False)
    titulo = db.Column(db.String(150), nullable=False)
    descricao = db.Column(db.String(500))
    responsavel = db.Column(db.String(100))
    status = db.Column(db.String(15), nullable=False, default='planejado')
    criado_por = db.Column(db.String(100), nullable=False)
    criado_em = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    atualizado_por = db.Column(db.String(100))
    atualizado_em = db.Column(db.DateTime)
