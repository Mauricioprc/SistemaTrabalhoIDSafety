"""Etapa G — metas 2027 em baldes exclusivos, três cenários, distribuição mensal e acompanhamento.

Tudo em centavos inteiros, SEM IMPOSTO, sobre pedidos: a partir de 2027 o IPI sai e entram CBS/IBS, então
comparar valores com imposto misturaria mudança de imposto com venda. A meta é calculada sem imposto e
MOSTRADA com o imposto do ano da meta (premissa `imposto_meta`), porque a comissão é paga sobre o valor com
imposto. O acompanhamento compara sem imposto (meta aprovada antes desta regra, sem `unidade`, segue com
imposto, como foi aprovada). Cada entidade (grupo ou cliente sem grupo) cai em
UMA classe do plano e cada balde só puxa da sua classe, então nada é contado duas vezes:

  ativo      faturou na base do ano     -> (a) base retida  e (b) reajuste; se caiu, (c) recuperação da queda
  perdido    não faturou, faturou antes -> (c) recuperação de perdidos (sem proposta pendente)
  proposta   não faturou, tem proposta  -> (e) conversão de propostas
  (novos)    ainda desconhecidos        -> (d) quantidade esperada x receita média do 1º ano

A base do ano é o real dos meses FECHADOS mais, nos meses ainda abertos, o mesmo mês do ano anterior
(estimativa rotulada). Premissa pendente (sem valor) faz o balde valer zero e aparece em `pendencias`."""
from collections import defaultdict
from fractions import Fraction

from app.services.curva import classificar
from app.services.planejamento.base import chave_entidade, corte_no_ano, sem_imposto, ultimo_dia
from app.services.planejamento.faturamento import sazonalidade

CENARIOS = ('conservador', 'realista', 'agressivo')

# chave: (unidade, fonte padrão, descrição)
PREMISSAS = {
    'perda_base': ('fracao', 'historico', 'Parcela da receita da base que se perde no ano (clientes que param de comprar).'),
    'reajuste': ('fracao', 'premissa', 'Reajuste de preço no ano, aplicado só sobre a base retida.'),
    'perda_volume_reajuste': ('fracao', 'premissa', 'Perda de volume (pares) esperada em reação ao reajuste.'),
    'recuperacao_perdidos': ('fracao', 'historico', 'Parcela da receita de quem parou de comprar que volta no ano.'),
    'recuperacao_queda': ('fracao', 'historico', 'Parcela da queda de receita do ano anterior que se recupera no ano.'),
    'novos_qtd': ('qtd', 'premissa', 'Clientes (grupos) novos esperados no ano.'),
    'novos_receita_media': ('centavos', 'historico', 'Receita média, no ano de entrada, de um cliente novo.'),
    'conversao_propostas': ('fracao', 'premissa', 'Conversão das propostas pendentes de quem não tem faturamento.'),
    'imposto_meta': ('fracao', 'premissa', 'Imposto sobre o preço no ano da meta (CBS + IBS em 2027). Só para MOSTRAR a '
                                           'meta com imposto; não muda o cálculo.'),
}
# Exemplo do Financeiro no treinamento de 18/12/2026: CBS + IBS de R$ 14,20 sobre o preço de R$ 168,00 (a base da
# CBS/IBS não tem ICMS, então o peso real varia com a UF). Valor inicial da premissa; trocar pelo real de 2027.
IMPOSTO_META_PADRAO = 0.0845
ROTULOS = {
    'perda_base': 'perda da base', 'reajuste': 'reajuste', 'perda_volume_reajuste': 'perda de volume após reajuste',
    'recuperacao_perdidos': 'recuperação de perdidos', 'recuperacao_queda': 'recuperação da queda',
    'novos_qtd': 'quantidade de novos', 'novos_receita_media': 'receita média de novo',
    'conversao_propostas': 'conversão de propostas', 'imposto_meta': 'imposto sobre o preço no ano da meta',
}
SEM_CLIENTE = ('S', None)


def chave_texto(entidade):
    return f'{entidade[0]}:{"" if entidade[1] is None else entidade[1]}'


def chave_de_texto(texto):
    tipo, _, resto = texto.partition(':')
    return (tipo, int(resto) if resto else None)


def _aplicar(valor, fracao):
    """valor (int) x fração (float decimal), arredondado em centavos sem erro de ponto flutuante."""
    return int(round(Fraction(valor) * Fraction(str(fracao))))


