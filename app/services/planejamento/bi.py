"""Números do painel (BI): funções puras sobre os tipos de `base`, prontas para guardar em JSON.

Tudo é calculado a cada importação e guardado no cache do planejamento, para a tela abrir rápido.
Entidades viram texto ('G:12' grupo, 'C:7' cliente); os nomes são resolvidos fora (`nomes_das`).

Comparações são ano contra ano: o ano do último pedido importado (real + previsão dos meses que não
fecharam, ver `projecao`) contra o ano anterior inteiro."""
from collections import defaultdict
from dataclasses import replace
from datetime import date

from app.services.planejamento.base import chave_entidade, corte_no_ano, janela_ano, no_intervalo, ultimo_dia
from app.services.planejamento.metas import chave_texto
from app.services.planejamento.projecao import meses_fechados, periodo, projetar

CANAIS = ('B2B', 'B2O', 'B2D', 'B2C')
LINHAS_PRODUTO = (('IDSAFETY', 'ID SAFETY (com grau)'), ('ONE', 'ONE SAFETY (sem grau)'))
TERMOMETROS_PAROU = ('preto', 'vermelho')
QUEDA_MINIMA = 0.30            # projeção do ano 30% ou mais abaixo do ano anterior
BASE_MINIMA_QUEDA = 100_000    # R$ 1.000 no ano anterior (abaixo disso, oscilação não é sinal; também é o mínimo para usar a taxa própria) (abaixo disso, oscilação não é sinal)
LIMITE_RISCO = 300
FAIXAS_PROPOSTA = ((30, 'até 30 dias'), (60, '31 a 60 dias'), (90, '61 a 90 dias'), (None, 'mais de 90 dias'))


def _var(atual, anterior):
    return (atual - anterior) / anterior if anterior else None


def _mes_indice(d):
    return d.year * 12 + d.month - 1


def _serie_mensal(pedidos, ano, valor):
    serie = [0] * 12
    for p in pedidos:
        if p.data.year == ano:
            serie[p.data.month - 1] += valor(p)
    return serie


def _kpis(pedidos, corte):
    ano = corte.year
    atual, anterior = no_intervalo(pedidos, *janela_ano(corte)), no_intervalo(pedidos, *janela_ano(corte, anterior=True))
    _, f = projetar(((p.data, 0, p.total_centavos) for p in pedidos), corte)
    _, q = projetar(((p.data, 0, 1) for p in pedidos), corte)
    # Em segundo plano: o mesmo faturamento sem imposto (IPI até 2026, CBS/IBS depois), que mostra se a venda
    # cresceu de verdade quando o imposto muda de um ano para o outro.
    _, fs = projetar(((p.data, 0, p.sem_imposto_centavos) for p in pedidos), corte)
    fat, fat_ant, ped, ped_ant = f['projetado'], f['anterior'], q['projetado'], q['anterior']
    # Clientes não têm previsão: compara quem comprou até o corte com o mesmo período do ano anterior.
    cli = {p.cliente_id for p in atual if p.cliente_id is not None}
    cli_ant = {p.cliente_id for p in anterior if p.cliente_id is not None}
    # O mês do corte só entra no minigráfico se estiver completo (senão parece uma queda que não houve).
    meses = meses_fechados(corte)
    fat_m = _serie_mensal(atual, ano, lambda p: p.total_centavos)[:meses]
    ped_m = _serie_mensal(atual, ano, lambda p: 1)[:meses]
    cli_m = [len({p.cliente_id for p in atual if p.data.month == m + 1 and p.cliente_id is not None})
             for m in range(meses)]
    ticket = round(fat / ped) if ped else None
    ticket_ant = round(fat_ant / ped_ant) if ped_ant else None
    return {
        'faturamento': {'valor': fat, 'anterior': fat_ant, 'variacao': _var(fat, fat_ant), 'serie': fat_m,
                        'real': f['real'], 'previsao': f['previsao'], 'taxa': f['taxa'],
                        'sem_imposto': {'valor': fs['projetado'], 'anterior': fs['anterior'],
                                        'variacao': _var(fs['projetado'], fs['anterior']),
                                        'imposto': fat - fs['projetado'], 'imposto_anterior': fat_ant - fs['anterior']}},
        'pedidos': {'valor': ped, 'anterior': ped_ant, 'variacao': _var(ped, ped_ant), 'serie': ped_m,
                    'real': q['real'], 'previsao': q['previsao'], 'taxa': q['taxa']},
        'ticket': {'valor': ticket, 'anterior': ticket_ant,
                   'variacao': _var(ticket, ticket_ant) if ticket and ticket_ant else None,
                   'serie': [round(f / q) if q else 0 for f, q in zip(fat_m, ped_m)]},
        'clientes': {'valor': len(cli), 'anterior': len(cli_ant), 'variacao': _var(len(cli), len(cli_ant)),
                     'serie': cli_m},
    }


