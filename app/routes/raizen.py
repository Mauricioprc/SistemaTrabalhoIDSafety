from datetime import datetime
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

from flask import Blueprint, current_app, flash, redirect, render_template, request, send_from_directory, url_for
from sqlalchemy import or_
from sqlalchemy.orm import joinedload
from werkzeug.utils import secure_filename

from app.auditoria import registrar
from app.extensions import db
from app.permissoes import exigir
from app.models import Contato, Pedido, Unidade
from app.utils.formatters import limpar_input

bp = Blueprint('raizen', __name__)


FILTROS_PENDENCIA_VALIDOS = ('pedidos', 'cobrados')

# Mínimo de dígitos pra comparar só os números (ignorando espaço, ponto, traço).
# Evita que "1" ou "20" case com metade dos arquivos.
MIN_DIGITOS_BUSCA_PEDIDO = 4


def pedido_casa_busca(pedido, q):
    """True se o número do pedido de compra (nome do PDF, sem a pasta) bate com a busca."""
    nome = pedido.numero.lower()
    termo = q.strip().lower()
    if not termo:
        return False
    if termo in nome:
        return True
    digitos = limpar_input(termo)
    return len(digitos) >= MIN_DIGITOS_BUSCA_PEDIDO and digitos in limpar_input(nome)


@bp.route('/raizen')
def raizen():
    q = request.args.get('q', '')
    filtro = request.args.get('filtro', '')
    if filtro not in FILTROS_PENDENCIA_VALIDOS:
        filtro = ''  # qualquer valor desconhecido cai em "Todas", nunca quebra a tela

    q = q.strip()
    if q:
        s = f"%{q}%"
        l = limpar_input(q)
        condicoes = [Unidade.nome.like(s), Unidade.cidade.like(s)]
        if l:
            # Sem dígitos, cnpj.like('') casaria toda unidade com CNPJ vazio.
            condicoes.append(Unidade.cnpj.like(l))
        unidades = Unidade.query.filter(or_(*condicoes)).all()
        # Busca também pelo número do pedido de compra da Raízen, que vem no
        # nome do PDF anexado ao pedido.
        ja_achadas = {u.id for u in unidades}
        for pedido in Pedido.query.options(joinedload(Pedido.unidade)).all():
            if pedido_casa_busca(pedido, q):
                if pedido.unidade_id not in ja_achadas:
                    ja_achadas.add(pedido.unidade_id)
                    unidades.append(pedido.unidade)
    else:
        unidades = Unidade.query.all()

    from app.models import Cliente
    clientes_por_cnpj = {c.cnpj: c for c in Cliente.query.options(joinedload(Cliente.propostas)).all()}
    for u in unidades:
        u.cliente_vinculado = clientes_por_cnpj.get(limpar_input(u.cnpj))
        u.tem_pedido_pendente = any(p.status == 'Pendente' for p in u.pedidos)
        # "Cobrado" = pedido já cobrado/contatado, mas ainda sem retorno/resolução.
        u.tem_pedido_cobrado = any(p.status == 'Cobrado' for p in u.pedidos)
        # Pedidos cujo número (nome do PDF) bate com a busca, pra mostrar na lista.
        u.pedidos_da_busca = [p for p in u.pedidos if pedido_casa_busca(p, q)] if q else []

    # Contagens pro rótulo de cada botão de filtro — sobre o resultado da
    # busca (q) mas antes do filtro de pendência ser aplicado, senão o botão
    # que não está ativo sempre mostraria a contagem já filtrada por ele
    # mesmo (inútil pra decidir se vale a pena clicar).
    contagens_filtro = {
        'total': len(unidades),
        'pedidos': sum(1 for u in unidades if u.tem_pedido_pendente),
        'cobrados': sum(1 for u in unidades if u.tem_pedido_cobrado),
    }

    # O modal "Lançar Pedido" precisa listar TODAS as unidades da busca,
    # mesmo com o filtro de pendência ativo reduzindo os cards visíveis —
    # senão fica impossível lançar pedido pra uma unidade que sumiu da tela
    # por não ter pendência ainda.
    unidades_para_modal = list(unidades)

    if filtro == 'pedidos':
        unidades = [u for u in unidades if u.tem_pedido_pendente]
    elif filtro == 'cobrados':
        unidades = [u for u in unidades if u.tem_pedido_cobrado]

    # --- ORDENAÇÃO INTELIGENTE ---
    # O foco da tela é o PEDIDO, não a proposta:
    # 2 = Pedido pendente (ainda não cobrado) -> precisa de ação agora -> Topo
    # 1 = Pedido já cobrado, aguardando retorno
    # 0 = Sem pedido pendente/cobrado
    def get_prioridade(u):
        if u.tem_pedido_pendente:
            return 2
        if u.tem_pedido_cobrado:
            return 1
        return 0

    unidades = sorted(unidades, key=lambda u: (get_prioridade(u), u.nome), reverse=True)

    return render_template('raizen.html', unidades=unidades, unidades_para_modal=unidades_para_modal,
                           q=q, filtro=filtro, contagens_filtro=contagens_filtro)


