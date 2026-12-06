from datetime import date, datetime

from flask import Blueprint, abort, flash, g, jsonify, redirect, render_template, request, url_for
from sqlalchemy import func

from app.auditoria import registrar, sem_detalhe
from app.extensions import db
from app.permissoes import exigir
from app.models import (Cliente, ClasseABC, GrupoEconomico, LoteImportacao, PedidoVenda, RazaoSocialAlias,
                        RevisaoRaizCnpj, Segmento, SegmentoRegra)
from app.services.importacao.curva_abc import CurvaABCImportador
from app.services.grupos import desmesclar_grupo, mapa_grupo_final, mesclar_grupos, reajustar_vinculos_grupo, sugestoes_mescla
from app.services.segmentos import inferir_todos, normalizar
from app.services.importacao.curva_abc_grupo import CurvaABCGrupoImportador
from app.services.importacao.empresas import EmpresasImportador
from app.services.importacao.nps import NPSImportador
from app.services.importacao.retencao import RetencaoImportador
from app.services.importacao.vendas import importar_vendas, sugerir_cobertura
from app.services.planejamento.cache import atualizar_apos_importacao
from app.services.priorizacao import recalcular_todos

bp = Blueprint('importacao', __name__)

FONTES_DO_PLANEJAMENTO = {'retencao', 'curva_abc_grupo', 'empresas'}
IMPORTADORES = {
    'retencao': ('Retenção', RetencaoImportador),
    'nps': ('NPS', NPSImportador),
    'curva_abc': ('Curva ABC', CurvaABCImportador),
    'curva_abc_grupo': ('Curva ABC por grupo', CurvaABCGrupoImportador),
    'empresas': ('Empresas', EmpresasImportador),
}


def _avisar_planejamento():
    """Recalcula as métricas do planejamento depois de uma importação já gravada; só avisa se falhar."""
    aviso = atualizar_apos_importacao(g.usuario.nome)
    if aviso:
        flash(aviso, 'warning')


@bp.route('/importacao')
def importacao():
    aliases_sem_match = RazaoSocialAlias.query.filter_by(cliente_id=None, motivo_pendencia='sem_match').all()
    aliases_ambiguos = RazaoSocialAlias.query.filter_by(cliente_id=None, motivo_pendencia='ambiguo').all()
    clientes = Cliente.query.order_by(Cliente.razao_social).all()
    revisoes_grupo = RevisaoRaizCnpj.query.filter_by(grupo_escolhido_id=None).all()

    ids_candidatos = {gid for rev in revisoes_grupo for gid in rev.grupos_candidatos}
    grupos_candidatos = GrupoEconomico.query.filter(GrupoEconomico.id.in_(ids_candidatos)).all()
    grupos = {g.id: g.nome for g in grupos_candidatos}
    detalhe_grupos = {
        g.id: {
            'nome': g.nome,
            'total_vendas_centavos': g.total_vendas_centavos or 0,
            'clientes': Cliente.query.filter_by(grupo_id=g.id).order_by(Cliente.razao_social).all(),
        }
        for g in grupos_candidatos
    }
    sugestoes_por_raiz = {
        rev.raiz: {gid for ids in sugestoes_mescla(
            [g for g in grupos_candidatos if g.id in rev.grupos_candidatos]).values() for gid in ids}
        for rev in revisoes_grupo
    }

    mesclados = GrupoEconomico.query.filter(GrupoEconomico.mesclado_em_id.isnot(None)).order_by(GrupoEconomico.nome).all()
    nomes_finais = {g.id: g.nome for g in GrupoEconomico.query.filter(
        GrupoEconomico.id.in_(set(mapa_grupo_final().values()))).all()} if mesclados else {}
    grupos_mesclados = [(g, nomes_finais.get(mapa_grupo_final()[g.id])) for g in mesclados]

    return render_template('importacao.html', fontes=IMPORTADORES, grupos_mesclados=grupos_mesclados,
                           aliases_sem_match=aliases_sem_match, aliases_ambiguos=aliases_ambiguos,
                           clientes=clientes,
                           revisoes_grupo=revisoes_grupo,
                           grupos=grupos, detalhe_grupos=detalhe_grupos,
                           sugestoes_por_raiz=sugestoes_por_raiz)


