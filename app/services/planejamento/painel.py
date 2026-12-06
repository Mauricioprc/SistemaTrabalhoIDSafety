"""Etapa H — números das telas, prontos para guardar em JSON. Funções puras sobre os tipos de `base`.

Cada seção traz `conclusao` (uma frase), o que a tela mostra e `nao_sustenta`. Entidades viram texto
('G:12'); os nomes são resolvidos fora (`nomes_das`), pois dependem do banco."""
from collections import defaultdict

from app.services.planejamento.base import (chave_entidade, corte_no_ano, janela_12_meses, no_intervalo,
                                            status_segmento)
from app.services.planejamento.canal_segmento import canal_e_segmento
from app.services.planejamento.carteira import movimento_carteira
from app.services.planejamento.concentracao import concentracao
from app.services.planejamento.faturamento import faturamento_por_periodo, sazonalidade
from app.services.planejamento.metas import chave_texto
from app.services.planejamento.ponte import ponte
from app.services.planejamento.precos import analise_precos
from app.services.planejamento.propostas import propostas_pendentes
from app.services.planejamento.risco import risco_carteira
from app.services.planejamento.unidades import unidades_por_grupo

LIMITE_RANKING = 300
ROTULOS_SINAL = {
    'perdido': 'Parou de comprar', 'em_queda': 'Faturamento em queda', 'risco_parou': 'Termômetro vermelho/preto',
    'risco_volume': 'Queda de volume (pares)', 'risco_ambos': 'Termômetro e queda de volume',
    'proposta': 'Proposta pendente', 'preco_congelado': 'Preço congelado', 'reajuste_com_queda': 'Reajuste com queda de volume',
    'unidades': 'Unidades abaixo da melhor',
}
STATUS_CARTEIRA = {'novo': 'Novos', 'reativado': 'Reativados', 'novo_ou_reativado': 'Novos ou reativados (sem data de conversão)',
                   'perdido': 'Perdidos', 'em_alta': 'Em alta', 'em_queda': 'Em queda', 'estavel': 'Estáveis'}


def brl(centavos):
    texto = f'{abs(centavos) / 100:,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.')
    return f'{"-" if centavos < 0 else ""}R$ {texto}'


def pct(valor, casas=1):
    return None if valor is None else f'{valor * 100:+.{casas}f}'.replace('.', ',') + '%'


def pct_simples(valor, casas=1):
    return f'{valor:.{casas}f}'.replace('.', ',') + '%'


def _data(d):
    return d.isoformat()


def _janela(janela):
    return [_data(janela[0]), _data(janela[1])]


def _erro(secao, erro):
    return {'erro': f'Não foi possível calcular {secao}: {erro}', 'conclusao': f'{secao.capitalize()}: indisponível.',
            'nao_sustenta': []}


# ------------------------------------------------------------------ diagnóstico (F1 a F4)

def diagnostico(pedidos, corte, info, nivel='grupo'):
    ano = corte.year
    anos = [a for a in sorted({p.data.year for p in pedidos if p.data <= corte}) if a >= ano - 2]
    mensal = faturamento_por_periodo(pedidos, anos, corte, 1, nivel)
    no_corte = {a: sum(m['centavos'] for m in linhas)
                for a, linhas in faturamento_por_periodo(pedidos, anos, corte, 1, nivel, no_corte=True).items()}
    atual, anterior = no_corte.get(ano, 0), no_corte.get(ano - 1, 0)
    variacao = (atual - anterior) / anterior if anterior > 0 else None
    sazonal = sazonalidade(pedidos, corte)
    secao = {
        'ano': ano, 'anos': anos, 'corte': _data(corte),
        'mensal': {str(a): [{'mes': i + 1, 'rotulo': m['rotulo'], 'parcial': m['parcial'], 'centavos': m['centavos'],
                             'pares': m['pares'], 'pedidos': m['pedidos'], 'clientes': m['clientes']}
                            for i, m in enumerate(linhas)] for a, linhas in mensal.items()},
        'no_corte': {str(a): v for a, v in no_corte.items()},
        'variacao_no_corte': variacao,
        'sazonalidade': {'completo': sazonal['completo'], 'peso': {str(m): p for m, p in sazonal['peso'].items()},
                         'anos_por_mes': {str(m): a for m, a in sazonal['anos_por_mes'].items()}},
        'ausentes': info.get('ausentes'),
        'conclusao': (f'Até {corte:%d/%m/%Y}, {ano} faturou {brl(atual)}'
                      + (f', {pct(variacao)} sobre o mesmo período de {ano - 1} ({brl(anterior)}).' if variacao is not None
                         else f'; não há pedidos de {ano - 1} para comparar.')),
        'nao_sustenta': ['Valores com IPI, sobre os pedidos aprovados importados; o último dia de cada exportação vem parcial.',
                         'Períodos que não terminaram no corte vêm marcados como parciais.'],
    }
    secao['ponte'] = _ponte(pedidos, corte, ano, nivel)
    secao['concentracao'] = _concentracao(pedidos, corte, nivel)
    secao['carteira'] = _carteira(pedidos, corte, info, nivel)
    return secao


