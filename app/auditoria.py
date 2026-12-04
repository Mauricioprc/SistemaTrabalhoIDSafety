from flask import g, has_request_context
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.models import AlteracaoOperacional, Proposta, Tarefa


@event.listens_for(Session, 'before_flush')
def registrar_alteracoes(sessao, contexto, instancias):
    if not has_request_context() or g.get('usuario') is None:
        return
    for acao, registros in (
        ('criou', sessao.new), ('alterou', sessao.dirty), ('excluiu', sessao.deleted),
    ):
        for registro in registros:
            if not isinstance(registro, (Proposta, Tarefa)):
                continue
            if acao == 'alterou' and not sessao.is_modified(registro, include_collections=False):
                continue
            if acao == 'criou':
                sessao.info.setdefault('auditoria_novos', []).append((g.usuario.id, registro))
                continue
            sessao.add(AlteracaoOperacional(
                usuario_id=g.usuario.id, entidade=registro.__tablename__,
                registro_id=registro.id, acao=acao,
            ))


@event.listens_for(Session, 'after_flush_postexec')
def registrar_novos(sessao, contexto):
    for usuario_id, registro in sessao.info.pop('auditoria_novos', []):
        sessao.add(AlteracaoOperacional(usuario_id=usuario_id, entidade=registro.__tablename__,
                                       registro_id=registro.id, acao='criou'))


@event.listens_for(Session, 'after_rollback')
def limpar_pendencias(sessao):
    sessao.info.pop('auditoria_novos', None)
