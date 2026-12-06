"""F1 — Faturamento mensal, trimestral e semestral no mesmo corte de datas, ticket por
cliente por mês e sazonalidade. Tudo sobre pedidos (total do cabeçalho, com IPI)."""
from collections import defaultdict

from app.services.planejamento.base import chave_entidade, corte_no_ano, no_intervalo, ultimo_dia


def _dividir(numerador, denominador):
    """Divisão inteira arredondada (metade para cima) para valores >= 0."""
    return (2 * numerador + denominador) // (2 * denominador) if denominador else None


def resumo(pedidos, nivel='grupo'):
    """Totais de um conjunto de pedidos. O ticket por cliente usa só o faturamento de pedidos
    COM cliente identificado; o que não tem cliente aparece à parte, nunca diluído no ticket."""
    com_cliente = [p for p in pedidos if p.cliente_id is not None]
    clientes = {chave_entidade(p, nivel) for p in com_cliente}
    centavos_cliente = sum(p.total_centavos for p in com_cliente)
    return {
        'centavos': sum(p.total_centavos for p in pedidos),
        'pares': sum(p.pares for p in pedidos),
        'pedidos': len(pedidos),
        'clientes': len(clientes),
        'ticket_cliente_centavos': _dividir(centavos_cliente, len(clientes)),
        'centavos_sem_cliente': sum(p.total_centavos for p in pedidos if p.cliente_id is None),
    }


def _periodos(ano, meses):
    return [(mes, mes + meses - 1) for mes in range(1, 13, meses)]


def _rotulo(meses, indice, primeiro):
    return {1: f'{primeiro:02d}', 3: f'T{indice + 1}', 6: f'S{indice + 1}'}[meses]


def faturamento_por_periodo(pedidos, anos, corte, meses_por_periodo=1, nivel='grupo', no_corte=False):
    """{ano: [período, ...]} com período = {'rotulo','inicio','fim','parcial', **resumo}.

    no_corte=False: ano inteiro; `parcial` marca períodos que ainda não terminaram na data de
    corte (dezembro/2026, por exemplo). no_corte=True: todo ano só até o mesmo dia/mês do corte
    (comparável entre anos); `parcial` marca o período em que o corte caiu no meio."""
    resultado = {}
    for ano in anos:
        limite = corte_no_ano(corte, ano) if no_corte else corte
        linhas = []
        for indice, (m_ini, m_fim) in enumerate(_periodos(ano, meses_por_periodo)):
            inicio, fim_natural = ultimo_dia(ano, m_ini).replace(day=1), ultimo_dia(ano, m_fim)
            if inicio > limite:
                continue
            fim = min(fim_natural, limite)
            linhas.append({
                'rotulo': _rotulo(meses_por_periodo, indice, m_ini), 'inicio': inicio, 'fim': fim,
                'parcial': fim < fim_natural,
                **resumo(no_intervalo(pedidos, inicio, fim), nivel)})
        resultado[ano] = linhas
    return resultado


def faturamento_por_entidade(pedidos, anos, corte, nivel='grupo'):
    """{entidade: {ano: {'centavos','pares','pedidos'}}} de 1º/jan até o corte de cada ano."""
    resultado = defaultdict(dict)
    for ano in anos:
        do_ano = no_intervalo(pedidos, corte_no_ano(corte, ano).replace(month=1, day=1), corte_no_ano(corte, ano))
        por_entidade = defaultdict(list)
        for pedido in do_ano:
            por_entidade[chave_entidade(pedido, nivel)].append(pedido)
        for chave, lista in por_entidade.items():
            resultado[chave][ano] = {'centavos': sum(p.total_centavos for p in lista),
                                     'pares': sum(p.pares for p in lista), 'pedidos': len(lista)}
    return dict(resultado)


def sazonalidade(pedidos, corte, min_meses_fechados=6):
    """Índice sazonal por mês (1 = mês médio). Só entram meses FECHADOS (terminam até o corte) de
    anos com ao menos `min_meses_fechados` meses fechados COM pedidos (ano com dados esparsos,
    como uma importação parcial, não vira "meses de venda zero"). Índice do mês = média,
    entre os anos, de (total do mês / média mensal dos meses fechados daquele ano). `peso` soma 1
    e serve para distribuir uma meta anual."""
    por_ano_mes = defaultdict(lambda: defaultdict(int))
    for pedido in pedidos:
        por_ano_mes[pedido.data.year][pedido.data.month] += pedido.total_centavos
    razoes = defaultdict(dict)
    for ano, meses in por_ano_mes.items():
        fechados = [m for m in range(1, 13) if ultimo_dia(ano, m) <= corte]
        if sum(1 for m in fechados if meses.get(m, 0) > 0) < min_meses_fechados:
            continue
        media = sum(meses.get(m, 0) for m in fechados) / len(fechados)
        if media <= 0:
            continue
        for mes in fechados:
            razoes[mes][ano] = meses.get(mes, 0) / media
    indice = {mes: sum(por_ano.values()) / len(por_ano) for mes, por_ano in razoes.items()}
    total = sum(indice.values())
    return {'indice': indice,
            'peso': {mes: valor / total for mes, valor in indice.items()} if total else {},
            'anos_por_mes': {mes: sorted(por_ano) for mes, por_ano in razoes.items()},
            'completo': len(indice) == 12}


def analisar(pedidos, anos, corte, nivel='grupo'):
    """Pacote da F1 + o que os dados não sustentam."""
    anos_com_pedidos = {p.data.year for p in pedidos}
    lacunas = [f'Sem pedidos de {ano} no sistema: o comparativo e a sazonalidade não o incluem.'
               for ano in anos if ano not in anos_com_pedidos]
    lacunas.append('Ticket por pedido não informa nada (1 pedido ≈ 1 par); o ticket é por cliente, '
                   'sobre o faturamento de pedidos com cliente identificado.')
    if any(p.cliente_id is None for p in pedidos):
        lacunas.append('Há pedidos sem cliente identificado: entram nos totais, mas não no ticket por cliente.')
    lacunas.append(f'Períodos que não terminaram em {corte:%d/%m/%Y} vêm marcados como parciais.')
    return {
        'corte': corte,
        'mensal': faturamento_por_periodo(pedidos, anos, corte, 1, nivel),
        'trimestral': faturamento_por_periodo(pedidos, anos, corte, 3, nivel),
        'semestral': faturamento_por_periodo(pedidos, anos, corte, 6, nivel),
        'mensal_no_corte': faturamento_por_periodo(pedidos, anos, corte, 1, nivel, no_corte=True),
        'trimestral_no_corte': faturamento_por_periodo(pedidos, anos, corte, 3, nivel, no_corte=True),
        'semestral_no_corte': faturamento_por_periodo(pedidos, anos, corte, 6, nivel, no_corte=True),
        'por_entidade': faturamento_por_entidade(pedidos, anos, corte, nivel),
        'sazonalidade': sazonalidade(pedidos, corte),
        'nao_sustenta': lacunas,
    }