def _fracao(valor):
    return Fraction(str(valor))


# ------------------------------------------------------------------ base do ano

def meses_fechados(ano, corte):
    return {mes for mes in range(1, 13) if ultimo_dia(ano, mes) <= corte}


def _por_entidade_mes(pedidos, ano, nivel, valor=lambda p: p.total_centavos):
    resultado = defaultdict(lambda: defaultdict(int))
    for pedido in pedidos:
        if pedido.data.year == ano:
            resultado[chave_entidade(pedido, nivel)][pedido.data.month] += valor(pedido)
    return resultado


def _um(_pedido):
    return 1


def base_do_ano(pedidos, ano, corte, nivel='grupo'):
    """Base do ano por entidade: real nos meses fechados, mesmo mês do ano anterior nos abertos."""
    real, anterior = _por_entidade_mes(pedidos, ano, nivel), _por_entidade_mes(pedidos, ano - 1, nivel)
    real_q, anterior_q = _por_entidade_mes(pedidos, ano, nivel, _um), _por_entidade_mes(pedidos, ano - 1, nivel, _um)
    fechados = meses_fechados(ano, corte)
    por_entidade = defaultdict(dict)
    pedidos_por_entidade = defaultdict(int)
    for entidade in set(real) | set(anterior):
        for mes in range(1, 13):
            origem, origem_q = (real, real_q) if mes in fechados else (anterior, anterior_q)
            valor = origem.get(entidade, {}).get(mes, 0)
            if valor:
                por_entidade[entidade][mes] = valor
                pedidos_por_entidade[entidade] += origem_q.get(entidade, {}).get(mes, 0)
    meses = {mes: {'estimado': mes not in fechados,
                   'centavos': sum(m.get(mes, 0) for m in por_entidade.values())} for mes in range(1, 13)}
    total = sum(m['centavos'] for m in meses.values())
    estimado = sum(m['centavos'] for m in meses.values() if m['estimado'])
    avisos = []
    if len(fechados) < 12 and not any(p.data.year == ano - 1 for p in pedidos):
        avisos.append(f'Sem pedidos de {ano - 1}: os meses abertos de {ano} ficam sem estimativa.')
    return {'ano': ano, 'por_entidade': {e: dict(m) for e, m in por_entidade.items()},
            'totais': {e: sum(m.values()) for e, m in por_entidade.items()}, 'meses': meses,
            'pedidos': dict(pedidos_por_entidade), 'pedidos_total': sum(pedidos_por_entidade.values()),
            'total_centavos': total, 'estimado_centavos': estimado,
            'meses_estimados': sorted(m for m, d in meses.items() if d['estimado']), 'avisos': avisos}


def ano_cheio(pedidos, ano, nivel='grupo'):
    return {e: sum(m.values()) for e, m in _por_entidade_mes(pedidos, ano, nivel).items()}


def ano_cheio_pedidos(pedidos, ano, nivel='grupo'):
    return {e: sum(m.values()) for e, m in _por_entidade_mes(pedidos, ano, nivel, _um).items()}


# ------------------------------------------------------------------ referências históricas

def _ytd(pedidos, ano, corte, nivel):
    limite = corte_no_ano(corte, ano)
    resultado = defaultdict(int)
    for pedido in pedidos:
        if pedido.cliente_id is not None and pedido.data.year == ano and pedido.data <= limite:
            resultado[chave_entidade(pedido, nivel)] += pedido.total_centavos
    return resultado


def _limitar(taxa):
    return min(max(taxa, 0.0), 1.0)


