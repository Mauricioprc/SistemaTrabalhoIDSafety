"""F3 (concentração), F4 (movimento de carteira) e F5 (risco). Dados 100% sintéticos."""
from datetime import date

import pytest

from app.services.planejamento.base import (ItemVenda, Pedido, Retencao, aviso_janela_incompleta,
                                            janela_12_meses)
from app.services.planejamento.carteira import movimento_carteira
from app.services.planejamento.concentracao import concentracao
from app.services.planejamento.risco import risco_carteira

CORTE = date(2026, 12, 3)
ATUAL = date(2026, 3, 10)      # dentro de 04/12/2025–03/12/2026
ANTERIOR = date(2025, 3, 10)   # dentro de 04/12/2024–03/12/2025
_seq = iter(range(1, 10**6))


def pedido(data, centavos, cliente=1, grupo=None, pares=1, **extras):
    return Pedido(id=next(_seq), data=data, cliente_id=cliente, grupo_id=grupo, total_centavos=centavos,
                  itens=(ItemVenda('IDSAFETY|x', pares, centavos),), **extras)


# ---------------------------------------------------------------- F3

JANELA = (date(2026, 1, 1), date(2026, 12, 31))


def carteira_de(valores, **extras):
    return [pedido(ATUAL, valor, cliente=i, **extras) for i, valor in enumerate(valores, 1)]


def test_top_n_e_quantas_entidades_fazem_50_e_80_com_fronteira_inclusiva():
    r = concentracao(carteira_de([500, 200, 100, 100, 50, 50]), *JANELA, nivel='cnpj')
    assert r['total_centavos'] == 1000 and r['entidades'] == 6
    assert r['tops'][3] == {'centavos': 800, 'percentual': 80.0}
    assert r['tops'][5]['percentual'] == 95.0 and r['tops'][10]['percentual'] == 100.0  # só 6 entidades
    assert r['entidades_para'] == {50: 1, 80: 3}  # 500 = 50% e 800 = 80% exatos
    assert [l['percentual_acumulado'] for l in r['ranking']][:3] == [50.0, 70.0, 80.0]


def test_concentracao_por_grupo_junta_cnpjs_e_exclui_sem_cliente_e_fora_da_janela():
    pedidos = [pedido(ATUAL, 300, cliente=1, grupo=9), pedido(ATUAL, 300, cliente=2, grupo=9),
               pedido(ATUAL, 400, cliente=3), pedido(ATUAL, 5000, cliente=None),
               pedido(date(2025, 6, 1), 7777, cliente=3)]
    por_grupo = concentracao(pedidos, *JANELA, nivel='grupo')
    assert por_grupo['entidades'] == 2 and por_grupo['tops'][3]['centavos'] == 1000
    assert por_grupo['ranking'][0]['entidade'] == ('G', 9) and por_grupo['ranking'][0]['percentual'] == 60.0
    assert por_grupo['sem_cliente_centavos'] == 5000
    assert concentracao(pedidos, *JANELA, nivel='cnpj')['entidades'] == 3


def test_dependencia_por_segmento_separa_fato_proposta_e_sem_segmento():
    pedidos = [pedido(ATUAL, 600, cliente=1, segmento='Usinas', segmento_validado=True),
               pedido(ATUAL, 200, cliente=2, segmento='Usinas', segmento_validado=True),
               pedido(ATUAL, 150, cliente=3, segmento='Mineração', segmento_validado=False),
               pedido(ATUAL, 50, cliente=4)]
    r = concentracao(pedidos, *JANELA, nivel='cnpj')
    usinas = next(l for l in r['por_segmento'] if l['segmento'] == 'Usinas')
    assert (usinas['status'], usinas['centavos'], usinas['entidades']) == ('fato', 800, 2)
    assert usinas['percentual'] == 80.0 and usinas['maior_entidade'] == ('C', 1)
    assert usinas['maior_entidade_percentual_do_segmento'] == 75.0
    assert r['segmento_centavos'] == {'fato': 800, 'proposta': 150, 'sem_segmento': 50}
    assert {l['status'] for l in r['por_segmento']} == {'fato', 'proposta', 'sem_segmento'}


def test_concentracao_sem_faturamento_declara_a_lacuna():
    r = concentracao([], *JANELA)
    assert r['ranking'] == [] and any('nada a concentrar' in t for t in r['nao_sustenta'])


# ---------------------------------------------------------------- F4

