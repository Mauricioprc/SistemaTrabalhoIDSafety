from collections import defaultdict

from sqlalchemy import func

from app.extensions import db
from app.models import Cliente, GrupoEconomico, RevisaoRaizCnpj
from app.services.segmentos import normalizar


def mapa_grupo_final():
    """{id do grupo: id do grupo final}, seguindo a cadeia de mesclagens (A->B->C).
    Grupo não mesclado mapeia para si mesmo. Cadeia circular é erro de dados."""
    destino = dict(db.session.query(GrupoEconomico.id, GrupoEconomico.mesclado_em_id).all())
    final = {}
    for gid in destino:
        atual, visitados = gid, set()
        while destino.get(atual) is not None:
            if atual in visitados:
                raise ValueError('Cadeia de mesclagem circular entre grupos.')
            visitados.add(atual)
            atual = destino[atual]
        final[gid] = atual
    return final


def grupo_final(grupo):
    return db.session.get(GrupoEconomico, mapa_grupo_final()[grupo.id])


def grupos_ativos():
    """Consulta dos grupos que valem para telas e rankings: os não mesclados."""
    return GrupoEconomico.query.filter(GrupoEconomico.mesclado_em_id.is_(None))


def recalcular_totais_grupos():
    """total_vendas_centavos de cada grupo ativo = total próprio (CSV) dele + totais
    próprios de todos os descendentes mesclados. Sempre do zero: nunca soma sobre
    um valor antigo. Grupo mesclado mostra o próprio total (não conta em ranking)."""
    grupos = GrupoEconomico.query.all()
    com_filhos = {g.mesclado_em_id for g in grupos if g.mesclado_em_id is not None}
    for g in grupos:  # banco anterior a total_proprio: o total gravado era o do CSV
        if g.total_proprio_centavos is None and g.total_vendas_centavos is not None and g.id not in com_filhos:
            g.total_proprio_centavos = g.total_vendas_centavos
    final = mapa_grupo_final()
    soma = {}
    for g in grupos:
        if g.total_proprio_centavos is not None:
            soma[final[g.id]] = soma.get(final[g.id], 0) + g.total_proprio_centavos
    for g in grupos:
        g.total_vendas_centavos = soma.get(g.id) if g.mesclado_em_id is None else g.total_proprio_centavos


CORTE_CLASSE_A = 80  # % acumulado até o qual o grupo é classe A
CORTE_CLASSE_B = 95  # % acumulado até o qual o grupo é classe B; acima disso, C


def recalcular_curva_grupos():
    """Recalcula classe ABC e % individual/acumulado dos grupos ATIVOS a partir dos
    totais (total_vendas_centavos), do maior para o menor: A até 80% acumulado,
    B até 95%, C o resto (acumulado inclui o próprio grupo). Aritmética inteira,
    sem arredondamento de ponto flutuante nas fronteiras. Grupos mesclados ficam
    fora; grupo sem total não é tocado; total <= 0 vira C sem percentual."""
    candidatos = [g for g in grupos_ativos().all() if g.total_vendas_centavos is not None]
    ranking = sorted((g for g in candidatos if g.total_vendas_centavos > 0),
                     key=lambda g: (-g.total_vendas_centavos, normalizar(g.nome), g.id))
    soma = sum(g.total_vendas_centavos for g in ranking)
    acumulado = 0
    for grupo in ranking:
        acumulado += grupo.total_vendas_centavos
        grupo.percentual_individual = grupo.total_vendas_centavos * 100 / soma
        grupo.percentual_acumulado = acumulado * 100 / soma
        if acumulado * 100 <= CORTE_CLASSE_A * soma:
            grupo.classe = 'A'
        elif acumulado * 100 <= CORTE_CLASSE_B * soma:
            grupo.classe = 'B'
        else:
            grupo.classe = 'C'
    for grupo in candidatos:
        if grupo.total_vendas_centavos <= 0:
            grupo.classe, grupo.percentual_individual, grupo.percentual_acumulado = 'C', None, None


