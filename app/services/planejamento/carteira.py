"""F4 — Movimento de carteira: 12 meses contra os 12 meses anteriores, por entidade.

Status: novo (Dt. Conversão dentro da janela atual), reativado (voltou a comprar com conversão
antiga), perdido (comprou antes, não comprou agora), em_alta / em_queda (variação de
faturamento além do limiar) e estavel. A classe A/B/C é calculada dos PEDIDOS de cada janela
(mesma regra 80/95), nunca da Curva ABC do CSV, que é janela móvel e não compara anos."""
from collections import defaultdict

from app.services.curva import classificar
from app.services.planejamento.base import (agregar_entidades, aviso_janela_incompleta, chave_entidade,
                                            janela_12_meses, ordenar_por_valor, total_sem_cliente)

STATUS = ('novo', 'reativado', 'novo_ou_reativado', 'perdido', 'em_alta', 'em_queda', 'estavel')
LIMIAR_VARIACAO_PADRAO = 0.10  # premissa editável: ±10% de variação de faturamento


def classes_da_janela(por_entidade):
    ordenado = ordenar_por_valor({k: v for k, v in por_entidade.items() if v['centavos'] > 0})
    return {chave: classe for chave, (classe, _, _) in
            classificar([(k, d['centavos']) for k, d in ordenado]).items()}


def _conversoes(pedidos, nivel):
    """Menor Dt. Conversão entre os clientes de cada entidade (só os que aparecem em pedidos)."""
    menor = {}
    for pedido in pedidos:
        if pedido.data_conversao is not None and pedido.cliente_id is not None:
            chave = chave_entidade(pedido, nivel)
            menor[chave] = min(menor.get(chave, pedido.data_conversao), pedido.data_conversao)
    return menor


def _status(atual, anterior, conversao, janela, limiar):
    if atual > 0 and anterior <= 0:
        if conversao is None:
            return 'novo_ou_reativado'
        return 'novo' if janela[0] <= conversao <= janela[1] else 'reativado'
    if anterior > 0 and atual <= 0:
        return 'perdido'
    variacao = (atual - anterior) / anterior
    if variacao >= limiar:
        return 'em_alta'
    if variacao <= -limiar:
        return 'em_queda'
    return 'estavel'


def movimento_carteira(pedidos, corte, nivel='grupo', limiar_variacao=LIMIAR_VARIACAO_PADRAO,
                       cobertura_inicio=None):
    janela_atual, janela_anterior = janela_12_meses(corte), janela_12_meses(corte, anterior=True)
    atual = agregar_entidades(pedidos, *janela_atual, nivel)
    anterior = agregar_entidades(pedidos, *janela_anterior, nivel)
    classe_atual, classe_anterior = classes_da_janela(atual), classes_da_janela(anterior)
    conversoes = _conversoes(pedidos, nivel)
    zero = {'centavos': 0, 'pares': 0, 'pedidos': 0}

    linhas = []
    for chave in set(atual) | set(anterior):
        a, b = atual.get(chave, zero), anterior.get(chave, zero)
        if a['centavos'] <= 0 and b['centavos'] <= 0:
            continue
        status = _status(a['centavos'], b['centavos'], conversoes.get(chave), janela_atual, limiar_variacao)
        c_ant, c_atu = classe_anterior.get(chave), classe_atual.get(chave)
        ordem = {None: 3, 'A': 0, 'B': 1, 'C': 2}
        mudanca = ('igual' if c_ant == c_atu else 'desceu' if ordem[c_atu] > ordem[c_ant] else 'subiu') \
            if c_ant and c_atu else None
        linhas.append({
            'entidade': chave, 'status': status, 'centavos_anterior': b['centavos'], 'centavos_atual': a['centavos'],
            'delta_centavos': a['centavos'] - b['centavos'], 'pares_anterior': b['pares'], 'pares_atual': a['pares'],
            'variacao': (a['centavos'] - b['centavos']) / b['centavos'] if b['centavos'] > 0 else None,
            'classe_anterior': c_ant, 'classe_atual': c_atu, 'mudanca_classe': mudanca,
            'sem_data_conversao': status == 'novo_ou_reativado'})
    linhas.sort(key=lambda l: (-abs(l['delta_centavos']), repr(l['entidade'])))

    resumo = {s: {'entidades': 0, 'anterior': 0, 'atual': 0, 'delta': 0} for s in STATUS}
    for linha in linhas:
        balde = resumo[linha['status']]
        balde['entidades'] += 1
        balde['anterior'] += linha['centavos_anterior']
        balde['atual'] += linha['centavos_atual']
        balde['delta'] += linha['delta_centavos']
    sem_cliente_delta = total_sem_cliente(pedidos, *janela_atual) - total_sem_cliente(pedidos, *janela_anterior)
    total_atual = sum(l['centavos_atual'] for l in linhas) + total_sem_cliente(pedidos, *janela_atual)
    total_anterior = sum(l['centavos_anterior'] for l in linhas) + total_sem_cliente(pedidos, *janela_anterior)
    if sum(b['delta'] for b in resumo.values()) + sem_cliente_delta != total_atual - total_anterior:
        raise ValueError('O movimento de carteira não fechou na variação total.')

    transicoes = defaultdict(int)
    for linha in linhas:
        transicoes[(linha['classe_anterior'], linha['classe_atual'])] += 1
    aviso = aviso_janela_incompleta(janela_anterior[0], cobertura_inicio)
    return {
        'nivel': nivel, 'janela_atual': janela_atual, 'janela_anterior': janela_anterior,
        'limiar_variacao': limiar_variacao, 'premissa': f'Limiar de alta/queda ±{limiar_variacao:.0%} é premissa editável.',
        'confiavel': aviso is None, 'aviso': aviso,
        'total_anterior': total_anterior, 'total_atual': total_atual, 'variacao': total_atual - total_anterior,
        'sem_cliente_delta': sem_cliente_delta, 'resumo': resumo, 'entidades': linhas,
        'transicoes_classe': dict(transicoes),
        'nao_sustenta': [
            'Novo x reativado depende da Dt. Conversão da retenção; sem ela o status fica "novo_ou_reativado".',
            'A classe A/B/C é calculada dos pedidos de cada janela, não é a da Curva ABC do CSV.',
            'Em alta/queda mede faturamento; queda de VOLUME de quem segue comprando é a análise de risco (F5).',
            'Em nível de grupo, a Dt. Conversão é a mais antiga entre os CNPJs do grupo que aparecem em pedidos.',
        ] + ([aviso] if aviso else []),
    }
