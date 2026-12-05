"""F1 (faturamento) e F2 (ponte). Pedidos 100% sintéticos, sem banco nas funções puras."""
import random
from datetime import date

import pytest

from app.services.planejamento.base import ItemVenda, Pedido, chave_entidade, chave_modelo, corte_no_ano
from app.services.planejamento.faturamento import (analisar, faturamento_por_entidade,
                                                    faturamento_por_periodo, sazonalidade)
from app.services.planejamento.ponte import ponte

CORTE = date(2026, 12, 3)
_seq = iter(range(1, 10**6))


def pedido(data, centavos, cliente=1, grupo=None, itens=None, dif=0):
    itens = itens if itens is not None else (ItemVenda('IDSAFETY|oculos a', 1, centavos - dif),)
    return Pedido(id=next(_seq), data=data, cliente_id=cliente, grupo_id=grupo,
                  total_centavos=centavos, diferenca_centavos=dif, itens=tuple(itens))


def item(modelo, qtd, centavos):
    return ItemVenda(chave_modelo('IDSAFETY', modelo), qtd, centavos)


# ---------------------------------------------------------------- F1

def test_mensal_trimestral_semestral_somam_igual_e_parcial_e_so_no_ultimo_periodo():
    pedidos = [pedido(date(2026, 1, 10), 100), pedido(date(2026, 4, 5), 200), pedido(date(2026, 8, 1), 300),
               pedido(date(2026, 11, 30), 400), pedido(date(2026, 12, 2), 50), pedido(date(2025, 12, 20), 999)]
    totais = {}
    for nome, meses in (('mes', 1), ('tri', 3), ('sem', 6)):
        periodos = faturamento_por_periodo(pedidos, [2026], CORTE, meses)[2026]
        totais[nome] = sum(p['centavos'] for p in periodos)
        assert [p['rotulo'] for p in periodos if p['parcial']] == [{1: '12', 3: 'T4', 6: 'S2'}[meses]]
    assert totais == {'mes': 1050, 'tri': 1050, 'sem': 1050}  # 2025 não entra; dezembro/2026 sim, parcial


def test_no_corte_trunca_todos_os_anos_no_mesmo_dia_e_mes():
    pedidos = [pedido(date(2025, 12, 2), 100), pedido(date(2025, 12, 20), 500), pedido(date(2026, 12, 3), 70)]
    cheio = faturamento_por_periodo(pedidos, [2025], CORTE, 1)[2025][-1]
    cortado = faturamento_por_periodo(pedidos, [2025], CORTE, 1, no_corte=True)[2025][-1]
    assert (cheio['centavos'], cheio['parcial']) == (600, False)
    assert (cortado['centavos'], cortado['parcial'], cortado['fim']) == (100, True, date(2025, 12, 3))
    assert faturamento_por_periodo(pedidos, [2026], CORTE, 1, no_corte=True)[2026][-1]['centavos'] == 70


def test_ticket_por_cliente_e_por_grupo_e_pedido_sem_cliente_nao_dilui():
    pedidos = [pedido(date(2026, 3, 1), 100, cliente=1, grupo=9), pedido(date(2026, 3, 2), 300, cliente=2, grupo=9),
               pedido(date(2026, 3, 3), 500, cliente=3), pedido(date(2026, 3, 4), 1000, cliente=None)]
    marco = lambda nivel: faturamento_por_periodo(pedidos, [2026], CORTE, 1, nivel)[2026][2]
    assert marco('cnpj')['clientes'] == 3 and marco('cnpj')['ticket_cliente_centavos'] == 300  # 900 / 3
    assert marco('grupo')['clientes'] == 2 and marco('grupo')['ticket_cliente_centavos'] == 450  # 900 / 2
    assert marco('cnpj')['centavos'] == 1900 and marco('cnpj')['centavos_sem_cliente'] == 1000