def _mensal(pedidos, corte):
    ano = corte.year
    pedidos = [p for p in pedidos if p.data <= corte]
    atual = _serie_mensal(pedidos, ano, lambda p: p.total_centavos)
    anterior = _serie_mensal(pedidos, ano - 1, lambda p: p.total_centavos)
    ped_atual = _serie_mensal(pedidos, ano, lambda p: 1)
    ped_anterior = _serie_mensal(pedidos, ano - 1, lambda p: 1)
    for m in range(corte.month, 12):
        atual[m] = ped_atual[m] = None
    _, geral = projetar(((p.data, 0, p.total_centavos) for p in pedidos), corte)
    fechados = geral['meses_fechados']
    previsao = [None] * 12
    for m in range(fechados, 12):
        previsao[m] = max(round(anterior[m] * (1 + geral['taxa'])), atual[m] or 0)
    return {'ano': ano, 'atual': atual, 'anterior': anterior, 'pedidos_atual': ped_atual,
            'pedidos_anterior': ped_anterior, 'previsao': previsao, 'taxa': geral['taxa'],
            'mes_parcial': corte.month if corte < ultimo_dia(ano, corte.month) else None}


def _linhas_produto(pedidos, corte):
    linhas, _ = projetar(((p.data, item.modelo.split('|', 1)[0], item.centavos) for p in pedidos for item in p.itens),
                         corte, BASE_MINIMA_QUEDA)
    totais = {k: l['projetado'] for k, l in linhas.items()}
    total = sum(totais.values())
    return [{'nome': nome, 'centavos': totais.get(chave, 0), 'percentual': totais.get(chave, 0) / total if total else None}
            for chave, nome in LINHAS_PRODUTO]


def _canais(pedidos, corte):
    linhas, _ = projetar(((p.data, p.canal if p.canal in CANAIS else 'Sem canal', p.total_centavos) for p in pedidos),
                         corte, BASE_MINIMA_QUEDA)
    totais = {k: l['projetado'] for k, l in linhas.items() if l['projetado'] > 0}
    total = sum(totais.values())
    return sorted(({'nome': c, 'centavos': v, 'percentual': v / total if total else None} for c, v in totais.items()),
                  key=lambda l: -l['centavos'])


def _projecao_clientes(pedidos, corte, parados=frozenset()):
    """Projeção por CNPJ (taxa própria ou a geral) e o grupo de cada CNPJ. Os grupos somam as projeções dos
    seus CNPJs, para o painel, a lista de grupos e a de clientes baterem entre si."""
    linhas, geral = projetar(((p.data, p.cliente_id, p.total_centavos) for p in pedidos if p.cliente_id is not None),
                             corte, BASE_MINIMA_QUEDA, parados)
    grupo_de = {}
    for p in sorted(pedidos, key=lambda p: p.data):
        if p.cliente_id is not None:
            grupo_de[p.cliente_id] = chave_entidade(p, 'grupo')
    return linhas, grupo_de, geral


def _por_grupo(linhas, grupo_de, campo):
    totais = defaultdict(int)
    for cliente_id, l in linhas.items():
        totais[grupo_de[cliente_id]] += l[campo]
    return totais


