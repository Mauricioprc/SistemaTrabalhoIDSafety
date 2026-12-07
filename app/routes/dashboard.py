import os
from datetime import date

from flask import Blueprint, current_app, flash, redirect, render_template, request, send_file, url_for

from app.auditoria import registrar_agora
from app.permissoes import exigir
from app.services.backup import arquivo_sqlite_da_uri
from app.services.planejamento import cache
from app.services.planejamento.conferencia import conferencia_no_sistema

bp = Blueprint('dashboard', __name__)

CANAIS = ('todos', 'B2B', 'B2O', 'B2D', 'B2C')
MOTIVOS = {'parou': 'Parou de comprar', 'atrasado': 'Atrasado', 'queda': 'Comprando menos'}
TERMOMETROS = {'preto': 'Preto', 'vermelho': 'Vermelho', 'amarelo': 'Amarelo', 'verde': 'Verde'}


@bp.app_template_filter('brl_curto')
def brl_curto(centavos):
    """R$ 4,80 mi / R$ 464,2 mil / R$ 980 (valores em centavos)."""
    if centavos is None:
        return '—'
    reais = centavos / 100
    sinal = '-' if reais < 0 else ''
    reais = abs(reais)
    if reais >= 1_000_000:
        texto = f'{reais / 1_000_000:.2f}'.replace('.', ',') + ' mi'
    elif reais >= 10_000:
        texto = f'{reais / 1_000:.1f}'.replace('.', ',') + ' mil'
    else:
        texto = f'{reais:,.0f}'.replace(',', '.')
    return f'{sinal}R$ {texto}'


@bp.app_template_filter('numero')
def numero(valor):
    return '—' if valor is None else f'{valor:,}'.replace(',', '.')


@bp.app_template_filter('dia_mes')
def dia_mes(texto):
    if not texto:
        return '—'
    d = date.fromisoformat(texto) if isinstance(texto, str) else texto
    return d.strftime('%d/%m')


@bp.app_template_filter('data_br')
def data_br(texto):
    if not texto:
        return '—'
    d = date.fromisoformat(texto) if isinstance(texto, str) else texto
    return d.strftime('%d/%m/%Y')


def _pacote():
    exigir('ver')
    linha, desatualizado = cache.ler()
    dados = (linha.dados or {}) if linha else {}
    return linha, desatualizado, dados.get('bi'), dados.get('nomes', {})


def _bi_valido(bi):
    return bool(bi) and 'por_canal' in bi


@bp.route('/')
def dashboard():
    """Painel: a visão geral comercial (faturamento, pedidos, grupos, propostas e clientes em risco)."""
    linha, desatualizado, bi, nomes = _pacote()
    canal = request.args.get('canal', 'todos')
    if not _bi_valido(bi):
        return render_template('painel.html', linha=linha, desatualizado=desatualizado, bi=None, s=None,
                               canal='todos', canais=[], nomes=nomes)
    canais = [c for c in CANAIS if c in bi['por_canal']]
    if canal not in canais:
        canal = 'todos'
    return render_template('painel.html', linha=linha, desatualizado=desatualizado, bi=bi, s=bi['por_canal'][canal],
                           canal=canal, canais=canais, nomes=nomes, MOTIVOS=MOTIVOS, TERMOMETROS=TERMOMETROS)


@bp.route('/em-risco')
def em_risco():
    """Clientes (CNPJ) que pararam, estão atrasados pelo termômetro ou compram bem menos que antes."""
    linha, desatualizado, bi, nomes = _pacote()
    motivo = request.args.get('motivo', '')
    canal = request.args.get('canal', '')
    busca = request.args.get('busca', '').strip().lower()
    linhas = list(bi['risco']['linhas']) if _bi_valido(bi) else []
    if motivo in MOTIVOS:
        linhas = [l for l in linhas if l['motivo'] == motivo]
    if canal in CANAIS[1:]:
        linhas = [l for l in linhas if l['canal'] == canal]
    if busca:
        linhas = [l for l in linhas if busca in nomes.get(l['entidade'], '').lower()
                  or busca in nomes.get(l['grupo'] or '', '').lower()]
    return render_template('em_risco.html', linha=linha, desatualizado=desatualizado, bi=bi if _bi_valido(bi) else None,
                           linhas=linhas, nomes=nomes, filtro_motivo=motivo, canal=canal, busca=busca,
                           MOTIVOS=MOTIVOS, TERMOMETROS=TERMOMETROS, CANAIS=CANAIS[1:])


@bp.route('/conferencia')
def conferencia():
    """Os números que estão no sistema, ano a ano, contra os totais já validados nos CSVs reais."""
    exigir('ver')
    return render_template('conferencia.html', c=conferencia_no_sistema())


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