def _ponte(pedidos, corte, ano, nivel):
    if not any(p.data.year == ano - 1 for p in pedidos) or not any(p.data.year == ano for p in pedidos):
        return _erro('a ponte entre anos', f'faltam pedidos de {ano - 1} ou de {ano}')
    try:
        dados = ponte(pedidos, ano - 1, ano, corte, nivel)
    except ValueError as erro:
        return _erro('a ponte entre anos', erro)
    baldes = {b: dados[b] for b in ('novas', 'perdidas', 'volume', 'preco_mix', 'arredondamento')}
    maior = max((b for b in baldes if b != 'arredondamento'), key=lambda b: abs(baldes[b]))
    nomes = {'novas': 'combinações novas', 'perdidas': 'combinações perdidas', 'volume': 'volume', 'preco_mix': 'preço e mix'}
    return {'ano_base': dados['ano_base'], 'ano_comp': dados['ano_comp'], 'total_base': dados['total_base'],
            'total_comp': dados['total_comp'], 'variacao': dados['variacao'], 'baldes': baldes,
            'maiores_efeitos': [{**e, 'entidade': chave_texto(e['entidade'])} for e in dados['maiores_efeitos'][:10]],
            'conclusao': f'A variação de {brl(dados["variacao"])} vem sobretudo de {nomes[maior]} ({brl(baldes[maior])}).',
            'nao_sustenta': dados['nao_sustenta']}


def _concentracao(pedidos, corte, nivel):
    janela = janela_12_meses(corte)
    try:
        dados = concentracao(pedidos, *janela, nivel)
    except ValueError as erro:
        return _erro('a concentração', erro)
    if not dados['total_centavos']:
        return {'janela': _janela(janela), 'total_centavos': 0, 'ranking': [], 'conclusao': 'Sem faturamento identificado nos últimos 12 meses.',
                'nao_sustenta': dados['nao_sustenta']}
    topo = dados['tops'][10]['percentual']
    return {'janela': _janela(janela), 'total_centavos': dados['total_centavos'], 'entidades': dados['entidades'],
            'sem_cliente_centavos': dados['sem_cliente_centavos'],
            'tops': {str(n): v for n, v in dados['tops'].items()},
            'entidades_para': {str(p): v for p, v in dados['entidades_para'].items()},
            'ranking': [{**l, 'entidade': chave_texto(l['entidade'])} for l in dados['ranking'][:15]],
            'por_segmento': [{**{k: v for k, v in l.items() if k != 'maior_entidade'},
                              'maior_entidade': chave_texto(l['maior_entidade'])} for l in dados['por_segmento'][:8]],
            'segmento_centavos': dados['segmento_centavos'],
            'conclusao': (f'Os 10 maiores respondem por {pct_simples(topo)} do faturamento dos últimos 12 meses; '
                          f'{dados["entidades_para"][80]} clientes somam 80%.'),
            'nao_sustenta': dados['nao_sustenta']}


