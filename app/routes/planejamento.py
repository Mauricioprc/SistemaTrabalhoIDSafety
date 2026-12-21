"""Planejamento comercial: telas de leitura (métricas pré-calculadas na importação) e edição."""
import re
from datetime import date

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from app.extensions import db
from app.models import CronogramaItem, MetaAprovada, PlanoCliente, PremissaMeta, Prioritario
from app.models.planejamento import LIMITE_PRIORITARIOS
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
    historico = {c: [(v.versao, v.meta_total_centavos, v.aprovada_por, v.aprovada_em)
                     for v in MetaAprovada.query.filter_by(ano=ano, cenario=c).order_by(MetaAprovada.versao.desc()).limit(5)]
                 for c in CENARIOS}
    base_total = plano['base']['total_centavos']
    metas_totais = {c: plano['cenarios'][c]['meta_total_centavos'] for c in CENARIOS}
    conclusao = (f'Meta de {ano}: {brl(metas_totais["realista"])} no cenário realista '
                 f'({_filtro_pct_sinal(metas_totais["realista"] / base_total - 1) if base_total else "sem base"} sobre a base de '
                 f'{plano["ano_base"]}, {brl(base_total)}); faixa de {brl(metas_totais["conservador"])} a {brl(metas_totais["agressivo"])}.')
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

@bp.get('/plano-clientes')
def plano_clientes():
    exigir('ver')
    _, desatualizado, oport, _ = _secao('oportunidades')
    pedidos, corte, plano = _plano_atual()
    ano = cache.ano_plano()
    if plano is None:
        return render_template('planejamento/plano_clientes.html', prioritarios=None)
    linhas = [l for l in plano['cenarios']['realista']['linhas'] if l['prioritario']]
    linhas.sort(key=lambda l: -l['meta'])
    acoes = {}
    for acao in PlanoCliente.query.filter_by(ano=ano).order_by(PlanoCliente.prazo.is_(None), PlanoCliente.prazo, PlanoCliente.id):
        acoes.setdefault(acao.entidade, []).append(acao)
    sinais = {l['entidade']: l for l in (oport or {}).get('linhas', [])}
    nomes = cache.nomes_das([chave_texto(l['entidade']) for l in linhas] + list(acoes))
    itens = [{'chave': chave_texto(l['entidade']), 'nome': nomes.get(chave_texto(l['entidade']), chave_texto(l['entidade'])),
              'meta': l['meta'], 'base': l['base'], 'sinais': sinais.get(chave_texto(l['entidade']), {}).get('sinais', []),
              'acoes': acoes.get(chave_texto(l['entidade']), [])} for l in linhas]
    sem_acao = sum(1 for i in itens if not i['acoes'])
    total_meta = sum(i['meta'] for i in itens)
    conclusao = (f'{len(itens)} clientes prioritários (classe A de {plano["ano_base"]}) concentram {brl(total_meta)} da meta realista; '
                 f'{sem_acao} ainda não têm ação planejada.' if itens else 'Nenhum cliente prioritário na base.')
    fora = [(chave, nomes.get(chave, chave), lista) for chave, lista in acoes.items() if chave not in {i['chave'] for i in itens}]
    return render_template('planejamento/plano_clientes.html', prioritarios=itens, conclusao=conclusao, fora=fora,
                           desatualizado=desatualizado, TIPOS=edicao.ROTULOS_TIPO, STATUS=edicao.ROTULOS_STATUS, ano=ano)


def _voltar(destino, ancora=''):
    return redirect(url_for(destino) + ancora)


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
    if _voltar_oportunidades(voltar):
        return redirect(voltar)
    return _voltar('planejamento.plano_clientes', '#' + request.form.get('entidade', '').replace(':', '-'))


@bp.post('/plano-clientes/<int:acao_id>/editar')
def acao_editar(acao_id):
    usuario = exigir('operar').nome
    try:
        acao = edicao.atualizar_acao(acao_id, request.form, usuario)
        db.session.commit()
        flash('Ação atualizada.', 'success')
        return _voltar('planejamento.plano_clientes', '#' + acao.entidade.replace(':', '-'))
    except LookupError:
        db.session.rollback()
        abort(404)
    except ValueError as erro:
        db.session.rollback()
        flash(str(erro), 'danger')
    return _voltar('planejamento.plano_clientes')


@bp.post('/plano-clientes/<int:acao_id>/excluir')
def acao_excluir(acao_id):
    usuario = exigir('excluir').nome
    try:
        edicao.excluir_acao(acao_id, usuario)
        db.session.commit()
        flash('Ação excluída.', 'success')
    except LookupError:
        db.session.rollback()
        abort(404)
    return _voltar('planejamento.plano_clientes')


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