def historico(cliente, anterior, atual, **extras):
    pedidos = []
    if anterior:
        pedidos.append(pedido(ANTERIOR, anterior, cliente=cliente, **extras))
    if atual:
        pedidos.append(pedido(ATUAL, atual, cliente=cliente, **extras))
    return pedidos


def status_de(r):
    return {l['entidade'][1]: l['status'] for l in r['entidades']}


def test_janelas_de_12_meses_e_o_aviso_de_historico_incompleto():
    assert janela_12_meses(CORTE) == (date(2025, 12, 4), date(2026, 12, 3))
    assert janela_12_meses(CORTE, anterior=True) == (date(2024, 12, 4), date(2025, 12, 3))
    assert aviso_janela_incompleta(date(2024, 12, 4), date(2025, 1, 1)) is not None
    assert aviso_janela_incompleta(date(2024, 12, 4), date(2024, 1, 1)) is None
    assert aviso_janela_incompleta(date(2024, 12, 4), None) is None


def test_status_da_carteira_e_ponte_que_fecha_na_variacao_total():
    pedidos = (historico(1, 1000, 1050) + historico(2, 1000, 2000) + historico(3, 1000, 500)
               + historico(4, 1000, 0) + historico(5, 0, 800, data_conversao=date(2026, 2, 1))
               + historico(6, 0, 600, data_conversao=date(2020, 1, 1)) + historico(7, 0, 400)
               + [pedido(ATUAL, 90, cliente=None), pedido(ANTERIOR, 30, cliente=None)])
    r = movimento_carteira(pedidos, CORTE, 'cnpj', cobertura_inicio=date(2024, 1, 1))
    assert status_de(r) == {1: 'estavel', 2: 'em_alta', 3: 'em_queda', 4: 'perdido', 5: 'novo',
                            6: 'reativado', 7: 'novo_ou_reativado'}
    assert next(l for l in r['entidades'] if l['entidade'][1] == 7)['sem_data_conversao']
    assert r['total_anterior'] == 4030 and r['total_atual'] == 5440 and r['variacao'] == 1410
    assert sum(b['delta'] for b in r['resumo'].values()) + r['sem_cliente_delta'] == r['variacao']
    assert r['resumo']['perdido'] == {'entidades': 1, 'anterior': 1000, 'atual': 0, 'delta': -1000}
    assert r['confiavel'] is True


def test_limiar_de_variacao_e_premissa_rotulada():
    pedidos = historico(1, 1000, 1080)
    assert status_de(movimento_carteira(pedidos, CORTE, 'cnpj'))[1] == 'estavel'
    r = movimento_carteira(pedidos, CORTE, 'cnpj', limiar_variacao=0.05)
    assert status_de(r)[1] == 'em_alta' and 'premissa' in r['premissa']


def test_mudanca_de_classe_vem_dos_pedidos_de_cada_janela():
    # anterior: 1 = 900 (acumulado 90% -> B), 2 = 100 (100% -> C); atual: invertido
    r = movimento_carteira(historico(1, 900, 100) + historico(2, 100, 900), CORTE, 'cnpj')
    por = {l['entidade'][1]: l for l in r['entidades']}
    assert (por[1]['classe_anterior'], por[1]['classe_atual'], por[1]['mudanca_classe']) == ('B', 'C', 'desceu')
    assert (por[2]['classe_anterior'], por[2]['classe_atual'], por[2]['mudanca_classe']) == ('C', 'B', 'subiu')
    assert r['transicoes_classe'] == {('B', 'C'): 1, ('C', 'B'): 1}


def test_classe_sobe_e_desce_entre_janelas():
    anterior = [pedido(ANTERIOR, v, cliente=i) for i, v in enumerate([700, 200, 50, 50], 1)]  # A, B, C, C
    atual = [pedido(ATUAL, v, cliente=i) for i, v in enumerate([50, 200, 700, 50], 1)]        # C, B(→?), A, C
    r = movimento_carteira(anterior + atual, CORTE, 'cnpj')
    por = {l['entidade'][1]: l for l in r['entidades']}
    assert por[1]['mudanca_classe'] == 'desceu' and por[3]['mudanca_classe'] == 'subiu'


