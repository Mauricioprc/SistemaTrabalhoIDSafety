import os
from datetime import date

from flask import Blueprint, current_app, flash, redirect, render_template, request, send_file, url_for

from app.config import DIAS_MINIMOS_COBRANCA, DIAS_RETORNO_APOS_OK
from app.permissoes import exigir
from app.services.backup import arquivo_sqlite_da_uri
from app.services.cobranca import hoje_brasilia, resumo_abertas_e_fila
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


def _inteiro(texto):
    try:
        return int(texto)
    except (TypeError, ValueError):
        return None


@bp.route('/')
def dashboard():
    """Painel: faturamento, pedidos, grupos e concentração de um ano contra outro (por padrão o ano do último
    pedido contra o anterior), com filtro de canal. Propostas e clientes em risco aparecem só como resumo."""
    linha, desatualizado, bi, nomes = _pacote()
    canal = request.args.get('canal', 'todos')
    if not _bi_valido(bi):
        return render_template('painel.html', linha=linha, desatualizado=desatualizado, bi=None, s=None,
                               canal='todos', canais=[], nomes=nomes)
    historico = bi.get('historico') or {'anos': [], 'secoes': {}}
    anos = [a for a in historico['anos'] if a > min(historico['anos'], default=a)] or [bi['ano']]
    ano = _inteiro(request.args.get('ano'))
    ano = ano if ano in anos else bi['ano']
    comps = [a for a in historico['anos'] if a < ano] or [ano - 1]
    comp = _inteiro(request.args.get('comp'))
    comp = comp if comp in comps else ano - 1
    padrao = ano == bi['ano'] and comp == ano - 1
    secoes = bi['por_canal'] if padrao else historico['secoes'].get(f'{ano}-{comp}')
    if secoes is None:
        ano, comp, padrao, secoes = bi['ano'], bi['ano'] - 1, True, bi['por_canal']
    canais = [c for c in CANAIS if c in secoes]
    if canal not in canais:
        canal = 'todos'
    return render_template('painel.html', linha=linha, desatualizado=desatualizado, bi=bi, s=secoes[canal],
                           canal=canal, canais=canais, nomes=nomes, ano=ano, ano_ant=comp, padrao=padrao,
                           anos=sorted(anos, reverse=True), comps=sorted(comps, reverse=True),
                           propostas=resumo_abertas_e_fila(hoje_brasilia()),
                           dias_minimos=DIAS_MINIMOS_COBRANCA, dias_retorno=DIAS_RETORNO_APOS_OK,
                           ano_em_andamento=ano == bi['ano'], MOTIVOS=MOTIVOS, TERMOMETROS=TERMOMETROS)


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
        flash(str(erro), 'danger')
        return redirect(url_for('dashboard.dashboard'))
    if not os.path.isfile(db_file):
        flash('Erro: Banco de dados não encontrado.', 'danger')
        return redirect(url_for('dashboard.dashboard'))
    from datetime import datetime
    data_hoje = datetime.now().strftime('%Y-%m-%d')
    return send_file(db_file, as_attachment=True, download_name=f'backup_sistema_{data_hoje}.db')
