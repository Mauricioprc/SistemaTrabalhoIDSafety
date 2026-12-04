import hmac
import os

from flask import Blueprint, flash, redirect, render_template, request, session, url_for

bp = Blueprint('auth', __name__)


def _credenciais_validas(usuario, senha, perfil='AUTH'):
    auth_usuario = os.environ.get(f'{perfil}_USER', '')
    auth_senha = os.environ.get(f'{perfil}_PASSWORD', '')
    if not auth_usuario or not auth_senha:
        return False
    usuario_ok = hmac.compare_digest((usuario or '').encode(), auth_usuario.encode())
    senha_ok = hmac.compare_digest((senha or '').encode(), auth_senha.encode())
    return usuario_ok and senha_ok


@bp.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        usuario = request.form.get('usuario', '')
        senha = request.form.get('senha', '')
        administrador = _credenciais_validas(usuario, senha)
        comercial = usuario != os.environ.get('AUTH_USER') and _credenciais_validas(
            usuario, senha, 'AUTH_COMERCIAL',
        )
        if administrador or comercial:
            session.clear()
            session['autenticado'] = True
            session['usuario'] = request.form['usuario']
            session['administrador'] = administrador
            session.permanent = True
            destino = request.args.get('next') or url_for('dashboard.dashboard')
            return redirect(destino)
        flash('Usuário ou senha inválidos.', 'danger')

    return render_template('login.html')


@bp.route('/logout')
def logout():
    session.clear()
    flash('Você saiu do sistema.', 'info')
    return redirect(url_for('auth.login'))