def referencias_historicas(pedidos, corte, ano, nivel='grupo'):
    """{chave: {cenario: valor|None}} calculado dos pedidos, sempre no mesmo corte (ano a ano).
    perda_base: pior / média / melhor entre os pares de anos observados; as demais têm uma só
    observação (três anos) e valem igual nos três cenários. Sem dados suficientes: None."""
    ytd = {a: _ytd(pedidos, a, corte, nivel) for a in (ano - 2, ano - 1, ano)}
    tem = {a: sum(v.values()) > 0 for a, v in ytd.items()}
    vazio = {cenario: None for cenario in CENARIOS}
    iguais = lambda valor: {cenario: valor for cenario in CENARIOS}
    referencias = {chave: dict(vazio) for chave in PREMISSAS}

    perdas = []
    for a0, a1 in ((ano - 2, ano - 1), (ano - 1, ano)):
        if tem[a0] and tem[a1]:
            base = sum(v for v in ytd[a0].values() if v > 0)
            perdido = sum(v for e, v in ytd[a0].items() if v > 0 and ytd[a1].get(e, 0) == 0)
            if base > 0:
                perdas.append(perdido / base)
    if perdas:
        referencias['perda_base'] = {'conservador': max(perdas), 'realista': sum(perdas) / len(perdas),
                                     'agressivo': min(perdas)}
    if tem[ano - 2] and tem[ano - 1] and tem[ano]:
        perdidos = [e for e, v in ytd[ano - 2].items() if v > 0 and ytd[ano - 1].get(e, 0) == 0]
        base = sum(ytd[ano - 2][e] for e in perdidos)
        if base > 0:
            referencias['recuperacao_perdidos'] = iguais(_limitar(sum(ytd[ano].get(e, 0) for e in perdidos) / base))
        queda = [e for e, v in ytd[ano - 1].items() if v > 0 and ytd[ano - 2].get(e, 0) > v]
        delta = sum(ytd[ano - 2][e] - ytd[ano - 1][e] for e in queda)
        if delta > 0:
            ganho = sum(ytd[ano].get(e, 0) - ytd[ano - 1][e] for e in queda)
            referencias['recuperacao_queda'] = iguais(_limitar(ganho / delta))

    conversoes = {}
    for pedido in pedidos:
        if pedido.data_conversao is not None and pedido.cliente_id is not None:
            chave = chave_entidade(pedido, nivel)
            conversoes[chave] = min(conversoes.get(chave, pedido.data_conversao), pedido.data_conversao)
    novos_do_ano = [e for e, d in conversoes.items() if d.year == ano and ytd[ano].get(e, 0) > 0]
    referencias['novos_qtd'] = {cenario: None for cenario in CENARIOS}
    referencias['novos_qtd_observado'] = len(novos_do_ano)  # só referência: não é premissa
    cheio = ano_cheio(pedidos, ano - 1, nivel)
    entrada = [cheio[e] for e, d in conversoes.items() if d.year == ano - 1 and cheio.get(e, 0) > 0]
    if entrada:
        referencias['novos_receita_media'] = iguais(round(sum(entrada) / len(entrada)))
    return referencias


# ------------------------------------------------------------------ plano de um cenário

