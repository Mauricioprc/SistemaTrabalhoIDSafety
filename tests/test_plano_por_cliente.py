"""Plano por cliente 2027: prioritários manuais, histórico por ano, "atrasada" automático e voltas seguras."""
from datetime import date, timedelta
from types import SimpleNamespace as NS

import pytest

from app.models import PlanoCliente, Prioritario
from app.services.planejamento import cache
from app.services.planejamento import plano_cliente as svc
from tests.test_planejamento_h import dados, logado  # noqa: F401  (fixtures)


def _acao(prazo, status):
    return NS(prazo=prazo, status=status)


def test_atrasada_e_automatica():
    hoje = date(2027, 3, 1)
    assert svc.atrasada(_acao(date(2027, 2, 28), 'planejado'), hoje)
    assert svc.atrasada(_acao(date(2027, 2, 28), 'em_andamento'), hoje)
    assert not svc.atrasada(_acao(date(2027, 2, 28), 'concluido'), hoje)
    assert not svc.atrasada(_acao(date(2027, 2, 28), 'cancelado'), hoje)
    assert not svc.atrasada(_acao(date(2027, 3, 1), 'planejado'), hoje)
    assert not svc.atrasada(_acao(None, 'planejado'), hoje)
    r = svc.resumo_acoes([_acao(date(2027, 1, 1), 'planejado'), _acao(None, 'planejado'), _acao(None, 'concluido')], hoje)
    assert r == {'total': 3, 'atrasadas': 1, 'abertas': 2, 'concluidas': 1, 'canceladas': 0}


def test_historico_por_ano_ate_o_corte():
    p = lambda d, v, g=1, c=10: NS(data=d, total_centavos=v, grupo_id=g, cliente_id=c)
    pedidos = [p(date(2024, 5, 1), 100), p(date(2025, 5, 1), 200), p(date(2025, 6, 1), 300),
               p(date(2026, 1, 1), 50), p(date(2026, 12, 20), 999), p(date(2025, 1, 1), 7, None, 11)]
    h = svc.historico(pedidos, {'G:1', 'C:11'}, [2024, 2025, 2026], date(2026, 12, 2))
    assert h['G:1'][2025] == {'centavos': 500, 'pedidos': 2}
    assert h['G:1'][2026] == {'centavos': 50, 'pedidos': 1}      # depois do corte não entra
    assert h['C:11'][2025] == {'centavos': 7, 'pedidos': 1}


def test_tela_usa_so_os_prioritarios_marcados(logado, db, dados):  # noqa: F811
    b = f'G:{dados["B"].id}'
    db.session.add(Prioritario(ano=2027, entidade=b, prioridade=1, criado_por='x'))
    db.session.commit()
    cache.recalcular()
    html = logado.get('/planejamento/plano-clientes').get_data(as_text=True)
    assert 'Grupo B' in html and 'Grupo A' not in html
    assert '1 <small class="pc-de">de 25</small>' in html
    assert 'Alta' in html and 'classe A de' not in html
    assert 'Volume caiu' in html                                  # B caiu 40%
    assert '2024' in html and '2025' in html and '2026 até 02/12' in html


def test_muda_prioridade_e_rejeita_valor_invalido(logado, db, dados):  # noqa: F811
    b = f'G:{dados["B"].id}'
    db.session.add(Prioritario(ano=2027, entidade=b, prioridade=2, criado_por='x'))
    db.session.commit()
    r = logado.post('/planejamento/plano-clientes/prioridade', data={'entidade': b, 'prioridade': '3'})
    assert r.status_code == 302 and r.headers['Location'].endswith(f'/planejamento/plano-clientes?e={b}')
    assert Prioritario.query.one().prioridade == 3
    assert logado.post('/planejamento/plano-clientes/prioridade', data={'entidade': b, 'prioridade': '9'}).status_code == 400
    assert logado.post('/planejamento/plano-clientes/prioridade', data={'entidade': 'G:999', 'prioridade': '1'}).status_code == 404


def test_status_rapido_e_atrasada_na_tela(logado, db, dados):  # noqa: F811
    a = f'G:{dados["A"].id}'
    acao = PlanoCliente(ano=2027, entidade=a, tipo='reter', descricao='Visitar compras', status='planejado',
                        prazo=date.today() - timedelta(days=3), criado_por='x')
    db.session.add(acao)
    db.session.commit()
    html = logado.get(f'/planejamento/plano-clientes?e={a}').get_data(as_text=True)
    assert 'Visitar compras' in html and '1 atrasada<' in html and 'is-atrasada' in html
    r = logado.post(f'/planejamento/plano-clientes/{acao.id}/status',
                    data={'status': 'concluido', 'voltar': '/planejamento/plano-clientes?vis=acoes'})
    assert r.headers['Location'].endswith('/planejamento/plano-clientes?vis=acoes')
    db.session.refresh(acao)
    assert acao.status == 'concluido' and acao.atualizado_por == 'teste'
    assert '0 atrasadas' in logado.get('/planejamento/plano-clientes').get_data(as_text=True)
    assert logado.post(f'/planejamento/plano-clientes/{acao.id}/status', data={'status': 'x'}).status_code == 400
    r = logado.post(f'/planejamento/plano-clientes/{acao.id}/status', data={'status': 'planejado', 'voltar': 'https://mal.com/'})
    assert r.headers['Location'].endswith(f'/planejamento/plano-clientes?e={a}')


def test_todas_as_acoes_inclui_quem_nao_e_prioritario(logado, db, dados):  # noqa: F811
    db.session.add(Prioritario(ano=2027, entidade=f'G:{dados["A"].id}', prioridade=2, criado_por='x'))
    db.session.add(PlanoCliente(ano=2027, entidade=f'G:{dados["C"].id}', tipo='recuperar', descricao='Reconquistar C',
                                status='planejado', criado_por='x'))
    db.session.commit()
    html = logado.get('/planejamento/plano-clientes?vis=acoes').get_data(as_text=True)
    assert 'Reconquistar C' in html and 'não é prioritário' in html
    det = logado.get(f'/planejamento/plano-clientes?e=G:{dados["C"].id}').get_data(as_text=True)
    assert 'Grupo C' in det and 'Reconquistar C' in det


def test_nova_acao_volta_para_o_cliente(logado, dados):  # noqa: F811
    a = f'G:{dados["A"].id}'
    r = logado.post('/planejamento/plano-clientes/nova', data={
        'entidade': a, 'descricao': 'X', 'tipo': 'reter', 'status': 'planejado', 'voltar': f'/planejamento/plano-clientes?e={a}'})
    assert r.headers['Location'].endswith(f'/planejamento/plano-clientes?e={a}')
    acao = PlanoCliente.query.one()
    r = logado.post(f'/planejamento/plano-clientes/{acao.id}/excluir')
    assert r.headers['Location'].endswith(f'/planejamento/plano-clientes?e={a}')


@pytest.mark.parametrize('url', ['/planejamento/plano-clientes', '/planejamento/plano-clientes?vis=acoes'])
def test_tela_abre_sem_dados(logado, url):  # noqa: F811
    assert logado.get(url).status_code == 200
