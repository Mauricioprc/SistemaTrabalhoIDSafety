"""Prospecção 2027: funil de empresas que ainda não compram."""
import re
from datetime import date

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from app.extensions import db
from app.models import GrupoEconomico
from app.models.prospeccao import (ETAPAS, LIMITE_ANDAMENTO, ORIGENS, ROTULOS_ETAPA, SEGMENTOS, AlvoProspeccao)
from app.permissoes import exigir
from app.services import prospeccao as svc
from app.services.metas_premissas import premissas_para_plano
from app.services.planejamento import cache

bp = Blueprint('prospeccao', __name__, url_prefix='/prospeccao')

FILTROS = ('busca', 'segmento', 'responsavel', 'origem', 'vis')


def _voltar(alvo_id=None):
    """Volta para o funil mantendo os filtros (só os conhecidos) e, se houver, o alvo aberto."""
    params = {k: request.form.get(k) for k in FILTROS if request.form.get(k)}
    if alvo_id:
        params['a'] = alvo_id
    return redirect(url_for('prospeccao.funil', **params))


@bp.get('/')
def funil():
    exigir('ver')
    hoje = date.today()
    ano = cache.ano_plano()
    if svc.detectar_clientes():
        db.session.commit()
    todos = AlvoProspeccao.query.order_by(AlvoProspeccao.etapa_desde, AlvoProspeccao.id).all()
    f = {k: request.args.get(k, '').strip() for k in FILTROS}
    visiveis = [a for a in todos if a.descartado_em is None and (a.etapa != 'cliente' or (a.primeiro_pedido and a.primeiro_pedido.year >= ano))]
    if f['busca']:
        visiveis = [a for a in visiveis if f['busca'].lower() in a.empresa.lower()]
    for campo in ('segmento', 'responsavel', 'origem'):
        if f[campo]:
            visiveis = [a for a in visiveis if (getattr(a, campo) or '') == f[campo]]
    colunas = {e: [a for a in visiveis if a.etapa == e] for e in ETAPAS}
    situacoes = {a.id: svc.situacao(a, hoje) for a in todos}
    andamento = [a for a in todos if a.descartado_em is None and a.etapa != 'cliente']
    novos = [a for a in todos if a.etapa == 'cliente' and a.primeiro_pedido and a.primeiro_pedido.year == ano]
    faturado = svc.faturado_no_ano(novos, ano)
    valores, _ = premissas_para_plano()
    meta_qtd = (valores.get('realista') or {}).get('novos_qtd')
    meta_media = (valores.get('realista') or {}).get('novos_receita_media')
    descartados = [a for a in todos if a.descartado_em]
    aberto = None
    if request.args.get('a', '').isdigit():
        aberto = db.session.get(AlvoProspeccao, int(request.args['a']))
    responsaveis = sorted({a.responsavel for a in todos if a.responsavel} | {'Reis', 'Gutierre'})
    return render_template(
        'prospeccao/funil.html', colunas=colunas, situacoes=situacoes, f=f, aberto=aberto, ano=ano, hoje=hoje,
        andamento=andamento, novos=novos, faturado=faturado, meta_qtd=meta_qtd, meta_media=meta_media,
        descartados=descartados, responsaveis=responsaveis, visiveis=visiveis,
        em_proposta=[a for a in andamento if a.etapa == 'proposta'],
        atencao=[a for a in andamento if situacoes[a.id]],
        vencidos=[i for i, s in situacoes.items() if s == 'vencido'],
        grupos=GrupoEconomico.query.order_by(GrupoEconomico.nome).all(),
        ETAPAS=ETAPAS, ROTULOS=ROTULOS_ETAPA, SEGMENTOS=SEGMENTOS, ORIGENS=ORIGENS, LIMITE=LIMITE_ANDAMENTO)


def _executar(funcao, *args, ok='Salvo.', alvo_id=None):
    usuario = exigir('operar').nome
    try:
        alvo = funcao(*args, usuario)
        db.session.commit()
        flash(ok, 'success')
        return _voltar(getattr(alvo, 'id', alvo_id))
    except LookupError:
        db.session.rollback()
        abort(404)
    except ValueError as erro:
        db.session.rollback()
        flash(str(erro), 'danger')
        return _voltar(alvo_id)


@bp.post('/novo')
def novo():
    return _executar(svc.criar, request.form, ok='Alvo cadastrado.')


@bp.post('/<int:alvo_id>/editar')
def editar(alvo_id):
    return _executar(svc.editar, alvo_id, request.form, alvo_id=alvo_id)


@bp.post('/<int:alvo_id>/etapa')
def etapa(alvo_id):
    return _executar(svc.mudar_etapa, alvo_id, request.form, ok='Etapa e próximo passo salvos.', alvo_id=alvo_id)


@bp.post('/<int:alvo_id>/contato')
def contato(alvo_id):
    return _executar(svc.registrar_contato, alvo_id, request.form, ok='Contato registrado.', alvo_id=alvo_id)


@bp.post('/<int:alvo_id>/descartar')
def descartar(alvo_id):
    return _executar(svc.descartar, alvo_id, request.form, ok='Alvo descartado.', alvo_id=alvo_id)


@bp.post('/<int:alvo_id>/reabrir')
def reabrir(alvo_id):
    return _executar(svc.reabrir, alvo_id, ok='Alvo reaberto.', alvo_id=alvo_id)


@bp.post('/<int:alvo_id>/excluir')
def excluir(alvo_id):
    exigir('excluir')
    try:
        svc.excluir(alvo_id)
    except LookupError:
        abort(404)
    db.session.commit()
    flash('Alvo excluído.', 'success')
    return _voltar()


@bp.app_template_filter('cnpj_fmt')
def _cnpj_fmt(cnpj):
    if not cnpj or not re.fullmatch(r'\d{14}', cnpj):
        return cnpj or '—'
    return f'{cnpj[:2]}.{cnpj[2:5]}.{cnpj[5:8]}/{cnpj[8:12]}-{cnpj[12:]}'
