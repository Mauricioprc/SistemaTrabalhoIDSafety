from collections import defaultdict

from app.extensions import db
from app.models import Cliente, GrupoEconomico, RevisaoRaizCnpj
from app.services.segmentos import normalizar


def reajustar_vinculos_grupo():
    por_raiz = defaultdict(list)
    for cliente in Cliente.query.all():
        documento = cliente.cnpj or ''
        if len(documento) == 14 and documento.isascii() and documento.isdigit():
            por_raiz[documento[:8]].append(cliente)
        else:
            cliente.grupo_id = None
            cliente.origem_vinculo = 'individual_sem_grupo'

    revisoes = {r.raiz: r for r in RevisaoRaizCnpj.query.all()}
    for raiz, clientes in por_raiz.items():
        candidatos = sorted({
            c.grupo_id for c in clientes if c.origem_vinculo == 'abc_explicito' and c.grupo_id is not None
        })
        revisao = revisoes.pop(raiz, None)
        grupo = candidatos[0] if len(candidatos) == 1 else None
        if len(candidatos) > 1:
            if revisao is None:
                revisao = RevisaoRaizCnpj(raiz=raiz, grupos_candidatos=candidatos)
                db.session.add(revisao)
            if revisao.grupos_candidatos != candidatos:
                revisao.grupo_escolhido_id = None
                revisao.revisado_por = None
            revisao.grupos_candidatos = candidatos
            grupo = revisao.grupo_escolhido_id
        elif revisao is not None:
            db.session.delete(revisao)

        for cliente in clientes:
            if cliente.origem_vinculo != 'abc_explicito':
                cliente.grupo_id = grupo
                cliente.origem_vinculo = 'raiz_cnpj' if grupo is not None else 'individual_sem_grupo'

    for revisao in revisoes.values():
        db.session.delete(revisao)


def sugestoes_mescla(grupos):
    """Agrupa, por nome normalizado, os GrupoEconomico que têm o mesmo nome
    (variação de grafia: acento, pontuação, maiúsculas) — candidatos óbvios a
    mesclar. Não decide nada: só agrupa para a tela sugerir, marcado."""
    por_nome = defaultdict(list)
    for grupo in grupos:
        por_nome[normalizar(grupo.nome)].append(grupo.id)
    return {nome: ids for nome, ids in por_nome.items() if len(ids) > 1}


def mesclar_grupos(ids_origem, id_destino):
    """Funde grupos_origem no grupo_destino: clientes e faturamento passam para
    o destino; a origem fica marcada (mesclado_em_id) mas não é apagada, pra
    manter rastro. Ação sempre explícita — quem chama decide os ids, nada aqui
    infere sozinho."""
    ids_origem = [i for i in dict.fromkeys(ids_origem) if i != id_destino]
    if not ids_origem:
        raise ValueError('Selecione ao menos um grupo de origem diferente do destino.')

    destino = db.session.get(GrupoEconomico, id_destino)
    if destino is None:
        raise ValueError('Grupo de destino não encontrado.')
    if destino.mesclado_em_id is not None:
        raise ValueError('O grupo de destino já foi mesclado em outro; escolha o grupo final.')

    origens = GrupoEconomico.query.filter(GrupoEconomico.id.in_(ids_origem)).all()
    if len(origens) != len(ids_origem):
        raise ValueError('Algum grupo de origem não foi encontrado.')
    for origem in origens:
        if origem.mesclado_em_id is not None:
            raise ValueError(f'O grupo "{origem.nome}" já foi mesclado anteriormente.')

    antes = {
        'destino': {'id': destino.id, 'nome': destino.nome, 'total_vendas_centavos': destino.total_vendas_centavos},
        'origens': [{'id': o.id, 'nome': o.nome, 'total_vendas_centavos': o.total_vendas_centavos} for o in origens],
    }

    for origem in origens:
        Cliente.query.filter_by(grupo_id=origem.id).update({'grupo_id': destino.id})
        destino.total_vendas_centavos = (destino.total_vendas_centavos or 0) + (origem.total_vendas_centavos or 0)
        origem.mesclado_em_id = destino.id

    db.session.flush()
    reajustar_vinculos_grupo()
    return antes
