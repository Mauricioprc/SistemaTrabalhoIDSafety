"""F6 (propostas pendentes e retratos), F7 (preço), F8 (unidades) e F9 (canal/segmento). Sintéticos."""
from datetime import date, datetime

import pytest

from app.extensions import db as _db
from app.models import Cliente, Proposta, RetratoPropostas
from app.services.importacao.propostas import importar_propostas
from app.services.planejamento.base import (ItemVenda, Pedido, PropostaPendente, Unidade, carregar_propostas,
                                            carregar_retrato, carregar_unidades, chave_modelo, listar_retratos)
from app.services.planejamento.canal_segmento import canal_e_segmento
from app.services.planejamento.precos import analise_precos, serie_precos
from app.services.planejamento.propostas import (movimento_entre_retratos, por_idade, propostas_pendentes,
                                                 serie_de_retratos)
from app.services.planejamento.unidades import unidades_por_grupo
from app.services.retrato_propostas import tirar_retrato
from tests.conftest import cria_cliente
from tests.test_importacao import _arquivo, _csv_propostas

CORTE = date(2026, 12, 3)
ATUAL, ANTERIOR = date(2026, 3, 10), date(2025, 3, 10)
_seq = iter(range(1, 10**6))


def pedido(data, itens, cliente=1, grupo=None, **extras):
    itens = [ItemVenda(chave_modelo('IDSAFETY', m), q, c) for m, q, c in itens]
    return Pedido(id=next(_seq), data=data, cliente_id=cliente, grupo_id=grupo,
                  total_centavos=sum(i.centavos for i in itens), itens=tuple(itens), **extras)


def proposta(numero, cliente=1, grupo=None, centavos=1000, criada=None, status='Pendente'):
    return PropostaPendente(numero, cliente, grupo, centavos, criada, status)


# ---------------------------------------------------------------- F6

HOJE = date(2026, 12, 3)


def test_por_idade_faixas_e_fronteiras():
    propostas = [proposta('a', criada=datetime(2026, 12, 3, 9)), proposta('b', criada=datetime(2026, 11, 3)),   # 0 e 30 dias
                 proposta('c', criada=datetime(2026, 11, 2)), proposta('d', criada=datetime(2026, 10, 4)),    # 31 e 60
                 proposta('e', criada=datetime(2026, 10, 3)), proposta('f', criada=None),                     # 61 e sem data
                 proposta('g', criada=datetime(2026, 12, 20))]                                                # futuro: 0
    faixas = por_idade(propostas, HOJE)
    assert [(k, v['qtd']) for k, v in faixas.items()] == [('0-30', 3), ('31-60', 2), ('mais_60', 1), ('sem_data', 1)]
    assert sum(v['centavos'] for v in faixas.values()) == 7000


def test_pendentes_por_grupo_com_peso_no_faturamento_e_quem_nao_comprou():
    pedidos = [pedido(ATUAL, [('x', 10, 100000)], cliente=1, grupo=9), pedido(ATUAL, [('x', 5, 50000)], cliente=2, grupo=9)]
    propostas = [proposta('1', cliente=1, grupo=9, centavos=30000, criada=datetime(2026, 11, 1)),
                 proposta('2', cliente=2, grupo=9, centavos=15000, criada=datetime(2026, 8, 1)),
                 proposta('3', cliente=7, grupo=None, centavos=99000, criada=datetime(2026, 12, 1))]
    r = propostas_pendentes(propostas, pedidos, HOJE, nivel='grupo')
    por = {l['entidade']: l for l in r['entidades']}
    assert por[('G', 9)]['centavos'] == 45000 and por[('G', 9)]['percentual_do_faturamento'] == 30.0
    assert por[('G', 9)]['idade_maxima_dias'] == 124 and por[('G', 9)]['faixas']['mais_60']['qtd'] == 1
    assert por[('C', 7)]['sem_faturamento_12m'] and por[('C', 7)]['percentual_do_faturamento'] is None
    assert r['centavos_sem_faturamento_12m'] == 99000 and r['centavos'] == 144000
    assert [l['entidade'] for l in r['entidades']][0] == ('C', 7)  # ordena pelo valor pendente
    assert any('NÃO são calculáveis' in t for t in r['nao_sustenta'])
    assert propostas_pendentes(propostas, pedidos, HOJE, nivel='cnpj')['entidades'][1]['entidade'] in {('C', 1), ('C', 2)}


