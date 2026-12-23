"""Planejamento comercial: telas de leitura (métricas pré-calculadas na importação) e edição."""
import re
from datetime import date, datetime

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from app.extensions import db
from app.models import CronogramaItem, MetaAprovada, PlanoCliente, PremissaMeta, Prioritario
from app.models.planejamento import LIMITE_PRIORITARIOS, PRIORIDADES
from app.permissoes import exigir
from app.services import planejamento_edicao as edicao
from app.services.metas_premissas import (aprovar_meta, calcular_plano, definir_premissa, garantir_premissas,
                                          meta_vigente, voltar_ao_historico)
from app.services.planejamento import cache
from app.services.planejamento.base import carregar_pedidos_leves, carregar_propostas, corte_padrao
from app.services.planejamento.metas import CENARIOS, PREMISSAS, ROTULOS, acompanhamento, chave_texto
from app.services.planejamento.painel import brl, pct_simples

bp = Blueprint('planejamento', __name__, url_prefix='/planejamento')

ROTULOS_CENARIO = {'conservador': 'Conservador', 'realista': 'Realista', 'agressivo': 'Agressivo'}
MESES = ['jan', 'fev', 'mar', 'abr', 'mai', 'jun', 'jul', 'ago', 'set', 'out', 'nov', 'dez']
BALDES = (('retida', 'Base retida'), ('reajuste', 'Reajuste'), ('recuperacao', 'Recuperação'),
          ('novos', 'Clientes novos'), ('propostas', 'Propostas'))


@bp.app_template_filter('brl')
def _filtro_brl(centavos):
    return '—' if centavos is None else brl(int(centavos))


@bp.app_template_filter('pct')
def _filtro_pct(fracao, casas=1):
    return '—' if fracao is None else pct_simples(fracao * 100, casas)


@bp.app_template_filter('pct_sinal')
def _filtro_pct_sinal(fracao, casas=1):
    return '—' if fracao is None else f'{fracao * 100:+.{casas}f}'.replace('.', ',') + '%'


@bp.context_processor
def _contexto():
    return {'ano_plano': cache.ano_plano(), 'MESES': MESES, 'ROTULOS_CENARIO': ROTULOS_CENARIO}


# ------------------------------------------------------------------ telas pré-calculadas

def _secao(nome):
    exigir('ver')
    linha, desatualizado = cache.ler()
    dados = linha.dados if linha else None
    return linha, desatualizado, (dados or {}).get(nome), (dados or {}).get('nomes', {})


@bp.post('/recalcular')
def recalcular():
    usuario = exigir('operar').nome
    try:
        linha = cache.recalcular(usuario)
    except Exception as erro:
        db.session.rollback()
        flash(f'Não foi possível recalcular: {type(erro).__name__}.', 'danger')
        return redirect(request.referrer or url_for('dashboard.dashboard'))
    db.session.commit()
    flash('Métricas recalculadas.' if linha else 'Não há pedidos importados para calcular.', 'success' if linha else 'warning')
    return redirect(request.referrer or url_for('dashboard.dashboard'))


# ------------------------------------------------------------------ metas

def _numero(texto, unidade):
    """'10,5' -> 0.105 (fração, digitada em %), 'R$ 1.500,00' -> 150000 (centavos), '3' -> 3.0 (qtd). '' -> None."""
    texto = (texto or '').strip().replace('R$', '').replace('%', '').strip()
    if not texto:
        return None
    if ',' in texto:
        texto = texto.replace('.', '').replace(',', '.')
    try:
        valor = float(texto)
    except ValueError:
        raise ValueError('Número inválido.') from None
    return valor / 100 if unidade == 'fracao' else round(valor * 100) if unidade == 'centavos' else valor


def _mostrar(valor, unidade):
    if valor is None:
        return ''
    if unidade == 'fracao':
        return f'{valor * 100:.2f}'.replace('.', ',')
    if unidade == 'centavos':
        return f'{valor / 100:.2f}'.replace('.', ',')
    return f'{valor:g}'.replace('.', ',')