def _top_e_concentracao(pedidos, corte, parados):
    """Os maiores grupos do ano e a concentração em duas perguntas simples: quanto do faturamento vem dos
    3 maiores e quanto vem do maior sozinho."""
    linhas, grupo_de, _ = _projecao_clientes(pedidos, corte, parados)
    atual, anterior = _por_grupo(linhas, grupo_de, 'projetado'), _por_grupo(linhas, grupo_de, 'anterior')
    ordenado = sorted(((k, v) for k, v in atual.items() if v > 0), key=lambda kv: (-kv[1], repr(kv[0])))
    total = sum(v for _, v in ordenado)
    top = [{'entidade': chave_texto(k), 'centavos': v, 'percentual': v / total if total else None,
            'variacao': _var(v, anterior.get(k, 0))} for k, v in ordenado[:8]]
    top3 = sum(v for _, v in ordenado[:3])
    conc = {'total': total, 'entidades': len(ordenado),
            'top1': ordenado[0][1] / total if total else None,
            'top3': top3 / total if total else None,
            'top3_entidades': [chave_texto(k) for k, _ in ordenado[:3]]}
    return top, conc


def _novos(pedidos, corte, info, novos_desde):
    """Fatia do faturamento do ano que veio de clientes (CNPJ) que compraram pela primeira vez no ano.
    Usa a data de conversão da retenção quando existe; senão, o primeiro pedido importado. Só é
    confiável se os pedidos importados cobrem o ano anterior inteiro."""
    ano = corte.year
    cobertura = info.get('cobertura_inicio')
    if cobertura is None or cobertura > date(ano - 1, 1, 1):
        return None
    do_ano = no_intervalo(pedidos, date(ano, 1, 1), corte)
    total = sum(p.total_centavos for p in do_ano)
    novos = {c for c, primeira in novos_desde.items() if primeira.year == ano}
    soma = sum(p.total_centavos for p in do_ano if p.cliente_id in novos)
    return {'percentual': soma / total if total else None, 'centavos': soma,
            'qtd': len({p.cliente_id for p in do_ano if p.cliente_id in novos})}


def _primeira_compra(pedidos):
    primeira = {}
    for p in pedidos:
        if p.cliente_id is None:
            continue
        data = p.data_conversao or p.data
        if p.cliente_id not in primeira or data < primeira[p.cliente_id]:
            primeira[p.cliente_id] = data
    return primeira


def secao(pedidos, corte, info, novos_desde, com_canais, parados=frozenset()):
    top, conc = _top_e_concentracao(pedidos, corte, parados)
    return {
        'qtd_pedidos_total': len(pedidos),
        'kpis': _kpis(pedidos, corte),
        'mensal': _mensal(pedidos, corte),
        'linhas_produto': _linhas_produto(pedidos, corte),
        'canais': _canais(pedidos, corte) if com_canais else None,
        'top': top,
        'concentracao': conc,
        'novos': _novos(pedidos, corte, info, novos_desde),
    }


def _propostas(propostas, hoje):
    faixas = [{'rotulo': r, 'qtd': 0, 'centavos': 0} for _, r in FAIXAS_PROPOSTA]
    for p in propostas:
        dias = (hoje - p.criada_em.date()).days if p.criada_em else None
        indice = len(FAIXAS_PROPOSTA) - 1
        if dias is not None:
            indice = next(i for i, (limite, _) in enumerate(FAIXAS_PROPOSTA) if limite is None or dias <= limite)
        faixas[indice]['qtd'] += 1
        faixas[indice]['centavos'] += p.centavos
    return {'qtd': len(propostas), 'centavos': sum(p.centavos for p in propostas), 'faixas': faixas}


