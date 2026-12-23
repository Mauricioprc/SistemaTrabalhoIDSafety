"""Plano por cliente: quem são os prioritários do ano, histórico de compra por ano, meta do cliente e
o estado das ações (com "atrasada" calculado, nunca digitado)."""
from app.services.planejamento.base import chave_entidade
from app.services.planejamento.metas import chave_texto

ABERTOS = ('planejado', 'em_andamento')


def atrasada(acao, hoje):
    """Prazo vencido e ainda não concluída nem cancelada."""
    return acao.prazo is not None and acao.prazo < hoje and acao.status in ABERTOS


def situacao_acao(acao, hoje):
    return 'atrasada' if atrasada(acao, hoje) else acao.status


def resumo_acoes(acoes, hoje):
    estados = [situacao_acao(a, hoje) for a in acoes]
    return {'total': len(estados), 'atrasadas': estados.count('atrasada'),
            'abertas': sum(1 for e in estados if e in ABERTOS or e == 'atrasada'),
            'concluidas': estados.count('concluido'), 'canceladas': estados.count('cancelado')}


def historico(pedidos, chaves, anos, corte):
    """{chave: {ano: {'centavos', 'pedidos'}}} só do real (até o corte), no nível grupo.
    Cada linha da planilha de pedidos é um pedido (um par), então pedidos = contagem de linhas."""
    hist = {c: {a: {'centavos': 0, 'pedidos': 0} for a in anos} for c in chaves}
    for pedido in pedidos:
        if pedido.data > corte or pedido.data.year not in anos:
            continue
        chave = chave_texto(chave_entidade(pedido))
        if chave in hist:
            hist[chave][pedido.data.year]['centavos'] += pedido.total_centavos or 0
            hist[chave][pedido.data.year]['pedidos'] += 1
    return hist


def escolher_prioritarios(manuais, linhas_plano):
    """Os prioritários marcados com a estrela; sem nenhum marcado, a classe A da base (mesma regra das Metas).
    Devolve ([(chave, prioridade ou None)], manual: bool)."""
    if manuais:
        return [(p.entidade, p.prioridade) for p in manuais], True
    return [(chave_texto(l['entidade']), None) for l in linhas_plano if l['prioritario']], False


def metas_por_cliente(vigente, linhas_plano):
    """{chave: {'meta', 'meta_sem_imposto', 'base', 'crescimento', 'pedidos_meta'}} da meta aprovada (se houver)
    ou do cálculo realista atual. 'meta' é com imposto (o que a comissão usa); 'crescimento' é sem imposto, sobre
    a base do ano-base sem imposto. Meta aprovada antes da regra dos impostos não tem 'meta_com_imposto': o
    valor dela já era com IPI."""
    def item(linha, entidade):
        sem = linha['meta'] if linha.get('meta_com_imposto') is not None else None
        base = linha.get('base') or 0
        return {'meta': linha.get('meta_com_imposto', linha['meta']), 'meta_sem_imposto': sem, 'base': base,
                'crescimento': (sem / base - 1) if sem is not None and base else None,
                'pedidos_meta': linha.get('pedidos_meta')}
    if vigente is not None:
        return {l['entidade']: item(l, l['entidade']) for l in vigente.dados.get('linhas', [])}
    return {chave_texto(l['entidade']): item(l, l['entidade']) for l in linhas_plano}
