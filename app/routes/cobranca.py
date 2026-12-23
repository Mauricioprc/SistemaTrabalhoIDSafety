from datetime import datetime, timedelta

from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for
from sqlalchemy.orm import selectinload

from app.config import DIAS_MINIMOS_COBRANCA, DIAS_RETORNO_APOS_OK
from app.registro_importacao import registrar_importacao
from app.extensions import db
from app.permissoes import exigir
from app.models import Cliente, Proposta
from app.models.proposta import STATUS_COBRANCA_VALIDOS
from app.services.importacao.propostas import RemocaoGrandeDemais, importar_propostas
from app.services.planejamento.cache import atualizar_apos_importacao
from app.services.cobranca import data_de_retorno, hoje_brasilia, proposta_na_fila
from app.services.painel_acao import (CHAVES_FAIXAS_DIAS_PARADO, FAIXAS_FORA_DA_FILA, ORDENACAO_PADRAO, ORDENACOES,
                                      montar_painel, resumo_propostas_paradas)

bp = Blueprint('cobranca', __name__)


def processar_propostas(arquivo):
    """Importa a planilha de propostas e avisa o resultado. Usada pela tela de
    Propostas paradas e pela tela de Importação."""
    exigir('importar')
    if not arquivo or not arquivo.filename:
        flash('Selecione a planilha de propostas.', 'danger')
        return
    confirmado = request.form.get('confirmar_remocao') == 'sim'
    try:
        resultado = importar_propostas(arquivo, g.usuario.nome, confirmar_remocao=confirmado)
        session.pop('confirmar_remocao_propostas', None)
        registrar_importacao('importacao_propostas', entidade='proposta', resumo=(
            f"{resultado['clientes_novos']} clientes novos, {resultado['propostas_novas']} novas, "
            f"{resultado['propostas_atualizadas']} atualizadas, {resultado['propostas_removidas']} removidas"),
            depois={k: resultado[k] for k in ('clientes_novos', 'propostas_novas',
                                              'propostas_atualizadas', 'propostas_removidas')})
        db.session.commit()
        aviso = atualizar_apos_importacao(g.usuario.nome)
        if aviso:
            flash(aviso, 'warning')
        flash(f"Processado! {resultado['clientes_novos']} clientes novos, "
              f"{resultado['propostas_novas']} propostas novas, "
              f"{resultado['propostas_atualizadas']} atualizadas, "
              f"{resultado['propostas_removidas']} removidas.", 'success')
    except RemocaoGrandeDemais as trava:
        db.session.rollback()
        session['confirmar_remocao_propostas'] = {'removidas': trava.removidas, 'total': trava.total}
        flash(f'Nada foi importado. Este arquivo apagaria {trava.removidas} das {trava.total} propostas '
              'pendentes de hoje. Confira se exportou a lista completa. Se estiver certo, marque '
              '"Confirmo" e importe de novo.', 'warning')
    except Exception as e:
        db.session.rollback()
        registrar_importacao('importacao_propostas', entidade='proposta', resultado='erro',
                  resumo=f'Falha ao importar propostas: {type(e).__name__}')
        db.session.commit()
        flash(f'Erro: {str(e)}', 'danger')


@bp.route('/cobranca', methods=['GET', 'POST'])
def cobranca():
    """Fila de cobrança: clientes com proposta aberta há 30 dias ou mais, da mais antiga para a mais nova."""
    if request.method == 'POST':
        processar_propostas(request.files.get('planilha'))
        return redirect(url_for('cobranca.cobranca'))

    q = request.args.get('q', '')
    filtro = request.args.get('filtro', '')  # faixa de idade (parada_0_15/15_30/30_60/60_mais)
    if filtro not in CHAVES_FAIXAS_DIAS_PARADO:
        filtro = ''
    ordenar = request.args.get('ordenar', '')  # '' (mais antigas) / 'valor' / 'prioridade'
    if ordenar not in ORDENACOES or ordenar == ORDENACAO_PADRAO:
        ordenar = ''

    todos_clientes = Cliente.query.options(selectinload(Cliente.propostas)).all()

    return render_template('painel_acao.html', linhas=montar_painel(todos_clientes, filtro, q, ordenar=ordenar),
                           resumo=resumo_propostas_paradas(todos_clientes),
                           q=q, filtro=filtro, ordenar=ordenar, fora_da_fila=filtro in FAIXAS_FORA_DA_FILA,
                           dias_minimos=DIAS_MINIMOS_COBRANCA, dias_retorno=DIAS_RETORNO_APOS_OK)


@bp.route('/proposta/<int:id>/status/<status>', methods=['POST'])
def marcar_status_proposta(id, status):
    exigir('operar')
    if status not in STATUS_COBRANCA_VALIDOS:
        flash(f'Status inválido: {status}.', 'danger')
        return redirect(request.referrer or url_for('cobranca.cobranca'))

    p = Proposta.query.get(id)
    if p:
        p.status_cobranca = status
        p.data_ultima_mudanca_status = datetime.utcnow()
        if status == 'Ok':
            p.data_ultima_cobranca = p.data_ultima_mudanca_status
        db.session.commit()
        if status == 'Ok':
            flash(f'Proposta #{p.numero_proposta} cobrada. Volta para a fila em '
                  f'{data_de_retorno(p):%d/%m} se continuar aberta.', 'info')
        else:
            flash(f'Proposta #{p.numero_proposta}: {status}.', 'info')
    return redirect(request.referrer or url_for('cobranca.cobranca'))


@bp.route('/cliente/<int:id>/propostas/status/<status>', methods=['POST'])
def marcar_status_propostas_lote(id, status):
    """"Todas OK": vale só para as propostas do cliente que estão na fila hoje (as mesmas da mensagem)."""
    exigir('operar')
    if status not in STATUS_COBRANCA_VALIDOS:
        flash(f'Status inválido: {status}.', 'danger')
        return redirect(request.referrer or url_for('clientes.propostas_cliente', id=id))

    cliente = Cliente.query.get_or_404(id)
    atualizadas = 0
    agora = datetime.utcnow()
    hoje = hoje_brasilia()
    for p in cliente.propostas:
        if proposta_na_fila(p, hoje):
            p.status_cobranca = status
            p.data_ultima_mudanca_status = agora
            if status == 'Ok':
                p.data_ultima_cobranca = agora
            atualizadas += 1
    db.session.commit()
    if status == 'Ok':
        flash(f'{atualizadas} proposta(s) da fila marcadas como cobradas. Voltam em '
              f'{hoje + timedelta(days=DIAS_RETORNO_APOS_OK):%d/%m} se continuarem abertas.', 'info')
    else:
        flash(f'{atualizadas} proposta(s) marcadas como {status}.', 'info')
    return redirect(request.referrer or url_for('clientes.propostas_cliente', id=id))
