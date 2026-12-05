"""scripts/conferir_planejamento.py: lê CSVs de uma pasta fora do git e confere totais. Sintético."""
import importlib.util
import sqlite3
from datetime import date
from pathlib import Path

import pytest

from app.services.planejamento.conferencia import (ESPERADO, ErroDeConferencia, brl, calcular, conferir,
                                                   detectar_arquivos_de_pedidos, ler_pedidos)

COLUNAS = ['Nº Pedido', 'Tipo', 'CNPJ/CPF', 'Empresa', 'Vendedor', 'Linhas do pedido', 'Item', 'Linha do item',
           'Qtd', 'Valor', 'Data Aprovação']
RAIZ_FALSA = Path('/raiz-do-repositorio-que-nao-existe')


def cabecalho(numero, valor, data):
    return [numero, 'PEDIDO', '00000000000', 'Empresa Sintética', 'Vend', '', '', '', '', valor, data]


def item(numero, valor, qtd, linha='IDSAFETY'):
    return [numero, 'ITEM', '', '', '', '', 'Óculos sintéticos', linha, qtd, valor, '']


def escrever(caminho, *linhas, colunas=COLUNAS):
    texto = '\n'.join(';'.join(str(c) for c in linha) for linha in [colunas, *linhas]) + '\n'
    caminho.write_bytes(texto.encode('utf-8-sig'))


@pytest.fixture()
def pasta(tmp_path):
    pasta = tmp_path / 'csvs'
    pasta.mkdir()
    escrever(pasta / 'pedidos_a.csv',
             cabecalho('1', '103,25', '10/03/2025'), item('1/1', '100,00', 3),
             cabecalho('2', '206,50', '30/12/2025'), item('2/1', '100,00', 1), item('2/2', '100,00', 1, 'ONE'),
             cabecalho('3', '51,63', '15/01/2026'), item('3/1', '50,00', 2),
             cabecalho('4', '103,25', '03/12/2026'), item('4/1', '100,00', 4),
             cabecalho('5', '103,25', '04/12/2026'), item('5/1', '100,00', 9),   # depois do corte
             cabecalho('6', '103,25', '20/11/2026'), item('6/1', '100,00', 5),   # depois de novembro
             cabecalho('7', '999,00', '05/05/2024'), item('7/1', '967,50', 7))   # 2024: fora da conferência
    return pasta


ESPERADO_SINTETICO = {
    'total_2025_centavos': 10325 + 20650,
    'total_2026_ate_corte_centavos': 5163 + 10325 + 10325,
    'total_2026_jan_nov_centavos': 5163 + 10325,
    'pedidos_2025_2026': 6, 'itens_2025_2026': 7, 'pares_2025_2026': 3 + 2 + 2 + 4 + 9 + 5,
}


def test_calcula_os_numeros_a_partir_do_cabecalho_e_confere(pasta):
    ok, linhas = conferir(pasta, RAIZ_FALSA, esperado=ESPERADO_SINTETICO)
    assert ok, '\n'.join(linhas)
    assert sum(1 for l in linhas if l.startswith('OK')) == 6
    assert '7 pedido(s) únicos' in linhas[0]  # o de 2024 foi lido, só não entra nos totais conferidos


def test_valor_que_nao_bate_falha_e_mostra_a_diferenca(pasta):
    errado = {**ESPERADO_SINTETICO, 'total_2025_centavos': 30000}
    ok, linhas = conferir(pasta, RAIZ_FALSA, esperado=errado)
    assert not ok
    linha = next(l for l in linhas if l.startswith('DIFERE'))
    assert 'Total de 2025' in linha and 'R$ 300,00' in linha and 'R$ 309,75' in linha and 'diferença R$ 9,75' in linha
    assert sum(1 for l in linhas if l.startswith('OK')) == 5


def test_detecta_pelo_cabecalho_e_ignora_outros_csv(pasta):
    (pasta / 'outro.csv').write_bytes('a;b;c\n1;2;3\n'.encode())
    escrever(pasta / 'nome-qualquer.csv', cabecalho('8', '10,33', '01/02/2026'), item('8/1', '10,00', 1))
    arquivos, outros = detectar_arquivos_de_pedidos(pasta)
    assert [a.name for a in arquivos] == ['nome-qualquer.csv', 'pedidos_a.csv'] and outros == 1