def test_movimento_em_grupo_consolida_cnpjs_e_alerta_historico_incompleto():
    pedidos = (historico(1, 500, 0, grupo=9) + historico(2, 0, 500, grupo=9, data_conversao=date(2019, 1, 1)))
    assert status_de(movimento_carteira(pedidos, CORTE, 'cnpj'))  # por CNPJ: um perdido e um reativado
    r = movimento_carteira(pedidos, CORTE, 'grupo', cobertura_inicio=date(2025, 1, 1))
    assert status_de(r) == {9: 'estavel'}
    assert r['confiavel'] is False and 'janela anterior' in r['aviso'] and r['aviso'] in r['nao_sustenta']


# ---------------------------------------------------------------- F5

def volume(cliente, pares_anterior, pares_atual, **extras):
    return [pedido(ANTERIOR, 100 * pares_anterior, cliente=cliente, pares=pares_anterior, **extras),
            pedido(ATUAL, 100 * pares_atual, cliente=cliente, pares=pares_atual, **extras)]


def linhas_por(r):
    return {l['entidade'][1]: l for l in r['linhas']}


def test_queda_de_volume_de_quem_continua_comprando_e_cega_ao_termometro():
    pedidos = volume(1, 100, 60) + volume(2, 100, 90) + volume(3, 5, 1) + volume(4, 100, 150)
    retencao = {1: Retencao(10.0, 'verde'), 2: Retencao(10.0, 'verde'), 3: Retencao(10.0, 'verde'),
                4: Retencao(10.0, 'verde')}
    r = risco_carteira(pedidos, retencao, CORTE, 'cnpj')
    linhas = linhas_por(r)
    assert set(linhas) == {1}  # 2: queda de 10% < 20%; 3: base de 5 pares < mínimo; 4: cresceu
    assert linhas[1]['tipo'] == 'queda_volume' and linhas[1]['cego_ao_termometro']
    assert linhas[1]['variacao_pares'] == pytest.approx(-0.4)
    assert r['cegos_ao_termometro'] == {'entidades': 1, 'centavos_atual': 6000}
    assert 'editáveis' in r['premissas']['rotulo']


def test_sinal_do_termometro_e_ambos_e_cliente_ja_parado():
    pedidos = (volume(1, 100, 100) + volume(2, 100, 50) + [pedido(ANTERIOR, 5000, cliente=3, pares=50)])
    retencao = {1: Retencao(80.0, 'vermelho'), 2: Retencao(100.0, 'preto'), 3: Retencao(120.0, 'preto')}
    linhas = linhas_por(risco_carteira(pedidos, retencao, CORTE, 'cnpj'))
    assert linhas[1]['tipo'] == 'parou' and linhas[1]['centavos_em_risco_retencao'] == 10000
    assert linhas[2]['tipo'] == 'ambos' and not linhas[2]['cego_ao_termometro']
    assert linhas[3]['tipo'] == 'parou' and linhas[3]['centavos_em_risco_anterior'] == 5000
    assert linhas[3]['centavos_atual'] == 0


def test_grupo_usa_o_pior_termometro_e_soma_so_o_faturamento_dos_cnpjs_vermelhos():
    pedidos = volume(1, 100, 100, grupo=9) + volume(2, 100, 100, grupo=9)
    retencao = {1: Retencao(10.0, 'verde'), 2: Retencao(75.0, 'vermelho')}
    r = risco_carteira(pedidos, retencao, CORTE, 'grupo')
    linha = r['linhas'][0]
    assert linha['entidade'] == ('G', 9) and linha['termometro_pior'] == 'vermelho'
    assert linha['centavos_em_risco_retencao'] == 10000 and linha['centavos_atual'] == 20000
    assert linha['gauge_maximo'] == 75.0


def test_cruzamento_termometro_x_classe_e_sem_retencao():
    pedidos = volume(1, 100, 100) + volume(2, 20, 20) + volume(3, 10, 10)
    retencao = {1: Retencao(5.0, 'verde'), 2: Retencao(65.0, 'vermelho')}
    r = risco_carteira(pedidos, retencao, CORTE, 'cnpj')
    cruz = r['cruzamento_termometro_classe']
    assert cruz['verde|A'] == {'entidades': 1, 'centavos_atual': 10000}
    assert cruz['None|C']['entidades'] == 1  # cliente 3 sem leitura de retenção
    assert any('PAROU' in t for t in r['nao_sustenta'])


def test_risco_avisa_historico_incompleto():
    r = risco_carteira(volume(1, 100, 50), {}, CORTE, 'cnpj', cobertura_inicio=date(2025, 1, 1))
    assert r['confiavel'] is False and r['aviso'] in r['nao_sustenta']
