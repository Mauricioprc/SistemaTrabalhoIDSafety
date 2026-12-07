from datetime import date

import pytest

from app.models import LenteConfirmada, PrecoTabela, RegistroAcao
from app.services import precos as svc

TABELA = {'lentes': [(n, {'SELECT': s, 'PRIME': p}) for n, s, p in svc.LENTES_PADRAO],
          'tratamentos': list(svc.TRATAMENTOS_PADRAO)}


def itens_exemplo():
    # Grupo 1: 10 pares PRIME a R$ 150 (abaixo da lente mais barata) desde 2025; 2 pares SELECT a R$ 300.
    # Cliente 7: 4 pares PRIME a R$ 230 só em 2026.
    return [
        (date(2025, 1, 10), 'G:1', 'PRIME', 5, 75000),
        (date(2026, 2, 10), 'G:1', 'PRIME', 10, 150000),
        (date(2026, 3, 5), 'G:1', 'SELECT', 2, 60000),
        (date(2026, 4, 1), 'C:7', 'PRIME', 4, 92000),
    ]


def test_linha_do_item():
    assert svc.linha_do_item('EPI ID 103 PRETO') == 'PRIME'
    assert svc.linha_do_item('ID 101 R') == 'SELECT'
    assert svc.linha_do_item('ID 1147 BR') == 'SELECT'
    assert svc.linha_do_item('ONE SAFETY ID 103') is None
    assert svc.linha_do_item('Óculos sintéticos') is None


def test_sugere_a_combinacao_mais_barata_acima_do_preco():
    combos = svc.combinacoes(TABELA)
    combo, _ = svc.sugerir(15000, 'PRIME', combos)
    assert svc.rotulo(combo) == 'All Lux HD'          # 210 é a mais barata acima de 150
    combo, ambiguas = svc.sugerir(23000, 'PRIME', combos)
    assert svc.rotulo(combo) == 'All Lux HD + ID FOG'  # 270
    assert 'All Lux HD + Coloração' in [svc.rotulo(c) for c in ambiguas]


def test_analisar_calcula_tabela_diferenca_e_alertas(db):
    pacote = svc.analisar(itens_exemplo(), confirmadas={}, tabela=TABELA)
    assert pacote['ano'] == 2026
    g1, c7 = pacote['linhas']                         # ordenado pela diferença
    assert g1['entidade'] == 'G:1'
    assert g1['principal']['preco'] == 15000 and g1['principal']['desde'] == '2025-01-10'
    # 10 pares PRIME a 210 + 2 pares a 300 -> combo SELECT acima de 300 é HD 168 + Antirreflexo 149 = 317
    assert g1['tabela'] == 10 * 21000 + 2 * 31700
    assert g1['perda'] == g1['tabela'] - 210000
    assert set(g1['alertas']) == {'abaixo', 'sem_reajuste'}
    assert g1['abaixo_mais_barata'] == 10
    assert c7['perda'] == 4 * 27000 - 92000 and c7['alertas'] == []
    assert pacote['kpis']['pares'] == 16 and pacote['kpis']['sem_reajuste'] == 1


def test_lente_confirmada_substitui_a_sugestao(db):
    conf = LenteConfirmada(entidade='C:7', preco_centavos=23000, lente='All Lux Pro HD', tratamento=None)
    pacote = svc.analisar(itens_exemplo(), confirmadas={('C:7', 23000): conf}, tabela=TABELA)
    c7 = next(l for l in pacote['linhas'] if l['entidade'] == 'C:7')
    assert c7['principal']['confirmada'] and c7['principal']['lente'] == 'All Lux Pro HD'
    assert c7['tabela'] == 4 * 33600 and c7['confirmadas'] == 1


def test_preco_acima_da_tabela_nao_gera_diferenca_negativa(db):
    itens = [(date(2026, 1, 1), 'C:1', 'PRIME', 1, 500000)]
    pacote = svc.analisar(itens, confirmadas={}, tabela=TABELA)
    assert pacote['linhas'][0]['perda'] == 0


def test_sem_itens_devolve_none(db):
    assert svc.analisar([], confirmadas={}, tabela=TABELA) is None


@pytest.fixture()
def logado(client, monkeypatch):
    monkeypatch.setattr(svc, 'carregar_itens', itens_exemplo)
    monkeypatch.setattr(svc, 'fator_ipi', lambda: 1.0325)
    with client.session_transaction() as sessao:
        sessao['usuario_id'] = 1
    return client


def test_tela_precos_lista_e_simulador(logado):
    html = logado.get('/precos?x=7').get_data(as_text=True)
    assert 'Reajuste geral' in html and 'value="7"' in html
    assert 'Se fosse tabela' in html and 'data-tabela=' in html and 'data-entidade=' in html
    assert 'class="prc-pct"' in html and 'prc-volta' in html   # % próprio por linha
    assert 'data-perda=' in html and 'precos.js' in html and 'data-preco="15000"' in html
    assert 'prc-preco-novo' in html and ' pares' not in html
    assert 'volume' not in html.lower()               # a tela não justifica preço por volume
    filtrada = logado.get('/precos?alerta=sem_reajuste').get_data(as_text=True)
    assert filtrada.count('data-perda=') == 1


def test_confirmar_lente_e_voltar_para_sugestao(logado, db):
    url = '/precos/cliente/C:7/lente'
    assert logado.post(url, data={'preco': '23000', 'combo': 'Inventada'}).status_code == 400
    logado.post(url, data={'preco': '23000', 'combo': 'All Lux Pro HD + Antirreflexo'})
    conf = LenteConfirmada.query.one()
    assert (conf.lente, conf.tratamento, conf.confirmado_por) == ('All Lux Pro HD', 'Antirreflexo', 'teste')
    html = logado.get('/precos/cliente/C:7').get_data(as_text=True)
    assert 'confirmada' in html
    logado.post(url, data={'preco': '23000', 'combo': ''})
    assert LenteConfirmada.query.count() == 0
    acoes = [r.acao for r in RegistroAcao.query.order_by(RegistroAcao.id)]
    assert acoes == ['lente_confirmada', 'lente_desconfirmada']
    assert logado.get('/precos/cliente/C:999').status_code == 404


def test_editar_tabela(logado, db):
    assert 'All Lux HD' in logado.get('/precos/tabela').get_data(as_text=True)
    hd_prime = PrecoTabela.query.filter_by(nome='All Lux HD', linha='PRIME').one()
    logado.post('/precos/tabela', data={f'p{hd_prime.id}': '0'})
    assert hd_prime.centavos == 21000                 # zero é recusado
    logado.post('/precos/tabela', data={f'p{hd_prime.id}': '225,50'})
    assert PrecoTabela.query.get(hd_prime.id).centavos == 22550
    assert dict(svc.tabela_atual()['lentes'])['All Lux HD']['PRIME'] == 22550
    assert RegistroAcao.query.filter_by(acao='tabela_precos').count() == 1
