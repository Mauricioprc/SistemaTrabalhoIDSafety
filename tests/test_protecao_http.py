import re

import pytest


def test_csrf_login_e_operacao(app, client):
    app.config['WTF_CSRF_ENABLED'] = True
    assert client.post('/login', data={'usuario': 'teste'}).status_code == 400
    resposta = client.get('/login')
    token = re.search(rb'name="csrf_token" value="([^"]+)"', resposta.data)[1].decode()
    resposta = client.post('/login', data={'usuario': 'teste', 'senha': 'senha-sintetica',
                                          'csrf_token': token})
    assert resposta.status_code == 302
    cookie = resposta.headers['Set-Cookie']
    assert all(atributo in cookie for atributo in ('Secure', 'HttpOnly', 'SameSite=Lax'))
    assert client.post('/criar_unidade', data={'csrf_token': token}).status_code == 400
    resposta = client.get('/raizen')
    token = re.search(rb'name="csrf_token" value="([^"]+)"', resposta.data)[1].decode()
    assert client.post('/criar_unidade', data={'nome': 'Teste', 'csrf_token': token}).status_code == 302


@pytest.mark.parametrize('path', [
    '/marcar_cobrado/1', '/concluir_pedido/1', '/excluir_unidade/1', '/logout',
])
def test_get_nao_executa_mutacao(client, path):
    with client.session_transaction() as sessao:
        sessao['usuario_id'] = 1
    assert client.get(path).status_code == 405


@pytest.mark.parametrize('destino, esperado', [
    ('/cobranca?filtro=parada_0_15', '/cobranca?filtro=parada_0_15'), ('//externo.example', '/'),
    ('https://externo.example', '/'), ('/\\externo.example', '/'),
    ('/%2fexterno.example', '/'), ('/%0a/externo.example', '/'),
])
def test_destino_pos_login(client, destino, esperado):
    resposta = client.post('/login', query_string={'next': destino},
                           data={'usuario': 'teste', 'senha': 'senha-sintetica'})
    assert resposta.location == esperado


def test_limite_persiste_entre_clientes(app, client):
    app.config['LOGIN_MAX_TENTATIVAS'] = 2
    for navegador in (client, app.test_client()):
        assert navegador.post('/login', data={'usuario': 'teste', 'senha': 'errada'}).status_code == 200
    resposta = client.post('/login', data={'usuario': 'teste', 'senha': 'senha-sintetica'})
    assert resposta.status_code == 429
    assert int(resposta.headers['Retry-After']) > 0
