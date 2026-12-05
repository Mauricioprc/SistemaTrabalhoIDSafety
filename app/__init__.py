import filecmp
import os
import secrets
import warnings
from pathlib import Path

import click
from dotenv import load_dotenv
from flask import Flask, abort, flash, g, redirect, request, session, url_for

from app.extensions import db, migrate
from app.seguranca import csrf_token, validar_csrf
from app.utils.formatters import formatar_cnpj, formatar_moeda, link_whatsapp

# Carrega variáveis de app/../.env se o arquivo existir (dev local). Em
# produção normalmente as variáveis já vêm do ambiente real (painel do
# PythonAnywhere, systemd, etc.) — load_dotenv() não sobrescreve o que já
# estiver setado no processo, então isso é seguro nos dois casos. Se o
# arquivo não existir, não faz nada (sem erro).
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(__file__)), '.env'))


def _resolver_secret_key():
    """SECRET_KEY vem de variável de ambiente. Em dev (FLASK_DEBUG=1) cai
    para uma chave aleatória gerada na hora — troca a cada restart, então
    sessões/flash não sobrevivem a um reload, mas isso não trava o dev local
    sem configurar nada. Em produção (FLASK_DEBUG não setado/false) a
    ausência de SECRET_KEY é um erro explícito: nunca sobe com uma chave
    hardcoded ou adivinhada."""
    secret_key = os.environ.get('SECRET_KEY')
    if secret_key:
        return secret_key

    debug = os.environ.get('FLASK_DEBUG', '').lower() in ('1', 'true', 'yes')
    if debug:
        warnings.warn(
            'SECRET_KEY não definida — usando chave aleatória temporária (só '
            'para dev). Defina a variável de ambiente SECRET_KEY antes de ir '
            'para produção.', RuntimeWarning)
        return secrets.token_hex(32)

    raise RuntimeError(
        'SECRET_KEY não definida. Configure a variável de ambiente SECRET_KEY '
        '(ex: python -c "import secrets; print(secrets.token_hex(32))") antes '
        'de rodar fora de FLASK_DEBUG=1.')


def create_app(config_overrides=None):
    """`config_overrides` é aplicado ANTES de `db.init_app(app)` — o
    Flask-SQLAlchemy lê SQLALCHEMY_DATABASE_URI já em init_app, então
    sobrescrever app.config depois de chamar create_app() não isola nada
    (foi exatamente isso que causou um data loss no banco de dev: os testes
    trocavam a URI depois do fato e acabavam batendo no arquivo real). Testes
    devem sempre passar config_overrides={'SQLALCHEMY_DATABASE_URI': ...}
    aqui, nunca mutar app.config após o retorno desta função."""
    app = Flask(__name__,
                template_folder=os.path.join(os.path.dirname(os.path.dirname(__file__)), 'templates'),
                static_folder=os.path.join(os.path.dirname(os.path.dirname(__file__)), 'static'))
    app.secret_key = _resolver_secret_key()
    app.config.update(
        SESSION_COOKIE_SECURE=True,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE='Lax',
        PERMANENT_SESSION_LIFETIME=8 * 60 * 60,
        WTF_CSRF_ENABLED=True,
        LOGIN_MAX_TENTATIVAS=5,
        LOGIN_JANELA_SEGUNDOS=15 * 60,
    )
    if os.environ.get('FLASK_DEBUG', '').lower() in ('1', 'true', 'yes'):
        app.config['SESSION_COOKIE_SECURE'] = False

    ENDPOINTS_PUBLICOS = {'auth.login', 'static'}

    @app.before_request
    def exigir_autenticacao():
        if request.endpoint == 'static':
            partes = Path(request.view_args['filename']).parts
            if 'pedidos_pdfs' in partes:
                abort(404)
        if request.endpoint in ENDPOINTS_PUBLICOS:
            return None
        usuario_id = session.get('usuario_id')
        g.usuario = db.session.get(models.Usuario, usuario_id) if usuario_id is not None else None
        if g.usuario is None or not g.usuario.ativo:
            if usuario_id is not None:
                session.clear()
            return redirect(url_for('auth.login', next=request.path))

    basedir = os.path.abspath(os.path.dirname(os.path.dirname(__file__)))
    app.config['BASEDIR'] = basedir
    app.config['SQLALCHEMY_DATABASE_URI'] = (
        os.environ.get('SQLALCHEMY_DATABASE_URI')
        or 'sqlite:///' + os.path.join(basedir, 'raizen_gestao.db'))
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

    app.config['PASTA_PDFS'] = os.path.join(basedir, 'instance', 'pedidos_pdfs')

    app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16MB — suficiente pra qualquer planilha

    if config_overrides:
        app.config.update(config_overrides)

    app.before_request(validar_csrf)
    app.jinja_env.globals['csrf_token'] = csrf_token

    @app.cli.command('mover-pdfs-pedidos')
    def mover_pdfs_pedidos():
        """Move os PDFs legados para a pasta privada, preservando os nomes."""
        origem = Path(app.static_folder) / 'pedidos_pdfs'
        destino = Path(app.config['PASTA_PDFS'])
        arquivos = sorted(origem.glob('*'))
        if not arquivos:
            click.echo('Nenhum arquivo legado para mover.')
            return

        destino.mkdir(parents=True, exist_ok=True, mode=0o700)
        for arquivo in arquivos:
            novo = destino / arquivo.name
            if arquivo.is_symlink() or not arquivo.is_file():
                raise click.ClickException('Há uma entrada inesperada na pasta legada.')
            try:
                os.link(arquivo, novo, follow_symlinks=False)
            except FileExistsError:
                if novo.is_symlink() or not novo.is_file() or not filecmp.cmp(arquivo, novo, shallow=False):
                    raise click.ClickException('Há um arquivo diferente com o mesmo nome no destino.')
            arquivo.unlink()
        click.echo(f'{len(arquivos)} arquivo(s) movido(s) para a pasta privada.')

    db.init_app(app)
    from app.services.segmentos import segmentos_cli
    app.cli.add_command(segmentos_cli)
    migrate.init_app(app, db)

    app.jinja_env.filters['cnpj'] = formatar_cnpj
    app.jinja_env.filters['moeda'] = formatar_moeda
    app.jinja_env.filters['whatsapp'] = link_whatsapp

    from app import auditoria, models  # noqa: F401 garante que os modelos são registrados no db antes das migrations

    from app.routes import register_blueprints
    register_blueprints(app)

    @app.errorhandler(413)
    def arquivo_grande_demais(_erro):
        limite_mb = app.config['MAX_CONTENT_LENGTH'] // (1024 * 1024)
        flash(f'Arquivo grande demais (limite de {limite_mb}MB). Divida a planilha em partes menores '
              'e importe cada uma separadamente.', 'danger')
        return redirect(request.referrer or url_for('importacao.importacao'))

    return app
