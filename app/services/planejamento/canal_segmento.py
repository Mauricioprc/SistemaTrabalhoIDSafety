"""F9 — Faturamento e quantidade (pares) por canal e por segmento, nos 12 meses até o corte e nos
12 anteriores. Canal = Categoria do cadastro de empresas (B2B, B2O, B2D, B2C). Só segmento
VALIDADO conta como fato; o inferido aparece como proposta."""
from collections import defaultdict

from app.services.planejamento.base import (aviso_janela_incompleta, chave_entidade, janela_12_meses, no_intervalo,
                                            status_segmento)

CANAIS = ('B2B', 'B2O', 'B2D', 'B2C')


def _novo():
    return {'centavos': 0, 'pares': 0, 'pedidos': 0, 'entidades': set()}


def _fechar(baldes):
    return {chave: {**{k: v for k, v in dados.items() if k != 'entidades'}, 'entidades': len(dados['entidades'])}
            for chave, dados in baldes.items()}


def _janela(pedidos, janela, nivel):
    por_canal, por_segmento, cruzamento = defaultdict(_novo), defaultdict(_novo), defaultdict(_novo)
    total = 0
    for pedido in no_intervalo(pedidos, *janela):
        total += pedido.total_centavos
        canal = pedido.canal if pedido.canal in CANAIS else None  # None = sem canal / canal fora do padrão
        segmento = (status_segmento(pedido), pedido.segmento)
        alvos = [por_canal[canal], por_segmento[segmento]]
        if segmento[0] == 'fato':
            alvos.append(cruzamento[(canal, pedido.segmento)])
        for balde in alvos:
            balde['centavos'] += pedido.total_centavos
            balde['pares'] += pedido.pares
            balde['pedidos'] += 1
            if pedido.cliente_id is not None:
                balde['entidades'].add(chave_entidade(pedido, nivel))
    return {'total_centavos': total, 'por_canal': _fechar(por_canal), 'por_segmento': _fechar(por_segmento),
            'cruzamento_fato': _fechar(cruzamento)}


def _variacao(atual, anterior):
    resultado = {}
    for chave in set(atual) | set(anterior):
        a = atual.get(chave, {'centavos': 0, 'pares': 0})
        b = anterior.get(chave, {'centavos': 0, 'pares': 0})
        resultado[chave] = {'delta_centavos': a['centavos'] - b['centavos'], 'delta_pares': a['pares'] - b['pares'],
                            'variacao': (a['centavos'] - b['centavos']) / b['centavos'] if b['centavos'] > 0 else None}
    return resultado


def canal_e_segmento(pedidos, corte, nivel='grupo', cobertura_inicio=None):
    janela_atual, janela_anterior = janela_12_meses(corte), janela_12_meses(corte, anterior=True)
    atual, anterior = _janela(pedidos, janela_atual, nivel), _janela(pedidos, janela_anterior, nivel)
    aviso = aviso_janela_incompleta(janela_anterior[0], cobertura_inicio)
    total = atual['total_centavos']
    fatos = sum(d['centavos'] for (status, _), d in atual['por_segmento'].items() if status == 'fato')
    return {
        'nivel': nivel, 'janela_atual': janela_atual, 'janela_anterior': janela_anterior,
        'confiavel': aviso is None, 'aviso': aviso,
        'atual': atual, 'anterior': anterior,
        'variacao_canal': _variacao(atual['por_canal'], anterior['por_canal']),
        'variacao_segmento': _variacao(atual['por_segmento'], anterior['por_segmento']),
        'cobertura_segmento_validado': fatos / total if total else None,
        'nao_sustenta': [
            'Só segmento validado é fato; o inferido (proposta) e o "sem segmento" aparecem separados e não '
            'devem ser somados como segmento confirmado.',
            'Canal é a categoria do cadastro de empresas; cliente sem cadastro ou com categoria fora de '
            'B2B/B2O/B2D/B2C fica em "sem canal".',
            'Em nível de grupo, "entidades" conta grupos; um grupo com CNPJs em canais diferentes aparece em cada canal.',
            'Pedido sem cliente identificado entra nos totais como sem canal e sem segmento.',
        ] + ([aviso] if aviso else []),
    }
