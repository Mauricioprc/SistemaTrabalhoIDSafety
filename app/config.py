"""Regras de negócio ajustáveis, num lugar só."""

# Fila de cobrança de propostas (ver app/services/cobranca.py).
DIAS_MINIMOS_COBRANCA = 30   # dias desde a Data Criação para a proposta entrar na fila
DIAS_RETORNO_APOS_OK = 10    # dias que a proposta fica fora da fila depois do OK
