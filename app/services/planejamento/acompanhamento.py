"""Acompanhamento do ano do plano: meta APROVADA x realizado, mês a mês, em R$ e em pedidos.

Regras (protótipo aprovado + formato de impostos de 2027):
- A meta é calculada sem imposto; na tela vai com imposto (meta x (1 + fator da meta aprovada)) e o
  realizado com imposto é o total do pedido. O atingimento sem imposto aparece em segundo plano.
- Acumulado e desvios só com meses FECHADOS. O mês em andamento mostra o real até o corte, sem projeção.
- Meta de pedidos por cliente no mês = pedidos da meta do cliente x (meta do mês / meta do ano do cliente).
"""
from collections import defaultdict
from fractions import Fraction

from app.services.planejamento.base import chave_entidade, ultimo_dia
from app.services.planejamento.metas import chave_texto, com_imposto

FAIXA_AMARELA = -0.15   # até 15% abaixo da meta: atenção; mais que isso: crítico
CRESCEU = 0.15          # não prioritário 15% acima da meta, sem ação: "cresceu sem ação"


def _estado(ano, mes, corte):
    if ultimo_dia(ano, mes) <= corte:
        return 'fechado'
    return 'parcial' if corte.year == ano and corte.month == mes else 'futuro'


def _razao(real, meta):
    return (real / meta - 1) if meta else None


