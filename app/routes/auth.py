import os

import click
from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from app.extensions import db
from app.models import Usuario

bp = Blueprint('auth', __name__)
HASH_SEM_USUARIO = generate_password_hash(os.urandom(32).hex())


@bp.cli.command('migrar-usuarios')
@click.option('--admin', envvar='AUTH_USER', prompt='Nome do administrador')
@click.option('--senha-admin', envvar='AUTH_PASSWORD', prompt=True, hide_input=True, confirmation_prompt=True)
@click.option('--comercial', envvar='AUTH_COMERCIAL_USER', prompt='Nome do comercial')
@click.option('--senha-comercial', envvar='AUTH_COMERCIAL_PASSWORD', prompt=True, hide_input=True, confirmation_prompt=True)
def migrar_usuarios(admin, senha_admin, comercial, senha_comercial):
    """Provisiona os dois logins individuais a partir das credenciais existentes."""
    admin, comercial = admin.strip(), comercial.strip()
    if not admin or not comercial or admin == comercial or not senha_admin or not senha_comercial:
        raise click.ClickException('Informe dois usuários distintos e suas senhas')
    if Usuario.query.first() is not None:
        raise click.ClickException('Já existem usuários. Nenhuma credencial foi alterada.')
    for nome, senha, papel in ((admin, senha_admin, 'admin'), (comercial, senha_comercial, 'comercial')):
        usuario = Usuario(nome=nome, papel=papel, ativo=True)
        usuario.definir_senha(senha)
        db.session.add(usuario)
    db.session.commit()
    click.echo('Dois usuários individuais cadastrados.')


@bp.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        nome = request.form.get('usuario', '').strip()
        senha = request.form.get('senha', '')
        usuario = Usuario.query.filter_by(nome=nome).first()
        senha_hash = usuario.senha_hash if usuario else HASH_SEM_USUARIO
        if check_password_hash(senha_hash, senha) and usuario and usuario.ativo:
            session.clear()
            session['usuario_id'] = usuario.id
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
