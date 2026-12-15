"""Trava contra envio duplicado (servidor) e o script de carregamento (tela)."""
import os

import pytest

from app import anti_duplo, create_app
from app.extensions import db as _db
from app.models import Unidade, Usuario


@pytest.fixture()
def app_trava():
    anti_duplo._vistos.clear()
    application = create_app(config_overrides={
        'SQLALCHEMY_DATABASE_URI': 'sqlite://', 'TESTING': True, 'WTF_CSRF_ENABLED': False,
        'ANTI_DUPLO_SEGUNDOS': 8,
    })
    with application.app_context():
        _db.create_all()
        usuario = Usuario(id=1, nome='teste')
        usuario.definir_senha('senha-sintetica')
        _db.session.add(usuario)
        _db.session.commit()
        yield application
        _db.session.remove()
        _db.drop_all()
    anti_duplo._vistos.clear()


def _logado(app):
    cliente = app.test_client()
    with cliente.session_transaction() as s:
        s['usuario_id'] = 1
    return cliente


def test_segundo_envio_igual_e_ignorado(app_trava):
    c = _logado(app_trava)
    dados = {'nome': 'Unidade Sintética', 'cidade': 'Piracicaba/SP'}
    c.post('/criar_unidade', data=dados, headers={'Referer': 'http://localhost/raizen'})
    r = c.post('/criar_unidade', data=dados, headers={'Referer': 'http://localhost/raizen'})
    assert Unidade.query.count() == 1
    assert r.status_code == 302 and r.headers['Location'].endswith('/raizen')
    with c.session_transaction() as s:
        assert any('segundo envio foi ignorado' in m for _, m in s['_flashes'])


def test_envios_diferentes_passam(app_trava):
    c = _logado(app_trava)
    c.post('/criar_unidade', data={'nome': 'A'})
    c.post('/criar_unidade', data={'nome': 'B'})
    assert Unidade.query.count() == 2


def test_janela_expira(app_trava, monkeypatch):
    c = _logado(app_trava)
    agora = [1000.0]
    monkeypatch.setattr(anti_duplo.time, 'monotonic', lambda: agora[0])
    c.post('/criar_unidade', data={'nome': 'A'})
    agora[0] += 9
    c.post('/criar_unidade', data={'nome': 'A'})
    assert Unidade.query.count() == 2


def test_redireciona_para_fora_nunca(app_trava):
    c = _logado(app_trava)
    c.post('/criar_unidade', data={'nome': 'A'})
    r = c.post('/criar_unidade', data={'nome': 'A'}, headers={'Referer': 'https://exemplo.com//mal'})
    assert r.headers['Location'] in ('/', 'http://localhost/')


def test_testes_comuns_sem_trava(client, app):
    with client.session_transaction() as s:
        s['usuario_id'] = 1
    client.post('/criar_unidade', data={'nome': 'A'})
    client.post('/criar_unidade', data={'nome': 'A'})
    assert Unidade.query.count() == 2


def test_script_de_carregamento_nas_telas(client):
    with client.session_transaction() as s:
        s['usuario_id'] = 1
    html = client.get('/importacao').get_data(as_text=True)
    assert 'carregando.js' in html and 'data-carregando="Importando' in html and 'data-download' in html
    assert 'carregando.js' in client.get('/login').get_data(as_text=True)
    raiz = os.path.dirname(os.path.dirname(__file__))
    js = open(os.path.join(raiz, 'static', 'carregando.js'), encoding='utf-8').read()
    assert 'Processando' in js and 'dataset.enviando' in js