def test_movimento_entre_retratos_nao_chama_saida_de_conversao():
    antes = [proposta('1', cliente=1), proposta('2', cliente=2, centavos=500), proposta('3', cliente=3)]
    depois = [proposta('2', cliente=2, centavos=500), proposta('4', cliente=4, centavos=700)]
    pedidos = [pedido(date(2026, 11, 20), [('x', 1, 100)], cliente=1),   # compra do cliente 1 entre as fotos
               pedido(date(2026, 11, 1), [('x', 1, 100)], cliente=3)]    # antes da foto anterior: não conta
    r = movimento_entre_retratos(antes, depois, pedidos, date(2026, 11, 10), date(2026, 11, 30))
    assert r['novas'] == {'qtd': 1, 'centavos': 700} and r['permanecem'] == {'qtd': 1, 'centavos': 500}
    assert r['sairam']['qtd'] == 2 and r['sairam']['centavos'] == 2000
    assert r['sairam']['com_pedido_do_cliente_no_intervalo'] == 1 and r['sairam']['centavos_com_pedido_do_cliente'] == 1000
    assert r['taxa_saida'] == pytest.approx(2 / 3)
    assert any('não é conversão' in t for t in r['nao_sustenta'])
    assert movimento_entre_retratos([], depois)['taxa_saida'] is None


def test_importacao_de_propostas_tira_retrato_e_reimportar_na_semana_substitui(db):
    cria_cliente(db, cnpj='22222222000100', razao_social='BETA LTDA')
    db.session.commit()
    linha = '{n},22222222000100,BETA LTDA,"R$ {v}",01/12/2026 10:00,VEND,F,1,2,a@b.com,c@d.com,e@f.com'
    importar_propostas(_arquivo(_csv_propostas([linha.format(n=1001, v='100,10'), linha.format(n=1002, v='200,00')]),
                                'p.csv'), usuario='maria')
    retrato = RetratoPropostas.query.one()
    assert (retrato.qtd, retrato.valor_centavos, retrato.tirado_por) == (2, 30010, 'maria')
    assert sorted(i.numero_proposta for i in retrato.itens) == ['1001', '1002']

    importar_propostas(_arquivo(_csv_propostas([linha.format(n=1001, v='100,10')]), 'p.csv'), usuario='joao')
    assert RetratoPropostas.query.count() == 1  # mesma semana: vale a última foto
    assert RetratoPropostas.query.one().qtd == 1 and RetratoPropostas.query.one().tirado_por == 'joao'


def test_retratos_de_semanas_diferentes_acumulam_e_alimentam_o_movimento(db):
    cliente = cria_cliente(db, cnpj='22222222000100', razao_social='BETA LTDA')
    db.session.add_all([Proposta(numero_proposta='A', valor=10.0, cliente_id=cliente.id,
                                 data_criacao_proposta=datetime(2026, 11, 1)),
                        Proposta(numero_proposta='B', valor=20.5, cliente_id=cliente.id,
                                 data_criacao_proposta=datetime(2026, 11, 2))])
    db.session.flush()
    primeiro = tirar_retrato('x', agora=datetime(2026, 11, 9, 10))
    db.session.delete(Proposta.query.filter_by(numero_proposta='A').one())
    db.session.add(Proposta(numero_proposta='C', valor=5.0, cliente_id=cliente.id))
    db.session.flush()
    segundo = tirar_retrato('x', agora=datetime(2026, 11, 16, 10))
    db.session.commit()
    assert [r[1] for r in listar_retratos()] == ['2026-W46', '2026-W47']
    assert [(s['qtd'], s['centavos']) for s in serie_de_retratos(listar_retratos())] == [(2, 3050), (2, 2550)]
    mov = movimento_entre_retratos(carregar_retrato(primeiro.id), carregar_retrato(segundo.id))
    assert (mov['novas']['qtd'], mov['sairam']['qtd'], mov['permanecem']['qtd']) == (1, 1, 1)
    assert {p.numero for p in carregar_propostas()} == {'B', 'C'}


# ---------------------------------------------------------------- F7

def compras(modelo, anterior, atual, cliente=1, grupo=None):
    """anterior/atual = (pares, centavos)."""
    return [pedido(ANTERIOR, [(modelo, *anterior)], cliente=cliente, grupo=grupo),
            pedido(ATUAL, [(modelo, *atual)], cliente=cliente, grupo=grupo)]


def linhas_de(r):
    return {l['entidade'][1]: l for l in r['linhas']}


