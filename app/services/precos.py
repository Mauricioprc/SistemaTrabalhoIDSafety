"""Preços praticados x tabela de preços da ID (Indústrias), por grupo econômico (ou cliente sem grupo).

Tudo sem IPI, como a tabela. O preço de um par é o valor do item ÷ pares. Cada cliente costuma ter
poucos preços fixos; cada preço corresponde a uma lente (+ tratamento) da tabela. Quando a pessoa ainda
não confirmou qual é, o sistema sugere a combinação mais barata da tabela que fica acima do preço
praticado (o desconto sugerido é, portanto, o MÍNIMO possível). O valor de tabela usa o preço da linha
de cada par (Prime ou Select), porque o mesmo preço praticado aparece nas duas linhas.
"""
import re
from collections import defaultdict
from datetime import date

from app.extensions import db
from app.models import Cliente, LenteConfirmada, PedidoVenda, PedidoVendaItem, PrecoTabela

LINHAS = ('PRIME', 'SELECT')
SEM_REAJUSTE_DIAS = 365
DESCONTO_ALTO = 0.30
AMBIGUO = 0.10   # outra combinação até 10% acima da sugerida também serve

# Tabela Indústrias 2026, sem IPI (a mesma da migração). Usada quando o banco ainda não tem a tabela.
LENTES_PADRAO = [('All Lux HD', 16800, 21000), ('All Lux Pro HD', 26900, 33600), ('Varilux monofocal', 51200, 64000),
                 ('Varilux Liberty', 146700, 183400), ('Varilux Comfort', 204900, 256200),
                 ('All Lux HD (diop. acima de 10)', 64800, 69000), ('All Lux Pro HD (diop. acima de 10)', 74900, 81600)]
TRATAMENTOS_PADRAO = [('ID FOG', 6000), ('Coloração', 6000), ('Antirreflexo', 14900), ('Filtro luz azul', 14900),
                      ('Fotossensível', 21800), ('Crizal Easy', 48800), ('Transitions', 139700)]
LENTE_MAIS_BARATA = 'All Lux HD'


def linha_do_item(texto):
    """PRIME (ID 102-106, Clip Universal), SELECT (ID 101 R, ID 1147 BR) ou None (ONE e outros)."""
    s = (texto or '').upper()
    if 'ONE' in s:
        return None
    if re.search(r'ID\s*101\s*R|ID\s*1147', s):
        return 'SELECT'
    if re.search(r'ID\s*10[2-6]|CLIP UNIVERSAL', s):
        return 'PRIME'
    return None


def tabela_atual():
    """{'lentes': [(nome, {'PRIME': c, 'SELECT': c})], 'tratamentos': [(nome, c)]}, do banco ou o padrão."""
    linhas = PrecoTabela.query.order_by(PrecoTabela.ordem, PrecoTabela.id).all()
    if not linhas:
        return {'lentes': [(n, {'SELECT': s, 'PRIME': p}) for n, s, p in LENTES_PADRAO],
                'tratamentos': list(TRATAMENTOS_PADRAO)}
    lentes, ordem = {}, []
    for l in linhas:
        if l.tipo == 'lente':
            if l.nome not in lentes:
                lentes[l.nome] = {}
                ordem.append(l.nome)
            lentes[l.nome][l.linha] = l.centavos
    return {'lentes': [(n, lentes[n]) for n in ordem if all(k in lentes[n] for k in LINHAS)],
            'tratamentos': [(l.nome, l.centavos) for l in linhas if l.tipo == 'tratamento']}


def combinacoes(tabela):
    """Lente sozinha ou lente + 1 tratamento: [{'lente','tratamento','PRIME','SELECT'}]."""
    saida = []
    for lente, precos in tabela['lentes']:
        saida.append({'lente': lente, 'tratamento': None, **precos})
        for trat, extra in tabela['tratamentos']:
            saida.append({'lente': lente, 'tratamento': trat, **{l: precos[l] + extra for l in LINHAS}})
    return saida


def sugerir(preco, linha, combos):
    """(combinação sugerida, [ambíguas]) para um preço praticado na linha dominante."""
    ordenadas = sorted(combos, key=lambda c: (c[linha], c['tratamento'] is not None))
    acima = [c for c in ordenadas if c[linha] >= preco]
    if not acima:
        return ordenadas[-1], []
    melhor = acima[0]
    return melhor, [c for c in acima[1:] if c[linha] <= melhor[linha] * (1 + AMBIGUO)][:3]


def rotulo(combo):
    return combo['lente'] + (f' + {combo["tratamento"]}' if combo['tratamento'] else '')


def carregar_itens():
    """[(data, entidade, linha, pares, centavos sem IPI, mês)] dos pedidos válidos das linhas ID SAFETY."""
    consulta = (db.session.query(PedidoVenda.data_aprovacao, PedidoVenda.cliente_id, Cliente.grupo_id,
                                 PedidoVendaItem.item, PedidoVendaItem.quantidade, PedidoVendaItem.total_sem_ipi_centavos)
                .join(PedidoVenda, PedidoVendaItem.pedido_venda_id == PedidoVenda.id)
                .outerjoin(Cliente, PedidoVenda.cliente_id == Cliente.id)
                .filter(PedidoVenda.lote_ausencia_id.is_(None), PedidoVenda.cliente_id.isnot(None)))
    itens = []
    for data, cliente_id, grupo_id, texto, pares, centavos in consulta:
        linha = linha_do_item(texto)
        if linha is None or not pares or pares <= 0:
            continue
        entidade = f'G:{grupo_id}' if grupo_id is not None else f'C:{cliente_id}'
        itens.append((data, entidade, linha, pares, centavos))
    return itens


