"""F3 — Concentração do faturamento: top 3/5/10, quantas entidades fazem 50% e 80%, e a
dependência por segmento (só segmento validado conta como fato; o resto é proposta)."""
from collections import defaultdict

from app.services.planejamento.base import (agregar_entidades, chave_entidade, no_intervalo,
                                            ordenar_por_valor, total_sem_cliente)


def _fatia(parte, total):
    return parte * 100 / total if total else None


def _quantas_para(ordenado, total, percentual):
    """Menor quantidade de entidades cuja soma chega a `percentual`% do total (inteiros)."""
    acumulado = 0
    for posicao, (_, dados) in enumerate(ordenado, 1):
        acumulado += dados['centavos']
        if acumulado * 100 >= percentual * total:
            return posicao
    return len(ordenado)


def _status_segmento(pedido):
    if pedido.segmento is None:
        return 'sem_segmento'
    return 'fato' if pedido.segmento_validado else 'proposta'


def concentracao(pedidos, inicio, fim, nivel='grupo', tops=(3, 5, 10), pontos=(50, 80)):
    por_entidade = {k: v for k, v in agregar_entidades(pedidos, inicio, fim, nivel).items() if v['centavos'] > 0}
    ordenado = ordenar_por_valor(por_entidade)
    total = sum(dados['centavos'] for _, dados in ordenado)
    nao_sustenta = [
        'Percentuais são sobre o faturamento de pedidos com cliente identificado; o valor sem cliente '
        'aparece à parte e fica fora do ranking.',
        'O grupo vale como está hoje (mesclagens reagrupam também o passado).',
        'Segmento é o do cadastro do cliente: o faturamento de um grupo com clientes em segmentos '
        'diferentes se divide entre eles; só segmento validado é fato, o resto é proposta do sistema.',
    ]
    resultado = {'inicio': inicio, 'fim': fim, 'nivel': nivel, 'total_centavos': total,
                 'sem_cliente_centavos': total_sem_cliente(pedidos, inicio, fim),
                 'entidades': len(ordenado), 'nao_sustenta': nao_sustenta}
    if not total:
        resultado.update(tops={}, entidades_para={}, ranking=[], por_segmento=[],
                         segmento_centavos={'fato': 0, 'proposta': 0, 'sem_segmento': 0})
        nao_sustenta.append('Sem faturamento identificado na janela: nada a concentrar.')
        return resultado

    resultado['tops'] = {n: {'centavos': (soma := sum(d['centavos'] for _, d in ordenado[:n])),
                             'percentual': _fatia(soma, total)} for n in tops}
    resultado['entidades_para'] = {p: _quantas_para(ordenado, total, p) for p in pontos}
    acumulado = 0
    resultado['ranking'] = []
    for posicao, (chave, dados) in enumerate(ordenado, 1):
        acumulado += dados['centavos']
        resultado['ranking'].append({'posicao': posicao, 'entidade': chave, **dados,
                                     'percentual': _fatia(dados['centavos'], total),
                                     'percentual_acumulado': _fatia(acumulado, total)})

    por_segmento = defaultdict(lambda: {'centavos': 0, 'por_entidade': defaultdict(int)})
    for pedido in no_intervalo(pedidos, inicio, fim):
        if pedido.cliente_id is None:
            continue
        balde = por_segmento[(_status_segmento(pedido), pedido.segmento)]
        balde['centavos'] += pedido.total_centavos
        balde['por_entidade'][chave_entidade(pedido, nivel)] += pedido.total_centavos
    linhas = []
    for (status, nome), balde in por_segmento.items():
        maior_chave, maior = max(balde['por_entidade'].items(), key=lambda kv: (kv[1], repr(kv[0])))
        linhas.append({'segmento': nome, 'status': status, 'centavos': balde['centavos'],
                       'percentual': _fatia(balde['centavos'], total), 'entidades': len(balde['por_entidade']),
                       'maior_entidade': maior_chave,
                       'maior_entidade_percentual_do_segmento': _fatia(maior, balde['centavos'])})
    linhas.sort(key=lambda l: (-l['centavos'], l['segmento'] or ''))
    resultado['por_segmento'] = linhas
    resultado['segmento_centavos'] = {status: sum(l['centavos'] for l in linhas if l['status'] == status)
                                      for status in ('fato', 'proposta', 'sem_segmento')}
    return resultado
