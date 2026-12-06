"""F2 — Ponte de faturamento entre dois anos (mesmo corte de datas), fechando EXATAMENTE
na diferença entre os totais oficiais (cabeçalho), em centavos inteiros.

Cada par (entidade, modelo) cai em um único balde:
  novas      pares que só existem no ano comparado (+ receita do ano comparado)
  perdidas   pares que só existiam no ano base (- receita do ano base)
  volume     pares comuns: (qtd_comp - qtd_base) x preço médio por par do ano base
  preco_mix  pares comuns: o resto da variação do par (preço por par e mix de variantes)
  arredondamento  diferença cabeçalho x soma dos itens (centavos, vem do importador)
O volume de cada par é arredondado em centavos e o preço/mix é o resto, então a soma fecha
por construção; `ponte()` ainda confere e se recusa a devolver uma ponte que não feche."""
from collections import defaultdict

from app.services.planejamento.base import chave_entidade, corte_no_ano, no_intervalo


def _arredondar(numerador, denominador):
    """Divisão inteira com sinal, arredondando a metade para longe do zero."""
    sinal = -1 if (numerador < 0) != (denominador < 0) else 1
    return sinal * ((2 * abs(numerador) + abs(denominador)) // (2 * abs(denominador)))


def _pares(pedidos, nivel):
    """{(entidade, modelo): [qtd, centavos]}, soma das diferenças de arredondamento e o total oficial."""
    por_par = defaultdict(lambda: [0, 0])
    for pedido in pedidos:
        entidade = chave_entidade(pedido, nivel)
        for item in pedido.itens:
            acumulado = por_par[(entidade, item.modelo)]
            acumulado[0] += item.quantidade
            acumulado[1] += item.centavos
    return (por_par, sum(p.diferenca_centavos for p in pedidos), sum(p.total_centavos for p in pedidos))


def ponte(pedidos, ano_base, ano_comp, corte, nivel='grupo', top=20):
    janela = {ano: no_intervalo(pedidos, corte_no_ano(corte, ano).replace(month=1, day=1), corte_no_ano(corte, ano))
              for ano in (ano_base, ano_comp)}
    base, dif_base, total_base = _pares(janela[ano_base], nivel)
    comp, dif_comp, total_comp = _pares(janela[ano_comp], nivel)

    baldes = {'novas': 0, 'perdidas': 0, 'volume': 0, 'preco_mix': 0}
    efeitos = []  # (balde, entidade, modelo, centavos)
    por_entidade = defaultdict(lambda: dict.fromkeys(baldes, 0))
    for par in sorted(set(base) | set(comp), key=repr):
        qtd_b, rec_b = base.get(par, (0, 0))
        qtd_c, rec_c = comp.get(par, (0, 0))
        if qtd_b == 0:
            parcial = {'novas': rec_c}
        elif qtd_c == 0:
            parcial = {'perdidas': -rec_b}
        else:
            volume = _arredondar((qtd_c - qtd_b) * rec_b, qtd_b)
            parcial = {'volume': volume, 'preco_mix': (rec_c - rec_b) - volume}
        for balde, valor in parcial.items():
            baldes[balde] += valor
            por_entidade[par[0]][balde] += valor
            efeitos.append((balde, par[0], par[1], valor))

    arredondamento = dif_comp - dif_base
    variacao = total_comp - total_base
    if sum(baldes.values()) + arredondamento != variacao:
        raise ValueError('A ponte não fechou no total oficial; há pedido com itens inconsistentes.')

    efeitos.sort(key=lambda e: -abs(e[3]))
    return {
        'ano_base': ano_base, 'ano_comp': ano_comp, 'nivel': nivel,
        'inicio_base': corte_no_ano(corte, ano_base).replace(month=1, day=1),
        'corte_base': corte_no_ano(corte, ano_base), 'corte_comp': corte_no_ano(corte, ano_comp),
        'total_base': total_base, 'total_comp': total_comp, 'variacao': variacao,
        **baldes, 'arredondamento': arredondamento,
        'por_entidade': {chave: dict(valores) for chave, valores in por_entidade.items()},
        'maiores_efeitos': [{'balde': b, 'entidade': e, 'modelo': m, 'centavos': v} for b, e, m, v in efeitos[:top]],
        'nao_sustenta': [
            'Preço e mix de variantes ficam juntos em "preço/mix": o texto do Item não separa as duas coisas.',
            '"Modelo" é o texto do Item normalizado; grafias diferentes do mesmo modelo aparecem como '
            'combinação perdida e nova ao mesmo tempo.',
            'A ponte não explica por que o cliente mudou: só mede quanto de cada efeito.',
            'O grupo vale como está hoje na Curva ABC: uma correção de grupo feita no sistema da ID reagrupa também os anos anteriores.',
        ],
    }
