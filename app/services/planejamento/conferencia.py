"""Conferência dos totais já validados contra os CSVs reais de pedidos (fora do git).

Só lê arquivos: não grava nada, não imprime cliente nem CNPJ. Os CSVs de pedidos são detectados
pelo cabeçalho, não pelo nome do arquivo."""
import csv
import io
import sqlite3
from datetime import date
from pathlib import Path

from app.services.importacao.vendas import COLUNAS, _ler_vendas

CORTE = date(2026, 12, 3)
ESPERADO = {
    'total_2025_centavos': 477298212,                    # R$ 4.772.982,12
    'total_2026_ate_corte_centavos': 484200971,          # R$ 4.842.009,71 (até 03/12/2026)
    'total_2026_jan_nov_centavos': 479605199,            # R$ 4.796.051,99
    'pedidos_2025_2026': 43628,
    'itens_2025_2026': 43830,
    'pares_2025_2026': 46826,
}
ROTULOS = {
    'total_2025_centavos': 'Total de 2025',
    'total_2026_ate_corte_centavos': 'Total de 2026 até 03/12',
    'total_2026_jan_nov_centavos': 'Jan–Nov de 2026',
    'pedidos_2025_2026': 'Pedidos (2025 + 2026)',
    'itens_2025_2026': 'Itens (2025 + 2026)',
    'pares_2025_2026': 'Pares (2025 + 2026)',
}


class ErroDeConferencia(Exception):
    pass


def brl(centavos):
    texto = f'{abs(centavos) / 100:,.2f}'.replace(',', '#').replace('.', ',').replace('#', '.')
    return f'{"-" if centavos < 0 else ""}R$ {texto}'


def formatar(chave, valor):
    return brl(valor) if chave.endswith('_centavos') else f'{valor:,}'.replace(',', '.')


def pasta_dentro_do_repositorio(pasta, raiz):
    pasta, raiz = Path(pasta).resolve(), Path(raiz).resolve()
    return pasta == raiz or raiz in pasta.parents


def _cabecalho(caminho):
    with open(caminho, 'rb') as arquivo:
        primeira = arquivo.readline().decode('utf-8-sig', errors='replace')
    return {campo.strip() for campo in primeira.rstrip('\r\n').split(';')}


def detectar_arquivos_de_pedidos(pasta):
    """(arquivos de pedidos, quantidade de outros .csv ignorados), pelo cabeçalho."""
    pedidos, outros = [], 0
    for caminho in sorted(Path(pasta).glob('*.csv')):
        if COLUNAS.issubset(_cabecalho(caminho)):
            pedidos.append(caminho)
        else:
            outros += 1
    return pedidos, outros


def ler_pedidos(arquivos):
    """Junta os CSVs. Pedido repetido entre arquivos vale uma vez; se o total divergir, é erro.
    Devolve ({numero: (data, total_centavos, qtd_itens, pares)}, repetidos)."""
    pedidos, repetidos = {}, 0
    for caminho in arquivos:
        lidos, itens, erros = _ler_vendas(caminho.read_bytes(), date(1900, 1, 1), date(2999, 12, 31))
        if erros:
            amostra = '; '.join(f'linha {e["linha"]}: {e["mensagem"]}' for e in erros[:5])
            raise ErroDeConferencia(f'{caminho.name}: {len(erros)} erro(s) de leitura ({amostra}).')
        for numero, (_, dados, _doc) in lidos.items():
            registro = (dados['data_aprovacao'], dados['total_com_ipi_centavos'], len(itens[numero]),
                        sum(item['quantidade'] for _, item in itens[numero].values()))
            if numero in pedidos:
                repetidos += 1
                if pedidos[numero] != registro:
                    raise ErroDeConferencia(
                        f'O pedido {numero} aparece em mais de um arquivo com dados diferentes.')
            pedidos[numero] = registro
    return pedidos, repetidos