@bp.route('/importacao/<fonte>', methods=['POST'])
def importar(fonte):
    if fonte not in IMPORTADORES:
        flash('Fonte de importação desconhecida.', 'danger')
        return redirect(url_for('importacao.importacao'))

    exigir('importar')
    nome_fonte, ImportadorClasse = IMPORTADORES[fonte]
    arquivo = request.files.get('arquivo')
    if not arquivo:
        flash('Selecione um arquivo CSV.', 'danger')
        return redirect(url_for('importacao.importacao'))

    try:
        importador = ImportadorClasse()
        if fonte in ('curva_abc', 'curva_abc_grupo'):
            inicio, fim = _periodo_formulario()
            importador = ImportadorClasse(janela_inicio=inicio, janela_fim=fim)
        with sem_detalhe():
            resultado = importador.processar(arquivo)
            registrar('importacao', entidade=fonte, resumo=(
                f'{nome_fonte}: {resultado.total_linhas} linha(s), {resultado.sucesso} ok, '
                f'{resultado.qtd_erros} erro(s)'),
                depois={'arquivo': arquivo.filename, 'linhas': resultado.total_linhas,
                        'sucesso': resultado.sucesso, 'erros': resultado.qtd_erros})
            db.session.commit()
            recalcular_todos()
        if fonte in FONTES_DO_PLANEJAMENTO:
            _avisar_planejamento()

        msg = (f'{nome_fonte}: {resultado.total_linhas} linha(s) lidas, '
               f'{resultado.sucesso} processada(s), {resultado.qtd_erros} erro(s).')
        if 'casados_automaticamente' in resultado.extra:
            msg += (f" {resultado.extra['casados_automaticamente']} casado(s) automaticamente, "
                    f"{resultado.extra['sem_match']} sem match (resolução manual necessária).")
        flash(msg, 'success' if resultado.qtd_erros == 0 else 'warning')

        for aviso in resultado.extra.get('avisos', []):
            flash(aviso, 'warning')

        for linha_num, erros in resultado.erros[:20]:
            flash(f'Linha {linha_num}: {", ".join(erros)}', 'danger')
    except Exception as e:
        db.session.rollback()
        registrar('importacao', entidade=fonte, resumo=f'Falha ao importar {nome_fonte}', resultado='erro')
        db.session.commit()
        flash(f'Erro ao importar {nome_fonte}: {str(e)}', 'danger')

    return redirect(url_for('importacao.importacao'))


@bp.route('/importacao/curva_abc/resolver/<int:alias_id>', methods=['POST'])
def resolver_alias(alias_id):
    exigir('operar')
    alias = RazaoSocialAlias.query.get_or_404(alias_id)
    cliente_id = request.form.get('cliente_id')
    if cliente_id:
        alias.cliente_id = int(cliente_id)
        alias.resolvido_manualmente = True
        alias.motivo_pendencia = None
        alias.candidatos_ambiguos_ids = None

        if alias.trimestre_referencia_pendente:
            classe_abc = ClasseABC.query.filter_by(
                cliente_id=alias.cliente_id,
                trimestre_referencia=alias.trimestre_referencia_pendente).first()
            if not classe_abc:
                classe_abc = ClasseABC(cliente_id=alias.cliente_id,
                                       trimestre_referencia=alias.trimestre_referencia_pendente)
                db.session.add(classe_abc)
            classe_abc.janela_inicio = alias.janela_inicio_pendente
            classe_abc.janela_fim = alias.janela_fim_pendente
            classe_abc.importado_em = alias.importado_em_pendente
            classe_abc.classe = alias.classe_pendente
            classe_abc.total_vendas = alias.total_vendas_pendente
            classe_abc.percentual_individual = alias.percentual_individual_pendente
            classe_abc.percentual_acumulado = alias.percentual_acumulado_pendente

        registrar('resolveu_alias', entidade='razao_social_alias', entidade_id=alias.id,
                  resumo='Razão social associada manualmente a um cliente',
                  depois={'cliente_id': alias.cliente_id})
        db.session.commit()
        recalcular_todos()
        flash(f'"{alias.razao_social_planilha}" associado ao cliente selecionado.', 'success')
    return redirect(url_for('importacao.importacao'))


def _periodo_formulario():
    try:
        inicio = date.fromisoformat(request.form.get('cobertura_inicio', ''))
        fim = date.fromisoformat(request.form.get('cobertura_fim', ''))
    except ValueError as erro:
        raise ValueError('Informe as datas inicial e final do relatório') from erro
    if inicio > fim:
        raise ValueError('A data inicial deve ser anterior ou igual à final')
    return inicio, fim


def _autorizar_vendas():
    exigir('importar')


@bp.post('/importacao/vendas/sugerir-cobertura')
def suggest_vendas():
    _autorizar_vendas()
    arquivo = request.files.get('arquivo')
    if not arquivo:
        return jsonify(erro='Selecione um CSV'), 400
    try:
        inicio, fim = sugerir_cobertura(arquivo)
    except ValueError as erro:
        return jsonify(erro=str(erro)), 400
    return jsonify(inicio=inicio.isoformat(), fim=fim.isoformat())


