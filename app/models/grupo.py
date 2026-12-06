from app.extensions import db


class GrupoEconomico(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    codigo = db.Column(db.String(50), unique=True, nullable=False)
    nome = db.Column(db.String(200), nullable=False)
    janela_inicio = db.Column(db.Date)
    janela_fim = db.Column(db.Date)
    classe = db.Column(db.String(1))
    # Total que o CSV da Curva ABC traz para este grupo (sem origens mescladas).
    # total_vendas_centavos = próprio + próprios dos descendentes mesclados; é
    # sempre recalculado a partir daqui (services.grupos.recalcular_totais_grupos).
    total_proprio_centavos = db.Column(db.Integer)
    total_vendas_centavos = db.Column(db.Integer)
    percentual_individual = db.Column(db.Float)
    percentual_acumulado = db.Column(db.Float)
    # Quando preenchido, este grupo foi mesclado em outro (mesma empresa com grafia
    # diferente no CSV, ou mesmo grupo econômico sob outra razão social). A linha
    # é mantida para auditoria/histórico; o faturamento já foi somado no destino.
    mesclado_em_id = db.Column(db.Integer, db.ForeignKey('grupo_economico.id'))
    mesclado_em = db.relationship('GrupoEconomico', remote_side=[id])


class RevisaoRaizCnpj(db.Model):
    raiz = db.Column(db.String(8), primary_key=True)
    grupos_candidatos = db.Column(db.JSON, nullable=False)
    grupo_escolhido_id = db.Column(db.Integer, db.ForeignKey('grupo_economico.id'))
    revisado_por = db.Column(db.String(100))