def _clientes_e_risco(pedidos, retencao, corte):
    """Linhas por CNPJ e por grupo (ano projetado x ano anterior inteiro) e a lista de clientes em risco (CNPJ)."""
    parados = {c for c, r in retencao.items() if r.termometro == 'preto'}
    projecao, _, _ = _projecao_clientes(pedidos, corte, parados)
    ano = corte.year
    fim_idx = _mes_indice(corte)
    por_cnpj = {}
    grupo_do = {}
    for p in pedidos:
        if p.cliente_id is None or p.data > corte:
            continue
        pr = projecao.get(p.cliente_id) or {'projetado': 0, 'anterior': 0, 'real': 0, 'previsao': 0, 'taxa': None,
                                            'taxa_propria': False}
        linha = por_cnpj.setdefault(p.cliente_id, {'atual': pr['projetado'], 'anterior': pr['anterior'],
                                                   'real': pr['real'], 'previsao': pr['previsao'],
                                                   'taxa': pr['taxa'], 'taxa_propria': pr['taxa_propria'],
                                                   'pedidos': 0, 'ultimo': p.data, 'canal': p.canal,
                                                   'serie': [0] * 24, 'serie_pedidos': [0] * 24})
        if p.grupo_id is not None:
            grupo_do[p.cliente_id] = p.grupo_id
        if p.data > linha['ultimo']:
            linha['ultimo'] = p.data
        if p.data.year == ano:
            linha['pedidos'] += 1
        idx = 23 - (fim_idx - _mes_indice(p.data))
        if 0 <= idx < 24:
            linha['serie'][idx] += p.total_centavos
            linha['serie_pedidos'][idx] += 1

    cnpjs, risco = [], []
    grupos = defaultdict(lambda: {'atual': 0, 'anterior': 0, 'real': 0, 'previsao': 0, 'pedidos': 0, 'ultimo': None,
                                  'clientes': 0})
    for cliente_id, l in por_cnpj.items():
        ret = retencao.get(cliente_id)
        termometro = ret.termometro if ret else None
        grupo = grupo_do.get(cliente_id)
        chave = f'C:{cliente_id}'
        base = {'entidade': chave, 'grupo': f'G:{grupo}' if grupo is not None else None, 'canal': l['canal'],
                'atual': l['atual'], 'anterior': l['anterior'], 'variacao': _var(l['atual'], l['anterior']),
                'real': l['real'], 'previsao': l['previsao'], 'taxa': l['taxa'], 'taxa_propria': l['taxa_propria'],
                'pedidos': l['pedidos'], 'ultimo': l['ultimo'].isoformat(), 'dias': (corte - l['ultimo']).days,
                'termometro': termometro}
        if l['atual'] or l['anterior']:
            cnpjs.append(base)
            g = grupos[f'G:{grupo}' if grupo is not None else chave]
            g['atual'] += l['atual']
            g['anterior'] += l['anterior']
            g['real'] += l['real']
            g['previsao'] += l['previsao']
            g['pedidos'] += l['pedidos']
            g['clientes'] += 1
            g['ultimo'] = max(g['ultimo'] or l['ultimo'], l['ultimo'])

        parou = termometro in TERMOMETROS_PAROU
        sumiu = l['anterior'] > 0 and l['atual'] == 0
        caiu = l['anterior'] >= BASE_MINIMA_QUEDA and l['atual'] <= (1 - QUEDA_MINIMA) * l['anterior']
        if (parou and (l['atual'] or l['anterior'])) or caiu or sumiu:
            em_jogo = max(l['anterior'] - l['atual'], 0) or l['atual']
            if termometro == 'preto' or sumiu:
                motivo = 'parou'
            elif parou:
                motivo = 'atrasado'
            else:
                motivo = 'queda'
            risco.append({**base, 'motivo': motivo, 'em_jogo': em_jogo, 'serie': l['serie'],
                          'serie_pedidos': l['serie_pedidos']})

    lista_grupos = [{'entidade': k, 'atual': g['atual'], 'anterior': g['anterior'],
                     'variacao': _var(g['atual'], g['anterior']), 'real': g['real'], 'previsao': g['previsao'],
                     'pedidos': g['pedidos'], 'clientes': g['clientes'],
                     'ultimo': g['ultimo'].isoformat(), 'dias': (corte - g['ultimo']).days}
                    for k, g in grupos.items()]
    total = sum(l['atual'] for l in cnpjs)
    for lista in (cnpjs, lista_grupos):
        for l in lista:
            l['percentual'] = l['atual'] / total if total else None
        lista.sort(key=lambda l: (-l['atual'], -l['anterior'], l['entidade']))
    risco.sort(key=lambda l: (-l['em_jogo'], l['entidade']))
    resumo = {m: {'qtd': sum(1 for l in risco if l['motivo'] == m), 'centavos': sum(l['em_jogo'] for l in risco if l['motivo'] == m)}
              for m in ('parou', 'atrasado', 'queda')}
    return {'cnpj': cnpjs, 'grupo': lista_grupos}, {'linhas': risco[:LIMITE_RISCO], 'total': len(risco),
                                                     'em_jogo': sum(l['em_jogo'] for l in risco), 'resumo': resumo}


