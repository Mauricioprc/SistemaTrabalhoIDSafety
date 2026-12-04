from app.extensions import db


class GrupoEconomico(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    codigo = db.Column(db.String(50), unique=True, nullable=False)
    nome = db.Column(db.String(200), nullable=False)
    janela_inicio = db.Column(db.Date)
    janela_fim = db.Column(db.Date)
    classe = db.Column(db.String(1))
    total_vendas_centavos = db.Column(db.Integer)
    percentual_individual = db.Column(db.Float)
    percentual_acumulado = db.Column(db.Float)


class RevisaoRaizCnpj(db.Model):
    raiz = db.Column(db.String(8), primary_key=True)
    grupos_candidatos = db.Column(db.JSON, nullable=False)
    grupo_escolhido_id = db.Column(db.Integer, db.ForeignKey('grupo_economico.id'))
    revisado_por = db.Column(db.String(100))
