"""F3 — Concentração do faturamento: top 3/5/10 e quantas entidades fazem 50% e 80%."""
from app.services.planejamento.base import agregar_entidades, ordenar_por_valor, total_sem_cliente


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


def concentracao(pedidos, inicio, fim, nivel='grupo', tops=(3, 5, 10), pontos=(50, 80)):
    por_entidade = {k: v for k, v in agregar_entidades(pedidos, inicio, fim, nivel).items() if v['centavos'] > 0}
    ordenado = ordenar_por_valor(por_entidade)
    total = sum(dados['centavos'] for _, dados in ordenado)
    nao_sustenta = [
        'Percentuais são sobre o faturamento de pedidos com cliente identificado; o valor sem cliente '
        'aparece à parte e fica fora do ranking.',
        'O grupo vale como está hoje na Curva ABC (uma correção de grupo reagrupa também o passado).',
    ]
    resultado = {'inicio': inicio, 'fim': fim, 'nivel': nivel, 'total_centavos': total,
                 'sem_cliente_centavos': total_sem_cliente(pedidos, inicio, fim),
                 'entidades': len(ordenado), 'nao_sustenta': nao_sustenta}
    if not total:
        resultado.update(tops={}, entidades_para={}, ranking=[])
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

    return resultado