@bp.post('/marcar_cobrado/<int:id>')
def marcar_cobrado(id):
    exigir('operar')
    data_cobranca = datetime.now(ZoneInfo('America/Sao_Paulo')).date()
    atualizados = Pedido.query.filter_by(id=id, status='Pendente').update(
        {Pedido.status: 'Cobrado', Pedido.data_cobranca: data_cobranca}
    )
    db.session.commit()
    if atualizados:
        registrar('alterou', entidade='pedido', entidade_id=id, resumo='Cobrança registrada',
                  antes={'status': 'Pendente'}, depois={'status': 'Cobrado', 'data_cobranca': data_cobranca})
        db.session.commit()
        flash('Cobrança registrada.', 'info')
    return redirect(request.referrer or url_for('raizen.raizen'))


@bp.route('/unidade/<int:id>')
def detalhe_unidade(id):
    unidade = Unidade.query.get_or_404(id)
    pedidos = Pedido.query.filter_by(unidade_id=id)
    pendentes = pedidos.filter_by(status='Pendente').order_by(Pedido.data_upload.asc()).all()
    cobrados = pedidos.filter_by(status='Cobrado').order_by(Pedido.data_upload.desc()).all()
    concluidos = pedidos.filter_by(status='Concluído').order_by(Pedido.data_upload.desc()).limit(10).all()
    return render_template('detalhe_unidade.html', unidade=unidade, pendentes=pendentes,
                           cobrados=cobrados, concluidos=concluidos)


@bp.route('/criar_unidade', methods=['POST'])
def criar_unidade():
    exigir('operar')
    nome = request.form.get('nome')
    if nome:
        nova = Unidade(nome=nome, cnpj=limpar_input(request.form.get('cnpj')), cidade=request.form.get('cidade'))
        db.session.add(nova)
        db.session.commit()
        flash('Unidade criada!', 'success')
    return redirect(url_for('raizen.raizen'))


@bp.route('/editar_unidade/<int:id>', methods=['POST'])
def editar_unidade(id):
    exigir('operar')
    u = Unidade.query.get_or_404(id)
    u.nome = request.form.get('nome')
    u.cidade = request.form.get('cidade')
    u.cnpj = limpar_input(request.form.get('cnpj'))
    u.contato = request.form.get('contato')
    u.telefone = request.form.get('telefone')
    u.email = request.form.get('email')
    db.session.commit()
    flash('Atualizado!', 'success')
    return redirect(url_for('raizen.raizen'))


@bp.route('/excluir_unidade/<int:id>', methods=['POST'])
def excluir_unidade(id):
    exigir('excluir')
    u = Unidade.query.get_or_404(id)
    db.session.delete(u)
    db.session.commit()
    flash('Excluído!', 'success')
    return redirect(url_for('raizen.raizen'))


@bp.route('/pedido/<int:id>/pdf')
def pdf_pedido(id):
    pedido = Pedido.query.get_or_404(id)
    resposta = send_from_directory(
        current_app.config['PASTA_PDFS'], pedido.arquivo, mimetype='application/pdf'
    )
    resposta.cache_control.private = True
    resposta.cache_control.no_store = True
    resposta.headers['X-Content-Type-Options'] = 'nosniff'
    return resposta


