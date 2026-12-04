import os
from hashlib import sha256
from time import time

import click
from flask import Blueprint, current_app, flash, redirect, render_template, request, session, url_for
from sqlalchemy import case
from sqlalchemy.dialects.sqlite import insert
from werkzeug.security import check_password_hash, generate_password_hash

from app.extensions import db
from app.models import Usuario
from app.models.usuario import TentativaLogin
from app.seguranca import destino_interno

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


def _reservar_tentativa():
    janela_segundos = current_app.config['LOGIN_JANELA_SEGUNDOS']
    janela = int(time()) // janela_segundos
    chave = sha256((request.remote_addr or 'desconhecido').encode()).hexdigest()
    registro = insert(TentativaLogin).values(chave=chave, janela=janela, quantidade=1)
    registro = registro.on_conflict_do_update(
        index_elements=[TentativaLogin.chave],
        set_={
            'janela': janela,
            'quantidade': case(
                (TentativaLogin.janela == janela, TentativaLogin.quantidade + 1), else_=1,
            ),
        },
    ).returning(TentativaLogin.quantidade)
    quantidade = db.session.execute(registro).scalar_one()
    TentativaLogin.query.filter(TentativaLogin.janela < janela - 1).delete()
    db.session.commit()
    return quantidade <= current_app.config['LOGIN_MAX_TENTATIVAS'], janela_segundos - int(time()) % janela_segundos


@bp.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        permitida, espera = _reservar_tentativa()
        if not permitida:
            flash('Limite de tentativas atingido. Tente novamente mais tarde.', 'warning')
            return render_template('login.html'), 429, {'Retry-After': str(espera)}
        nome = request.form.get('usuario', '').strip()
        senha = request.form.get('senha', '')
        usuario = Usuario.query.filter_by(nome=nome).first()
        senha_hash = usuario.senha_hash if usuario else HASH_SEM_USUARIO
        if check_password_hash(senha_hash, senha) and usuario and usuario.ativo:
            session.clear()
            session['usuario_id'] = usuario.id
            session.permanent = True
            destino = destino_interno(request.args.get('next')) or url_for('dashboard.dashboard')
            return redirect(destino)
        flash('Usuário ou senha inválidos.', 'danger')
    return render_template('login.html')


@bp.post('/logout')
def logout():
    session.clear()
    flash('Você saiu do sistema.', 'info')
    return redirect(url_for('auth.login'))