def _carteira(pedidos, corte, info, nivel):
    try:
        dados = movimento_carteira(pedidos, corte, nivel, cobertura_inicio=info.get('cobertura_inicio'))
    except ValueError as erro:
        return _erro('o movimento de carteira', erro)
    resumo = dados['resumo']
    entra = resumo['novo']['delta'] + resumo['reativado']['delta'] + resumo['novo_ou_reativado']['delta']
    sai = resumo['perdido']['delta'] + resumo['em_queda']['delta']
    return {'janela_atual': _janela(dados['janela_atual']), 'janela_anterior': _janela(dados['janela_anterior']),
            'confiavel': dados['confiavel'], 'aviso': dados['aviso'], 'premissa': dados['premissa'],
            'total_atual': dados['total_atual'], 'total_anterior': dados['total_anterior'], 'variacao': dados['variacao'],
            'resumo': resumo,
            'maiores': [{**l, 'entidade': chave_texto(l['entidade'])} for l in dados['entidades'][:15]],
            'conclusao': (f'Nos últimos 12 meses a carteira entrou com {brl(entra)} (novos e reativados) '
                          f'e perdeu {brl(sai)} (perdidos e em queda).'),
            'nao_sustenta': dados['nao_sustenta']}


# ------------------------------------------------------------------ oportunidades (F4 a F8)

def oportunidades(pedidos, retencao, propostas, unidades, corte, hoje, info, nivel='grupo'):
    cobertura = info.get('cobertura_inicio')
    carteira = movimento_carteira(pedidos, corte, nivel, cobertura_inicio=cobertura)
    risco = risco_carteira(pedidos, retencao, corte, nivel, cobertura_inicio=cobertura)
    pendentes = propostas_pendentes(propostas, pedidos, hoje, corte, nivel)
    precos = analise_precos(pedidos, corte, nivel, cobertura_inicio=cobertura)
    espaco = unidades_por_grupo(pedidos, unidades, corte)

    linhas = defaultdict(lambda: {'sinais': [], 'recuperavel': 0, 'exposto': 0, 'faturamento_atual': 0,
                                  'faturamento_anterior': 0, 'classe': None})

    def sinal(entidade, tipo, valor=None, detalhe=None):
        linhas[chave_texto(entidade)]['sinais'].append({'tipo': tipo, 'rotulo': ROTULOS_SINAL[tipo], 'valor': valor, 'detalhe': detalhe})

    for l in carteira['entidades']:
        if l['entidade'][0] == 'S':
            continue
        linha = linhas[chave_texto(l['entidade'])]
        linha.update(faturamento_atual=l['centavos_atual'], faturamento_anterior=l['centavos_anterior'], classe=l['classe_atual'] or l['classe_anterior'])
        if l['status'] == 'perdido':
            linha['recuperavel'] += l['centavos_anterior']
            sinal(l['entidade'], 'perdido', l['centavos_anterior'])
        elif l['status'] == 'em_queda':
            linha['recuperavel'] += -l['delta_centavos']
            sinal(l['entidade'], 'em_queda', -l['delta_centavos'], pct(l['variacao']))
    for l in risco['linhas']:
        tipo = {'parou': 'risco_parou', 'queda_volume': 'risco_volume', 'ambos': 'risco_ambos'}[l['tipo']]
        linha = linhas[chave_texto(l['entidade'])]
        linha['exposto'] = max(linha['exposto'], l['centavos_atual'])
        sinal(l['entidade'], tipo, l['centavos_atual'], pct(l['variacao_pares']) + ' em pares' if l['variacao_pares'] is not None else None)
    for l in pendentes['entidades']:
        linha = linhas[chave_texto(l['entidade'])]
        linha['recuperavel'] += l['centavos']
        sinal(l['entidade'], 'proposta', l['centavos'], f'{l["qtd"]} proposta(s)' + (', cliente sem compra em 12 meses' if l['sem_faturamento_12m'] else ''))
    for l in precos['linhas']:
        linha = linhas[chave_texto(l['entidade'])]
        if l['reajuste_com_queda']:
            linha['exposto'] = max(linha['exposto'], l['centavos_atual'])
            sinal(l['entidade'], 'reajuste_com_queda', l['centavos_atual'], f'preço {pct(l["variacao_preco"])}, pares {pct(l["variacao_pares"])}')
        elif l['congelado']:
            linha['exposto'] = max(linha['exposto'], l['centavos_atual'])
            sinal(l['entidade'], 'preco_congelado', l['centavos_atual'], f'preço {pct(l["variacao_preco"])} em 12 meses')
    for g in espaco['grupos']:
        if g['indicio_diferenca_centavos'] > 0:
            linha = linhas[chave_texto(('G', g['grupo_id']))]
            linha['recuperavel'] += g['indicio_diferenca_centavos']
            sinal(('G', g['grupo_id']), 'unidades', g['indicio_diferenca_centavos'], f'{g["sem_compra_12m"]} de {g["unidades"]} sem compra')

    lista = [{'entidade': chave, **dados} for chave, dados in linhas.items() if dados['sinais']]
    lista.sort(key=lambda l: (-l['recuperavel'], -l['exposto'], l['entidade']))
    contagem = defaultdict(lambda: {'entidades': 0, 'centavos': 0})
    for l in lista:
        for s in l['sinais']:
            contagem[s['tipo']]['entidades'] += 1
            contagem[s['tipo']]['centavos'] += s['valor'] or 0
    avisos = [a for a in (carteira['aviso'], risco['aviso'], precos['aviso']) if a]
    total_recuperavel = sum(l['recuperavel'] for l in lista)
    return {
        'corte': _data(corte), 'total_entidades': len(lista), 'total_recuperavel_centavos': total_recuperavel,
        'por_sinal': dict(contagem), 'linhas': lista[:LIMITE_RANKING], 'truncado': len(lista) > LIMITE_RANKING,
        'avisos': list(dict.fromkeys(avisos)),
        'conclusao': (f'{len(lista)} clientes têm algum sinal; os 10 primeiros somam '
                      f'{brl(sum(l["recuperavel"] for l in lista[:10]))} em jogo de recuperação.' if lista
                      else 'Nenhum cliente com sinal de oportunidade ou risco no corte.'),
        'como_ler': ('"Em jogo" soma o que já foi faturado e caiu ou parou (perdido ou queda em 12 meses), as propostas pendentes e '
                     'o indício de espaço entre unidades do mesmo grupo. "Exposto" é o faturamento de 12 meses de quem tem alerta de '
                     'risco ou preço congelado. A ordem usa só essas colunas; não é previsão nem probabilidade, e as colunas '
                     'se sobrepõem em parte (por isso não há total único por cliente).'),
        'nao_sustenta': list(dict.fromkeys(risco['nao_sustenta'][:3] + precos['nao_sustenta'][:3]
                                           + espaco['nao_sustenta'][:2] + pendentes['nao_sustenta'][-2:])),
    }


