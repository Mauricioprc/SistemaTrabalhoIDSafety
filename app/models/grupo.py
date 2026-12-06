from app.extensions import db


class GrupoEconomico(db.Model):
    """Grupo econômico exatamente como vem na Curva ABC por grupo do sistema da ID.
    Total, classe e percentuais são os do CSV; grupo que não veio na última importação
    fica sem total/classe (correções de grupo são feitas no sistema da ID)."""
    id = db.Column(db.Integer, primary_key=True)
    codigo = db.Column(db.String(50), unique=True, nullable=False)
    nome = db.Column(db.String(200), nullable=False)
    janela_inicio = db.Column(db.Date)
    janela_fim = db.Column(db.Date)
    classe = db.Column(db.String(1))
    total_vendas_centavos = db.Column(db.Integer)
    percentual_individual = db.Column(db.Float)
    percentual_acumulado = db.Column(db.Float)
