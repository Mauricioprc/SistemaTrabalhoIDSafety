"""Oportunidades 2027: regras dos motivos, sem contar a mesma receita duas vezes; prioritários com teto."""
from datetime import date, datetime
from types import SimpleNamespace as NS

import pytest

from app.models import Prioritario
from app.models.planejamento import LIMITE_PRIORITARIOS
from app.services.planejamento.oportunidades import montar


def _g(entidade, atual, anterior, ultimo='2026-11-30'):
    return {'entidade': entidade, 'atual': atual, 'anterior': anterior,
            'variacao': (atual - anterior) / anterior if anterior else None, 'ultimo': ultimo}


def _c(entidade, grupo, atual, anterior, ultimo='2026-11-30'):
    return {**_g(entidade, atual, anterior, ultimo), 'grupo': grupo, 'termometro': None}


def _bi(grupos, cnpjs):
    return {'ano': 2026, 'clientes': {'grupo': grupos, 'cnpj': cnpjs}}


def test_queda_desconta_unidade_parada_e_parou_nao_entra_em_preco():
    bi = _bi([_g('G:1', 600_000, 1_000_000), _g('C:9', 0, 300_000, '2025-10-01'), _g('C:8', 950_000, 1_000_000)],
             [_c('C:2', 'G:1', 0, 150_000, '2025-06-01'), _c('C:3', 'G:1', 600_000, 850_000),
              _c('C:9', None, 0, 300_000, '2025-10-01'), _c('C:8', None, 950_000, 1_000_000)])
    precos = [{'entidade': 'C:9', 'perda': 50_000, 'pares': 10, 'principal': {'preco': 1, 'tabela_unitario': 2, 'desde': '2025-01-01'}},
              {'entidade': 'C:8', 'perda': 100_000, 'pares': 50, 'principal': {'preco': 16500, 'tabela_unitario': 21000, 'desde': '2025-01-01'}}]
    r = montar(bi, precos, 1.1, [], date(2026, 12, 16))
    por = {l['entidade']: l for l in r['linhas']}
    assert por['G:1']['motivos']['unidade']['centavos'] == 150_000
    assert por['G:1']['motivos']['queda']['centavos'] == 400_000 - 150_000
    assert por['G:1']['em_jogo'] == 400_000
    assert set(por['C:9']['motivos']) == {'parou'}                 # parou: preço não conta
    assert por['C:9']['em_jogo'] == 300_000
    assert set(por['C:8']['motivos']) == {'preco'}                 # caiu 5%: não é queda
    assert por['C:8']['motivos']['preco']['centavos'] == 110_000   # com IPI
    assert [l['entidade'] for l in r['linhas']] == ['G:1', 'C:9', 'C:8']
    assert r['resumo']['queda'] == {'qtd': 1, 'centavos': 250_000}


def test_queda_abaixo_da_base_minima_nao_conta():
    r = montar(_bi([_g('C:1', 10_000, 90_000)], [_c('C:1', None, 10_000, 90_000)]), [], 1.0, [], date(2026, 12, 16))
    assert r['linhas'] == []


def test_so_propostas_paradas_ha_mais_de_30_dias_somam():
    hoje = date(2026, 12, 16)
    props = [NS(cliente_id=5, grupo_id=None, centavos=20_000, criada_em=datetime(2026, 10, 1)),
             NS(cliente_id=5, grupo_id=None, centavos=7_000, criada_em=datetime(2026, 12, 10)),
             NS(cliente_id=6, grupo_id=3, centavos=1_000, criada_em=None)]
    r = montar(_bi([], []), [], 1.0, props, hoje)
    assert [l['entidade'] for l in r['linhas']] == ['C:5']
    assert r['linhas'][0]['motivos']['proposta'] == {'centavos': 20_000, 'qtd': 1, 'mais_antiga': 76}


@pytest.fixture()
def logado(client):
    with client.session_transaction() as sessao:
        sessao['usuario_id'] = 1
    return client


def test_prioritario_alterna_e_respeita_o_teto(client, db, app, logado):
    for i in range(LIMITE_PRIORITARIOS):
        db.session.add(Prioritario(ano=2027, entidade=f'C:{i + 100}', prioridade=2, criado_por='x'))
    db.session.commit()
    r = client.post('/planejamento/oportunidades/prioritario', data={'entidade': 'G:1', 'voltar': '/planejamento/oportunidades'})
    assert r.status_code == 302
    assert Prioritario.query.filter_by(entidade='G:1').count() == 0
    client.post('/planejamento/oportunidades/prioritario', data={'entidade': 'C:100'})
    assert Prioritario.query.count() == LIMITE_PRIORITARIOS - 1
    r = client.post('/planejamento/oportunidades/prioritario', data={'entidade': 'G:1', 'voltar': 'https://mal.example/'})
    assert r.headers['Location'].endswith('/planejamento/oportunidades')
    assert Prioritario.query.filter_by(entidade='G:1').count() == 1


def test_tela_abre_sem_dados(client, logado):
    r = client.get('/planejamento/oportunidades')
    assert r.status_code == 200
    assert 'Oportunidades' in r.get_data(as_text=True)