def calcular(pedidos, corte=CORTE):
    ano = lambda y: [p for p in pedidos.values() if p[0].year == y]
    soma = lambda lista: sum(p[1] for p in lista)
    dois_anos = ano(2025) + ano(2026)
    return {
        'total_2025_centavos': soma(ano(2025)),
        'total_2026_ate_corte_centavos': soma([p for p in ano(2026) if p[0] <= corte]),
        'total_2026_jan_nov_centavos': soma([p for p in ano(2026) if p[0] <= date(2026, 11, 30)]),
        'pedidos_2025_2026': len(dois_anos),
        'itens_2025_2026': sum(p[2] for p in dois_anos),
        'pares_2025_2026': sum(p[3] for p in dois_anos),
    }


def comparar(calculado, esperado=ESPERADO):
    """[(chave, esperado, calculado, diferença)]; diferença 0 = bateu."""
    return [(chave, esperado[chave], calculado[chave], calculado[chave] - esperado[chave]) for chave in esperado]


def calcular_do_banco(caminho_banco, corte=CORTE):
    """Os mesmos números a partir do banco (aberto SÓ para leitura), com e sem os pedidos marcados
    como ausentes. Informativo: mostra se o banco já reflete o que os CSVs dizem."""
    conexao = sqlite3.connect(f'file:{Path(caminho_banco).resolve().as_posix()}?mode=ro', uri=True)
    try:
        resultado = {}
        for rotulo, filtro in (('sem ausentes', 'AND p.lote_ausencia_id IS NULL'), ('com ausentes', '')):
            def um(sql):
                return conexao.execute(sql).fetchone()[0] or 0
            base = f"FROM pedido_venda p WHERE p.data_aprovacao >= '2025-01-01' AND p.data_aprovacao <= '2026-12-31' {filtro}"
            resultado[rotulo] = {
                'total_2025_centavos': um(f"SELECT SUM(p.total_com_ipi_centavos) {base} AND p.data_aprovacao <= '2025-12-31'"),
                'total_2026_ate_corte_centavos': um(
                    f"SELECT SUM(p.total_com_ipi_centavos) {base} AND p.data_aprovacao >= '2026-01-01' "
                    f"AND p.data_aprovacao <= '{corte.isoformat()}'"),
                'total_2026_jan_nov_centavos': um(
                    f"SELECT SUM(p.total_com_ipi_centavos) {base} AND p.data_aprovacao >= '2026-01-01' "
                    "AND p.data_aprovacao <= '2026-11-30'"),
                'pedidos_2025_2026': um(f'SELECT COUNT(*) {base}'),
                'itens_2025_2026': um(f'SELECT COUNT(*) FROM pedido_venda_item i WHERE i.pedido_venda_id IN '
                                      f'(SELECT p.id {base})'),
                'pares_2025_2026': um(f'SELECT SUM(i.quantidade) FROM pedido_venda_item i WHERE i.pedido_venda_id IN '
                                      f'(SELECT p.id {base})'),
            }
        return resultado
    finally:
        conexao.close()