def _plano_atual():
    pedidos = carregar_pedidos_leves()
    corte = corte_padrao(pedidos)
    if corte is None:
        return None, None, None
    ano = cache.ano_plano()
    return pedidos, corte, calcular_plano(pedidos, carregar_propostas(), corte, ano)


@bp.get('/metas')
def metas():
    exigir('ver')
    cenario = request.args.get('cenario', 'realista')
    if cenario not in CENARIOS:
        abort(404)
    pedidos, corte, plano = _plano_atual()
    if plano is None:
        return render_template('planejamento/metas.html', plano=None)
    ano = plano['ano_meta']
    garantir_premissas()
    por_chave = {}
    for p in PremissaMeta.query.all():
        por_chave.setdefault(p.chave, {})[p.cenario] = p
    premissas = [{'chave': chave, 'rotulo': ROTULOS[chave], 'unidade': unidade, 'descricao': descricao,
                  'por_cenario': {c: {'texto': _mostrar(por_chave[chave][c].valor, unidade), 'fonte': por_chave[chave][c].fonte,
                                      'referencia': _mostrar(por_chave[chave][c].referencia_historica, unidade),
                                      'por': por_chave[chave][c].atualizado_por, 'em': por_chave[chave][c].atualizado_em}
                                  for c in CENARIOS}}
                 for chave, (unidade, _, descricao) in PREMISSAS.items()]
    vigentes = {c: meta_vigente(ano, c) for c in CENARIOS}
    acomp = None
    if vigentes[cenario] is not None:
        acomp = acompanhamento(vigentes[cenario].dados, pedidos, corte)
    nomes = cache.nomes_das([chave_texto(l['entidade']) for l in plano['cenarios'][cenario]['linhas']]
                            + ([a['linha'] for a in acomp['linhas'] if ':' in a['linha']] if acomp else []))
    nomes_marcados = {'demais': 'Demais clientes do plano (não prioritários)', 'novos_fora_do_plano': 'Novos / fora do plano', **nomes}
    historico = {c: [(v.versao, (v.dados or {}).get('meta_com_imposto_centavos', v.meta_total_centavos), v.aprovada_por, v.aprovada_em)
                     for v in MetaAprovada.query.filter_by(ano=ano, cenario=c).order_by(MetaAprovada.versao.desc()).limit(5)]
                 for c in CENARIOS}
    base_total = plano['base']['total_centavos']
    metas_totais = {c: plano['cenarios'][c]['meta_total_centavos'] for c in CENARIOS}
    metas_com = {c: plano['cenarios'][c]['meta_com_imposto_centavos'] for c in CENARIOS}
    conclusao = (f'Meta de {ano}: {brl(metas_com["realista"])} com impostos no cenário realista '
                 f'({brl(metas_totais["realista"])} sem impostos, '
                 f'{_filtro_pct_sinal(metas_totais["realista"] / base_total - 1) if base_total else "sem base"} sobre a base de '
                 f'{plano["ano_base"]} sem impostos, {brl(base_total)}); faixa de {brl(metas_com["conservador"])} a '
                 f'{brl(metas_com["agressivo"])} com impostos.')
    cen = plano['cenarios'][cenario]
    ativos = [l for l in cen['linhas'] if l['classe_plano'] == 'ativo' and l['entidade'][1] is not None]
    estresse = None
    if ativos and cen['base_centavos']:
        maior = max(ativos, key=lambda l: (l['base'], repr(l['entidade'])))
        chave = chave_texto(maior['entidade'])
        estresse = {'nome': cache.nomes_das([chave]).get(chave, chave), 'base': maior['base'], 'meta': maior['meta'],
                    'peso': maior['base'] / cen['base_centavos']}
    from app.models import ReajusteCliente
    return render_template('planejamento/metas.html', plano=plano, premissas=premissas, vigentes=vigentes, acomp=acomp,
                           cenario=cenario, nomes=nomes_marcados, historico=historico, conclusao=conclusao, corte=corte,
                           grafico={'meta': cen['mensal'],
                                    'base': {m: d['centavos'] for m, d in plano['base']['meses'].items()}},
                           estresse=estresse, proprios_qtd=ReajusteCliente.query.count(),
                           BALDES=BALDES, ROTULOS=ROTULOS, CENARIOS=CENARIOS)