def plano_cenario(cenario, base, anterior, propostas, premissas, fontes=None, prioridade='A',
                  reajustes_proprios=None, prioritarios=None, anterior_pedidos=None):
    """Meta do ano para um cenário.

    base: resultado de base_do_ano; anterior: {entidade: receita do ano cheio anterior};
    propostas: {entidade: centavos pendentes}; premissas: {chave: valor|None} do cenário.
    reajustes_proprios: {entidade: fração} definidos na tela Preços; quem tem usa o seu no lugar do reajuste
    do cenário. Sem reajuste (0 ou vazio) não há perda de volume. prioritarios: conjunto escolhido à mão
    (tela Oportunidades); vazio = classe A da base, como antes.
    Também calcula a meta em PEDIDOS: o volume retido, menos a perda de volume quando há reajuste, mais
    recuperação, propostas e novos convertidos em pedidos pelo preço médio (do próprio cliente ou o geral)."""
    fontes = fontes or {}
    reajustes_proprios = reajustes_proprios or {}
    anterior_pedidos = anterior_pedidos or {}
    pendencias = []

    def premissa(chave, necessaria=True):
        valor = premissas.get(chave)
        if valor is None and necessaria and chave not in pendencias:
            pendencias.append(chave)
        return valor

    perda, reajuste = premissa('perda_base'), premissa('reajuste')
    rec_perdidos = premissa('recuperacao_perdidos')
    rec_queda, conversao = premissa('recuperacao_queda'), premissa('conversao_propostas')
    novos_qtd, novos_media = premissa('novos_qtd'), premissa('novos_receita_media')
    totais = base['totais']
    pedidos_base = base.get('pedidos', {})
    ativos = [e for e, v in totais.items() if v > 0]
    tem_reajuste = ((reajuste or 0) > 0 and any(e not in reajustes_proprios for e in ativos)) or any(
        reajustes_proprios.get(e, 0) > 0 for e in ativos)
    perda_volume = premissa('perda_volume_reajuste', necessaria=tem_reajuste)
    soma_base = sum(v for v in totais.values() if v > 0)
    soma_pedidos = sum(pedidos_base.get(e, 0) for e in ativos)
    preco_geral = Fraction(soma_base, soma_pedidos) if soma_pedidos else None

    def preco_medio(entidade):
        if pedidos_base.get(entidade) and totais.get(entidade, 0) > 0:
            return Fraction(totais[entidade], pedidos_base[entidade])
        if anterior_pedidos.get(entidade) and anterior.get(entidade, 0) > 0:
            return Fraction(anterior[entidade], anterior_pedidos[entidade])
        return preco_geral

    def em_pedidos(centavos, entidade):
        preco = preco_medio(entidade)
        return Fraction(centavos) / preco if preco else Fraction(0)

    linhas = []
    entidades = set(totais) | set(anterior) | set(propostas)
    for entidade in sorted(entidades, key=repr):
        valor_base, valor_anterior = totais.get(entidade, 0), anterior.get(entidade, 0)
        pendente = propostas.get(entidade, 0) if entidade != SEM_CLIENTE else 0
        linha = {'entidade': entidade, 'classe_plano': None, 'base': valor_base, 'retida': 0, 'reajuste': 0,
                 'recuperacao': 0, 'propostas': 0, 'pedidos_base': pedidos_base.get(entidade, 0),
                 'reajuste_usado': None, 'reajuste_proprio': entidade in reajustes_proprios}
        volume = Fraction(0)
        if valor_base > 0:
            linha['classe_plano'] = 'ativo'
            linha['retida'] = _aplicar(valor_base, 1 - perda) if perda is not None else valor_base
            volume = Fraction(linha['pedidos_base']) * (1 - _fracao(perda or 0))
            taxa = reajustes_proprios.get(entidade, reajuste)
            linha['reajuste_usado'] = taxa
            if taxa:
                pv = _fracao(perda_volume or 0)
                linha['reajuste'] = int(round(Fraction(linha['retida']) * ((1 + _fracao(taxa)) * (1 - pv) - 1)))
                volume *= 1 - pv
            if entidade != SEM_CLIENTE and rec_queda is not None and valor_anterior > valor_base:
                linha['recuperacao'] = _aplicar(valor_anterior - valor_base, rec_queda)
        elif entidade != SEM_CLIENTE and pendente > 0:
            linha['classe_plano'] = 'proposta'
            if conversao is not None:
                linha['propostas'] = _aplicar(pendente, conversao)
        elif entidade != SEM_CLIENTE and valor_anterior > 0:
            linha['classe_plano'] = 'perdido'
            if rec_perdidos is not None:
                linha['recuperacao'] = _aplicar(valor_anterior, rec_perdidos)
        else:
            continue
        linha['meta'] = linha['retida'] + linha['reajuste'] + linha['recuperacao'] + linha['propostas']
        linha['pedidos_meta'] = int(round(volume + em_pedidos(linha['recuperacao'] + linha['propostas'], entidade)))
        linhas.append(linha)

    # prioritários: classe A da base do ano, pela mesma regra do sistema (só entidades com cliente)
    ordenadas = sorted(((l['entidade'], l['base']) for l in linhas
                        if l['base'] > 0 and l['entidade'] != SEM_CLIENTE), key=lambda x: (-x[1], repr(x[0])))
    classes = {e: c for e, (c, _, _) in classificar(ordenadas).items()}
    for linha in linhas:
        linha['classe_abc_base'] = classes.get(linha['entidade'])
        linha['prioritario'] = (linha['entidade'] in prioritarios if prioritarios
                                else classes.get(linha['entidade']) == prioridade)

    novos = (int(round(Fraction(str(novos_qtd)) * Fraction(str(novos_media))))
             if novos_qtd is not None and novos_media is not None else 0)
    baldes = {'retida': sum(l['retida'] for l in linhas), 'reajuste': sum(l['reajuste'] for l in linhas),
              'recuperacao': sum(l['recuperacao'] for l in linhas), 'novos': novos,
              'propostas': sum(l['propostas'] for l in linhas)}
    meta_total = sum(baldes.values())
    pedidos_novos = int(round(Fraction(novos) / preco_geral)) if preco_geral and novos else 0
    pedidos_meta = sum(l['pedidos_meta'] for l in linhas) + pedidos_novos
    fonte = lambda chave: 'estimativa' if fontes.get(chave, PREMISSAS[chave][1]) == 'premissa' else 'histórico'
    rotulo = lambda chave, valor: ('PENDENTE' if valor is None else f'{valor}') + f' ({fonte(chave)})'
    contas = [
        {'balde': 'retida', 'resultado': baldes['retida'],
         'formula': f'base de {base["ano"]} dos grupos ativos x (1 - perda da base)',
         'insumos': {'base dos ativos': sum(l['base'] for l in linhas if l['classe_plano'] == 'ativo'),
                     'perda da base': rotulo('perda_base', perda)}},
        {'balde': 'reajuste', 'resultado': baldes['reajuste'],
         'formula': 'retida x ((1 + reajuste) x (1 - perda de volume) - 1); quem tem % próprio na tela Preços usa o '
                    'dele; sem reajuste não há perda de volume',
         'insumos': {'retida': baldes['retida'], 'reajuste': rotulo('reajuste', reajuste),
                     'perda de volume': rotulo('perda_volume_reajuste', perda_volume),
                     'clientes com % próprio': str(sum(1 for l in linhas if l['reajuste_proprio'] and l['classe_plano'] == 'ativo'))}},
        {'balde': 'recuperacao', 'resultado': baldes['recuperacao'],
         'formula': 'receita do ano anterior de quem parou x recuperação de perdidos + '
                    '(queda de quem segue ativo) x recuperação da queda',
         'insumos': {'recuperação de perdidos': rotulo('recuperacao_perdidos', rec_perdidos),
                     'recuperação da queda': rotulo('recuperacao_queda', rec_queda)}},
        {'balde': 'novos', 'resultado': novos, 'formula': 'quantidade de novos x receita média do 1º ano',
         'insumos': {'quantidade': rotulo('novos_qtd', novos_qtd), 'receita média': rotulo('novos_receita_media', novos_media)}},
        {'balde': 'propostas', 'resultado': baldes['propostas'],
         'formula': 'pendente de quem não tem faturamento no ano-base x conversão',
         'insumos': {'pendente elegível': sum(propostas.get(l['entidade'], 0) for l in linhas if l['classe_plano'] == 'proposta'),
                     'conversão': rotulo('conversao_propostas', conversao)}},
    ]
    return {
        'cenario': cenario, 'ano_base': base['ano'], 'base_centavos': base['total_centavos'],
        'base_estimada_centavos': base['estimado_centavos'], 'meses_estimados': base['meses_estimados'],
        'baldes': baldes, 'novos_centavos': novos, 'meta_total_centavos': meta_total,
        'pedidos_base': soma_pedidos, 'pedidos_meta': pedidos_meta, 'pedidos_novos': pedidos_novos,
        'preco_medio_base': round(preco_geral) if preco_geral else None,
        'preco_medio_meta': round(meta_total / pedidos_meta) if pedidos_meta else None,
        'crescimento_sobre_base': (meta_total / base['total_centavos'] - 1) if base['total_centavos'] else None,
        'linhas': linhas, 'pendencias': pendencias, 'completo': not pendencias, 'contas': contas,
        'sem_perda_base': perda is None,
        'propostas_de_ativos_ignoradas_centavos': sum(v for e, v in propostas.items() if totais.get(e, 0) > 0),
    }