def test_pedido_repetido_entre_arquivos_vale_uma_vez_e_divergente_e_erro(pasta):
    escrever(pasta / 'pedidos_b.csv', cabecalho('3', '51,63', '15/01/2026'), item('3/1', '50,00', 2))
    pedidos, repetidos = ler_pedidos(detectar_arquivos_de_pedidos(pasta)[0])
    assert repetidos == 1 and len(pedidos) == 7
    escrever(pasta / 'pedidos_c.csv', cabecalho('3', '99,99', '15/01/2026'), item('3/1', '50,00', 2))
    with pytest.raises(ErroDeConferencia, match='dados diferentes'):
        ler_pedidos(detectar_arquivos_de_pedidos(pasta)[0])


def test_erro_de_leitura_impede_a_conferencia(pasta):
    escrever(pasta / 'quebrado.csv', cabecalho('9', 'abc', '01/01/2026'), item('9/1', '1,00', 1))
    with pytest.raises(ErroDeConferencia, match='erro'):
        conferir(pasta, RAIZ_FALSA, esperado=ESPERADO_SINTETICO)


def test_recusa_pasta_dentro_do_repositorio_e_pasta_inexistente_ou_sem_pedidos(tmp_path, pasta):
    with pytest.raises(ErroDeConferencia, match='dentro do repositório'):
        conferir(pasta, pasta.parent)
    with pytest.raises(ErroDeConferencia, match='não existe'):
        conferir(tmp_path / 'nada', RAIZ_FALSA)
    vazia = tmp_path / 'vazia'
    vazia.mkdir()
    with pytest.raises(ErroDeConferencia, match='Nenhum CSV'):
        conferir(vazia, RAIZ_FALSA)


def test_banco_e_aberto_so_para_leitura_e_compara_com_e_sem_ausentes(pasta, tmp_path):
    banco = tmp_path / 'copia.db'
    con = sqlite3.connect(banco)
    con.executescript('''
        CREATE TABLE pedido_venda (id INTEGER PRIMARY KEY, data_aprovacao DATE, total_com_ipi_centavos INTEGER,
                                   lote_ausencia_id INTEGER);
        CREATE TABLE pedido_venda_item (id INTEGER PRIMARY KEY, pedido_venda_id INTEGER, quantidade INTEGER);
        INSERT INTO pedido_venda VALUES (1, '2025-03-10', 10325, NULL), (2, '2026-01-15', 5163, 77);
        INSERT INTO pedido_venda_item VALUES (1, 1, 3), (2, 2, 2);''')
    con.commit()
    con.close()
    antes = banco.read_bytes()
    _, linhas = conferir(pasta, RAIZ_FALSA, esperado=ESPERADO_SINTETICO, banco=banco)
    assert banco.read_bytes() == antes
    texto = '\n'.join(linhas)
    assert 'sem ausentes' in texto and 'com ausentes' in texto and 'difere dos CSVs' in texto


def test_script_codigos_de_saida_e_nao_imprime_dados_de_cliente(pasta, tmp_path, capsys):
    spec = importlib.util.spec_from_file_location('conferir_script', Path(__file__).parent.parent / 'scripts' / 'conferir_planejamento.py')
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    assert script.main([str(pasta)]) == 1  # os valores reais validados não batem com dados sintéticos
    saida = capsys.readouterr().out
    assert 'FALHOU' in saida and 'Empresa' not in saida and '00000000000' not in saida
    assert script.main([str(tmp_path / 'nao-existe')]) == 2
    assert 'Não foi possível conferir' in capsys.readouterr().out
    assert script.main([str(Path(script.__file__).parent)]) == 2  # pasta dentro do repositório
    assert 'dentro do repositório' in capsys.readouterr().out


def test_valores_validados_e_formato_brl():
    assert ESPERADO['total_2025_centavos'] == 477298212 and ESPERADO['total_2026_ate_corte_centavos'] == 484200971
    assert ESPERADO['total_2026_jan_nov_centavos'] == 479605199
    assert (ESPERADO['pedidos_2025_2026'], ESPERADO['itens_2025_2026'], ESPERADO['pares_2025_2026']) == (43628, 43830, 46826)
    assert brl(477298212) == 'R$ 4.772.982,12' and brl(-975) == '-R$ 9,75'