@bp.post('/metas/premissa')
def salvar_premissa():
    usuario = exigir('operar').nome
    chave = request.form.get('chave', '')
    if chave not in PREMISSAS:
        abort(400)
    unidade = PREMISSAS[chave][0]
    alteradas = 0
    try:
        garantir_premissas()
        atuais = {p.cenario: p for p in PremissaMeta.query.filter_by(chave=chave)}
        for cenario in CENARIOS:
            texto = request.form.get(f'valor_{cenario}', '')
            if texto.strip() == request.form.get(f'atual_{cenario}', '').strip():
                continue  # não mexeu: a fonte (histórico) não muda por salvar sem editar
            definir_premissa(chave, cenario, _numero(texto, unidade), usuario)
            alteradas += 1
        db.session.commit()
    except ValueError as erro:
        db.session.rollback()
        flash(str(erro), 'danger')
        return redirect(url_for('planejamento.metas', cenario=request.form.get('voltar', 'realista')) + '#premissas')
    flash(f'Premissa "{ROTULOS[chave]}" salva.' if alteradas else 'Nada mudou.', 'success' if alteradas else 'info')
    return redirect(url_for('planejamento.metas', cenario=request.form.get('voltar', 'realista')) + '#premissas')


@bp.post('/metas/premissa/historico')
def premissa_ao_historico():
    usuario = exigir('operar').nome
    chave, cenario = request.form.get('chave', ''), request.form.get('cenario', '')
    try:
        voltar_ao_historico(chave, cenario, usuario)
        db.session.commit()
        flash('Premissa voltou ao valor do histórico.', 'success')
    except (ValueError, KeyError) as erro:
        db.session.rollback()
        flash(str(erro) or 'Premissa desconhecida.', 'danger')
    return redirect(url_for('planejamento.metas', cenario=request.form.get('voltar', 'realista')) + '#premissas')


@bp.post('/metas/aprovar')
def aprovar():
    usuario = exigir('operar').nome
    cenario = request.form.get('cenario', '')
    if cenario not in CENARIOS:
        abort(400)
    _, _, plano = _plano_atual()
    if plano is None:
        flash('Não há pedidos importados.', 'danger')
        return redirect(url_for('planejamento.metas'))
    try:
        meta = aprovar_meta(plano, cenario, usuario, permitir_pendentes=request.form.get('permitir_pendentes') == 'sim')
        db.session.commit()
        flash(f'Meta {meta.ano} ({ROTULOS_CENARIO[cenario]}) aprovada: versão {meta.versao}, {brl(meta.meta_total_centavos)}.', 'success')
    except ValueError as erro:
        db.session.rollback()
        flash(str(erro), 'danger')
    return redirect(url_for('planejamento.metas', cenario=cenario))


# ------------------------------------------------------------------ acompanhamento