def _secoes(pedidos, corte, info, novos_desde, parados):
    """Uma seção por canal ('todos' e cada canal com pedidos)."""
    por_canal = {'todos': secao(pedidos, corte, info, novos_desde, com_canais=True, parados=parados)}
    for canal in CANAIS:
        do_canal = [p for p in pedidos if p.canal == canal]
        if do_canal:
            por_canal[canal] = secao(do_canal, corte, info, novos_desde, com_canais=False, parados=parados)
    return por_canal


def _mover_ano(pedido, ano):
    """O pedido com a data levada para outro ano (29/02 vira 28/02 quando o ano não é bissexto)."""
    return replace(pedido, data=corte_no_ano(pedido.data, ano))


def historico(pedidos, corte, info, novos_desde, parados):
    """Painel de qualquer ano contra qualquer ano anterior: {'2026-2024': {canal: seção}}. O par padrão (ano do
    último pedido contra o anterior) não entra aqui: é o `por_canal` do pacote.

    Ano passado usa o ano inteiro (corte 31/12, sem previsão). O ano do último pedido usa o corte de sempre,
    com previsão. Para comparar com um ano que não é o imediatamente anterior, os pedidos do ano de
    comparação são levados para o lugar do "ano anterior" das contas (as datas de dia e mês não mudam);
    a fatia de clientes novos sai nesse caso, porque depende do ano imediatamente anterior."""
    anos = sorted({p.data.year for p in pedidos if p.data <= corte})
    resultado = {}
    for ano in anos:
        corte_ano = corte if ano == corte.year else date(ano, 12, 31)
        do_ano = [p for p in pedidos if p.data.year == ano and p.data <= corte_ano]
        for comp in (a for a in anos if a < ano):
            if ano == corte.year and comp == ano - 1:
                continue  # é o painel padrão (por_canal), já calculado
            if comp == ano - 1:
                base = do_ano + [p for p in pedidos if p.data.year == comp]
            else:
                base = do_ano + [_mover_ano(p, ano - 1) for p in pedidos if p.data.year == comp]
            secoes = _secoes(base, corte_ano, info, novos_desde, parados if ano == corte.year else frozenset())
            if comp != ano - 1:
                for s in secoes.values():
                    s['novos'] = None
            for s in secoes.values():
                s['mensal']['ano_comparacao'] = comp
            resultado[f'{ano}-{comp}'] = secoes
    return {'anos': anos, 'secoes': resultado}


def montar_bi(pedidos, retencao, propostas, corte, hoje, info):
    """Pacote do painel: uma seção por canal ('todos' e cada canal com pedidos), propostas, clientes e risco."""
    novos_desde = _primeira_compra(pedidos)
    parados = frozenset(c for c, r in retencao.items() if r.termometro == 'preto')
    por_canal = _secoes(pedidos, corte, info, novos_desde, parados)
    clientes, risco = _clientes_e_risco(pedidos, retencao, corte)
    return {'corte': corte.isoformat(), 'ano': corte.year, 'por_canal': por_canal,
            'periodo': {**periodo(corte), 'taxa_geral': por_canal['todos']['kpis']['faturamento']['taxa']},
            'propostas': _propostas(propostas, hoje), 'clientes': clientes, 'risco': risco,
            'historico': historico(pedidos, corte, info, novos_desde, parados),
            'regras_risco': {'queda_minima': QUEDA_MINIMA, 'base_minima': BASE_MINIMA_QUEDA}}