# ------------------------------------------------------------------ prospecção (F9 + entrada de clientes novos)

def novos_por_ano(pedidos, corte, nivel='grupo', anos=3):
    """Entidades cuja PRIMEIRA data de conversão cai em cada ano (e que compraram), com a receita
    até o mesmo dia do corte, por canal e segmento do primeiro pedido."""
    conversao, primeiro = {}, {}
    for pedido in sorted(pedidos, key=lambda p: (p.data, p.id)):
        if pedido.cliente_id is None:
            continue
        chave = chave_entidade(pedido, nivel)
        primeiro.setdefault(chave, pedido)
        if pedido.data_conversao is not None:
            conversao[chave] = min(conversao.get(chave, pedido.data_conversao), pedido.data_conversao)
    resultado = {}
    for ano in range(corte.year - anos + 1, corte.year + 1):
        limite = corte_no_ano(corte, ano)
        inicio = limite.replace(month=1, day=1)
        receita = defaultdict(int)
        for pedido in no_intervalo(pedidos, inicio, limite):
            if pedido.cliente_id is not None:
                receita[chave_entidade(pedido, nivel)] += pedido.total_centavos
        novos = [e for e, d in conversao.items() if d.year == ano and receita.get(e, 0) > 0]
        por_canal, por_segmento = defaultdict(lambda: {'qtd': 0, 'centavos': 0}), defaultdict(lambda: {'qtd': 0, 'centavos': 0})
        for e in novos:
            ref = primeiro[e]
            for balde in (por_canal[ref.canal or 'sem canal'], por_segmento[(status_segmento(ref), ref.segmento)]):
                balde['qtd'] += 1
                balde['centavos'] += receita[e]
        total = sum(receita.values())
        soma = sum(receita[e] for e in novos)
        resultado[str(ano)] = {
            'ate': _data(limite), 'qtd': len(novos), 'centavos': soma,
            'media_centavos': round(soma / len(novos)) if novos else None,
            'percentual_do_faturamento': soma / total if total else None,
            'por_canal': dict(por_canal),
            'por_segmento': sorted(({'segmento': s, 'status': st, **v} for (st, s), v in por_segmento.items()),
                                   key=lambda x: (-x['centavos'], x['segmento'] or '')),
        }
    janela = janela_12_meses(corte)
    sem_conversao = len({chave_entidade(p, nivel) for p in no_intervalo(pedidos, *janela)
                         if p.cliente_id is not None and chave_entidade(p, nivel) not in conversao})
    return resultado, sem_conversao


