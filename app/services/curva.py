"""Curva ABC pura (sem banco): uma única regra para grupos e para análises de pedidos."""

CORTE_CLASSE_A = 80  # % acumulado até o qual a entidade é classe A
CORTE_CLASSE_B = 95  # % acumulado até o qual é classe B; acima disso, C


def classificar(itens):
    """`itens`: [(chave, valor)] JÁ ordenados do maior para o menor (quem chama define o
    desempate) e só com valor > 0. Devolve {chave: (classe, % individual, % acumulado)}.
    O acumulado inclui a própria entidade; aritmética inteira nas fronteiras."""
    soma = sum(valor for _, valor in itens)
    acumulado = 0
    resultado = {}
    for chave, valor in itens:
        acumulado += valor
        if acumulado * 100 <= CORTE_CLASSE_A * soma:
            classe = 'A'
        elif acumulado * 100 <= CORTE_CLASSE_B * soma:
            classe = 'B'
        else:
            classe = 'C'
        resultado[chave] = (classe, valor * 100 / soma, acumulado * 100 / soma)
    return resultado
