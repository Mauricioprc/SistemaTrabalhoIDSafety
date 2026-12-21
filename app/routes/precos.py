"""Preços: preço praticado por cliente/grupo contra a tabela da ID, com simulador de reajuste."""
import re
from datetime import datetime

from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, url_for

from app.extensions import db
from app.models import LenteConfirmada, PrecoTabela, ReajusteCliente
from app.permissoes import exigir
from app.services import precos as svc
from app.services.importacao.parsing import parse_centavos_brl

bp = Blueprint('precos', __name__)

ALERTAS = {'abaixo': 'Abaixo da lente mais barata', 'sem_reajuste': 'Sem reajuste há 12 meses ou mais',
           'desconto_alto': 'Desconto de 30% ou mais'}


@bp.app_template_filter('brl_preco')
def brl_preco(centavos):
    if centavos is None:
        return '—'
    return 'R$ ' + f'{centavos / 100:,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.')


def _nomes(entidades):
    from app.services.planejamento.cache import nomes_das
    return nomes_das(entidades)


@bp.route('/precos')
def lista():
    exigir('ver')
    pacote = svc.analisar()
    linhas, nomes = [], {}
    busca = request.args.get('q', '').strip().lower()
    alerta = request.args.get('alerta', '')
    if pacote:
        nomes = _nomes([l['entidade'] for l in pacote['linhas']])
        linhas = pacote['linhas']
        if busca:
            linhas = [l for l in linhas if busca in nomes.get(l['entidade'], '').lower()]
        if alerta in ALERTAS:
            linhas = [l for l in linhas if alerta in l['alertas']]
    try:
        x = max(0.0, min(float(request.args.get('x', '5').replace(',', '.')), 100.0))
    except ValueError:
        x = 5.0
    proprios = {r.entidade: round(r.fracao * 100, 4) for r in ReajusteCliente.query.all()}
    return render_template('precos/lista.html', pacote=pacote, linhas=linhas, nomes=nomes, busca=busca,
                           alerta=alerta, ALERTAS=ALERTAS, x=x, ipi=svc.fator_ipi() if pacote else 1.0,
                           proprios=proprios)


@bp.post('/precos/reajuste')
def salvar_reajuste():
    """Grava (ou apaga, com pct vazio) o % de reajuste próprio de uma linha. Chamado pelo simulador (fetch).
    entidade='*' com pct vazio apaga todos."""
    usuario = exigir('operar')
    entidade = request.form.get('entidade', '')
    texto = request.form.get('pct', '').strip().replace(',', '.')
    if entidade == '*' and not texto:
        ReajusteCliente.query.delete()
        db.session.commit()
        return jsonify(ok=True)
    if not re.fullmatch(r'[GC]:\d+', entidade):
        abort(400)
    atual = ReajusteCliente.query.filter_by(entidade=entidade).first()
    if not texto:
        if atual:
            db.session.delete(atual)
            db.session.commit()
        return jsonify(ok=True)
    try:
        pct = float(texto)
    except ValueError:
        abort(400)
    if not 0 <= pct <= 100:
        abort(400)
    if atual is None:
        atual = ReajusteCliente(entidade=entidade, fracao=0)
        db.session.add(atual)
    atual.fracao, atual.atualizado_por, atual.atualizado_em = pct / 100, getattr(usuario, 'nome', None), datetime.utcnow()
    db.session.commit()
    return jsonify(ok=True, pct=pct)


@bp.route('/precos/cliente/<entidade>')
def detalhe(entidade):
    exigir('ver')
    pacote = svc.analisar()
    linha = next((l for l in (pacote or {}).get('linhas', []) if l['entidade'] == entidade), None)
    if linha is None:
        abort(404)
    nome = _nomes([entidade]).get(entidade, entidade)
    meses = sorted({m for p in linha['precos'] for m in p['meses']})
    return render_template('precos/detalhe.html', pacote=pacote, l=linha, nome=nome, meses=meses,
                           combos=pacote['combos'], ALERTAS=ALERTAS)


@bp.post('/precos/cliente/<entidade>/lente')
def confirmar_lente(entidade):
    usuario = exigir('operar')
    try:
        preco = int(request.form['preco'])
    except (KeyError, ValueError):
        abort(400)
    escolha = request.form.get('combo', '')
    atual = LenteConfirmada.query.filter_by(entidade=entidade, preco_centavos=preco).first()
    if not escolha:
        if atual:
            db.session.delete(atual)
            db.session.commit()
        return redirect(url_for('precos.detalhe', entidade=entidade))
    validas = {svc.rotulo(c) for c in svc.combinacoes(svc.tabela_atual())}
    if escolha not in validas:
        abort(400)
    lente, _, tratamento = escolha.partition(' + ')
    if atual is None:
        atual = LenteConfirmada(entidade=entidade, preco_centavos=preco)
        db.session.add(atual)
    atual.lente, atual.tratamento = lente, tratamento or None
    atual.confirmado_por = usuario.nome if usuario else None
    db.session.flush()
    db.session.commit()
    flash(f'{brl_preco(preco)} confirmado como {escolha}.', 'success')
    return redirect(url_for('precos.detalhe', entidade=entidade))


@bp.route('/precos/tabela', methods=['GET', 'POST'])
def tabela():
    exigir('ver')
    if request.method == 'POST':
        exigir('operar')
        _garantir_tabela_no_banco()
        erros, mudou = [], []
        for linha in PrecoTabela.query.all():
            campo = request.form.get(f'p{linha.id}')
            if campo is None:
                continue
            try:
                centavos = parse_centavos_brl(campo)
            except ValueError:
                erros.append(f'{linha.nome}: valor inválido')
                continue
            if centavos <= 0:
                erros.append(f'{linha.nome}: o valor precisa ser maior que zero')
            elif centavos != linha.centavos:
                mudou.append({'nome': linha.nome, 'linha': linha.linha, 'antes': linha.centavos, 'depois': centavos})
                linha.centavos = centavos
        if erros:
            db.session.rollback()
            for erro in erros:
                flash(erro, 'warning')
        else:
            if mudou:
                db.session.commit()
            flash('Tabela salva.' if mudou else 'Nada mudou na tabela.', 'success' if mudou else 'info')
        return redirect(url_for('precos.tabela'))
    _garantir_tabela_no_banco()
    db.session.commit()
    lentes = PrecoTabela.query.filter_by(tipo='lente').order_by(PrecoTabela.ordem, PrecoTabela.linha).all()
    por_lente = {}
    for l in lentes:
        por_lente.setdefault(l.nome, {})[l.linha] = l
    tratamentos = PrecoTabela.query.filter_by(tipo='tratamento').order_by(PrecoTabela.ordem).all()
    return render_template('precos/tabela.html', por_lente=por_lente, tratamentos=tratamentos)


def _garantir_tabela_no_banco():
    """Banco sem tabela (ex.: criado sem a migração): grava a tabela padrão de 2026."""
    if PrecoTabela.query.first():
        return
    for ordem, (nome, select, prime) in enumerate(svc.LENTES_PADRAO):
        db.session.add(PrecoTabela(tipo='lente', linha='SELECT', nome=nome, centavos=select, ordem=ordem))
        db.session.add(PrecoTabela(tipo='lente', linha='PRIME', nome=nome, centavos=prime, ordem=ordem))
    for ordem, (nome, centavos) in enumerate(svc.TRATAMENTOS_PADRAO):
        db.session.add(PrecoTabela(tipo='tratamento', linha=None, nome=nome, centavos=centavos, ordem=ordem))
    db.session.flush()
