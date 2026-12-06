"""Análises do planejamento comercial: funções puras sobre pedidos já carregados.

Regras de dados (não reinterpretar): o total do pedido é o do cabeçalho, em centavos
inteiros, com IPI; o item é o total da linha; volume é a soma da Qtd (pares). Comparativos
usam os pedidos, nunca a Curva ABC. Toda análise devolve também o que os dados NÃO sustentam.
"""
