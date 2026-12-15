"""Registro das importações de relatórios.

A tela de Importação usa estes registros para mostrar quando cada relatório foi
importado, por quem e se a última tentativa falhou. Não é auditoria: nada além
das importações é gravado.
"""
from flask import g, has_request_context

from app.extensions import db
from app.models import RegistroAcao


def registrar_importacao(acao, entidade, resumo=None, depois=None, resultado='ok', entidade_id=None):
    """Adiciona o registro à sessão; quem chama faz o commit."""
    usuario = g.get('usuario') if has_request_context() else None
    registro = RegistroAcao(
        usuario=(usuario.nome if usuario else 'sistema')[:100],
        usuario_id=usuario.id if usuario else None,
        acao=acao, entidade=entidade,
        entidade_id=None if entidade_id is None else str(entidade_id),
        resumo=(resumo or '')[:300] or None, depois=depois, resultado=resultado,
    )
    db.session.add(registro)
    return registro
