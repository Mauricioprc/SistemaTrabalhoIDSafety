from datetime import date, datetime

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from app.auditoria import registrar, sem_detalhe
from app.extensions import db
from app.permissoes import exigir
from app.models import Cliente, ClasseABC, LoteImportacao, RazaoSocialAlias
from app.services.importacao.curva_abc import CurvaABCImportador
from app.services.grupos import raizes_em_varios_grupos
from app.routes.cobranca import processar_propostas
from app.services.importacao.catalogo import montar_passos, periodo_sugerido_abc
from app.services.importacao.curva_abc_grupo import CurvaABCGrupoImportador
from app.services.importacao.empresas import EmpresasImportador
from app.services.importacao.nps import NPSImportador
from app.services.importacao.retencao import RetencaoImportador
from app.services.importacao.vendas import anos_carregados, cobertura_por_ano, importar_vendas, remover_ano, resumo_do_ano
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
    passos, outros, em_dia, proximo = montar_passos()
    abc_inicio, abc_fim = periodo_sugerido_abc()
    return render_template('importacao.html', anos=anos_carregados(), passos=passos, outros=outros, em_dia=em_dia, proximo=proximo,
                           abc_inicio=abc_inicio, abc_fim=abc_fim,
                           aliases_sem_match=aliases_sem_match, aliases_ambiguos=aliases_ambiguos,
                           clientes=clientes, qtd_raizes_em_varios_grupos=len(raizes_em_varios_grupos()))


@bp.post('/importacao/propostas')
def importar_propostas():
    processar_propostas(request.files.get('planilha'))
    return redirect(url_for('importacao.importacao'))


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


@bp.post('/importacao/vendas')
def importar_pedidos_venda():
    _autorizar_vendas()
    arquivo = request.files.get('arquivo')
    try:
        if not arquivo or not arquivo.filename:
            raise ValueError('Selecione um arquivo CSV')
        if request.form.get('cobertura_inicio') or request.form.get('cobertura_fim'):
            inicio, fim = _periodo_formulario()
        else:
            inicio, fim = cobertura_por_ano(arquivo)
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


@bp.get('/importacao/vendas/ano/<int:ano>/remover')
def confirmar_remocao_ano(ano):
    """Tela de confirmação: mostra o que será apagado antes de apagar."""
    _autorizar_vendas()
    resumo = resumo_do_ano(ano)
    if not resumo['pedidos']:
        flash(f'Não há pedidos de {ano} no sistema.', 'info')
        return redirect(url_for('importacao.importacao'))
    return render_template('remover_ano.html', resumo=resumo)


@bp.post('/importacao/vendas/ano/<int:ano>/remover')
def remover_ano_vendas(ano):
    _autorizar_vendas()
    if request.form.get('confirmacao', '').strip() != str(ano):
        flash(f'Para remover, digite {ano} no campo de confirmação.', 'warning')
        return redirect(url_for('importacao.confirmar_remocao_ano', ano=ano))
    resultado = remover_ano(ano)
    registrar('remocao_vendas_ano', entidade='lote_importacao', entidade_id=','.join(map(str, resultado['lotes_removidos'])) or None,
              resumo=f'Pedidos de {ano} removidos ({resultado["pedidos"]} pedidos)', antes=resultado)
    db.session.commit()
    _avisar_planejamento()
    flash(f'Pedidos de {ano} removidos: {resultado["pedidos"]} pedidos. Para trazer de volta, importe o arquivo de {ano} de novo.',
          'success')
    return redirect(url_for('importacao.importacao'))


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