@bp.get('/acompanhamento')
def acompanhamento_ano():
    from app.models import PropostaSaida
    from app.services.planejamento import acompanhamento as svc
    from app.services.planejamento import plano_cliente as svc_plano
    from app.services.planejamento.propostas import conversao_aproximada
    exigir('ver')
    ano = cache.ano_plano()
    pedidos = carregar_pedidos_leves()
    corte = corte_padrao(pedidos)
    vigentes = {c: meta_vigente(ano, c) for c in CENARIOS}
    pedido_cenario = request.args.get('cenario', '')
    if pedido_cenario and pedido_cenario not in CENARIOS:
        abort(404)
    cenario = pedido_cenario or ('realista' if vigentes['realista'] else next((c for c in CENARIOS if vigentes[c]), 'realista'))
    vigente = vigentes[cenario]
    if vigente is None or corte is None:
        return render_template('planejamento/acompanhamento.html', pacote=None, ano=ano, cenario=cenario,
                               vigentes=vigentes, corte=corte)
    hoje = date.today()
    todas = PlanoCliente.query.filter_by(ano=ano).order_by(PlanoCliente.prazo).all()
    acoes = {}
    for acao in todas:
        acoes.setdefault(acao.entidade, []).append(acao)
    pacote = svc.montar(vigente.dados, pedidos, corte, acoes, hoje)
    atrasadas = [a for a in todas if svc_plano.atrasada(a, hoje)]
    conversao = conversao_aproximada(PropostaSaida.query.all(), pedidos, hoje, desde=date(ano, 1, 1))
    chaves = ({p['entidade'] for p in pacote['prioritarios']} | {f['entidade'] for f in pacote['fora']}
              | {a.entidade for a in atrasadas})
    nomes = cache.nomes_das(chaves)
    return render_template('planejamento/acompanhamento.html', pacote=pacote, ano=ano, cenario=cenario,
                           vigentes=vigentes, vigente=vigente, corte=corte, atrasadas=atrasadas, hoje=hoje,
                           conversao=conversao, nomes=nomes, cor=svc.cor_desvio,
                           resumo=svc_plano.resumo_acoes, MESES=MESES)


# ------------------------------------------------------------------ oportunidades

def _voltar_oportunidades(texto):
    """Só aceita voltar para a própria tela Oportunidades (com filtros), nunca para outro endereço."""
    return bool(re.fullmatch(r'/planejamento/oportunidades(\?[\w=&%+.:-]*)?(#[\w-]*)?', texto or ''))


@bp.get('/oportunidades')
def oportunidades():
    from app.services import precos as precos_svc
    from app.services.planejamento import oportunidades as svc
    from app.services.planejamento.base import carregar_propostas as propostas_de_hoje
    exigir('ver')
    linha, desatualizado = cache.ler()
    bi = ((linha.dados or {}) if linha else {}).get('bi')
    ano = cache.ano_plano()
    prioritarios = {p.entidade: p for p in Prioritario.query.filter_by(ano=ano)}
    if not bi or 'clientes' not in bi:
        return render_template('planejamento/oportunidades.html', pacote=None, linha=linha, desatualizado=desatualizado,
                               prioritarios=prioritarios, LIMITE=LIMITE_PRIORITARIOS)
    precos = precos_svc.analisar()
    pacote = svc.montar(bi, (precos or {}).get('linhas', []), precos_svc.fator_ipi() if precos else 1.0,
                        propostas_de_hoje(), date.today())
    nomes = cache.nomes_das(svc.chaves_para_nomes(pacote) | set(prioritarios))
    motivo = request.args.get('motivo', '')
    classe = request.args.get('classe', '')
    so_prio = request.args.get('prio') == '1'
    busca = request.args.get('busca', '').strip().lower()
    linhas = pacote['linhas']
    if motivo in svc.MOTIVOS:
        linhas = [l for l in linhas if motivo in l['motivos']]
    if classe in ('A', 'B', 'C'):
        linhas = [l for l in linhas if l['classe'] == classe]
    if so_prio:
        linhas = [l for l in linhas if l['entidade'] in prioritarios]
    if busca:
        linhas = [l for l in linhas if busca in nomes.get(l['entidade'], '').lower()]
    acoes = {}
    for acao in PlanoCliente.query.filter_by(ano=ano):
        acoes[acao.entidade] = acoes.get(acao.entidade, 0) + 1
    fora = [k for k in prioritarios if k not in {l['entidade'] for l in pacote['linhas']}]
    return render_template('planejamento/oportunidades.html', pacote=pacote, linhas=linhas, nomes=nomes,
                           prioritarios=prioritarios, LIMITE=LIMITE_PRIORITARIOS, MOTIVOS=svc.MOTIVOS,
                           motivo=motivo, classe=classe, so_prio=so_prio, busca=request.args.get('busca', ''),
                           acoes=acoes, fora=fora, linha=linha, desatualizado=desatualizado, bi=bi,
                           TIPOS=edicao.ROTULOS_TIPO, STATUS=edicao.ROTULOS_STATUS,
                           voltar=request.full_path.rstrip('?'))


