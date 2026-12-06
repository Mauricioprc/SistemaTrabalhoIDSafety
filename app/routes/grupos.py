from flask import Blueprint, render_template, request

from app.permissoes import exigir
from app.services.grupos import raizes_em_varios_grupos, resumo_grupos

bp = Blueprint('grupos', __name__)


@bp.get('/grupos')
def grupos():
    """Consulta dos grupos como vêm da Curva ABC. Não altera nada: correções são no sistema da ID."""
    exigir('ver')
    busca = request.args.get('busca', '').strip()
    return render_template('grupos.html', itens=resumo_grupos(busca), busca=busca,
                           conflitos=raizes_em_varios_grupos())
