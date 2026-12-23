"""Monta a tela de Propostas pendentes (rota /cobranca): a fila de cobrança, por cliente.

Não introduz nenhum dado novo: tudo é derivado de Cliente/Proposta já existentes, na hora da
requisição. Quem decide o que está na fila é app/services/cobranca.py.
"""
from app.services.cobranca import (aguardando_retorno, dias_desde_cobranca, dias_desde_criacao, hoje_brasilia,
                                   proposta_na_fila)

# Faixas de idade (dias desde a Data Criação) para o resumo/filtro da tela. Intervalos semiabertos
# [minimo, maximo) — 15 e 30 e 60 caem na faixa de cima, não na de baixo
# (ex: exatos 30 dias entra em "30-60", não "15-30").
FAIXAS_DIAS_PARADO = (
    ('parada_0_15', '0–15 dias', 0, 15),
    ('parada_15_30', '15–30 dias', 15, 30),
    ('parada_30_60', '30–60 dias', 30, 60),
    ('parada_60_mais', '60+ dias', 60, None),
)
CHAVES_FAIXAS_DIAS_PARADO = frozenset(chave for chave, *_ in FAIXAS_DIAS_PARADO)
FAIXAS_FORA_DA_FILA = frozenset({'parada_0_15', 'parada_15_30'})

# Ordenações do ?ordenar= da tela. Qualquer outro valor (ou nenhum) cai em "mais antigas".
ORDENACAO_PADRAO = 'dias'
ORDENACOES = {
    'dias': lambda l: (-l['dias'], -l['valor']),
    'valor': lambda l: (-l['valor'], -l['dias']),
    'prioridade': lambda l: (-(l['valor'] * l['dias']), -l['dias']),
}


def _faixa(proposta, hoje):
    dias = dias_desde_criacao(proposta, hoje) or 0  # sem data de criação: conta como recente
    for chave, _rotulo, minimo, maximo in FAIXAS_DIAS_PARADO:
        if dias >= minimo and (maximo is None or dias < maximo):
            return chave


def _soma(propostas):
    return sum(p.valor or 0 for p in propostas)


def resumo_propostas_paradas(clientes, hoje=None):
    """Topo da tela: a fila de hoje e, como visão geral, tudo que está em aberto no arquivo do ID PRO,
    por faixa de idade (inclui as recentes e as que receberam OK). As faixas somam o total aberto."""
    hoje = hoje or hoje_brasilia()
    abertas = [p for c in clientes for p in c.propostas]
    fila = [p for p in abertas if proposta_na_fila(p, hoje)]
    por_faixa = {chave: [] for chave, *_ in FAIXAS_DIAS_PARADO}
    for p in abertas:
        por_faixa[_faixa(p, hoje)].append(p)
    return {
        'fila': {'qtd': len(fila), 'valor': _soma(fila), 'clientes': len({p.cliente_id for p in fila}),
                 'ja_cobradas': sum(1 for p in fila if p.data_ultima_cobranca)},
        'abertas': {'qtd': len(abertas), 'valor': _soma(abertas)},
        'faixas': [{'chave': chave, 'rotulo': rotulo, 'qtd': len(por_faixa[chave]), 'valor': _soma(por_faixa[chave])}
                   for chave, rotulo, *_ in FAIXAS_DIAS_PARADO],
    }


def montar_painel(clientes, filtro, q, ordenar=None, hoje=None):
    """Linhas da lista: {'cliente', 'qtd', 'valor', 'dias', 'cobrada_ha', 'sem_cobranca'}, só com as propostas que estão na fila.

    ?filtro= restringe a uma faixa de idade. As faixas abaixo de 30 dias não fazem parte da fila: servem
    para consultar as recentes (menos as que já receberam OK e estão esperando)."""
    hoje = hoje or hoje_brasilia()
    if q:
        s = q.lower()
        clientes = [c for c in clientes if s in (c.razao_social or '').lower() or s in (c.cnpj or '')]

    linhas = []
    for c in clientes:
        if filtro in FAIXAS_FORA_DA_FILA:
            propostas = [p for p in c.propostas if not aguardando_retorno(p, hoje)]
        else:
            propostas = [p for p in c.propostas if proposta_na_fila(p, hoje)]
        if filtro in CHAVES_FAIXAS_DIAS_PARADO:
            propostas = [p for p in propostas if _faixa(p, hoje) == filtro]
        if propostas:
            cobrancas = [d for d in (dias_desde_cobranca(p, hoje) for p in propostas) if d is not None]
            linhas.append({'cliente': c, 'qtd': len(propostas), 'valor': _soma(propostas),
                           'dias': max(dias_desde_criacao(p, hoje) or 0 for p in propostas),
                           'cobrada_ha': min(cobrancas, default=None), 'sem_cobranca': len(propostas) - len(cobrancas)})
    linhas.sort(key=ORDENACOES.get(ordenar, ORDENACOES[ORDENACAO_PADRAO]))
    return linhas
