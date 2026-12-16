"""F6 — Propostas pendentes: por idade, por grupo, peso no faturamento e o movimento entre os
retratos semanais. O relatório do ERP só traz as PENDENTES: taxa de conversão, motivo de perda
e tempo até aprovação NÃO são calculáveis e aparecem como lacuna; o retrato semanal permite
medir quem saiu da lista daqui para frente, sem dizer se virou venda ou perda."""
from collections import defaultdict
from datetime import datetime

from app.services.planejamento.base import (agregar_entidades, chave_entidade, janela_12_meses, no_intervalo)

FAIXAS_IDADE = (('0-30', 'até 30 dias', 0, 30), ('31-60', '31 a 60 dias', 31, 60),
                ('mais_60', 'mais de 60 dias', 61, None), ('sem_data', 'sem data de criação', None, None))
LACUNAS = [
    'Taxa de conversão, motivo de perda e tempo até aprovação NÃO são calculáveis: o relatório só traz '
    'as propostas pendentes, não as aprovadas nem as perdidas.',
    'Idade é a data de criação da proposta até hoje; não diz se alguém trabalhou a proposta.',
    'O valor pendente do relatório é o de cotação; não é previsão de faturamento.',
]


def _data(valor):
    return valor.date() if isinstance(valor, datetime) else valor


def idade_dias(proposta, hoje):
    criada = _data(proposta.criada_em)
    return None if criada is None else max((hoje - criada).days, 0)


def faixa_de_idade(dias):
    if dias is None:
        return 'sem_data'
    return '0-30' if dias <= 30 else '31-60' if dias <= 60 else 'mais_60'


def por_idade(propostas, hoje):
    faixas = {chave: {'rotulo': rotulo, 'qtd': 0, 'centavos': 0} for chave, rotulo, *_ in FAIXAS_IDADE}
    for proposta in propostas:
        balde = faixas[faixa_de_idade(idade_dias(proposta, hoje))]
        balde['qtd'] += 1
        balde['centavos'] += proposta.centavos
    return faixas


def propostas_pendentes(propostas, pedidos, hoje, corte=None, nivel='grupo'):
    """Panorama das pendentes de hoje. O faturamento de comparação são os 12 meses até o corte
    (padrão: hoje), dos pedidos; pendente / faturamento só existe para quem comprou na janela."""
    corte = corte or hoje
    faturamento = agregar_entidades(pedidos, *janela_12_meses(corte), nivel)
    por_entidade = defaultdict(list)
    for proposta in propostas:
        por_entidade[chave_entidade(proposta, nivel)].append(proposta)
    linhas = []
    for chave, lista in por_entidade.items():
        idades = [i for i in (idade_dias(p, hoje) for p in lista) if i is not None]
        pendente = sum(p.centavos for p in lista)
        base = faturamento.get(chave, {}).get('centavos', 0)
        linhas.append({
            'entidade': chave, 'qtd': len(lista), 'centavos': pendente,
            'idade_maxima_dias': max(idades, default=None),
            'faixas': por_idade(lista, hoje),
            'faturamento_12m_centavos': base,
            'percentual_do_faturamento': pendente * 100 / base if base > 0 else None,
            'sem_faturamento_12m': base <= 0})
    linhas.sort(key=lambda l: (-l['centavos'], repr(l['entidade'])))
    return {
        'hoje': hoje, 'nivel': nivel, 'janela_faturamento': janela_12_meses(corte),
        'qtd': len(propostas), 'centavos': sum(p.centavos for p in propostas),
        'por_idade': por_idade(propostas, hoje), 'entidades': linhas,
        'centavos_sem_faturamento_12m': sum(l['centavos'] for l in linhas if l['sem_faturamento_12m']),
        'nao_sustenta': LACUNAS + [
            'A % do faturamento só existe para quem comprou nos 12 meses da janela; os demais aparecem '
            'como "sem faturamento", sem percentual.'],
    }