@bp.post('/oportunidades/prioritario')
def alternar_prioritario():
    usuario = exigir('operar').nome
    entidade = request.form.get('entidade', '')
    voltar = request.form.get('voltar', '')
    destino = voltar if _voltar_oportunidades(voltar) else url_for('planejamento.oportunidades')
    if not re.fullmatch(r'[GC]:\d+', entidade):
        abort(400)
    ano = cache.ano_plano()
    atual = Prioritario.query.filter_by(ano=ano, entidade=entidade).first()
    if atual is not None:
        db.session.delete(atual)
        db.session.commit()
        return redirect(destino)
    if Prioritario.query.filter_by(ano=ano).count() >= LIMITE_PRIORITARIOS:
        flash(f'Já são {LIMITE_PRIORITARIOS} prioritários. Tire um antes de incluir outro.', 'warning')
        return redirect(destino)
    db.session.add(Prioritario(ano=ano, entidade=entidade, prioridade=2, criado_por=usuario))
    db.session.commit()
    return redirect(destino)


# ------------------------------------------------------------------ plano por cliente

PADRAO_CHAVE = re.compile(r'[GC]:\d+')


def _pacote_oportunidades(bi):
    """Motivos de oportunidade por cliente (mesma conta da tela Oportunidades)."""
    from app.services import precos as precos_svc
    from app.services.planejamento import oportunidades as svc
    from app.services.planejamento.base import carregar_propostas as propostas_de_hoje
    precos = precos_svc.analisar()
    return svc.montar(bi, (precos or {}).get('linhas', []), precos_svc.fator_ipi() if precos else 1.0,
                      propostas_de_hoje(), date.today())


@bp.get('/plano-clientes')
def plano_clientes():
    from app.services.planejamento import oportunidades as svc_op
    from app.services.planejamento import plano_cliente as svc
    exigir('ver')
    linha_cache, desatualizado = cache.ler()
    bi = ((linha_cache.dados or {}) if linha_cache else {}).get('bi')
    pedidos, corte, plano = _plano_atual()
    ano = cache.ano_plano()
    hoje = date.today()
    todas = (PlanoCliente.query.filter_by(ano=ano)
             .order_by(PlanoCliente.prazo.is_(None), PlanoCliente.prazo, PlanoCliente.id).all())
    acoes = {}
    for acao in todas:
        acoes.setdefault(acao.entidade, []).append(acao)
    if plano is None:
        return render_template('planejamento/plano_clientes.html', itens=None, ano=ano)
    linhas_plano = plano['cenarios']['realista']['linhas']
    manuais = Prioritario.query.filter_by(ano=ano).all()
    escolhidos, manual = svc.escolher_prioritarios(manuais, linhas_plano)
    vigente = meta_vigente(ano, 'realista')
    metas_cli = svc.metas_por_cliente(vigente, linhas_plano)
    pacote = _pacote_oportunidades(bi) if bi and 'clientes' in bi else None
    oport = {l['entidade']: l for l in (pacote or {}).get('linhas', [])}
    situacao = {l['entidade']: l for l in ((bi or {}).get('clientes') or {}).get('grupo', [])}
    anos = [ano - 3, ano - 2, ano - 1]
    chaves = [c for c, _ in escolhidos]
    hist = svc.historico(pedidos, set(chaves) | set(acoes), anos, corte)
    nomes = cache.nomes_das(set(chaves) | set(acoes) | (svc_op.chaves_para_nomes(pacote) if pacote else set()))
    itens = []
    for chave, prioridade in escolhidos:
        lista = acoes.get(chave, [])
        itens.append({'chave': chave, 'nome': nomes.get(chave, chave), 'prioridade': prioridade,
                      'meta': metas_cli.get(chave), 'hist': hist.get(chave), 'op': oport.get(chave),
                      'sit': situacao.get(chave), 'acoes': lista, 'resumo': svc.resumo_acoes(lista, hoje)})
    itens.sort(key=lambda i: (i['prioridade'] or 2, -((i['meta'] or {}).get('meta') or 0), i['nome']))
    selecionado = request.args.get('e', '')
    atual = next((i for i in itens if i['chave'] == selecionado), None)
    if atual is None and PADRAO_CHAVE.fullmatch(selecionado) and selecionado in nomes:
        lista = acoes.get(selecionado, [])
        atual = {'chave': selecionado, 'nome': nomes[selecionado], 'prioridade': None, 'fora': True,
                 'meta': metas_cli.get(selecionado), 'hist': hist.get(selecionado), 'op': oport.get(selecionado),
                 'sit': situacao.get(selecionado), 'acoes': lista, 'resumo': svc.resumo_acoes(lista, hoje)}
    if atual is None and itens:
        atual = itens[0]
    carteira = sum(g['atual'] for g in situacao.values())
    base_prio = sum((i['sit'] or {}).get('atual', 0) for i in itens)
    chaves_prio = {i['chave'] for i in itens}
    linhas_acoes = [{'acao': a, 'nome': nomes.get(a.entidade, a.entidade), 'situacao': svc.situacao_acao(a, hoje),
                     'prioritario': a.entidade in chaves_prio} for a in todas]
    return render_template('planejamento/plano_clientes.html', itens=itens, atual=atual, manual=manual, ano=ano,
                           vis=request.args.get('vis', ''), linhas_acoes=linhas_acoes,
                           resumo=svc.resumo_acoes(todas, hoje), carteira=carteira, base_prio=base_prio,
                           vigente=vigente, anos=anos, corte=corte, pacote=pacote, nomes=nomes, bi=bi,
                           MOTIVOS=svc_op.MOTIVOS, LIMITE=LIMITE_PRIORITARIOS, PRIORIDADES=ROTULOS_PRIORIDADE,
                           desatualizado=desatualizado, hoje=hoje,
                           TIPOS=edicao.ROTULOS_TIPO, STATUS=edicao.ROTULOS_STATUS)