@bp.route('/lancar_pedido', methods=['POST'])
def lancar_pedido():
    exigir('operar')
    unidade = Unidade.query.filter_by(id=request.form.get('unidade_id', type=int)).first()
    arquivo = request.files.get('arquivo')
    retorno = url_for('raizen.raizen')
    if unidade and request.form.get('origem') == 'detalhe':
        retorno = url_for('raizen.detalhe_unidade', id=unidade.id)
    if not unidade or not arquivo:
        flash('Selecione uma unidade e um arquivo PDF.', 'warning')
        return redirect(retorno)

    nome = secure_filename(arquivo.filename)
    if not nome.lower().endswith('.pdf') or len(nome) > 167 or arquivo.stream.read(5) != b'%PDF-':
        flash('Selecione um PDF válido com um nome de até 167 caracteres.', 'warning')
        return redirect(retorno)
    arquivo.stream.seek(0)

    pasta = Path(current_app.config['PASTA_PDFS']) / uuid4().hex
    pasta.mkdir(parents=True, exist_ok=False, mode=0o700)
    destino = pasta / nome
    try:
        arquivo.save(destino)
        db.session.add(Pedido(arquivo=f'{pasta.name}/{nome}', unidade_id=unidade.id,
                              observacao=request.form.get('observacao'), data_upload=datetime.now().date()))
        db.session.commit()
    except Exception:
        db.session.rollback()
        destino.unlink(missing_ok=True)
        pasta.rmdir()
        raise

    flash('Pedido lançado!', 'success')
    return redirect(retorno)


@bp.post('/concluir_pedido/<int:id>')
def concluir_pedido(id):
    exigir('operar')
    p = Pedido.query.get(id)
    if p:
        p.status = 'Concluído'
        db.session.commit()
        flash('Concluído!', 'success')
    return redirect(request.referrer or url_for('raizen.raizen'))


@bp.route('/excluir_pedido/<int:id>', methods=['POST'])
def excluir_pedido(id):
    exigir('excluir')
    p = Pedido.query.get_or_404(id)
    uid = p.unidade_id
    db.session.delete(p)
    db.session.commit()
    flash('Excluído.', 'success')
    return redirect(url_for('raizen.detalhe_unidade', id=uid))


@bp.route('/editar_pedido_obs/<int:id>', methods=['POST'])
def editar_pedido_obs(id):
    exigir('operar')
    p = Pedido.query.get_or_404(id)
    p.observacao = request.form.get('observacao')
    db.session.commit()
    flash('Atualizado.', 'success')
    return redirect(url_for('raizen.detalhe_unidade', id=p.unidade_id))


@bp.route('/adicionar_contato/<int:unidade_id>', methods=['POST'])
def adicionar_contato(unidade_id):
    exigir('operar')
    nome = request.form.get('nome')
    if nome:
        db.session.add(Contato(nome=nome, cargo=request.form.get('cargo'), telefone=request.form.get('telefone'),
                                email=request.form.get('email'), unidade_id=unidade_id))
        db.session.commit()
        flash('Contato adicionado!', 'success')
    return redirect(url_for('raizen.detalhe_unidade', id=unidade_id))


@bp.route('/editar_contato/<int:id>', methods=['POST'])
def editar_contato(id):
    exigir('operar')
    c = Contato.query.get_or_404(id)
    c.nome = request.form.get('nome')
    c.cargo = request.form.get('cargo')
    c.telefone = request.form.get('telefone')
    c.email = request.form.get('email')
    db.session.commit()
    flash('Contato atualizado!', 'success')
    return redirect(url_for('raizen.detalhe_unidade', id=c.unidade_id))


@bp.route('/excluir_contato/<int:id>', methods=['POST'])
def excluir_contato(id):
    exigir('excluir')
    c = Contato.query.get_or_404(id)
    uid = c.unidade_id
    db.session.delete(c)
    db.session.commit()
    flash('Contato removido.', 'success')
    return redirect(url_for('raizen.detalhe_unidade', id=uid))
