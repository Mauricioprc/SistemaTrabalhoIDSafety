from datetime import datetime, timedelta

from flask import Blueprint, flash, redirect, render_template, request, url_for

from app.auditoria import registrar, restaurar
from app.extensions import db
from app.models import RegistroAcao
from app.permissoes import exigir

bp = Blueprint('auditoria', __name__)
POR_PAGINA = 50


def _data(texto):
    try:
        return datetime.strptime(texto, '%Y-%m-%d')
    except (TypeError, ValueError):
        return None


@bp.get('/auditoria')
def auditoria():
    exigir('auditoria')
    consulta = RegistroAcao.query
    filtros = {chave: request.args.get(chave, '').strip() for chave in ('usuario', 'acao', 'entidade', 'de', 'ate')}
    if filtros['usuario']:
        consulta = consulta.filter(RegistroAcao.usuario == filtros['usuario'])
    if filtros['acao']:
        consulta = consulta.filter(RegistroAcao.acao == filtros['acao'])
    if filtros['entidade']:
        consulta = consulta.filter(RegistroAcao.entidade == filtros['entidade'])
    if _data(filtros['de']):
        consulta = consulta.filter(RegistroAcao.momento >= _data(filtros['de']))
    if _data(filtros['ate']):
        consulta = consulta.filter(RegistroAcao.momento < _data(filtros['ate']) + timedelta(days=1))
    pagina = consulta.order_by(RegistroAcao.id.desc()).paginate(
        page=request.args.get('pagina', 1, type=int), per_page=POR_PAGINA, error_out=False)
    opcoes = {
        'usuarios': [u for (u,) in db.session.query(RegistroAcao.usuario).distinct().order_by(RegistroAcao.usuario)],
        'acoes': [a for (a,) in db.session.query(RegistroAcao.acao).distinct().order_by(RegistroAcao.acao)],
        'entidades': [e for (e,) in db.session.query(RegistroAcao.entidade).distinct().order_by(RegistroAcao.entidade) if e],
    }
    return render_template('auditoria.html', pagina=pagina, filtros=filtros, opcoes=opcoes)


@bp.post('/auditoria/<int:registro_id>/restaurar')
def restaurar_registro(registro_id):
    exigir('auditoria')
    registro = db.get_or_404(RegistroAcao, registro_id)
    try:
        restaurar(registro)
    except ValueError as erro:
        flash(str(erro), 'danger')
        return redirect(url_for('auditoria.auditoria'))
    db.session.commit()
    flash('Item restaurado.', 'success')
    return redirect(url_for('auditoria.auditoria'))
