"""F5 — Risco: cruza retenção (termômetro) x faturamento x ABC e acrescenta o alerta de QUEDA DE
VOLUME para quem continua comprando — o termômetro só detecta quem PAROU de comprar."""
from collections import defaultdict

from app.services.planejamento.base import (agregar_entidades, aviso_janela_incompleta, chave_entidade,
                                            janela_12_meses, no_intervalo)
from app.services.planejamento.carteira import classes_da_janela

LIMIAR_QUEDA_PADRAO = 0.20     # premissa editável: queda de pares >= 20%
MIN_PARES_BASE_PADRAO = 10     # premissa editável: ignora base com poucos pares (ruído)
TERMOMETROS_DE_RISCO = ('vermelho', 'preto')


def risco_carteira(pedidos, retencao, corte, nivel='grupo', limiar_queda=LIMIAR_QUEDA_PADRAO,
                   min_pares_base=MIN_PARES_BASE_PADRAO, cobertura_inicio=None):
    janela_atual, janela_anterior = janela_12_meses(corte), janela_12_meses(corte, anterior=True)
    atual = agregar_entidades(pedidos, *janela_atual, nivel)
    anterior = agregar_entidades(pedidos, *janela_anterior, nivel)
    classe = classes_da_janela(atual)
    zero = {'centavos': 0, 'pares': 0, 'pedidos': 0}

    clientes_da_entidade = defaultdict(set)
    for pedido in pedidos:
        if pedido.cliente_id is not None:
            clientes_da_entidade[chave_entidade(pedido, nivel)].add(pedido.cliente_id)
    atual_por_cliente, anterior_por_cliente = defaultdict(int), defaultdict(int)
    for destino, janela in ((atual_por_cliente, janela_atual), (anterior_por_cliente, janela_anterior)):
        for pedido in no_intervalo(pedidos, *janela):
            if pedido.cliente_id is not None:
                destino[pedido.cliente_id] += pedido.total_centavos

    linhas = []
    for chave in set(atual) | set(anterior):
        a, b = atual.get(chave, zero), anterior.get(chave, zero)
        clientes = clientes_da_entidade.get(chave, set())
        leituras = [retencao[c] for c in clientes if c in retencao]
        gauges = [r.gauge for r in leituras if r.gauge is not None]
        vermelhos = [c for c in clientes if c in retencao and retencao[c].termometro in TERMOMETROS_DE_RISCO]
        em_risco = sum(atual_por_cliente.get(c, 0) for c in vermelhos)
        em_risco_anterior = sum(anterior_por_cliente.get(c, 0) for c in vermelhos)
        pior = max((r for r in leituras if r.termometro), default=None,
                   key=lambda r: ('verde', 'amarelo', 'vermelho', 'preto').index(r.termometro), )
        queda_volume = (a['pares'] > 0 and b['pares'] >= min_pares_base
                        and (a['pares'] - b['pares']) / b['pares'] <= -limiar_queda)
        sinal_parou = em_risco > 0 or em_risco_anterior > 0  # vermelho/preto que ainda aparece em pedidos
        if not (queda_volume or sinal_parou):
            continue
        linhas.append({
            'entidade': chave, 'classe_atual': classe.get(chave),
            'centavos_atual': a['centavos'], 'centavos_anterior': b['centavos'],
            'pares_atual': a['pares'], 'pares_anterior': b['pares'],
            'variacao_pares': (a['pares'] - b['pares']) / b['pares'] if b['pares'] else None,
            'gauge_maximo': max(gauges) if gauges else None,
            'termometro_pior': pior.termometro if pior else None,
            'sem_retencao': not leituras,
            'centavos_em_risco_retencao': em_risco, 'centavos_em_risco_anterior': em_risco_anterior,
            'sinal_parou': sinal_parou, 'queda_volume': queda_volume,
            'tipo': 'ambos' if sinal_parou and queda_volume else 'parou' if sinal_parou else 'queda_volume',
            # o termômetro não enxerga queda de volume: só quem está verde/amarelo/sem leitura é "cego"
            'cego_ao_termometro': queda_volume and not sinal_parou})
    linhas.sort(key=lambda l: (-(l['centavos_em_risco_retencao'] or l['centavos_em_risco_anterior']
                                 or l['centavos_atual']), repr(l['entidade'])))

    cruzamento = defaultdict(lambda: {'entidades': 0, 'centavos_atual': 0})
    for chave, dados in atual.items():
        if dados['centavos'] <= 0:
            continue
        leituras = [retencao[c] for c in clientes_da_entidade.get(chave, ()) if c in retencao and retencao[c].termometro]
        pior = max(leituras, key=lambda r: ('verde', 'amarelo', 'vermelho', 'preto').index(r.termometro),
                   default=None)
        balde = cruzamento[(pior.termometro if pior else None, classe.get(chave))]
        balde['entidades'] += 1
        balde['centavos_atual'] += dados['centavos']

    por_tipo = {t: {'entidades': 0, 'centavos_atual': 0} for t in ('parou', 'queda_volume', 'ambos')}
    for linha in linhas:
        por_tipo[linha['tipo']]['entidades'] += 1
        por_tipo[linha['tipo']]['centavos_atual'] += linha['centavos_atual']
    aviso = aviso_janela_incompleta(janela_anterior[0], cobertura_inicio)
    return {
        'nivel': nivel, 'janela_atual': janela_atual, 'janela_anterior': janela_anterior,
        'confiavel': aviso is None, 'aviso': aviso,
        'premissas': {'limiar_queda_pares': limiar_queda, 'min_pares_base': min_pares_base,
                      'rotulo': 'Limiar de queda e mínimo de pares da base são premissas editáveis.'},
        'linhas': linhas, 'por_tipo': por_tipo,
        'cegos_ao_termometro': {'entidades': sum(1 for l in linhas if l['cego_ao_termometro']),
                                'centavos_atual': sum(l['centavos_atual'] for l in linhas if l['cego_ao_termometro'])},
        'cruzamento_termometro_classe': {f'{t}|{c}': v for (t, c), v in cruzamento.items()},
        'nao_sustenta': [
            'O termômetro (Gauge) só detecta quem PAROU de comprar; queda de volume de quem continua '
            'comprando é o alerta próprio desta análise.',
            'A retenção é a foto do último import, não um histórico: não dá para dizer desde quando o sinal existe.',
            'Queda de pares compara 12 meses com 12 meses e não separa sazonalidade, mudança de modelo ou '
            'perda real; é um alerta para olhar, não um diagnóstico.',
            'A classe A/B/C é calculada dos pedidos da janela atual, não é a da Curva ABC do CSV.',
            'Em nível de grupo, o termômetro é o pior entre os CNPJs; "em risco" soma só o faturamento '
            'dos CNPJs vermelhos/pretos (e o do ano anterior, para quem já parou).',
        ] + ([aviso] if aviso else []),
    }