def montar(dados, pedidos, corte, acoes_por_entidade=None, hoje=None):
    """`dados` = JSON da MetaAprovada; `pedidos` = Pedido (com imposto). Devolve tudo que a tela usa."""
    acoes_por_entidade = acoes_por_entidade or {}
    ano = dados['ano']
    sem = dados.get('unidade') == 'sem_imposto'
    fator = dados.get('fator_imposto') or 0 if sem else 0

    def exibir(centavos):   # meta (na unidade da meta) -> com imposto, para mostrar
        return com_imposto(centavos, fator) if sem else centavos

    linhas = {l['entidade']: l for l in dados['linhas']}
    estados = {m: _estado(ano, m, corte) for m in range(1, 13)}
    fechados = [m for m in range(1, 13) if estados[m] == 'fechado']
    parcial = next((m for m in range(1, 13) if estados[m] == 'parcial'), None)

    # realizado por entidade e mês: com imposto, na unidade da meta, e pedidos
    com = defaultdict(lambda: defaultdict(int))
    unid = defaultdict(lambda: defaultdict(int))
    qtd = defaultdict(lambda: defaultdict(int))
    primeiro = {}
    for p in pedidos:
        if p.data.year != ano or p.data > corte:
            continue
        e = chave_texto(chave_entidade(p))
        com[e][p.data.month] += p.total_centavos
        unid[e][p.data.month] += p.sem_imposto_centavos if sem else p.total_centavos
        qtd[e][p.data.month] += 1
        primeiro[e] = min(primeiro.get(e, p.data), p.data)

    # meta mensal total (R$ na unidade da meta e pedidos)
    meta_mes = defaultdict(int)
    for l in linhas.values():
        for m, v in l['mensal'].items():
            meta_mes[int(m)] += v
    for m, v in dados.get('novos_mensal', {}).items():
        meta_mes[int(m)] += v
    meta_ped_mes = {int(m): v for m, v in dados.get('pedidos_mensal', {}).items()}

    def soma(tabela, meses):
        return sum(tabela[e][m] for e in tabela for m in meses)

    meses = []
    for m in range(1, 13):
        real_com = sum(com[e][m] for e in com) if estados[m] != 'futuro' else None
        meses.append({'mes': m, 'estado': estados[m], 'meta': exibir(meta_mes.get(m, 0)),
                      'meta_pedidos': meta_ped_mes.get(m), 'real': real_com,
                      'real_pedidos': sum(qtd[e][m] for e in qtd) if estados[m] != 'futuro' else None})

    meta_f = sum(meta_mes.get(m, 0) for m in fechados)
    real_f_unid = soma(unid, fechados)
    real_f_com = soma(com, fechados)
    ped_meta_f = sum(meta_ped_mes.get(m, 0) for m in fechados) if meta_ped_mes else None
    ped_real_f = soma(qtd, fechados)
    preco_real = Fraction(real_f_com, ped_real_f) if ped_real_f else None
    preco_meta = Fraction(exibir(meta_f), ped_meta_f) if ped_meta_f else None
    cards = {
        'meses_fechados': len(fechados),
        'acumulado': {'real': real_f_com, 'meta': exibir(meta_f), 'desvio': _razao(real_f_com, exibir(meta_f)),
                      'desvio_sem_imposto': _razao(real_f_unid, meta_f) if sem else None},
        'pedidos': {'real': ped_real_f, 'meta': ped_meta_f, 'desvio': _razao(ped_real_f, ped_meta_f)},
        'preco': {'real': round(preco_real) if preco_real else None, 'meta': round(preco_meta) if preco_meta else None,
                  'desvio': _razao(preco_real, preco_meta) if preco_real and preco_meta else None},
        'parcial': None,
    }
    if parcial:
        real_p = sum(com[e][parcial] for e in com)
        meta_p = exibir(meta_mes.get(parcial, 0))
        cards['parcial'] = {'mes': parcial, 'dia': corte.day, 'real': real_p, 'meta': meta_p,
                            'fracao': real_p / meta_p if meta_p else None}

    # prioritários
    prioritarios = []
    for e, l in linhas.items():
        if not l.get('prioritario'):
            continue
        mensal = {int(m): v for m, v in l['mensal'].items()}
        meta_ano = sum(mensal.values())
        meta_fe = sum(mensal.get(m, 0) for m in fechados)
        ped_meta = (Fraction(l['pedidos_meta'] or 0) * Fraction(meta_fe, meta_ano)) if meta_ano and l.get('pedidos_meta') else None
        real_unid = sum(unid[e][m] for m in fechados)
        acoes = acoes_por_entidade.get(e, [])
        prioritarios.append({
            'entidade': e, 'meta': exibir(meta_fe), 'real': sum(com[e][m] for m in fechados),
            'desvio': _razao(real_unid, meta_fe), 'diferenca': exibir(real_unid) - exibir(meta_fe) if sem else real_unid - meta_fe,
            'pedidos': sum(qtd[e][m] for m in fechados), 'pedidos_meta': round(ped_meta) if ped_meta is not None else None,
            'acoes': acoes})
    prioritarios.sort(key=lambda r: (r['diferenca'], r['entidade']))

    # fora do plano
    fora = []
    for e in sorted(set(com) - set(linhas)):
        if e.startswith('S:'):
            continue
        fora.append({'entidade': e, 'tipo': 'novo', 'real': sum(com[e].values()), 'primeiro': primeiro[e]})
    for e, l in linhas.items():
        real_total = sum(com[e].values())
        if l.get('classe_plano') == 'perdido' and real_total and not acoes_por_entidade.get(e):
            fora.append({'entidade': e, 'tipo': 'voltou', 'real': real_total, 'primeiro': primeiro.get(e)})
        elif not l.get('prioritario') and fechados and not acoes_por_entidade.get(e):
            mensal = {int(m): v for m, v in l['mensal'].items()}
            meta_fe = sum(mensal.get(m, 0) for m in fechados)
            real_unid = sum(unid[e][m] for m in fechados)
            if meta_fe and real_unid > meta_fe * (1 + CRESCEU):
                fora.append({'entidade': e, 'tipo': 'cresceu', 'real': sum(com[e][m] for m in fechados),
                             'acima': exibir(real_unid - meta_fe) if sem else real_unid - meta_fe})
    fora.sort(key=lambda r: -r['real'])

    return {'ano': ano, 'corte': corte, 'cenario': dados['cenario'], 'versao': dados.get('versao'), 'sem_imposto': sem,
            'fator': fator, 'meta_ano': dados.get('meta_com_imposto_centavos') or exibir(sum(meta_mes.values())), 'meta_pedidos_ano': dados.get('pedidos_meta'),
            'meses': meses, 'cards': cards, 'prioritarios': prioritarios, 'fora': fora, 'parcial': parcial,
            'ultimo_fechado': fechados[-1] if fechados else None}


def cor_desvio(desvio):
    if desvio is None:
        return ''
    if desvio >= 0:
        return 'ok'
    return 'atencao' if desvio >= FAIXA_AMARELA else 'critico'