ROTULOS_PRIORIDADE = {1: 'Alta', 2: 'Média', 3: 'Baixa'}


def _voltar(destino, ancora=''):
    return redirect(url_for(destino) + ancora)


def _voltar_plano(texto):
    """Só aceita voltar para a própria tela Plano por cliente (com cliente/visão), nunca para outro endereço."""
    return bool(re.fullmatch(r'/planejamento/plano-clientes(\?[\w=&%+.:-]*)?(#[\w-]*)?', texto or ''))


def _ao_plano(entidade=''):
    if PADRAO_CHAVE.fullmatch(entidade or ''):
        return redirect(url_for('planejamento.plano_clientes', e=entidade))
    return redirect(url_for('planejamento.plano_clientes'))


@bp.post('/plano-clientes/prioridade')
def definir_prioridade():
    exigir('operar')
    entidade = request.form.get('entidade', '')
    try:
        prioridade = int(request.form.get('prioridade', ''))
    except ValueError:
        abort(400)
    if prioridade not in PRIORIDADES:
        abort(400)
    linha = Prioritario.query.filter_by(ano=cache.ano_plano(), entidade=entidade).first()
    if linha is None:
        abort(404)
    linha.prioridade = prioridade
    db.session.commit()
    return _ao_plano(entidade)


@bp.post('/plano-clientes/nova')
def acao_nova():
    usuario = exigir('operar').nome
    try:
        edicao.criar_acao(request.form, cache.ano_plano(), usuario)
        db.session.commit()
        flash('Ação criada.', 'success')
    except ValueError as erro:
        db.session.rollback()
        flash(str(erro), 'danger')
    voltar = request.form.get('voltar', '')
    if re.fullmatch(r'/ficha/[GC]:\d+#acoes', voltar):  # veio da ficha do cliente: volta para ela
        return redirect(voltar)
    if _voltar_oportunidades(voltar) or _voltar_plano(voltar):
        return redirect(voltar)
    return _ao_plano(request.form.get('entidade', ''))


