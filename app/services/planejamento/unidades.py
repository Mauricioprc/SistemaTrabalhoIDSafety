"""F8 — Grupos com várias unidades (CNPJs): faturamento de cada unidade nos últimos 12 meses
comparado com a melhor unidade do próprio grupo. É INDÍCIO de espaço para expansão, nunca previsão:
unidades têm portes diferentes e os dados não dizem o tamanho de cada uma."""
from collections import defaultdict

from app.services.planejamento.base import agregar_entidades, janela_12_meses


def unidades_por_grupo(pedidos, unidades, corte, min_unidades=2):
    janela = janela_12_meses(corte)
    por_cliente = agregar_entidades(pedidos, *janela, nivel='cnpj')
    do_grupo = defaultdict(list)
    for unidade in unidades:
        do_grupo[unidade.grupo_id].append(unidade)

    grupos = []
    for grupo_id, lista in do_grupo.items():
        if len(lista) < min_unidades:
            continue
        linhas = []
        for unidade in lista:
            dados = por_cliente.get(('C', unidade.cliente_id), {'centavos': 0, 'pares': 0, 'pedidos': 0})
            linhas.append({'cliente_id': unidade.cliente_id, 'nome': unidade.nome, 'cnpj': unidade.cnpj,
                           'centavos': dados['centavos'], 'pares': dados['pares'], 'pedidos': dados['pedidos']})
        melhor = max(linhas, key=lambda l: (l['centavos'], -l['cliente_id']))
        for linha in linhas:
            linha['percentual_da_melhor'] = linha['centavos'] * 100 / melhor['centavos'] if melhor['centavos'] > 0 else None
            linha['diferenca_para_melhor_centavos'] = max(melhor['centavos'] - linha['centavos'], 0)
            linha['sem_compra_12m'] = linha['centavos'] <= 0
        linhas.sort(key=lambda l: (-l['centavos'], l['cliente_id']))
        grupos.append({
            'grupo_id': grupo_id, 'unidades': len(linhas),
            'ativas': sum(1 for l in linhas if not l['sem_compra_12m']),
            'sem_compra_12m': sum(1 for l in linhas if l['sem_compra_12m']),
            'centavos': sum(l['centavos'] for l in linhas),
            'melhor_unidade': {'cliente_id': melhor['cliente_id'], 'nome': melhor['nome'], 'centavos': melhor['centavos']},
            'indicio_diferenca_centavos': sum(l['diferenca_para_melhor_centavos'] for l in linhas),
            'linhas': linhas})
    grupos.sort(key=lambda g: (-g['indicio_diferenca_centavos'], g['grupo_id']))
    return {
        'janela': janela, 'grupos': grupos,
        'rotulo': 'INDÍCIO de espaço para expansão: a diferença para a melhor unidade é uma referência, não uma previsão.',
        'nao_sustenta': [
            'Unidades têm portes diferentes (pessoas, turnos, tipo de operação); os dados não trazem o tamanho '
            'de cada uma, então a diferença para a melhor unidade pode ser só porte.',
            'A "melhor unidade" é a que mais comprou nos 12 meses; se ela compra por outras unidades, o quadro distorce.',
            'Unidade sem compra pode estar encerrada ou cadastrada em duplicidade, não só "sem compra".',
            'Só conta pedidos: compras feitas por fora do ERP não aparecem.',
        ],
    }