# ------------------------------------------------------------------ distribuição mensal

def distribuir(total, pesos):
    """Divide `total` (int) nos meses pelos pesos, com soma EXATA (maiores restos). pesos: {mes: peso}."""
    soma = sum(Fraction(str(p)) for p in pesos.values())
    sinal = -1 if total < 0 else 1
    cotas = {mes: Fraction(abs(total)) * Fraction(str(p)) / soma for mes, p in pesos.items()}
    base = {mes: int(cota) for mes, cota in cotas.items()}
    sobra = abs(total) - sum(base.values())
    for mes in sorted(cotas, key=lambda m: (-(cotas[m] - base[m]), m))[:sobra]:
        base[mes] += 1
    return {mes: sinal * valor for mes, valor in base.items()}


def pesos_mensais(pedidos, corte):
    """Pesos da sazonalidade real; se faltar mês, distribui por igual e avisa."""
    sazonal = sazonalidade(pedidos, corte)
    if sazonal['completo'] and sazonal['peso']:
        return dict(sazonal['peso']), None
    return ({mes: 1 / 12 for mes in range(1, 13)},
            'Sazonalidade incompleta (faltam meses fechados com pedidos): meta distribuída igualmente.')


def com_imposto(centavos, fator):
    return int(round(Fraction(centavos) * (1 + _fracao(fator))))