def test_preco_congelado_reajuste_com_queda_e_fronteiras():
    pedidos = (compras('m', (100, 10000), (100, 10200), cliente=1)       # +2,0% exato: congelado
               + compras('m', (100, 10000), (100, 10300), cliente=2)     # +3%: nem congelado nem reajuste alto
               + compras('m', (100, 10000), (60, 6600), cliente=3)       # +10% exato com queda de 40%: NÃO é acima de 10%
               + compras('m', (100, 10000), (60, 6700), cliente=4)       # +11,67% com queda de 40%
               + compras('m', (100, 10000), (95, 10450), cliente=5)      # +10% com queda de só 5%
               + compras('m', (100, 10000), (100, 9800), cliente=6)      # -2%: congelado (módulo)
               + compras('m', (5, 500), (5, 800), cliente=7))            # base de 5 pares: fora
    r = analise_precos(pedidos, CORTE, 'cnpj', cobertura_inicio=date(2024, 1, 1))
    linhas = linhas_de(r)
    assert {c for c, l in linhas.items() if l['congelado']} == {1, 6}
    assert {c for c, l in linhas.items() if l['reajuste_com_queda']} == {4}
    assert 7 not in linhas and linhas[4]['variacao_preco'] == pytest.approx(0.11666667, abs=1e-6)
    assert linhas[4]['variacao_pares'] == pytest.approx(-0.4)
    assert r['congelados']['entidades'] == 2 and r['reajuste_com_queda']['entidades'] == 1
    assert r['confiavel'] and 'editáveis' in r['premissas']['rotulo']


def test_indice_de_preco_neutraliza_o_mix_de_modelos():
    # modelo caro cai de volume e o barato cresce: o preço médio por par "cai", mas nenhum preço mudou
    pedidos = [pedido(ANTERIOR, [('caro', 50, 50000), ('barato', 50, 5000)]),
               pedido(ATUAL, [('caro', 10, 10000), ('barato', 90, 9000)])]
    r = analise_precos(pedidos, CORTE, 'cnpj')
    linha = linhas_de(r)[1]
    assert linha['variacao_preco'] == 0.0 and linha['congelado']
    assert linha['modelos_comuns'] == 2


def test_modelo_novo_ou_perdido_nao_entra_no_indice_e_grupo_junta_cnpjs():
    pedidos = (compras('m', (100, 10000), (100, 10000), cliente=1, grupo=9) + compras('m', (100, 20000), (100, 21000), cliente=2, grupo=9)
               + [pedido(ATUAL, [('novo', 500, 999999)], cliente=1, grupo=9)])
    por_grupo = linhas_de(analise_precos(pedidos, CORTE, 'grupo'))[9]
    assert por_grupo['modelos_comuns'] == 1  # (grupo 9, 'm'): os dois CNPJs somam no mesmo modelo
    assert por_grupo['variacao_preco'] == pytest.approx((10000 + 21000) / (10000 + 20000) - 1)


def test_preco_aviso_de_historico_incompleto_e_serie_por_periodo():
    r = analise_precos(compras('m', (100, 10000), (100, 10000)), CORTE, 'cnpj', cobertura_inicio=date(2025, 1, 1))
    assert not r['confiavel'] and r['aviso'] in r['nao_sustenta']
    pedidos = [pedido(date(2026, 1, 5), [('m', 10, 1000)]), pedido(date(2026, 2, 5), [('m', 10, 1100)]),
               pedido(date(2026, 4, 5), [('m', 4, 500)]), pedido(date(2026, 4, 6), [('m', 3, 1)], cliente=None)]
    serie = serie_precos(pedidos, 'cnpj', 3)[(('C', 1), chave_modelo('IDSAFETY', 'm'))]
    assert serie['2026-T1'] == {'pares': 20, 'centavos': 2100, 'preco_centavos': 105}
    assert serie['2026-T2']['preco_centavos'] == 125
    assert list(serie_precos(pedidos, 'cnpj', 12).values())[0]['2026']['pares'] == 24
    with pytest.raises(ValueError):
        serie_precos(pedidos, 'cnpj', 5)


# ---------------------------------------------------------------- F8

