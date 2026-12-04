from datetime import date, datetime

from app.extensions import db


class IndicadorRetencao(db.Model):
    """1 por Cliente — sobrescrito a cada importação de Retenção."""
    id = db.Column(db.Integer, primary_key=True)
    cliente_id = db.Column(db.Integer, db.ForeignKey('cliente.id'), nullable=False, unique=True)
    frequencia_compra = db.Column(db.String(30))
    classificacao = db.Column(db.String(30))          # ex: "★★", "Em análise"
    dias_desde_ultimo_pedido = db.Column(db.Integer)
    gauge = db.Column(db.String(20))
    ira_cair = db.Column(db.Boolean)
    previsao_queda = db.Column(db.Date, nullable=True)
    atualizado_em = db.Column(db.DateTime, default=datetime.utcnow)
    frequencia_compra_dias = db.Column(db.Integer)
    classificacao_estrelas = db.Column(db.Integer)
    data_conversao = db.Column(db.Date)
    primeiro_pedido_ciclo = db.Column(db.Date)
    segundo_pedido_ciclo = db.Column(db.Date)
    terceiro_pedido_ciclo = db.Column(db.Date)
    quarto_pedido_ciclo = db.Column(db.Date)
    gauge_percentual = db.Column(db.Numeric(8, 2))

    @property
    def termometro(self):
        gauge = self.gauge_percentual
        if gauge is None:
            return None
        if gauge >= 100:
            return 'preto'
        if gauge > 60:
            return 'vermelho'
        if gauge > 30:
            return 'amarelo'
        return 'verde'

    def risco_queda_em(self, referencia):
        if self.ira_cair is not None:
            return self.ira_cair
        return self.termometro in ('vermelho', 'preto') or (
            self.previsao_queda is not None and self.previsao_queda <= referencia
        )

    @property
    def risco_queda(self):
        return self.risco_queda_em(date.today())


class NotaNPS(db.Model):
    """N por Cliente — histórico acumulado, nunca sobrescreve."""
    id = db.Column(db.Integer, primary_key=True)
    cliente_id = db.Column(db.Integer, db.ForeignKey('cliente.id'), nullable=False)
    nota = db.Column(db.Integer, nullable=False)
    comentario = db.Column(db.Text, nullable=True)
    importado_em = db.Column(db.DateTime, default=datetime.utcnow)


class ClasseABC(db.Model):
    """1 por Cliente por trimestre."""
    id = db.Column(db.Integer, primary_key=True)
    cliente_id = db.Column(db.Integer, db.ForeignKey('cliente.id'), nullable=False)
    classe = db.Column(db.String(1))                  # A/B/C
    total_vendas = db.Column(db.Float)
    percentual_individual = db.Column(db.Float)
    percentual_acumulado = db.Column(db.Float)
    trimestre_referencia = db.Column(db.String(10))    # ex: "2026-Q3"

    janela_inicio = db.Column(db.Date)
    janela_fim = db.Column(db.Date)
    importado_em = db.Column(db.DateTime)

    __table_args__ = (
        db.UniqueConstraint('cliente_id', 'trimestre_referencia', name='uq_classe_abc_cliente_trimestre'),
    )


class RazaoSocialAlias(db.Model):
    """Resolve o problema de Curva ABC não ter CNPJ: guarda a razão social
    exatamente como veio na planilha e o Cliente que ela representa (quando
    já resolvido, seja automaticamente pelo matching ou manualmente)."""
    id = db.Column(db.Integer, primary_key=True)
    razao_social_planilha = db.Column(db.String(200), nullable=False, unique=True)
    cliente_id = db.Column(db.Integer, db.ForeignKey('cliente.id'), nullable=True)
    resolvido_manualmente = db.Column(db.Boolean, default=False)

    # Por que está pendente: 'sem_match' (0 candidatos) ou 'ambiguo' (2+
    # candidatos com a mesma razão social normalizada). Nulo quando já
    # resolvido (cliente_id preenchido).
    motivo_pendencia = db.Column(db.String(20), nullable=True)
    # IDs dos Cliente candidatos quando motivo_pendencia == 'ambiguo',
    # serializados como "1,2,3" (lista simples, não justifica uma tabela à parte).
    candidatos_ambiguos_ids = db.Column(db.Text, nullable=True)

    # Dados da linha da Curva ABC mais recente para essa razão social, mantidos
    # aqui enquanto o alias está pendente para que, ao resolver manualmente,
    # o ClasseABC correspondente possa ser criado sem precisar reimportar.
    classe_pendente = db.Column(db.String(1))
    total_vendas_pendente = db.Column(db.Float)
    percentual_individual_pendente = db.Column(db.Float)
    percentual_acumulado_pendente = db.Column(db.Float)
    trimestre_referencia_pendente = db.Column(db.String(10))

    janela_inicio_pendente = db.Column(db.Date)
    janela_fim_pendente = db.Column(db.Date)
    importado_em_pendente = db.Column(db.DateTime)

    cliente = db.relationship('Cliente', foreign_keys=[cliente_id])

    @property
    def candidatos_ambiguos(self):
        if not self.candidatos_ambiguos_ids:
            return []
        from app.models.cliente import Cliente
        ids = [int(i) for i in self.candidatos_ambiguos_ids.split(',') if i]
        return Cliente.query.filter(Cliente.id.in_(ids)).all()
