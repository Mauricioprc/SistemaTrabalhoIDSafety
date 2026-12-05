import os

from flask import Blueprint, current_app, flash, redirect, send_file, url_for

from app.auditoria import registrar_agora
from app.permissoes import exigir
from app.services.backup import arquivo_sqlite_da_uri

bp = Blueprint('dashboard', __name__)


@bp.route('/')
def dashboard():
    """Raiz do sistema — aponta direto pra Propostas Paradas (/cobranca), a
    única tela de "o que fazer agora". Sem dashboard genérico misturando
    métricas de várias áreas."""
    return redirect(url_for('cobranca.cobranca'))


@bp.post('/backup')
def backup():
    exigir('backup')
    try:
        db_file = arquivo_sqlite_da_uri(current_app.config['SQLALCHEMY_DATABASE_URI'], current_app.instance_path)
    except ValueError as erro:
        registrar_agora('backup', entidade='banco', resumo=str(erro), resultado='erro')
        flash(str(erro), 'danger')
        return redirect(url_for('dashboard.dashboard'))
    if not os.path.isfile(db_file):
        registrar_agora('backup', entidade='banco', resumo='Arquivo do banco não encontrado', resultado='erro')
        flash('Erro: Banco de dados não encontrado.', 'danger')
        return redirect(url_for('dashboard.dashboard'))
    from datetime import datetime
    data_hoje = datetime.now().strftime('%Y-%m-%d')
    registrar_agora('backup', entidade='banco', resumo='Download do backup do banco')
    return send_file(db_file, as_attachment=True, download_name=f'backup_sistema_{data_hoje}.db')
