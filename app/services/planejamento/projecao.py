"""Ano contra ano com previsão dos meses que ainda não fecharam.

Regra (decidida pelo Reis em 07/12/2026): o ano do último pedido importado é comparado com o ano
anterior INTEIRO. Os meses do ano atual que ainda não fecharam recebem uma previsão: o mesmo mês do
ano anterior x (1 + crescimento dos meses fechados contra os mesmos meses do ano anterior).

- O crescimento é o de cada cliente/grupo/canal quando ele comprou pelo menos `base_minima` nos meses
  fechados do ano anterior; abaixo disso (pouco histórico, número instável) usa o crescimento geral.
- O crescimento é limitado entre -100% e +100% para um pedido grande isolado não estourar a previsão.
- Cliente que parou de comprar (termômetro preto) não recebe previsão.
- No mês em andamento vale o maior entre o que já foi vendido e a previsão do mês (a previsão nunca
  fica abaixo do real já faturado).
"""
import calendar
from collections import defaultdict
from datetime import date

TAXA_MIN, TAXA_MAX = -1.0, 1.0


def meses_fechados(corte):
    """Quantos meses do ano do corte já fecharam (0 a 12). O mês do corte só conta se o corte é o último dia."""
    ultimo = calendar.monthrange(corte.year, corte.month)[1]
    return corte.month if corte.day == ultimo else corte.month - 1


def _limitar(taxa):
    return max(TAXA_MIN, min(TAXA_MAX, taxa))


def taxa_de(real, anterior):
    return _limitar(real / anterior - 1) if anterior else None


def projetar(registros, corte, base_minima=0, sem_previsao=frozenset()):
    """registros: iteráveis (data, chave, valor). Devolve ({chave: linha}, geral), onde linha tem
    'real' (ano atual até o corte), 'previsao' (o que falta prever), 'projetado' (real + previsão),
    'anterior' (ano anterior inteiro), 'taxa' (crescimento usado) e 'taxa_propria' (se é a da própria chave).
    Chaves em `sem_previsao` (ex.: cliente com termômetro preto, que parou de comprar) ficam só com o real."""
    ano, fechados = corte.year, meses_fechados(corte)
    real_f, ant_f = defaultdict(int), defaultdict(int)          # meses fechados (atual x anterior)
    real_a = defaultdict(lambda: [0] * 12)                      # meses abertos do ano atual, até o corte
    ant_a = defaultdict(lambda: [0] * 12)                       # os mesmos meses no ano anterior
    for data, chave, valor in registros:
        if data.year == ano and data <= corte:
            if data.month <= fechados:
                real_f[chave] += valor
            else:
                real_a[chave][data.month - 1] += valor
        elif data.year == ano - 1:
            if data.month <= fechados:
                ant_f[chave] += valor
            else:
                ant_a[chave][data.month - 1] += valor

    def abertos(real_mes, ant_mes, taxa):
        """Por mês aberto: o maior entre o real já faturado e a previsão do mês."""
        return sum(max(real_mes[m], round(ant_mes[m] * (1 + taxa))) for m in range(fechados, 12))

    tot_rf, tot_af = sum(real_f.values()), sum(ant_f.values())
    taxa_geral = taxa_de(tot_rf, tot_af) or 0.0
    linhas = {}
    for chave in set(real_f) | set(ant_f) | set(real_a) | set(ant_a):
        propria = ant_f[chave] >= base_minima and ant_f[chave] > 0
        taxa = taxa_de(real_f[chave], ant_f[chave]) if propria else taxa_geral
        real_aberto = sum(real_a[chave])
        if chave in sem_previsao:
            projetado = real_f[chave] + real_aberto
        else:
            projetado = real_f[chave] + abertos(real_a[chave], ant_a[chave], taxa)
        linhas[chave] = {'real': real_f[chave] + real_aberto, 'previsao': projetado - real_f[chave] - real_aberto,
                         'projetado': projetado, 'anterior': ant_f[chave] + sum(ant_a[chave]), 'taxa': taxa,
                         'taxa_propria': propria}
    real_mes = [sum(v[m] for v in real_a.values()) for m in range(12)]
    ant_mes = [sum(v[m] for v in ant_a.values()) for m in range(12)]
    geral = {'taxa': taxa_geral, 'meses_fechados': fechados, 'real': tot_rf + sum(real_mes),
             'anterior': tot_af + sum(ant_mes), 'projetado': tot_rf + abertos(real_mes, ant_mes, taxa_geral)}
    geral['previsao'] = geral['projetado'] - geral['real']
    return linhas, geral


def periodo(corte):
    """Datas para os textos das telas."""
    fechados = meses_fechados(corte)
    return {'ano': corte.year, 'corte': corte.isoformat(), 'meses_fechados': fechados,
            'primeiro_mes_previsto': fechados + 1 if fechados < 12 else None,
            'inicio_anterior': date(corte.year - 1, 1, 1).isoformat(),
            'fim_anterior': date(corte.year - 1, 12, 31).isoformat()}
