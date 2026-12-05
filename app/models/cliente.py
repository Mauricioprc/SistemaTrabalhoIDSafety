from datetime import datetime

from sqlalchemy.orm import validates

from app.extensions import db


class Cliente(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    razao_social = db.Column(db.String(150), nullable=False)
    cnpj = db.Column(db.String(20), unique=True)
    tipo_documento = db.Column(db.String(4))
    origem = db.Column(db.String(20))
    cadastro_validado_em = db.Column(db.DateTime)
    canal = db.Column(db.String(3))
    grupo_id = db.Column(db.Integer, db.ForeignKey('grupo_economico.id'), index=True)
    origem_vinculo = db.Column(db.String(25), nullable=False, default='individual_sem_grupo')
    grupo = db.relationship('GrupoEconomico', foreign_keys=[grupo_id])
    # Grupo em que o CSV da Curva ABC colocou o cliente, antes de seguir mesclagens.
    # Para origem 'abc_explicito', grupo_id = grupo_final(grupo_abc_id).
    grupo_abc_id = db.Column(db.Integer, db.ForeignKey('grupo_economico.id'))
    segmento_id = db.Column(db.Integer, db.ForeignKey('segmento.id'))
    segmento_status = db.Column(db.String(10))
    segmento_validado_por = db.Column(db.String(100))
    segmento_validado_em = db.Column(db.DateTime)
    segmento = db.relationship('Segmento')
    emails_cobranca = db.Column(db.Text)
    telefone = db.Column(db.String(50))
    vendedor = db.Column(db.String(100))
    data_atualizacao = db.Column(db.DateTime, default=datetime.utcnow)
    # Data em que o Cliente foi criado no sistema (setada só na criação, pelos
    # importadores de Empresas/Propostas). NULL para os registros que já
    # existiam antes desse campo — nunca inferida/backfilled, pois não há
    # como saber a data real de cadastro deles.
    data_cadastro = db.Column(db.DateTime, nullable=True)

    # Derivado pelo services/priorizacao.py a cada importação — não é fonte de verdade.
    score_prioridade = db.Column(db.Integer, default=0)
    motivo_prioridade = db.Column(db.Text)

    propostas = db.relationship('Proposta', backref='cliente', lazy=True, cascade="all, delete-orphan")
    indicador_retencao = db.relationship('IndicadorRetencao', backref='cliente', lazy=True,
                                          uselist=False, cascade="all, delete-orphan")
    notas_nps = db.relationship('NotaNPS', backref='cliente', lazy=True,
                                 cascade="all, delete-orphan", order_by='NotaNPS.importado_em.desc()')
    classes_abc = db.relationship('ClasseABC', backref='cliente', lazy=True,
                                   cascade="all, delete-orphan",
                                   order_by='ClasseABC.trimestre_referencia.desc()')

    @validates('cnpj')
    def identificar_documento(self, _chave, documento):
        self.tipo_documento = {11: 'CPF', 14: 'CNPJ'}.get(len(documento or ''))
        return documento

    @property
    def cadastro_pendente(self):
        return self.origem == 'pedido_venda' and self.cadastro_validado_em is None

    @property
    def status_cobranca(self):
        """Calculado a partir das propostas: Pendente > Ok."""
        if any(p.status_cobranca == 'Pendente' for p in self.propostas):
            return 'Pendente'
        return 'Ok'

    @property
    def valor_pendente(self):
        return sum(p.valor for p in self.propostas if p.status_cobranca == 'Pendente')

    @property
    def dias_parado_maximo(self):
        pendentes = [p.dias_parado for p in self.propostas if p.status_cobranca == 'Pendente']
        return max(pendentes) if pendentes else 0

    @property
    def qtd_pendentes(self):
        return sum(1 for p in self.propostas if p.status_cobranca == 'Pendente')

    @property
    def classe_abc_atual(self):
        return self.classes_abc[0] if self.classes_abc else None

    @property
    def nota_nps_mais_recente(self):
        return self.notas_nps[0] if self.notas_nps else None

    @property
    def tendencia_nps(self):
        """Compara as 2 notas mais recentes (notas_nps já vem ordenada por
        importado_em desc). None com 0 ou 1 nota — não dá pra ter tendência."""
        if len(self.notas_nps) < 2:
            return None
        mais_recente, anterior = self.notas_nps[0], self.notas_nps[1]
        if mais_recente.nota > anterior.nota:
            return 'subindo'
        if mais_recente.nota < anterior.nota:
            return 'caindo'
        return 'estavel'

    @property
    def tendencia_classe_abc(self):
        """Compara as 2 classificações ABC mais recentes (classes_abc já vem
        ordenada por trimestre_referencia desc), na ordem A > B > C. None com
        0 ou 1 classificação, ou se alguma classe for um valor inesperado."""
        if len(self.classes_abc) < 2:
            return None
        ordem = {'A': 3, 'B': 2, 'C': 1}
        rank_atual = ordem.get(self.classes_abc[0].classe)
        rank_anterior = ordem.get(self.classes_abc[1].classe)
        if rank_atual is None or rank_anterior is None:
            return None
        if rank_atual > rank_anterior:
            return 'subindo'
        if rank_atual < rank_anterior:
            return 'caindo'
        return 'estavel'


class Contato(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nome = db.Column(db.String(100), nullable=False)
    cargo = db.Column(db.String(50))
    telefone = db.Column(db.String(20))
    email = db.Column(db.String(100))
    unidade_id = db.Column(db.Integer, db.ForeignKey('unidade.id'), nullable=False)