def recalcular_grupos():
    """Totais (próprio + mesclados) e, em seguida, a curva ABC dos grupos ativos."""
    recalcular_totais_grupos()
    recalcular_curva_grupos()


def reajustar_vinculos_grupo():
    final = mapa_grupo_final()
    por_raiz = defaultdict(list)
    for cliente in Cliente.query.all():
        documento = cliente.cnpj or ''
        if len(documento) == 14 and documento.isascii() and documento.isdigit():
            por_raiz[documento[:8]].append(cliente)
            if cliente.origem_vinculo == 'abc_explicito':
                if cliente.grupo_abc_id is None:  # legado: grupo_id era o do CSV
                    cliente.grupo_abc_id = cliente.grupo_id
                if cliente.grupo_abc_id is not None:
                    cliente.grupo_id = final.get(cliente.grupo_abc_id, cliente.grupo_abc_id)
        else:
            cliente.grupo_id = None
            cliente.grupo_abc_id = None
            cliente.origem_vinculo = 'individual_sem_grupo'

    revisoes = {r.raiz: r for r in RevisaoRaizCnpj.query.all()}
    for revisao in revisoes.values():
        if revisao.grupo_escolhido_id is not None:
            revisao.grupo_escolhido_id = final.get(revisao.grupo_escolhido_id, revisao.grupo_escolhido_id)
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


def resumo_grupos_ativos(busca=None):
    """Grupos ativos (não mesclados) com quantidade de CNPJs, do maior total para o menor.
    `busca` compara o nome normalizado (sem acento/pontuação) ou o código do grupo."""
    qtd = dict(db.session.query(Cliente.grupo_id, func.count(Cliente.id))
               .filter(Cliente.grupo_id.isnot(None)).group_by(Cliente.grupo_id).all())
    termo = normalizar(busca or '')
    itens = []
    for grupo in grupos_ativos().all():
        if termo and termo not in normalizar(grupo.nome) and termo != normalizar(grupo.codigo):
            continue
        itens.append({'grupo': grupo, 'qtd_cnpjs': qtd.get(grupo.id, 0)})
    itens.sort(key=lambda i: (-(i['grupo'].total_vendas_centavos or 0), normalizar(i['grupo'].nome)))
    return itens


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
    o destino (derivados de grupo_abc_id / total_proprio, então sobrevivem a
    reimportações); a origem fica marcada (mesclado_em_id) mas não é apagada,
    pra manter rastro. Ação sempre explícita — quem chama decide os ids, nada aqui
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
        origem.mesclado_em_id = destino.id

    db.session.flush()
    reajustar_vinculos_grupo()  # clientes vão para o grupo final pelo grupo_abc_id
    recalcular_grupos()
    return antes


def desmesclar_grupo(id_grupo):
    """Desfaz a mesclagem de um grupo: limpa mesclado_em_id; os clientes voltam
    pelo grupo_abc_id e os totais são recalculados. Ação sempre explícita."""
    grupo = db.session.get(GrupoEconomico, id_grupo)
    if grupo is None:
        raise ValueError('Grupo não encontrado.')
    if grupo.mesclado_em_id is None:
        raise ValueError(f'O grupo "{grupo.nome}" não está mesclado.')
    antes = {
        'grupo': {'id': grupo.id, 'nome': grupo.nome, 'total_vendas_centavos': grupo.total_vendas_centavos},
        'mesclado_em_id': grupo.mesclado_em_id,
        'destino_final': {'id': mapa_grupo_final()[grupo.id],
                          'total_vendas_centavos': db.session.get(
                              GrupoEconomico, mapa_grupo_final()[grupo.id]).total_vendas_centavos},
    }
    grupo.mesclado_em_id = None
    db.session.flush()
    reajustar_vinculos_grupo()
    recalcular_grupos()
    return antes