def conferir(pasta, raiz_repositorio, esperado=ESPERADO, banco=None, corte=CORTE):
    """Roda a conferência e devolve (ok, linhas de texto). ErroDeConferencia = não deu para conferir."""
    if pasta_dentro_do_repositorio(pasta, raiz_repositorio):
        raise ErroDeConferencia('A pasta com os CSVs reais está dentro do repositório. Mova-a para fora do git '
                                'antes de conferir: dados reais não ficam no repositório.')
    if not Path(pasta).is_dir():
        raise ErroDeConferencia('A pasta informada não existe.')
    arquivos, outros = detectar_arquivos_de_pedidos(pasta)
    if not arquivos:
        raise ErroDeConferencia('Nenhum CSV de pedidos de venda encontrado (pelo cabeçalho) na pasta.')
    pedidos, repetidos = ler_pedidos(arquivos)
    calculado = calcular(pedidos, corte)
    linhas = [f'{len(arquivos)} arquivo(s) de pedidos detectado(s) pelo cabeçalho; {outros} outro(s) .csv ignorado(s); '
              f'{len(pedidos)} pedido(s) únicos ({repetidos} repetido(s) entre arquivos, idênticos).', '']
    ok = True
    for chave, valor_esperado, valor_calculado, diferenca in comparar(calculado, esperado):
        status = 'OK' if diferenca == 0 else 'DIFERE'
        ok = ok and diferenca == 0
        linha = (f'{status:6} {ROTULOS[chave]:26} esperado {formatar(chave, valor_esperado):>20}  '
                 f'calculado {formatar(chave, valor_calculado):>20}')
        if diferenca:
            linha += f'  diferença {formatar(chave, diferenca)}'
        linhas.append(linha)
    if banco:
        linhas += ['', 'Banco (informativo, aberto só para leitura):']
        do_banco = calcular_do_banco(banco, corte)
        for variante, valores in do_banco.items():
            diferencas = [ROTULOS[c] for c in valores if valores[c] != calculado[c]]
            linhas.append(f'  {variante:13}: ' + ('igual aos CSVs' if not diferencas
                                                  else 'difere dos CSVs em ' + ', '.join(diferencas)))
    return ok, linhas


def conferencia_no_sistema(corte=CORTE):
    """Para a tela de Conferência: os números do banco (sem pedidos marcados como ausentes) por ano e,
    lado a lado, os totais já validados contra os CSVs reais. Só lê o banco."""
    from sqlalchemy import extract, func

    from app.extensions import db
    from app.models import PedidoVenda, PedidoVendaItem

    validos = PedidoVenda.lote_ausencia_id.is_(None)
    ano = extract('year', PedidoVenda.data_aprovacao)
    pedidos = dict((int(a), (q, t)) for a, q, t in db.session.query(
        ano, func.count(PedidoVenda.id), func.coalesce(func.sum(PedidoVenda.total_com_ipi_centavos), 0))
        .filter(validos).group_by(ano))
    itens = dict((int(a), (q, p)) for a, q, p in db.session.query(
        ano, func.count(PedidoVendaItem.id), func.coalesce(func.sum(PedidoVendaItem.quantidade), 0))
        .join(PedidoVenda, PedidoVendaItem.pedido_venda_id == PedidoVenda.id).filter(validos).group_by(ano))
    ausentes = dict((int(a), q) for a, q in db.session.query(ano, func.count(PedidoVenda.id))
                    .filter(PedidoVenda.lote_ausencia_id.isnot(None)).group_by(ano))
    anos = [{'ano': a, 'pedidos': pedidos[a][0], 'centavos': pedidos[a][1], 'itens': itens.get(a, (0, 0))[0],
             'pares': itens.get(a, (0, 0))[1], 'ausentes': ausentes.get(a, 0)} for a in sorted(pedidos, reverse=True)]

    def soma(inicio, fim):
        return db.session.query(func.coalesce(func.sum(PedidoVenda.total_com_ipi_centavos), 0)).filter(
            validos, PedidoVenda.data_aprovacao.between(inicio, fim)).scalar()
    dois = [a for a in anos if a['ano'] in (2025, 2026)]
    calculado = {
        'total_2025_centavos': soma(date(2025, 1, 1), date(2025, 12, 31)),
        'total_2026_ate_corte_centavos': soma(date(2026, 1, 1), corte),
        'total_2026_jan_nov_centavos': soma(date(2026, 1, 1), date(2026, 11, 30)),
        'pedidos_2025_2026': sum(a['pedidos'] for a in dois),
        'itens_2025_2026': sum(a['itens'] for a in dois),
        'pares_2025_2026': sum(a['pares'] for a in dois),
    }
    linhas = [{'rotulo': ROTULOS[chave], 'esperado': formatar(chave, esperado), 'calculado': formatar(chave, valor),
               'diferenca': formatar(chave, dif) if dif else '', 'bateu': dif == 0}
              for chave, esperado, valor, dif in comparar(calculado)]
    return {'anos': anos, 'linhas': linhas, 'tem_pedidos': bool(anos)}