@bp.post('/plano-clientes/<int:acao_id>/editar')
def acao_editar(acao_id):
    usuario = exigir('operar').nome
    try:
        acao = edicao.atualizar_acao(acao_id, request.form, usuario)
        db.session.commit()
        flash('Ação atualizada.', 'success')
        voltar = request.form.get('voltar', '')
        return redirect(voltar) if _voltar_plano(voltar) else _ao_plano(acao.entidade)
    except LookupError:
        db.session.rollback()
        abort(404)
    except ValueError as erro:
        db.session.rollback()
        flash(str(erro), 'danger')
    acao = db.session.get(PlanoCliente, acao_id)
    return _ao_plano(acao.entidade if acao else '')


@bp.post('/plano-clientes/<int:acao_id>/status')
def acao_status(acao_id):
    usuario = exigir('operar').nome
    acao = db.session.get(PlanoCliente, acao_id)
    if acao is None:
        abort(404)
    status = request.form.get('status', '')
    if status not in edicao.ROTULOS_STATUS:
        abort(400)
    acao.status, acao.atualizado_por, acao.atualizado_em = status, usuario, datetime.utcnow()
    db.session.commit()
    voltar = request.form.get('voltar', '')
    return redirect(voltar) if _voltar_plano(voltar) else _ao_plano(acao.entidade)


@bp.post('/plano-clientes/<int:acao_id>/excluir')
def acao_excluir(acao_id):
    usuario = exigir('excluir').nome
    try:
        entidade = edicao.excluir_acao(acao_id, usuario)
        db.session.commit()
        flash('Ação excluída.', 'success')
    except LookupError:
        db.session.rollback()
        abort(404)
    return _ao_plano(entidade)


# ------------------------------------------------------------------ cronograma

@bp.get('/cronograma')
def cronograma():
    exigir('ver')
    ano = cache.ano_plano()
    por_mes = {mes: [] for mes in range(1, 13)}
    for marco in CronogramaItem.query.filter_by(ano=ano).order_by(CronogramaItem.mes, CronogramaItem.id):
        por_mes[marco.mes].append(marco)
    todos = [m for lista in por_mes.values() for m in lista]
    concluidos = sum(1 for m in todos if m.status == 'concluido')
    vazios = [MESES[m - 1] for m, lista in por_mes.items() if not lista]
    conclusao = (f'{len(todos)} marco(s) em {ano}, {concluidos} concluído(s)' +
                 (f'; sem marco em {", ".join(vazios)}.' if vazios and todos else '.') if todos
                 else f'Nenhum marco cadastrado para {ano}.')
    return render_template('planejamento/cronograma.html', por_mes=por_mes, conclusao=conclusao, ano=ano,
                           STATUS=edicao.ROTULOS_STATUS)


@bp.post('/cronograma/novo')
def marco_novo():
    usuario = exigir('operar').nome
    try:
        edicao.criar_marco(request.form, cache.ano_plano(), usuario)
        db.session.commit()
        flash('Marco criado.', 'success')
    except ValueError as erro:
        db.session.rollback()
        flash(str(erro), 'danger')
    return _voltar('planejamento.cronograma')


@bp.post('/cronograma/<int:marco_id>/editar')
def marco_editar(marco_id):
    usuario = exigir('operar').nome
    try:
        edicao.atualizar_marco(marco_id, request.form, usuario)
        db.session.commit()
        flash('Marco atualizado.', 'success')
    except LookupError:
        db.session.rollback()
        abort(404)
    except ValueError as erro:
        db.session.rollback()
        flash(str(erro), 'danger')
    return _voltar('planejamento.cronograma')


@bp.post('/cronograma/<int:marco_id>/excluir')
def marco_excluir(marco_id):
    usuario = exigir('excluir').nome
    try:
        edicao.excluir_marco(marco_id, usuario)
        db.session.commit()
        flash('Marco excluído.', 'success')
    except LookupError:
        db.session.rollback()
        abort(404)
    return _voltar('planejamento.cronograma')