def test_por_entidade_grupo_junta_cnpjs_e_cnpj_separa():
    pedidos = [pedido(date(2025, 5, 1), 100, cliente=1, grupo=9), pedido(date(2026, 5, 1), 250, cliente=2, grupo=9),
               pedido(date(2026, 12, 20), 999, cliente=2, grupo=9)]  # depois do corte: fora
    grupo = faturamento_por_entidade(pedidos, [2025, 2026], CORTE, 'grupo')
    assert grupo == {('G', 9): {2025: {'centavos': 100, 'pares': 1, 'pedidos': 1},
                                2026: {'centavos': 250, 'pares': 1, 'pedidos': 1}}}
    cnpj = faturamento_por_entidade(pedidos, [2025, 2026], CORTE, 'cnpj')
    assert set(cnpj) == {('C', 1), ('C', 2)}


def test_sazonalidade_so_usa_meses_fechados_de_anos_com_historico():
    def ano(a, valores):
        return [pedido(date(a, m, 15), v) for m, v in enumerate(valores, 1) if v]
    pedidos = ano(2025, [100] * 11 + [200]) + ano(2026, [100] * 11 + [999])  # dezembro/2026 é parcial: fora
    pedidos += [pedido(date(2024, 3, 1), 5000)]  # 2024 só com 1 mês: abaixo do mínimo de meses fechados
    resultado = sazonalidade(pedidos, CORTE)
    assert resultado['anos_por_mes'][12] == [2025]
    assert resultado['anos_por_mes'][6] == [2025, 2026]
    assert sum(resultado['peso'].values()) == pytest.approx(1.0)
    assert resultado['indice'][12] > resultado['indice'][1] and resultado['completo']
    assert 3 not in [m for m, anos in resultado['anos_por_mes'].items() if 2024 in anos]


def test_analisar_declara_lacuna_de_ano_sem_pedidos_e_o_que_nao_sustenta():
    pacote = analisar([pedido(date(2026, 2, 1), 100)], [2024, 2026], CORTE)
    assert any('2024' in texto for texto in pacote['nao_sustenta'])
    assert any('Ticket por pedido' in texto for texto in pacote['nao_sustenta'])
    assert pacote['mensal'][2024] and pacote['mensal'][2024][0]['centavos'] == 0  # estrutura existe, valor é zero


# ---------------------------------------------------------------- F2

def comparar(base, comp, nivel='grupo'):
    return ponte(base + comp, 2025, 2026, CORTE, nivel)


def test_ponte_fecha_exato_e_separa_os_cinco_efeitos():
    base = [pedido(date(2025, 3, 1), 1000, cliente=1, itens=[item('X', 10, 1000)], dif=0),
            pedido(date(2025, 4, 1), 501, cliente=2, itens=[item('Y', 5, 500)], dif=1)]
    comp = [pedido(date(2026, 3, 1), 1320, cliente=1, itens=[item('X', 12, 1320)]),
            pedido(date(2026, 5, 1), 700, cliente=3, itens=[item('Z', 7, 700)]),
            pedido(date(2026, 6, 1), 98, cliente=1, itens=[item('X', 0 + 1, 100)], dif=-2)]
    resultado = comparar(base, comp, 'cnpj')
    # X (cliente 1): base 10 pares / 1000; comp 13 pares / 1420. volume = 3 x 100 = 300; preço/mix = 420 - 300
    assert resultado['volume'] == 300 and resultado['preco_mix'] == 120
    assert resultado['novas'] == 700 and resultado['perdidas'] == -500
    assert resultado['arredondamento'] == -2 - 1
    assert resultado['variacao'] == (1320 + 700 + 98) - (1000 + 501) == 617
    assert (resultado['novas'] + resultado['perdidas'] + resultado['volume'] + resultado['preco_mix']
            + resultado['arredondamento']) == resultado['variacao']


def test_ponte_arredonda_volume_em_centavos_e_ainda_fecha():
    base = [pedido(date(2025, 3, 1), 1000, itens=[item('X', 3, 1000)])]
    comp = [pedido(date(2026, 3, 1), 1500, itens=[item('X', 4, 1500)])]
    resultado = comparar(base, comp)
    assert resultado['volume'] == 333 and resultado['preco_mix'] == 167  # 500 - 333
    assert resultado['volume'] + resultado['preco_mix'] == resultado['variacao'] == 500