def fator_ipi():
    """Com IPI ÷ sem IPI nos itens das linhas ID SAFETY (para mostrar o ganho também com IPI)."""
    sem, com = (db.session.query(db.func.sum(PedidoVendaItem.total_sem_ipi_centavos),
                                 db.func.sum(PedidoVendaItem.total_com_ipi_centavos))
                .join(PedidoVenda, PedidoVendaItem.pedido_venda_id == PedidoVenda.id)
                .filter(PedidoVenda.lote_ausencia_id.is_(None)).one())
    return com / sem if sem and com else 1.0


def _preco_unitario(centavos, pares):
    return (2 * centavos + pares) // (2 * pares)


def analisar(itens=None, confirmadas=None, tabela=None, ano=None):
    """Pacote da tela: {'ano','corte','kpis','linhas' (por entidade, ordenadas pela perda)}."""
    itens = carregar_itens() if itens is None else itens
    if not itens:
        return None
    tabela = tabela or tabela_atual()
    combos = combinacoes(tabela)
    por_nome = {(c['lente'], c['tratamento']): c for c in combos}
    mais_barata = next((p for n, p in tabela['lentes'] if n == LENTE_MAIS_BARATA), tabela['lentes'][0][1])
    if confirmadas is None:
        confirmadas = {(c.entidade, c.preco_centavos): c for c in LenteConfirmada.query.all()}
    corte = max(i[0] for i in itens)
    ano = ano or corte.year

    pontos = defaultdict(lambda: defaultdict(lambda: {'pares': 0, 'centavos': 0, 'PRIME': 0, 'SELECT': 0,
                                                       'meses': defaultdict(int)}))
    desde, ultimo = {}, {}
    for data, entidade, linha, pares, centavos in itens:
        preco = _preco_unitario(centavos, pares)
        chave = (entidade, preco)
        desde[chave] = min(desde.get(chave, data), data)
        ultimo[chave] = max(ultimo.get(chave, data), data)
        if data.year != ano:
            continue
        p = pontos[entidade][preco]
        p['pares'] += pares
        p['centavos'] += centavos
        p[linha] += pares
        p['meses'][data.month] += pares

    linhas, tot = [], defaultdict(int)
    for entidade, precos in pontos.items():
        lista = []
        for preco, p in precos.items():
            dominante = 'PRIME' if p['PRIME'] >= p['SELECT'] else 'SELECT'
            conf = confirmadas.get((entidade, preco))
            combo = por_nome.get((conf.lente, conf.tratamento)) if conf else None
            confirmado, ambiguas = combo is not None, []
            if combo is None:
                combo, ambiguas = sugerir(preco, dominante, combos)
            tabela_valor = sum(p[l] * combo[l] for l in LINHAS)
            abaixo = sum(p[l] for l in LINHAS if preco < mais_barata[l])
            lista.append({
                'preco': preco, 'pares': p['pares'], 'centavos': p['centavos'], 'prime': p['PRIME'], 'select': p['SELECT'],
                'lente': rotulo(combo), 'lente_chave': [combo['lente'], combo['tratamento']], 'confirmada': confirmado,
                'ambiguas': [rotulo(c) for c in ambiguas], 'tabela_unitario': combo[dominante],
                'tabela': tabela_valor, 'perda': max(tabela_valor - p['centavos'], 0),
                'desconto': 1 - p['centavos'] / tabela_valor if tabela_valor else None,
                'abaixo_mais_barata': abaixo, 'desde': desde[(entidade, preco)].isoformat(),
                'ultimo': ultimo[(entidade, preco)].isoformat(), 'meses': dict(p['meses']),
            })
        lista.sort(key=lambda x: (-x['pares'], x['preco']))
        principal = lista[0]
        pares = sum(x['pares'] for x in lista)
        centavos = sum(x['centavos'] for x in lista)
        tabela_total = sum(x['tabela'] for x in lista)
        perda = sum(x['perda'] for x in lista)
        dias_principal = (corte - date.fromisoformat(principal['desde'])).days
        abaixo = sum(x['abaixo_mais_barata'] for x in lista)
        desconto = 1 - centavos / tabela_total if tabela_total else None
        alertas = []
        if abaixo:
            alertas.append('abaixo')
        if dias_principal >= SEM_REAJUSTE_DIAS:
            alertas.append('sem_reajuste')
        if desconto is not None and desconto >= DESCONTO_ALTO:
            alertas.append('desconto_alto')
        linhas.append({'entidade': entidade, 'pares': pares, 'centavos': centavos, 'tabela': tabela_total,
                       'perda': perda, 'desconto': desconto, 'principal': principal, 'outros': lista[1:],
                       'dias_principal': dias_principal, 'abaixo_mais_barata': abaixo, 'alertas': alertas,
                       'confirmadas': sum(1 for x in lista if x['confirmada']), 'precos': lista})
        tot['pares'] += pares
        tot['centavos'] += centavos
        tot['tabela'] += tabela_total
        tot['perda'] += perda
        tot['abaixo'] += abaixo
        tot['sem_reajuste'] += 'sem_reajuste' in alertas
    linhas.sort(key=lambda l: (-l['perda'], -l['centavos'], l['entidade']))
    kpis = {**tot, 'clientes': len(linhas),
            'desconto': 1 - tot['centavos'] / tot['tabela'] if tot['tabela'] else None,
            'pct_abaixo': tot['abaixo'] / tot['pares'] if tot['pares'] else None}
    return {'ano': ano, 'corte': corte.isoformat(), 'kpis': kpis, 'linhas': linhas,
            'regras': {'sem_reajuste_dias': SEM_REAJUSTE_DIAS, 'desconto_alto': DESCONTO_ALTO},
            'combos': [rotulo(c) for c in combos]}
