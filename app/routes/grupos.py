from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from app.auditoria import registrar
from app.extensions import db
from app.models import GrupoEconomico
from app.permissoes import exigir
from app.services.planejamento.cache import atualizar_apos_importacao
from app.services.grupos import mesclar_grupos, resumo_grupos_ativos, sugestoes_mescla

bp = Blueprint('grupos', __name__)


@bp.get('/grupos')
def grupos():
    exigir('ver')
    busca = request.args.get('busca', '').strip()
    itens = resumo_grupos_ativos(busca)
    # Sugestões olham todos os grupos ativos (não só a busca atual) e nunca são aplicadas sozinhas.
    ativos = {i['grupo'].id: i['grupo'] for i in resumo_grupos_ativos()}
    sugestoes = [[ativos[gid] for gid in ids] for ids in sugestoes_mescla(ativos.values()).values()]
    marcados = {int(v) for v in request.args.get('marcar', '').split(',') if v.strip().isdigit()}
    return render_template('grupos.html', itens=itens, busca=busca, sugestoes=sugestoes, marcados=marcados)


@bp.post('/grupos/mesclar')
def mesclar():
    usuario = exigir('operar')
    ids_origem = request.form.getlist('grupos_origem', type=int)
    id_destino = request.form.get('grupo_destino', type=int)
    if id_destino is None:
        abort(400)
    try:
        antes = mesclar_grupos(ids_origem, id_destino)
    except ValueError as erro:
        db.session.rollback()
        flash(str(erro), 'danger')
        return redirect(url_for('grupos.grupos'))
    destino = db.session.get(GrupoEconomico, id_destino)
    registrar('mesclou_grupos', entidade='grupo_economico', entidade_id=id_destino,
              resumo=f'{len(antes["origens"])} grupo(s) mesclado(s) em "{destino.nome}" (tela de grupos)',
              antes=antes, depois={'grupo_destino': id_destino, 'origens': [o['id'] for o in antes['origens']],
                                   'total_vendas_centavos': destino.total_vendas_centavos,
                                   'classe': destino.classe})
    db.session.commit()
    aviso = atualizar_apos_importacao(g.usuario.nome)
    if aviso:
        flash(aviso, 'warning')
    flash(f'{len(antes["origens"])} grupo(s) mesclado(s) em "{destino.nome}"; classe e percentuais recalculados.',
          'success')
    return redirect(url_for('grupos.grupos'))
