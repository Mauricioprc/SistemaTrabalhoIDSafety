"""Confere os totais já validados contra os CSVs REAIS de pedidos de venda.

Uso:  python scripts/conferir_planejamento.py PASTA_COM_OS_CSVS [--banco CAMINHO.db]

- A pasta tem que ficar FORA do repositório (o script recusa pasta dentro do git).
- Os CSVs de pedidos são detectados pelo cabeçalho; outros .csv são ignorados.
- Só lê: não grava nada, não imprime cliente nem CNPJ. --banco (opcional) abre o SQLite só
  para leitura e compara, de forma informativa, com e sem os pedidos marcados como ausentes.
- Código de saída: 0 = tudo bateu; 1 = algum valor difere; 2 = não foi possível conferir.
"""
import argparse
import sys
from pathlib import Path

raiz = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(raiz))

from app.services.planejamento.conferencia import ErroDeConferencia, conferir  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('pasta', help='pasta (fora do git) com os CSVs reais de pedidos de venda')
    parser.add_argument('--banco', help='arquivo SQLite para comparar (somente leitura)')
    argumentos = parser.parse_args(argv)
    try:
        ok, linhas = conferir(argumentos.pasta, raiz, banco=argumentos.banco)
    except ErroDeConferencia as erro:
        print(f'Não foi possível conferir: {erro}')
        return 2
    print('\n'.join(linhas))
    print('\nTUDO BATEU.' if ok else '\nFALHOU: há valores que não batem com os validados.')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
