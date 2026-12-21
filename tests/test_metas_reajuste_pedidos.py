"""PR 3 de metas: reajuste próprio por cliente, sem reajuste = sem perda de volume, meta em pedidos,
prioritários escolhidos à mão. Dados sintéticos."""
from datetime import date

import pytest

from app.models import Prioritario, ReajusteCliente
from app.services.metas_premissas import calcular_plano
from app.services.planejamento.base import Pedido
from app.services.planejamento.metas import CENARIOS, plano_completo

CORTE = date(2026, 12, 31)
_seq = iter(range(1, 10**6))


def todo_mes(ano, grupo, valor):
    return [Pedido(id=next(_seq), data=date(ano, m, 10), cliente_id=grupo, grupo_id=grupo, total_centavos=valor)
            for m in range(1, 13)]


PEDIDOS = todo_mes(2025, 1, 20000) + todo_mes(2026, 1, 20000) + todo_mes(2025, 2, 10000) + todo_mes(2026, 2, 10000)
BASE = {'perda_base': 0.0, 'reajuste': 0.10, 'perda_volume_reajuste': 0.05, 'recuperacao_perdidos': 0.0,
        'recuperacao_queda': 0.0, 'novos_qtd': 0, 'novos_receita_media': 0, 'conversao_propostas': 0.0}


def _plano(premissas=None, **kw):
    p = premissas or BASE
    return plano_completo(PEDIDOS, {}, {c: dict(p) for c in CENARIOS}, CORTE, 2027, **kw)['cenarios']['realista']


def _linha(plano, grupo):
    return next(l for l in plano['linhas'] if l['entidade'] == ('G', grupo))


def test_reajuste_do_cenario_com_perda_de_volume_e_meta_em_pedidos():
    p = _plano()
    g1 = _linha(p, 1)
    assert g1['base'] == 240000 and g1['pedidos_base'] == 12
    assert g1['reajuste'] == round(240000 * (1.10 * 0.95 - 1))
    assert g1['pedidos_meta'] == round(12 * 0.95)          # 11,4 -> 11
    assert p['pedidos_base'] == 24 and p['pedidos_meta'] == 11 + 11


def test_reajuste_proprio_substitui_o_do_cenario_e_zero_nao_perde_volume():
    p = _plano(reajustes_proprios={('G', 1): 0.0, ('G', 2): 0.20})
    g1, g2 = _linha(p, 1), _linha(p, 2)
    assert g1['reajuste'] == 0 and g1['pedidos_meta'] == 12 and g1['reajuste_proprio']
    assert g2['reajuste'] == round(120000 * (1.20 * 0.95 - 1))
    assert 'perda_volume_reajuste' not in p['pendencias']


def test_sem_reajuste_nao_exige_perda_de_volume_nem_perde_pedidos():
    p = _plano({**BASE, 'reajuste': None, 'perda_volume_reajuste': None})
    assert p['pendencias'] == ['reajuste']                 # reajuste pendente; perda de volume não é cobrada
    assert p['baldes']['reajuste'] == 0 and p['pedidos_meta'] == 24


def test_recuperacao_vira_pedidos_pelo_preco_medio_do_cliente():
    pedidos = todo_mes(2025, 3, 30000)                     # parou em 2026: 12 pedidos de R$ 300
    plano = plano_completo(pedidos + PEDIDOS, {}, {c: {**BASE, 'recuperacao_perdidos': 0.5} for c in CENARIOS},
                           CORTE, 2027)['cenarios']['realista']
    g3 = _linha(plano, 3)
    assert g3['recuperacao'] == 180000 and g3['pedidos_meta'] == 6


def test_prioritarios_manuais_no_lugar_da_classe_a():
    p = _plano(prioritarios={('G', 2)})
    assert {l['entidade'] for l in p['linhas'] if l['prioritario']} == {('G', 2)}
    sem = _plano()
    assert ('G', 1) in {l['entidade'] for l in sem['linhas'] if l['prioritario']}


def test_calcular_plano_le_reajuste_e_prioritarios_do_banco(db):
    db.session.add(ReajusteCliente(entidade='G:1', fracao=0.0))
    db.session.add(Prioritario(ano=2027, entidade='G:2', prioridade=1, criado_por='x'))
    db.session.commit()
    plano = calcular_plano(PEDIDOS, [], CORTE, 2027)['cenarios']['realista']
    assert _linha(plano, 1)['reajuste_proprio'] and _linha(plano, 2)['prioritario']


def test_salvar_reajuste_pela_tela_precos(client, db):
    with client.session_transaction() as s:
        s['usuario_id'] = 1
    assert client.post('/precos/reajuste', data={'entidade': 'G:7', 'pct': '7,5'}).get_json()['ok']
    assert ReajusteCliente.query.filter_by(entidade='G:7').one().fracao == pytest.approx(0.075)
    client.post('/precos/reajuste', data={'entidade': 'G:7', 'pct': '3'})
    assert ReajusteCliente.query.filter_by(entidade='G:7').one().fracao == pytest.approx(0.03)
    client.post('/precos/reajuste', data={'entidade': 'G:7', 'pct': ''})
    assert ReajusteCliente.query.count() == 0
    client.post('/precos/reajuste', data={'entidade': 'C:1', 'pct': '5'})
    client.post('/precos/reajuste', data={'entidade': '*', 'pct': ''})
    assert ReajusteCliente.query.count() == 0
    assert client.post('/precos/reajuste', data={'entidade': 'x', 'pct': '5'}).status_code == 400
    assert client.post('/precos/reajuste', data={'entidade': 'C:1', 'pct': '150'}).status_code == 400
