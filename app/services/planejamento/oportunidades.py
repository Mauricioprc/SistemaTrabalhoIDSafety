"""Oportunidades 2027: onde existe receita a ganhar ou a proteger, por grupo (ou CNPJ sem grupo), ordenado
pelo VALOR EM JOGO em R$ com IPI. Sem nota nem score: só a soma de motivos que não contam a mesma receita
duas vezes.

Fontes (todas já calculadas em outro lugar, aqui só se cruzam):
- `bi['clientes']` (cache do painel): ano do último pedido com previsão x ano anterior inteiro, por CNPJ e
  por grupo, com o termômetro da retenção por CNPJ;
- tela Preços (`precos.analisar`): quanto falta para a tabela, SEM IPI (aqui vira com IPI pelo fator médio);
- propostas pendentes de hoje.

Motivos e regra do valor em jogo:
- parou:    o grupo não comprou no ano e comprou no anterior -> faturamento do ano anterior;
- unidade:  um CNPJ do grupo parou (comprou no ano anterior, nada no ano) e o grupo segue comprando
            -> faturamento do ano anterior daquele CNPJ;
- queda:    o grupo segue comprando, mas QUEDA_MINIMA ou mais abaixo do ano anterior (base mínima)
            -> a queda, descontado o que já entrou como "unidade parou";
- preco:    preço abaixo da tabela -> diferença até a tabela no volume do ano (não vale para quem parou);
- proposta: propostas pendentes há mais de DIAS_PROPOSTA_PARADA dias -> valor pendente."""
from collections import defaultdict

from app.services.curva import classificar

QUEDA_MINIMA = 0.20
BASE_MINIMA = 100_000          # R$ 1.000 no ano anterior
DIAS_PROPOSTA_PARADA = 30
MOTIVOS = {'queda': 'Volume caiu', 'parou': 'Parou de comprar', 'preco': 'Preço abaixo da tabela',
           'proposta': 'Proposta parada', 'unidade': 'Unidade do grupo parou'}


def _chave_proposta(p):
    return f'G:{p.grupo_id}' if p.grupo_id is not None else f'C:{p.cliente_id}'


def montar(bi, precos_linhas, fator_ipi, propostas, hoje):
    """{'ano', 'linhas' [...], 'resumo' {motivo: {qtd, centavos}}, 'regras'}. Cada linha:
    {'entidade', 'atual', 'anterior', 'variacao', 'classe', 'motivos': {motivo: {...}}, 'em_jogo'}.
    Os textos com nome de unidade guardam só a chave ('unidade_chave'); o nome é resolvido na tela."""
    ano = bi['ano']
    grupos = {l['entidade']: l for l in bi['clientes']['grupo']}
    motivos = defaultdict(dict)

    # unidade parou (CNPJ dentro de um grupo que continua comprando)
    unidades = defaultdict(list)
    for c in bi['clientes']['cnpj']:
        g = c.get('grupo')
        if g and c['anterior'] > 0 and c['atual'] == 0 and grupos.get(g, {}).get('atual', 0) > 0:
            unidades[g].append(c)
    for g, lista in unidades.items():
        lista.sort(key=lambda c: -c['anterior'])
        motivos[g]['unidade'] = {'centavos': sum(c['anterior'] for c in lista),
                                 'unidades': [{'chave': c['entidade'], 'anterior': c['anterior'], 'ultimo': c['ultimo']}
                                              for c in lista]}

    for chave, l in grupos.items():
        if l['anterior'] > 0 and l['atual'] == 0:
            motivos[chave]['parou'] = {'centavos': l['anterior'], 'ultimo': l['ultimo']}
        elif l['anterior'] >= BASE_MINIMA and l['atual'] <= (1 - QUEDA_MINIMA) * l['anterior']:
            liquida = l['anterior'] - l['atual'] - motivos[chave].get('unidade', {}).get('centavos', 0)
            if liquida > 0:
                motivos[chave]['queda'] = {'centavos': liquida, 'variacao': l['variacao']}

    for p in precos_linhas:
        chave = p['entidade']
        if p['perda'] > 0 and 'parou' not in motivos.get(chave, {}):
            motivos[chave]['preco'] = {'centavos': round(p['perda'] * fator_ipi), 'preco': p['principal']['preco'],
                                       'tabela': p['principal']['tabela_unitario'], 'desde': p['principal']['desde'],
                                       'pares': p['pares']}

    for p in propostas:
        dias = (hoje - p.criada_em.date()).days if p.criada_em else None
        if dias is not None and dias > DIAS_PROPOSTA_PARADA:
            motivos[_chave_proposta(p)].setdefault('proposta', {'centavos': 0, 'qtd': 0, 'mais_antiga': 0})
            m = motivos[_chave_proposta(p)]['proposta']
            m['centavos'] += p.centavos
            m['qtd'] += 1
            m['mais_antiga'] = max(m['mais_antiga'], dias)

    ordem = sorted(((k, l['atual']) for k, l in grupos.items() if l['atual'] > 0), key=lambda kv: (-kv[1], kv[0]))
    classes = {k: c for k, (c, _, _) in classificar(ordem).items()}

    linhas = []
    for chave, ms in motivos.items():
        if not ms:
            continue
        g = grupos.get(chave, {'atual': 0, 'anterior': 0, 'variacao': None})
        linhas.append({'entidade': chave, 'atual': g['atual'], 'anterior': g['anterior'], 'variacao': g['variacao'],
                       'classe': classes.get(chave), 'motivos': ms, 'em_jogo': sum(m['centavos'] for m in ms.values())})
    linhas.sort(key=lambda l: (-l['em_jogo'], l['entidade']))
    resumo = {m: {'qtd': sum(1 for l in linhas if m in l['motivos']),
                  'centavos': sum(l['motivos'][m]['centavos'] for l in linhas if m in l['motivos'])} for m in MOTIVOS}
    return {'ano': ano, 'linhas': linhas, 'resumo': resumo,
            'regras': {'queda_minima': QUEDA_MINIMA, 'base_minima': BASE_MINIMA, 'dias_proposta': DIAS_PROPOSTA_PARADA,
                       'fator_ipi': fator_ipi}}


def chaves_para_nomes(pacote):
    chaves = {l['entidade'] for l in pacote['linhas']}
    for l in pacote['linhas']:
        for u in l['motivos'].get('unidade', {}).get('unidades', []):
            chaves.add(u['chave'])
    return chaves