def test_ponte_usa_o_mesmo_corte_nos_dois_anos():
    base = [pedido(date(2025, 12, 2), 100, itens=[item('X', 1, 100)]),
            pedido(date(2025, 12, 20), 9999, itens=[item('X', 99, 9999)])]  # depois de 03/12: fora
    comp = [pedido(date(2026, 12, 3), 150, itens=[item('X', 1, 150)])]
    resultado = comparar(base, comp)
    assert (resultado['total_base'], resultado['total_comp'], resultado['variacao']) == (100, 150, 50)
    assert resultado['corte_base'] == date(2025, 12, 3)


def test_grupo_consolida_o_que_no_cnpj_aparece_como_perdido_e_novo():
    base = [pedido(date(2025, 3, 1), 100, cliente=1, grupo=9, itens=[item('X', 1, 100)])]
    comp = [pedido(date(2026, 3, 1), 130, cliente=2, grupo=9, itens=[item('X', 1, 130)])]
    por_cnpj, por_grupo = comparar(base, comp, 'cnpj'), comparar(base, comp, 'grupo')
    assert (por_cnpj['novas'], por_cnpj['perdidas'], por_cnpj['preco_mix']) == (130, -100, 0)
    assert (por_grupo['novas'], por_grupo['perdidas'], por_grupo['preco_mix']) == (0, 0, 30)
    assert por_cnpj['variacao'] == por_grupo['variacao'] == 30


def test_modelo_normalizado_une_grafias_com_acento_e_caixa():
    assert chave_modelo('idsafety', 'Óculos  ÂMBAR-01') == chave_modelo('IDSAFETY', 'oculos ambar 01')
    assert chave_modelo('ONE', 'oculos') != chave_modelo('IDSAFETY', 'oculos')


@pytest.mark.parametrize('semente', range(20))
def test_ponte_sempre_fecha_com_dados_aleatorios(semente):
    aleatorio = random.Random(semente)
    pedidos = []
    for _ in range(60):
        ano = aleatorio.choice([2025, 2026])
        itens = [item(f'm{aleatorio.randint(1, 4)}', aleatorio.randint(1, 9), aleatorio.randint(0, 5000))
                 for _ in range(aleatorio.randint(1, 3))]
        dif = aleatorio.choice([-1, 0, 0, 1])
        total = sum(i.centavos for i in itens) + dif
        pedidos.append(pedido(date(ano, aleatorio.randint(1, 11), aleatorio.randint(1, 28)), total,
                              cliente=aleatorio.choice([None, 1, 2, 3]), grupo=aleatorio.choice([None, 7]),
                              itens=itens, dif=dif))
    for nivel in ('grupo', 'cnpj'):
        r = ponte(pedidos, 2025, 2026, CORTE, nivel)
        assert (r['novas'] + r['perdidas'] + r['volume'] + r['preco_mix'] + r['arredondamento']) == r['variacao']
        soma_entidades = sum(sum(v.values()) for v in r['por_entidade'].values())
        assert soma_entidades + r['arredondamento'] == r['variacao']


def test_ponte_recusa_pedido_cujo_total_nao_bate_com_itens_mais_diferenca():
    ruim = Pedido(id=1, data=date(2026, 3, 1), cliente_id=1, grupo_id=None, total_centavos=500,
                  diferenca_centavos=0, itens=(item('X', 1, 100),))
    with pytest.raises(ValueError, match='não fechou'):
        ponte([ruim], 2025, 2026, CORTE)


def test_corte_em_29_de_fevereiro_cai_em_28_nos_anos_nao_bissextos():
    assert corte_no_ano(date(2024, 2, 29), 2025) == date(2025, 2, 28)
    assert corte_no_ano(date(2024, 2, 29), 2028) == date(2028, 2, 29)


def test_chave_entidade_por_nivel():
    p = pedido(date(2026, 1, 1), 1, cliente=5, grupo=9)
    assert chave_entidade(p, 'grupo') == ('G', 9) and chave_entidade(p, 'cnpj') == ('C', 5)
    assert chave_entidade(pedido(date(2026, 1, 1), 1, cliente=5), 'grupo') == ('C', 5)
    assert chave_entidade(pedido(date(2026, 1, 1), 1, cliente=None), 'cnpj') == ('S', None)