@bp.post('/importacao/vendas')
def importar_pedidos_venda():
    _autorizar_vendas()
    arquivo = request.files.get('arquivo')
    try:
        if request.form.get('confirmar_cobertura') != 'sim':
            raise ValueError('Confirme a cobertura do relatório antes de importar')
        if not arquivo or not arquivo.filename:
            raise ValueError('Selecione um arquivo CSV')
        inicio, fim = _periodo_formulario()
        lote, duplicado = importar_vendas(arquivo, inicio, fim, g.usuario.nome)
    except ValueError as erro:
        registrar('importacao_vendas', entidade='lote_importacao', resumo=str(erro), resultado='erro')
        db.session.commit()
        flash(str(erro), 'danger')
        return redirect(url_for('importacao.importacao'))
    registrar('importacao_vendas', entidade='lote_importacao', entidade_id=lote.id,
              resumo=f'Lote {lote.id} {lote.status}' + (' (arquivo já publicado)' if duplicado else ''),
              depois={'arquivo': arquivo.filename, 'pedidos': lote.qtd_pedidos, 'status': lote.status,
                      'duplicado': duplicado, 'erros': len(lote.erros or [])})
    db.session.commit()
    if not duplicado and lote.status == 'publicado':
        _avisar_planejamento()

    if duplicado:
        flash('Este arquivo já foi publicado. Exibindo o lote original.', 'info')
    return redirect(url_for('importacao.lote_vendas', lote_id=lote.id))


@bp.get('/importacao/vendas/lotes/<int:lote_id>')
def lote_vendas(lote_id):
    lote = db.get_or_404(LoteImportacao, lote_id)
    return render_template('lote_vendas.html', lote=lote)


@bp.post('/importacao/vendas/validar-cliente/<int:cliente_id>')
def validar_cliente_venda(cliente_id):
    _autorizar_vendas()
    cliente = db.get_or_404(Cliente, cliente_id)
    if cliente.cadastro_pendente:
        cliente.cadastro_validado_em = datetime.utcnow()
        registrar('validou_cadastro', entidade='cliente', entidade_id=cliente.id,
                  resumo='Cadastro criado por pedido validado')
        db.session.commit()
        recalcular_todos()
    return redirect(url_for('importacao.importacao'))


def _autorizar_revisao():
    return exigir('operar').nome


@bp.post('/importacao/grupos/revisar/<raiz>')
def revisar_grupo(raiz):
    usuario = _autorizar_revisao()
    revisao = db.get_or_404(RevisaoRaizCnpj, raiz)
    grupo = request.form.get('grupo_id', type=int)
    if grupo not in revisao.grupos_candidatos:
        abort(400)
    revisao.grupo_escolhido_id = grupo
    revisao.revisado_por = usuario
    reajustar_vinculos_grupo()
    registrar('resolveu_raiz_grupo', entidade='revisao_raiz_cnpj', entidade_id=raiz,
              resumo=f'Raiz {raiz} atribuída ao grupo {grupo}', depois={'grupo_id': grupo})
    db.session.commit()
    return redirect(url_for('importacao.importacao'))


@bp.post('/importacao/grupos/mesclar/<raiz>')
def mesclar_grupo(raiz):
    _autorizar_revisao()
    revisao = db.get_or_404(RevisaoRaizCnpj, raiz)
    ids_origem = request.form.getlist('grupos_origem', type=int)
    id_destino = request.form.get('grupo_destino', type=int)
    if id_destino not in revisao.grupos_candidatos or not set(ids_origem) <= set(revisao.grupos_candidatos):
        abort(400)
    try:
        antes = mesclar_grupos(ids_origem, id_destino)
    except ValueError as erro:
        db.session.rollback()
        flash(str(erro), 'danger')
        return redirect(url_for('importacao.importacao'))
    registrar('mesclou_grupos', entidade='grupo_economico', entidade_id=id_destino,
              resumo=f'Raiz {raiz}: {len(ids_origem)} grupo(s) mesclado(s) no grupo {id_destino}',
              antes=antes, depois={'grupo_destino': id_destino, 'origens': ids_origem,
                                   'total_vendas_centavos': db.session.get(GrupoEconomico, id_destino).total_vendas_centavos})
    db.session.commit()
    _avisar_planejamento()
    flash('Grupos mesclados.', 'success')
    return redirect(url_for('importacao.importacao'))


