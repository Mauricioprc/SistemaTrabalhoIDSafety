"""Helpers de parsing compartilhados pelos importadores de CSV."""
import re
from datetime import datetime
from decimal import Decimal

from app.utils.formatters import limpar_cnpj

VAZIOS = ('', '—', '-', 'nan', 'none')


def campo(linha: dict, nome: str) -> str:
    valor = linha.get(nome, '')
    if valor is None:
        return ''
    valor = str(valor).strip()
    return '' if valor.lower() in VAZIOS else valor


def cnpj_limpo(linha: dict, nome: str) -> str:
    return limpar_cnpj(campo(linha, nome))


def parse_data_br(valor: str):
    """Datas no formato dd/mm/yyyy vindas das planilhas de Retenção."""
    if not valor:
        return None
    try:
        return datetime.strptime(valor.strip(), '%d/%m/%Y').date()
    except (ValueError, TypeError):
        return None


def parse_percentual(valor: str) -> float:
    if not valor:
        return 0.0
    limpo = valor.replace('%', '').replace(',', '.').strip()
    try:
        return float(limpo)
    except ValueError:
        return 0.0


def parse_centavos_brl(valor) -> int:
    texto = str(valor).strip().removeprefix('R$').strip()
    if not re.fullmatch(r'-?(?:[0-9]+|[0-9]{1,3}(?:\.[0-9]{3})+)(?:,[0-9]{1,2})?', texto):
        raise ValueError('Valor monetário inválido')
    centavos = int(Decimal(texto.replace('.', '').replace(',', '.')) * 100)
    if abs(centavos) > 9_223_372_036_854_775_807:
        raise ValueError('Valor monetário fora do limite')
    return centavos


def parse_valor_brl(valor) -> float:
    """Adaptador para colunas legadas em reais."""
    return parse_centavos_brl(valor) / 100