def plano_completo(pedidos, propostas_por_entidade, premissas, corte, ano_meta, nivel='grupo', fontes=None,
                   reajustes_proprios=None, prioritarios=None):
    """Os três cenários de `ano_meta`, a partir da base de `ano_meta - 1`, com meta mensal por linha.
    premissas: {cenario: {chave: valor|None}}; fontes: {cenario: {chave: 'historico'|'premissa'}}.
    `pedidos` vêm com imposto: o cálculo usa o valor sem imposto e cada cenário ganha também os valores
    com imposto (meta x (1 + imposto_meta)); a base com imposto é a real, com o imposto do ano-base."""
    ano_base = ano_meta - 1
    base_com = base_do_ano(pedidos, ano_base, corte, nivel)
    pedidos = sem_imposto(pedidos)
    base = base_do_ano(pedidos, ano_base, corte, nivel)
    anterior = ano_cheio(pedidos, ano_base - 1, nivel)
    anterior_pedidos = ano_cheio_pedidos(pedidos, ano_base - 1, nivel)
    pesos, aviso_sazonal = pesos_mensais(pedidos, corte)
    cenarios = {}
    for cenario in CENARIOS:
        plano = plano_cenario(cenario, base, anterior, propostas_por_entidade, premissas.get(cenario, {}),
                              (fontes or {}).get(cenario), reajustes_proprios=reajustes_proprios,
                              prioritarios=prioritarios, anterior_pedidos=anterior_pedidos)
        for linha in plano['linhas']:
            linha['mensal'] = distribuir(linha['meta'], pesos)
        plano['novos_mensal'] = distribuir(plano['novos_centavos'], pesos)
        plano['mensal'] = {mes: sum(l['mensal'][mes] for l in plano['linhas']) + plano['novos_mensal'][mes]
                           for mes in range(1, 13)}
        plano['pedidos_mensal'] = distribuir(plano['pedidos_meta'], pesos)
        fator = premissas.get(cenario, {}).get('imposto_meta')
        fator = IMPOSTO_META_PADRAO if fator is None else fator
        plano['fator_imposto'] = fator
        plano['meta_com_imposto_centavos'] = com_imposto(plano['meta_total_centavos'], fator)
        plano['imposto_meta_centavos'] = plano['meta_com_imposto_centavos'] - plano['meta_total_centavos']
        plano['mensal_com_imposto'] = distribuir(plano['meta_com_imposto_centavos'], pesos)
        for linha in plano['linhas']:
            linha['meta_com_imposto'] = com_imposto(linha['meta'], fator)
        cenarios[cenario] = plano
    avisos = list(base['avisos']) + ([aviso_sazonal] if aviso_sazonal else [])
    return {'ano_meta': ano_meta, 'ano_base': ano_base, 'corte': corte, 'base': base, 'pesos': pesos,
            'base_com_imposto_centavos': base_com['total_centavos'],
            'imposto_base_centavos': base_com['total_centavos'] - base['total_centavos'],
            'cenarios': cenarios, 'avisos': avisos, 'nao_sustenta': NAO_SUSTENTA}


NAO_SUSTENTA = [
    'Premissa pendente vale zero no balde correspondente: a meta mostrada é um piso até ela ser preenchida.',
    'Conversão de propostas, reajuste, perda de volume e quantidade de novos não têm histórico nos dados: '
    'são estimativas, rotuladas como tal.',
    'Clientes que começaram no meio do ano-base têm ano cheio no ano seguinte (annualização): não é um balde '
    'pedido e fica fora; a base os subestima um pouco.',
    'Meta mensal segue a sazonalidade real; para clientes novos é uma simplificação (a receita deles não segue a mesma curva).',
    'O valor das propostas é o da cotação e entra como se fosse sem imposto; se a cotação incluir imposto, a conversão fica um pouco superestimada.',
    'A meta com imposto usa a premissa de imposto do ano da meta (CBS + IBS em 2027, valor inicial do exemplo do '
    'Financeiro); o peso real varia com a UF do cliente, porque a base da CBS/IBS não tem ICMS.',
    'Sem imposto = total do pedido menos a soma dos itens, que vêm sem imposto no relatório; diferenças do cabeçalho '
    '(arredondamento) entram como imposto.',
    'Perdidos e queda usam a receita do ano cheio anterior; o histórico de recuperação vem de uma única observação de três anos.',
]


