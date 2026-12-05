from datetime import datetime

from sqlalchemy import DDL, event

from app.extensions import db

# Travas no próprio banco: nenhum UPDATE/DELETE em registro_acao passa, nem por
# SQL direto ou query.delete() (que não dispara eventos do ORM).
SQL_TRAVAS = (
    "CREATE TRIGGER IF NOT EXISTS registro_acao_sem_update BEFORE UPDATE ON registro_acao "
    "BEGIN SELECT RAISE(ABORT, 'registro_acao é somente de acréscimo'); END",
    "CREATE TRIGGER IF NOT EXISTS registro_acao_sem_delete BEFORE DELETE ON registro_acao "
    "BEGIN SELECT RAISE(ABORT, 'registro_acao é somente de acréscimo'); END",
)


class RegistroAcao(db.Model):
    """Registro de auditoria. Somente de acréscimo."""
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
    referencia_id = db.Column(db.Integer, index=True)  # ex.: registro excluído que foi restaurado


@event.listens_for(RegistroAcao, 'before_update')
@event.listens_for(RegistroAcao, 'before_delete')
def _bloquear_alteracao(*_args):
    raise RuntimeError('registro_acao é somente de acréscimo')


for _sql in SQL_TRAVAS:
    event.listen(RegistroAcao.__table__, 'after_create', DDL(_sql))