def movimento_entre_retratos(anterior, atual, pedidos=(), data_anterior=None, data_atual=None):
    """Compara dois retratos (listas de PropostaPendente): novas, permanecem e saíram da lista.
    "Saiu" NÃO é conversão: pode ser aprovada, perdida, cancelada ou removida do relatório. Como
    indício, marca as que saíram de clientes com pedido aprovado entre as duas datas."""
    antes = {p.numero: p for p in anterior}
    depois = {p.numero: p for p in atual}
    novas = [depois[n] for n in sorted(depois) if n not in antes]
    permanecem = [depois[n] for n in sorted(depois) if n in antes]
    sairam = [antes[n] for n in sorted(antes) if n not in depois]
    compradores = set()
    if pedidos and data_anterior and data_atual:
        compradores = {p.cliente_id for p in no_intervalo(pedidos, data_anterior, data_atual)
                       if p.cliente_id is not None and p.data > data_anterior}
    soma = lambda lista: sum(p.centavos for p in lista)
    return {
        'novas': {'qtd': len(novas), 'centavos': soma(novas)},
        'permanecem': {'qtd': len(permanecem), 'centavos': soma(permanecem)},
        'sairam': {'qtd': len(sairam), 'centavos': soma(sairam),
                   'com_pedido_do_cliente_no_intervalo': sum(1 for p in sairam if p.cliente_id in compradores),
                   'centavos_com_pedido_do_cliente': soma([p for p in sairam if p.cliente_id in compradores])},
        'taxa_saida': len(sairam) / len(antes) if antes else None,
        'nao_sustenta': [
            '"Saiu da lista" não é conversão: o relatório não diz se a proposta foi aprovada, perdida ou cancelada.',
            'O indício de compra cruza só o cliente e as datas: um pedido do cliente no intervalo não prova que '
            'veio daquela proposta.',
            'Mudança de valor de uma proposta que permanece não aparece aqui.',
        ],
    }


def serie_de_retratos(retratos):
    """Resumo semanal [(semana, qtd, centavos)] a partir de listar_retratos(); base da série histórica."""
    return [{'semana': semana, 'tirado_em': tirado_em, 'qtd': qtd, 'centavos': centavos}
            for _, semana, tirado_em, qtd, centavos in retratos]


# Conversão aproximada: a planilha de pedidos não traz o número da proposta, então "aprovada" é
# um indício (pedido do mesmo cliente perto da saída), nunca uma prova.
DIAS_DEPOIS_DA_SAIDA = 60
DIAS_ANTES_DA_SAIDA = 30


def _dia(valor):
    return valor.date() if isinstance(valor, datetime) else valor


def classificar_saida(saida, datas_do_cliente, hoje, dias_depois=DIAS_DEPOIS_DA_SAIDA,
                      dias_antes=DIAS_ANTES_DA_SAIDA):
    """'aprovada' se o cliente tem pedido entre (saída - dias_antes, sem passar da criação da proposta)
    e (saída + dias_depois); senão 'aguardando' enquanto a janela não fechou, depois 'perdida'.
    datas_do_cliente: lista ORDENADA de datas (date) dos pedidos do cliente."""
    from bisect import bisect_left
    from datetime import timedelta
    saiu = _dia(saida.saiu_em)
    inicio = saiu - timedelta(days=dias_antes)
    criada = _dia(saida.data_criacao_proposta)
    if criada is not None and criada > inicio:
        inicio = min(criada, saiu)
    fim = saiu + timedelta(days=dias_depois)
    posicao = bisect_left(datas_do_cliente, inicio)
    if posicao < len(datas_do_cliente) and datas_do_cliente[posicao] <= fim:
        return 'aprovada'
    return 'aguardando' if hoje <= fim else 'perdida'


def conversao_aproximada(saidas, pedidos, hoje, desde=None, ate=None):
    """Resumo das propostas que saíram da lista (opcionalmente só as que saíram entre desde e ate,
    datas inclusivas). taxa = aprovadas / (aprovadas + perdidas), em quantidade e em valor; as que
    ainda estão na janela de 60 dias ficam de fora da taxa ('aguardando')."""
    datas = defaultdict(list)
    for pedido in pedidos:
        if pedido.cliente_id is not None:
            datas[pedido.cliente_id].append(_dia(pedido.data))
    for lista in datas.values():
        lista.sort()
    resumo = {estado: {'qtd': 0, 'centavos': 0} for estado in ('aprovada', 'perdida', 'aguardando')}
    for saida in saidas:
        dia = _dia(saida.saiu_em)
        if (desde is not None and dia < desde) or (ate is not None and dia > ate):
            continue
        estado = classificar_saida(saida, datas.get(saida.cliente_id, []), hoje)
        resumo[estado]['qtd'] += 1
        resumo[estado]['centavos'] += saida.valor_centavos
    decididas = resumo['aprovada']['qtd'] + resumo['perdida']['qtd']
    valor_decidido = resumo['aprovada']['centavos'] + resumo['perdida']['centavos']
    return {
        **resumo,
        'taxa_qtd': resumo['aprovada']['qtd'] / decididas if decididas else None,
        'taxa_valor': resumo['aprovada']['centavos'] / valor_decidido if valor_decidido else None,
        'nao_sustenta': [
            'Aproximação: a planilha de pedidos não traz o número da proposta. "Aprovada" = o mesmo CNPJ '
            f'teve pedido entre {DIAS_ANTES_DA_SAIDA} dias antes e {DIAS_DEPOIS_DA_SAIDA} dias depois da saída da lista.',
            'Cliente que compra todo mês tende a contar como aprovada mesmo quando a proposta foi perdida.',
            'Propostas que entraram e saíram entre duas importações não aparecem.',
        ],
    }