def test_unidades_comparam_com_a_melhor_do_grupo_e_marcam_sem_compra():
    unidades = [Unidade(1, 'Matriz', '1', 9), Unidade(2, 'Filial A', '2', 9), Unidade(3, 'Filial B', '3', 9),
                Unidade(4, 'Solo', '4', 8)]
    pedidos = [pedido(ATUAL, [('x', 10, 10000)], cliente=1, grupo=9), pedido(ATUAL, [('x', 4, 2500)], cliente=2, grupo=9),
               pedido(ANTERIOR, [('x', 99, 99999)], cliente=3, grupo=9),   # fora da janela atual
               pedido(ATUAL, [('x', 1, 100)], cliente=4, grupo=8)]
    r = unidades_por_grupo(pedidos, unidades, CORTE)
    assert [g['grupo_id'] for g in r['grupos']] == [9]  # grupo de 1 unidade não entra
    grupo = r['grupos'][0]
    assert (grupo['unidades'], grupo['ativas'], grupo['sem_compra_12m']) == (3, 2, 1)
    assert grupo['melhor_unidade']['nome'] == 'Matriz' and grupo['centavos'] == 12500
    por = {l['nome']: l for l in grupo['linhas']}
    assert por['Filial A']['percentual_da_melhor'] == 25.0 and por['Filial A']['diferenca_para_melhor_centavos'] == 7500
    assert por['Filial B']['sem_compra_12m'] and por['Filial B']['diferenca_para_melhor_centavos'] == 10000
    assert grupo['indicio_diferenca_centavos'] == 17500
    assert 'INDÍCIO' in r['rotulo'] and any('porte' in t for t in r['nao_sustenta'])


def test_grupo_sem_nenhuma_compra_nao_quebra():
    r = unidades_por_grupo([], [Unidade(1, 'A', None, 9), Unidade(2, 'B', None, 9)], CORTE)
    linha = r['grupos'][0]
    assert linha['ativas'] == 0 and linha['indicio_diferenca_centavos'] == 0
    assert all(l['percentual_da_melhor'] is None for l in linha['linhas'])


def test_carregador_de_unidades_so_traz_cadastros_com_grupo(db):
    from app.models import GrupoEconomico
    grupo = GrupoEconomico(codigo='1', nome='G', total_proprio_centavos=1, total_vendas_centavos=1)
    db.session.add(grupo)
    db.session.flush()
    db.session.add_all([Cliente(razao_social='A', cnpj='11111111000111', grupo_id=grupo.id),
                        Cliente(razao_social='B', cnpj='22222222000122')])
    db.session.commit()
    assert [(u.nome, u.grupo_id) for u in carregar_unidades()] == [('A', grupo.id)]


# ---------------------------------------------------------------- F9

def test_canal_e_segmento_fecham_no_total_e_separam_fato_de_proposta():
    pedidos = [pedido(ATUAL, [('x', 10, 1000)], cliente=1, canal='B2B', segmento='Usinas', segmento_validado=True),
               pedido(ATUAL, [('x', 5, 500)], cliente=2, canal='B2O', segmento='Mineração', segmento_validado=False),
               pedido(ATUAL, [('x', 2, 200)], cliente=3, canal='B2B'),
               pedido(ATUAL, [('x', 1, 50)], cliente=None),
               pedido(ATUAL, [('x', 1, 70)], cliente=4, canal='XPTO'),
               pedido(ANTERIOR, [('x', 8, 600)], cliente=1, canal='B2B', segmento='Usinas', segmento_validado=True)]
    r = canal_e_segmento(pedidos, CORTE, 'cnpj', cobertura_inicio=date(2024, 1, 1))
    atual = r['atual']
    assert atual['total_centavos'] == 1820
    assert sum(d['centavos'] for d in atual['por_canal'].values()) == 1820
    assert sum(d['centavos'] for d in atual['por_segmento'].values()) == 1820
    assert atual['por_canal']['B2B'] == {'centavos': 1200, 'pares': 12, 'pedidos': 2, 'entidades': 2}
    assert atual['por_canal'][None]['centavos'] == 120  # sem cliente + canal fora do padrão
    assert atual['por_segmento'][('fato', 'Usinas')]['centavos'] == 1000
    assert atual['por_segmento'][('proposta', 'Mineração')]['centavos'] == 500
    assert atual['cruzamento_fato'] == {('B2B', 'Usinas'): {'centavos': 1000, 'pares': 10, 'pedidos': 1, 'entidades': 1}}
    assert r['variacao_canal']['B2B']['delta_centavos'] == 1200 - 600
    assert r['variacao_segmento'][('fato', 'Usinas')]['variacao'] == pytest.approx(1000 / 600 - 1)
    assert r['cobertura_segmento_validado'] == pytest.approx(1000 / 1820)
    assert r['confiavel'] and any('Só segmento validado é fato' in t for t in r['nao_sustenta'])


def test_canal_e_segmento_em_grupo_conta_grupos_e_alerta_janela():
    pedidos = [pedido(ATUAL, [('x', 1, 100)], cliente=1, grupo=9, canal='B2B'),
               pedido(ATUAL, [('x', 1, 100)], cliente=2, grupo=9, canal='B2B')]
    r = canal_e_segmento(pedidos, CORTE, 'grupo', cobertura_inicio=date(2025, 1, 1))
    assert r['atual']['por_canal']['B2B']['entidades'] == 1 and not r['confiavel']