# ------------------------------------------------------------------ acompanhamento

def acompanhamento(dados_aprovados, pedidos, corte, nivel='grupo'):
    """Meta APROVADA x realizado, por mês e por grupo prioritário. `dados_aprovados` é o JSON da
    MetaAprovada. Linhas: cada grupo prioritário; 'demais' (do plano, não prioritários); 'novos_fora_do_plano'
    (quem não estava no plano). Mês fechado / parcial (contém o corte) / futuro.
    `pedidos` vêm com imposto. Meta aprovada sem imposto (`unidade`) compara com o realizado sem imposto;
    a antiga, com o total. Os totais com imposto (meta x fator e realizado real) vêm à parte."""
    ano = dados_aprovados['ano']
    sem = dados_aprovados.get('unidade') == 'sem_imposto'
    linhas = {l['entidade']: l for l in dados_aprovados['linhas']}
    realizado = defaultdict(lambda: defaultdict(int))
    realizado_com_imposto = 0
    for pedido in pedidos:
        if pedido.data.year == ano and pedido.data <= corte:
            entidade = chave_texto(chave_entidade(pedido, nivel))
            grupo = entidade if entidade in linhas and linhas[entidade]['prioritario'] else (
                'demais' if entidade in linhas else 'novos_fora_do_plano')
            realizado[grupo][pedido.data.month] += pedido.sem_imposto_centavos if sem else pedido.total_centavos
            realizado_com_imposto += pedido.total_centavos

    def status(mes):
        if ultimo_dia(ano, mes) <= corte:
            return 'fechado'
        return 'parcial' if corte.year == ano and corte.month == mes else 'futuro'

    estados = {mes: status(mes) for mes in range(1, 13)}
    meta_demais = defaultdict(int)
    meta_novos = {int(m): v for m, v in dados_aprovados['novos_mensal'].items()}
    por_chave = {}
    for chave, linha in linhas.items():
        mensal = {int(m): v for m, v in linha['mensal'].items()}
        if linha['prioritario']:
            por_chave[chave] = mensal
        else:
            for mes, valor in mensal.items():
                meta_demais[mes] += valor
    por_chave['demais'] = dict(meta_demais)
    por_chave['novos_fora_do_plano'] = meta_novos

    resultado = []
    for chave, meta_mensal in por_chave.items():
        real = {mes: realizado[chave].get(mes, 0) for mes in range(1, 13)}
        meses = [{'mes': mes, 'status': estados[mes], 'meta': meta_mensal.get(mes, 0), 'realizado': real[mes],
                  'atingimento': (real[mes] / meta_mensal[mes]) if estados[mes] == 'fechado' and meta_mensal.get(mes) else None}
                 for mes in range(1, 13)]
        fechados = [m for m in meses if m['status'] == 'fechado']
        meta_f, real_f = sum(m['meta'] for m in fechados), sum(m['realizado'] for m in fechados)
        resultado.append({'linha': chave, 'meses': meses, 'meta_fechados': meta_f, 'realizado_fechados': real_f,
                          'atingimento_fechados': real_f / meta_f if meta_f else None,
                          'meta_ano': sum(meta_mensal.values()), 'realizado_ate_corte': sum(real.values())})
    resultado.sort(key=lambda r: (r['linha'] in ('demais', 'novos_fora_do_plano'), -r['meta_ano'], r['linha']))
    meta_ano = sum(r['meta_ano'] for r in resultado)
    return {'ano': ano, 'corte': corte, 'cenario': dados_aprovados['cenario'], 'versao': dados_aprovados.get('versao'),
            'sem_imposto': sem, 'realizado_com_imposto': realizado_com_imposto,
            'meta_ano_com_imposto': (dados_aprovados.get('meta_com_imposto_centavos', com_imposto(meta_ano, dados_aprovados.get('fator_imposto', 0)))
                                     if sem else meta_ano),
            'linhas': resultado, 'meta_ano': meta_ano,
            'realizado_ate_corte': sum(r['realizado_ate_corte'] for r in resultado),
            'parcial': [mes for mes, s in estados.items() if s == 'parcial'],
            'nao_sustenta': ['O mês parcial mostra só o realizado até o corte; não é comparado com a meta do mês inteiro.',
                             'Realizado de quem não estava no plano aparece em "novos_fora_do_plano", sem meta própria '
                             'além da de novos.']}
