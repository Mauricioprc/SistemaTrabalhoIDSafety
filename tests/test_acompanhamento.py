"""Acompanhamento: meta aprovada x realizado, só meses fechados no acumulado, mês parcial sem projeção."""
from datetime import date, timedelta

import pytest

from app.models import MetaAprovada, PlanoCliente
from app.services.planejamento import acompanhamento as svc
from app.services.planejamento.base import Pedido
from tests.test_planejamento_h import dados, logado  # noqa: F401  (fixtures)


def _p(d, total, grupo=1, cliente=10, imposto=0):
    return Pedido(id=hash((d, total, grupo, cliente)), data=d, cliente_id=cliente, grupo_id=grupo,
                  total_centavos=total, imposto_centavos=imposto)


def _meta(**extra):
    mensal = {str(m): 100_000 for m in range(1, 13)}
    base = {'ano': 2027, 'cenario': 'realista', 'versao': 1, 'unidade': 'sem_imposto', 'fator_imposto': 0.1,
            'novos_mensal': {str(m): 0 for m in range(1, 13)}, 'pedidos_meta': 120,
            'pedidos_mensal': {str(m): 10 for m in range(1, 13)},
            'linhas': [{'entidade': 'G:1', 'classe_plano': 'ativo', 'prioritario': True, 'meta': 1_200_000,
                        'pedidos_meta': 120, 'mensal': mensal},
                       {'entidade': 'G:2', 'classe_plano': 'ativo', 'prioritario': False, 'meta': 120_000,
                        'pedidos_meta': 12, 'mensal': {str(m): 10_000 for m in range(1, 13)}},
                       {'entidade': 'G:3', 'classe_plano': 'perdido', 'prioritario': False, 'meta': 0,
                        'pedidos_meta': 0, 'mensal': {str(m): 0 for m in range(1, 13)}}]}
    return base | extra


def test_acumulado_so_meses_fechados_com_imposto_em_destaque():
    pedidos = [_p(date(2027, 1, 10), 88_000, imposto=8_000), _p(date(2027, 1, 20), 22_000, imposto=2_000),   # jan: 100 mil sem imposto
               _p(date(2027, 2, 5), 55_000, imposto=5_000),                                                    # fev parcial
               _p(date(2027, 2, 6), 50_000, grupo=2, cliente=20),                                             # depois do corte: fora
               _p(date(2027, 1, 15), 30_000, grupo=2, cliente=20),                                            # G:2 30 mil x meta 10 mil
               _p(date(2027, 1, 3), 7_000, grupo=None, cliente=99),                                           # cliente novo
               _p(date(2027, 1, 4), 9_000, grupo=3, cliente=30)]                                              # perdido que voltou
    r = svc.montar(_meta(), pedidos, date(2027, 2, 5))
    k = r['cards']
    assert k['meses_fechados'] == 1 and r['parcial'] == 2 and r['ultimo_fechado'] == 1
    assert k['acumulado']['meta'] == 121_000                       # (100 mil + 10 mil) x 1,1
    assert k['acumulado']['real'] == 88_000 + 22_000 + 30_000 + 7_000 + 9_000
    assert k['parcial'] == {'mes': 2, 'dia': 5, 'real': 55_000, 'meta': 121_000, 'fracao': 55_000 / 121_000}
    assert k['pedidos']['real'] == 5 and k['pedidos']['meta'] == 10
    prio = r['prioritarios'][0]
    assert prio['entidade'] == 'G:1' and prio['desvio'] == 0      # sem imposto: 100 mil x 100 mil
    assert prio['real'] == 110_000 and prio['meta'] == 110_000 and prio['pedidos'] == 2 and prio['pedidos_meta'] == 10
    tipos = {f['entidade']: f['tipo'] for f in r['fora']}
    assert tipos == {'C:99': 'novo', 'G:3': 'voltou', 'G:2': 'cresceu'}
    assert r['meses'][1]['estado'] == 'parcial' and r['meses'][2]['real'] is None


def test_nada_fechado_ainda():
    r = svc.montar(_meta(), [], date(2026, 12, 2))
    assert r['cards']['meses_fechados'] == 0 and r['parcial'] is None
    assert all(m['estado'] == 'futuro' and m['real'] is None for m in r['meses'])
    assert r['meta_ano'] == 1_452_000                               # (1,2 mi + 120 mil) x 1,1


def test_meta_antiga_com_ipi_compara_pelo_total():
    dados_antigos = _meta()
    dados_antigos.pop('unidade')
    r = svc.montar(dados_antigos, [_p(date(2027, 1, 10), 110_000, imposto=10_000)], date(2027, 1, 31))
    assert r['cards']['acumulado']['meta'] == 110_000 and r['prioritarios'][0]['desvio'] == pytest.approx(0.1)


def test_cores():
    assert (svc.cor_desvio(0.01), svc.cor_desvio(-0.1), svc.cor_desvio(-0.2), svc.cor_desvio(None)) == ('ok', 'atencao', 'critico', '')


def test_tela_sem_meta_aprovada(logado, dados):  # noqa: F811
    html = logado.get('/planejamento/acompanhamento').get_data(as_text=True)
    assert 'Ainda não há meta de 2027 aprovada' in html


def test_tela_com_meta_aprovada(logado, db, app, dados):  # noqa: F811
    app.config['ANO_PLANEJAMENTO'] = 2026
    a = f'G:{dados["A"].id}'
    meta = _meta(ano=2026)
    meta['linhas'][0]['entidade'] = a
    db.session.add(MetaAprovada(ano=2026, cenario='realista', versao=1, aprovada_por='Reis', corte=date(2026, 1, 1),
                                meta_total_centavos=1_320_000, dados=meta))
    db.session.add(PlanoCliente(ano=2026, entidade=a, tipo='reter', descricao='Visitar compras', status='planejado',
                                prazo=date.today() - timedelta(days=4), criado_por='x'))
    db.session.commit()
    html = logado.get('/planejamento/acompanhamento').get_data(as_text=True)
    assert 'versão 1' in html and 'Grupo A' in html and 'Visitar compras' in html and '4 dias de atraso' in html
    assert 'Clientes prioritários (1)' in html and 'cliente novo' not in html.split('Fora do plano')[0]
    assert logado.get('/planejamento/acompanhamento?cenario=x').status_code == 404
