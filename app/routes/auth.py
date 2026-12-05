import os
from hashlib import sha256
from time import time

import click
from flask.cli import AppGroup
from flask import Blueprint, current_app, g, flash, redirect, render_template, request, session, url_for
from sqlalchemy import case
from sqlalchemy.dialects.sqlite import insert
from werkzeug.security import check_password_hash, generate_password_hash

from app.extensions import db
from app.models import Usuario
from app.models.usuario import TentativaLogin
from app.auditoria import registrar, registrar_agora
from app.seguranca import POLITICA_SENHA, destino_interno, validar_senha

bp = Blueprint('auth', __name__)
HASH_SEM_USUARIO = generate_password_hash(os.urandom(32).hex())


def _criar_usuario(nome, senha):
    nome = (nome or '').strip()
    if not nome:
        raise click.ClickException('Informe o nome de usuário.')
    erro = validar_senha(senha, nome)
    if erro:
        raise click.ClickException(erro)
    if Usuario.query.filter_by(nome=nome).first():
        raise click.ClickException(f'O usuário "{nome}" já existe.')
    usuario = Usuario(nome=nome, ativo=True)
    usuario.definir_senha(senha)
    db.session.add(usuario)
    registrar('usuario_criado', entidade='usuario', resumo=f'Conta criada: {nome}', usuario='cli')
    db.session.commit()


usuarios_cli = AppGroup('usuarios', help='Gerencia as contas de acesso (todas com os mesmos poderes).')


@usuarios_cli.command('criar')
@click.argument('nome')
@click.option('--senha', prompt=True, hide_input=True, confirmation_prompt=True,
              help='Se omitida, é pedida sem eco. Nunca coloque a senha em arquivo ou commit.')
def criar_usuario(nome, senha):
    """Cria uma conta. Política: """ + POLITICA_SENHA + """."""
    _criar_usuario(nome, senha)
    click.echo(f'Conta "{nome.strip()}" criada.')


@usuarios_cli.command('redefinir')
@click.argument('nome')
@click.option('--senha', prompt=True, hide_input=True, confirmation_prompt=True)
def redefinir_usuario(nome, senha):
    """Troca a senha de uma conta existente."""
    usuario = Usuario.query.filter_by(nome=nome.strip()).first()
    if usuario is None:
        raise click.ClickException('Usuário não encontrado.')
    erro = validar_senha(senha, usuario.nome)
    if erro:
        raise click.ClickException(erro)
    usuario.definir_senha(senha)
    registrar('senha_redefinida', entidade='usuario', entidade_id=usuario.id,
              resumo=f'Senha redefinida por linha de comando: {usuario.nome}', usuario='cli')
    db.session.commit()
    click.echo('Senha redefinida.')


@usuarios_cli.command('ativar')
@click.argument('nome')
@click.option('--desativar', is_flag=True, help='Desativa em vez de ativar.')
def ativar_usuario(nome, desativar):
    """Ativa ou desativa uma conta (nunca apaga: o histórico de ações continua ligado a ela)."""
    usuario = Usuario.query.filter_by(nome=nome.strip()).first()
    if usuario is None:
        raise click.ClickException('Usuário não encontrado.')
    usuario.ativo = not desativar
    registrar('usuario_desativado' if desativar else 'usuario_ativado', entidade='usuario',
              entidade_id=usuario.id, resumo=usuario.nome, usuario='cli')
    db.session.commit()
    click.echo('Conta desativada.' if desativar else 'Conta ativada.')


@usuarios_cli.command('listar')
def listar_usuarios():
    """Lista contas (sem senhas)."""
    for usuario in Usuario.query.order_by(Usuario.nome):
        click.echo(f"{usuario.nome}\t{'ativo' if usuario.ativo else 'inativo'}")


bp.cli.add_command(usuarios_cli)


@bp.cli.command('migrar-usuarios')
@click.option('--admin', envvar='AUTH_USER', prompt='Primeiro usuário')
@click.option('--senha-admin', envvar='AUTH_PASSWORD', prompt=True, hide_input=True, confirmation_prompt=True)
@click.option('--comercial', envvar='AUTH_COMERCIAL_USER', prompt='Segundo usuário')
@click.option('--senha-comercial', envvar='AUTH_COMERCIAL_PASSWORD', prompt=True, hide_input=True,
              confirmation_prompt=True)
def migrar_usuarios(admin, senha_admin, comercial, senha_comercial):
    """Provisiona os dois logins individuais (mesmos poderes) a partir das credenciais existentes."""
    admin, comercial = admin.strip(), comercial.strip()
    if not admin or not comercial or admin == comercial:
        raise click.ClickException('Informe dois usuários distintos.')
    if Usuario.query.first() is not None:
        raise click.ClickException('Já existem usuários. Nenhuma credencial foi alterada.')
    for nome, senha in ((admin, senha_admin), (comercial, senha_comercial)):
        erro = validar_senha(senha, nome)
        if erro:
            raise click.ClickException(f'{nome}: {erro} Use "flask auth usuarios criar".')
    for nome, senha in ((admin, senha_admin), (comercial, senha_comercial)):
        _criar_usuario(nome, senha)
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
            registrar_agora('login_bloqueado', resumo='Limite de tentativas atingido', resultado='negado')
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
            g.usuario = usuario
            registrar_agora('login', entidade='usuario', entidade_id=usuario.id, resumo='Login realizado')
            destino = destino_interno(request.args.get('next')) or url_for('dashboard.dashboard')
            return redirect(destino)
        # Só grava o nome digitado se for uma conta real (evita registrar senha digitada no campo errado).
        registrar_agora('login_falhou', entidade='usuario', resultado='negado',
                        resumo=f'Tentativa de login para {nome}' if usuario else 'Tentativa de login (usuário desconhecido)',
                        usuario=nome if usuario else 'desconhecido')
        flash('Usuário ou senha inválidos.', 'danger')
    return render_template('login.html')


@bp.post('/logout')
def logout():
    if g.get('usuario') is not None:
        registrar_agora('logout', entidade='usuario', entidade_id=g.usuario.id, resumo='Logout')
    session.clear()
    flash('Você saiu do sistema.', 'info')
    return redirect(url_for('auth.login'))


@bp.route('/conta/senha', methods=['GET', 'POST'])
def trocar_senha():
    if request.method == 'POST':
        atual = request.form.get('senha_atual', '')
        nova = request.form.get('nova_senha', '')
        confirma = request.form.get('confirma_senha', '')
        erro = None
        if not g.usuario.verifica_senha(atual):
            erro = 'A senha atual está incorreta.'
        elif nova != confirma:
            erro = 'A confirmação não confere com a nova senha.'
        else:
            erro = validar_senha(nova, g.usuario.nome)
        if erro:
            registrar_agora('senha_troca_falhou', entidade='usuario', entidade_id=g.usuario.id,
                            resumo='Tentativa de troca de senha recusada', resultado='negado')
            flash(erro, 'danger')
        else:
            g.usuario.definir_senha(nova)
            registrar('senha_trocada', entidade='usuario', entidade_id=g.usuario.id, resumo='Senha trocada pelo próprio usuário')
            db.session.commit()
            flash('Senha alterada.', 'success')
            return redirect(url_for('dashboard.dashboard'))
    return render_template('conta_senha.html', politica=POLITICA_SENHA)