def prospeccao(pedidos, corte, info, nivel='grupo'):
    novos, sem_conversao = novos_por_ano(pedidos, corte, nivel)
    atual = novos[str(corte.year)]
    canal = canal_e_segmento(pedidos, corte, nivel, cobertura_inicio=info.get('cobertura_inicio'))
    total = canal['atual']['total_centavos']

    def lista(origem, variacao, validos=None):
        itens = []
        for chave, dados in origem.items():
            itens.append({'chave': chave, 'centavos': dados['centavos'], 'pares': dados['pares'], 'entidades': dados['entidades'],
                          'percentual': dados['centavos'] / total if total else None,
                          'variacao': variacao.get(chave, {}).get('variacao')})
        return sorted(itens, key=lambda i: -i['centavos'])

    por_canal = [{**i, 'chave': i['chave'] or 'sem canal'} for i in lista(canal['atual']['por_canal'], canal['variacao_canal'])]
    por_segmento = [{**i, 'status': i['chave'][0], 'segmento': i['chave'][1], 'chave': None}
                    for i in lista(canal['atual']['por_segmento'], canal['variacao_segmento'])]
    topo = atual['por_segmento'][0] if atual['por_segmento'] else None
    if atual['qtd']:
        conclusao = (f'Em {corte.year} entraram {atual["qtd"]} clientes novos com compra, média de {brl(atual["media_centavos"])} '
                     f'e {pct_simples(atual["percentual_do_faturamento"] * 100)} do faturamento até o corte'
                     + (f'; {topo["segmento"] or "sem segmento"} lidera com {topo["qtd"]}.' if topo else '.'))
    else:
        conclusao = f'Sem clientes novos com compra em {corte.year} (por Dt. Conversão) até o corte.'
    return {
        'corte': _data(corte), 'novos': novos, 'sem_data_conversao': sem_conversao,
        'confiavel': canal['confiavel'], 'aviso': canal['aviso'],
        'janela_atual': _janela(canal['janela_atual']), 'total_centavos': total,
        'por_canal': por_canal, 'por_segmento': por_segmento[:12],
        'cobertura_segmento_validado': canal['cobertura_segmento_validado'],
        'conclusao': conclusao,
        'nao_sustenta': [
            'O sistema não tem dados de mercado nem lista de prospects: esta tela mostra de onde vieram os clientes que '
            'JÁ entraram e onde o faturamento está, não onde estão os próximos.',
            'Cliente novo é quem tem Dt. Conversão no ano e comprou; quem não tem data de conversão não entra '
            f'({sem_conversao} cliente(s) com compra nos últimos 12 meses sem essa data).',
            'Canal e segmento do cliente novo são os do primeiro pedido; só segmento validado é fato.',
        ] + canal['nao_sustenta'][:2],
    }


# ------------------------------------------------------------------ pacote

def montar(pedidos, info, retencao, propostas, unidades, corte, hoje, nivel='grupo'):
    """Tudo que as telas pré-calculadas mostram. Cada seção falha sozinha, sem derrubar as outras."""
    pacote = {}
    for nome, funcao in (('diagnostico', lambda: diagnostico(pedidos, corte, info, nivel)),
                         ('oportunidades', lambda: oportunidades(pedidos, retencao, propostas, unidades, corte, hoje, info, nivel)),
                         ('prospeccao', lambda: prospeccao(pedidos, corte, info, nivel))):
        try:
            pacote[nome] = funcao()
        except Exception as erro:  # uma seção quebrada não pode esconder as outras
            pacote[nome] = _erro(nome, f'{type(erro).__name__}: {erro}')
    return pacote


def entidades_do_pacote(pacote):
    """Chaves textuais de entidade citadas no pacote (para buscar os nomes)."""
    achadas = set()

    def varrer(valor):
        if isinstance(valor, dict):
            for k, v in valor.items():
                if k in ('entidade', 'maior_entidade') and isinstance(v, str):
                    achadas.add(v)
                else:
                    varrer(v)
        elif isinstance(valor, list):
            for v in valor:
                varrer(v)
    varrer(pacote)
    return achadas