@bp.post('/importacao/grupos/desmesclar/<int:grupo_id>')
def desmesclar(grupo_id):
    _autorizar_revisao()
    try:
        antes = desmesclar_grupo(grupo_id)
    except ValueError as erro:
        db.session.rollback()
        flash(str(erro), 'danger')
        return redirect(url_for('importacao.importacao'))
    destino_final = db.session.get(GrupoEconomico, antes['destino_final']['id'])
    grupo = db.session.get(GrupoEconomico, grupo_id)
    registrar('desmesclou_grupo', entidade='grupo_economico', entidade_id=grupo_id,
              resumo=f'Mesclagem do grupo {grupo_id} desfeita',
              antes=antes, depois={'grupo': {'id': grupo.id, 'total_vendas_centavos': grupo.total_vendas_centavos},
                                   'destino_final': {'id': destino_final.id,
                                                     'total_vendas_centavos': destino_final.total_vendas_centavos}})
    db.session.commit()
    _avisar_planejamento()
    flash(f'Mesclagem do grupo "{grupo.nome}" desfeita.', 'success')
    return redirect(url_for('importacao.importacao'))


@bp.get('/importacao/segmentos')
def segmentos():
    # Fila de validação: maiores faturamentos primeiro, pendentes antes dos validados.
    faturamento = dict(db.session.query(PedidoVenda.cliente_id, func.sum(PedidoVenda.total_com_ipi_centavos))
                       .group_by(PedidoVenda.cliente_id).all())
    clientes = Cliente.query.all()
    clientes.sort(key=lambda c: (c.segmento_status == 'validado', -(faturamento.get(c.id) or 0), c.razao_social))
    return render_template('segmentos.html', clientes=clientes, faturamento=faturamento,
                           opcoes=Segmento.query.order_by(Segmento.nome).all(),
                           regras=SegmentoRegra.query.order_by(SegmentoRegra.termo).all())


@bp.post('/importacao/segmentos/inferir')
def inferir_segmentos():
    _autorizar_revisao()
    alterados = inferir_todos()
    registrar('inferiu_segmentos', entidade='cliente', resumo=f'{alterados} proposta(s) de segmento geradas/atualizadas',
              depois={'alterados': alterados})
    db.session.commit()
    return redirect(url_for('importacao.segmentos'))


@bp.post('/importacao/segmentos/validar')
def validar_segmentos():
    usuario = _autorizar_revisao()
    ids = request.form.getlist('cliente_id', type=int)
    selecionados = Cliente.query.filter(Cliente.id.in_(ids)).all()
    for cliente in selecionados:
        segmento_id = request.form.get(f'segmento_{cliente.id}', type=int)
        segmento = db.session.get(Segmento, segmento_id) if segmento_id is not None else None
        if segmento is None:
            db.session.rollback()
            abort(400)
        anterior = cliente.segmento.nome if cliente.segmento else None
        cliente.segmento = segmento
        cliente.segmento_status = 'validado'
        cliente.segmento_validado_por = usuario
        cliente.segmento_validado_em = datetime.utcnow()
        registrar('validou_segmento', entidade='cliente', entidade_id=cliente.id,
                  resumo=f'Segmento validado: {segmento.nome}',
                  antes={'segmento': anterior}, depois={'segmento': segmento.nome})
    db.session.commit()
    return redirect(url_for('importacao.segmentos'))


@bp.post('/importacao/segmentos/regras')
def adicionar_regra_segmento():
    usuario = _autorizar_revisao()
    termo = normalizar(request.form.get('termo', ''))
    segmento = db.session.get(Segmento, request.form.get('segmento_id', type=int) or 0)
    if len(termo) < 3 or segmento is None:
        flash('Informe um termo com pelo menos 3 letras e escolha o segmento.', 'danger')
        return redirect(url_for('importacao.segmentos'))
    existente = SegmentoRegra.query.filter_by(termo=termo).first()
    if existente:
        antes = existente.segmento.nome
        existente.segmento = segmento
        registrar('alterou_regra_segmento', entidade='segmento_regra', entidade_id=existente.id,
                  resumo=f'Termo "{termo}" agora aponta para {segmento.nome}',
                  antes={'segmento': antes}, depois={'segmento': segmento.nome})
    else:
        db.session.add(SegmentoRegra(termo=termo, segmento=segmento, criado_por=usuario))
        registrar('criou_regra_segmento', entidade='segmento_regra', resumo=f'Termo "{termo}" -> {segmento.nome}',
                  depois={'termo': termo, 'segmento': segmento.nome})
    db.session.commit()
    return redirect(url_for('importacao.segmentos'))


@bp.post('/importacao/segmentos/regras/<int:regra_id>/excluir')
def excluir_regra_segmento(regra_id):
    exigir('excluir')
    regra = db.get_or_404(SegmentoRegra, regra_id)
    registrar('excluiu_regra_segmento', entidade='segmento_regra', entidade_id=regra.id,
              antes={'termo': regra.termo, 'segmento': regra.segmento.nome}, resumo=f'Termo "{regra.termo}" removido')
    db.session.delete(regra)
    db.session.commit()
    return redirect(url_for('importacao.segmentos'))
