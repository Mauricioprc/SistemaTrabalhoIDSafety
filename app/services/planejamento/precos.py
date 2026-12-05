"""F7 — Preço por cliente e modelo ao longo do tempo; clientes com preço congelado e com
reajuste alto junto com queda de volume.

Preço = total da linha com IPI / pares. O índice de preço de uma entidade compara, nos pares
cliente-modelo que compraram nas DUAS janelas de 12 meses, o que foi faturado agora contra o que
seria faturado agora ao preço antigo (quantidades atuais): tira o efeito de mix do modelo."""
from collections import defaultdict
from fractions import Fraction

from app.services.planejamento.base import (aviso_janela_incompleta, chave_entidade, janela_12_meses, no_intervalo)

CONGELADO_PADRAO = 0.02          # |variação| de até 2% em 12 meses
REAJUSTE_PADRAO = 0.10           # acima de 10%
LIMIAR_QUEDA_PADRAO = 0.20       # premissa editável: queda de pares junto com o reajuste
MIN_PARES_BASE_PADRAO = 10       # premissa editável: ignora base com poucos pares


def _rotulo(data, meses):
    if meses == 1:
        return f'{data.year}-{data.month:02d}'
    if meses == 3:
        return f'{data.year}-T{(data.month - 1) // 3 + 1}'
    if meses == 6:
        return f'{data.year}-S{(data.month - 1) // 6 + 1}'
    return f'{data.year}'


def _preco(centavos, pares):
    return (2 * centavos + pares) // (2 * pares) if pares else None


def serie_precos(pedidos, nivel='grupo', meses_por_periodo=3):
    """{(entidade, modelo): {rótulo do período: {'pares','centavos','preco_centavos'}}} com o preço
    médio por par de cada período (inteiro, em centavos). Períodos sem compra não aparecem."""
    if meses_por_periodo not in (1, 3, 6, 12):
        raise ValueError('Períodos aceitos: 1, 3, 6 ou 12 meses.')
    acumulado = defaultdict(lambda: defaultdict(lambda: {'pares': 0, 'centavos': 0}))
    for pedido in pedidos:
        if pedido.cliente_id is None:
            continue
        entidade = chave_entidade(pedido, nivel)
        for item in pedido.itens:
            balde = acumulado[(entidade, item.modelo)][_rotulo(pedido.data, meses_por_periodo)]
            balde['pares'] += item.quantidade
            balde['centavos'] += item.centavos
    return {par: {rotulo: {**dados, 'preco_centavos': _preco(dados['centavos'], dados['pares'])}
                  for rotulo, dados in sorted(periodos.items())}
            for par, periodos in acumulado.items()}


def _por_par(pedidos, janela, nivel):
    por_par = defaultdict(lambda: [0, 0])
    for pedido in no_intervalo(pedidos, *janela):
        if pedido.cliente_id is None:
            continue
        entidade = chave_entidade(pedido, nivel)
        for item in pedido.itens:
            por_par[(entidade, item.modelo)][0] += item.quantidade
            por_par[(entidade, item.modelo)][1] += item.centavos
    return por_par


def analise_precos(pedidos, corte, nivel='grupo', congelado=CONGELADO_PADRAO, reajuste=REAJUSTE_PADRAO,
                   limiar_queda=LIMIAR_QUEDA_PADRAO, min_pares_base=MIN_PARES_BASE_PADRAO, cobertura_inicio=None):
    janela_atual, janela_anterior = janela_12_meses(corte), janela_12_meses(corte, anterior=True)
    atual, anterior = _por_par(pedidos, janela_atual, nivel), _por_par(pedidos, janela_anterior, nivel)
    pares_entidade = {'atual': defaultdict(int), 'anterior': defaultdict(int)}
    for rotulo, por_par in (('atual', atual), ('anterior', anterior)):
        for (entidade, _), (pares, _) in por_par.items():
            pares_entidade[rotulo][entidade] += pares

    por_entidade = defaultdict(list)
    for par in set(atual) & set(anterior):
        por_entidade[par[0]].append(par)

    linhas = []
    for entidade, pares in por_entidade.items():
        faturado_agora = Fraction(0)
        ao_preco_antigo = Fraction(0)
        base_anterior = 0
        modelos = []
        for par in sorted(pares, key=repr):
            (q_a, r_a), (q_b, r_b) = atual[par], anterior[par]
            faturado_agora += r_a
            ao_preco_antigo += Fraction(r_b, q_b) * q_a
            base_anterior += q_b
            modelos.append({'modelo': par[1], 'preco_anterior_centavos': _preco(r_b, q_b),
                            'preco_atual_centavos': _preco(r_a, q_a),
                            'variacao': float(Fraction(r_a, q_a) / Fraction(r_b, q_b) - 1) if r_b else None,
                            'pares_anterior': q_b, 'pares_atual': q_a})
        if ao_preco_antigo <= 0 or base_anterior < min_pares_base:
            continue  # sem base de comparação suficiente: não classifica
        variacao = faturado_agora / ao_preco_antigo - 1
        total_a, total_b = pares_entidade['atual'][entidade], pares_entidade['anterior'][entidade]
        variacao_volume = Fraction(total_a - total_b, total_b)
        is_congelado = abs(variacao) <= Fraction(str(congelado))
        is_reajuste_com_queda = (variacao > Fraction(str(reajuste))
                                 and variacao_volume <= -Fraction(str(limiar_queda)))
        linhas.append({
            'entidade': entidade, 'variacao_preco': float(variacao), 'variacao_pares': float(variacao_volume),
            'pares_anterior': total_b, 'pares_atual': total_a, 'centavos_atual': int(faturado_agora),
            'modelos_comuns': len(pares), 'modelos': modelos,
            'congelado': is_congelado, 'reajuste_com_queda': is_reajuste_com_queda})
    linhas.sort(key=lambda l: (-l['centavos_atual'], repr(l['entidade'])))

    aviso = aviso_janela_incompleta(janela_anterior[0], cobertura_inicio)
    congelados = [l for l in linhas if l['congelado']]
    reajustados = [l for l in linhas if l['reajuste_com_queda']]
    return {
        'nivel': nivel, 'janela_atual': janela_atual, 'janela_anterior': janela_anterior,
        'confiavel': aviso is None, 'aviso': aviso,
        'premissas': {'congelado': congelado, 'reajuste': reajuste, 'limiar_queda_pares': limiar_queda,
                      'min_pares_base': min_pares_base,
                      'rotulo': 'Limiar de queda de pares e mínimo de pares da base são premissas editáveis; '
                                'congelado (até 2%) e reajuste (acima de 10%) são os critérios definidos.'},
        'entidades_comparaveis': len(linhas),
        'congelados': {'entidades': len(congelados), 'centavos_atual': sum(l['centavos_atual'] for l in congelados)},
        'reajuste_com_queda': {'entidades': len(reajustados),
                               'centavos_atual': sum(l['centavos_atual'] for l in reajustados)},
        'linhas': linhas,
        'nao_sustenta': [
            'Só entram pares cliente-modelo que compraram nas duas janelas de 12 meses; quem trocou de modelo não tem índice.',
            'O preço é o total da linha com IPI por par: desconto, frete embutido e variantes dentro do mesmo '
            'texto de Item aparecem como variação de preço.',
            'Preço congelado é uma observação das notas, não prova de que ninguém propôs reajuste.',
            'Reajuste junto com queda de volume é coincidência no tempo, não prova que o reajuste causou a queda.',
        ] + ([aviso] if aviso else []),
    }
