"""Tema claro/escuro: escolhido no navegador (cookie) e aplicado em todas as telas."""


def _logado(client):
    with client.session_transaction() as s:
        s['usuario_id'] = 1
    return client


def test_escuro_por_padrao(client):
    html = _logado(client).get('/').get_data(as_text=True)
    assert 'data-bs-theme="dark"' in html and 'data-tema="claro"' not in html
    assert 'id="tema-troca"' in html


def test_cookie_claro_aplica_tema(client):
    _logado(client).set_cookie('tema', 'claro')
    for url in ('/', '/precos', '/raizen', '/cobranca'):
        html = client.get(url).get_data(as_text=True)
        assert 'data-tema="claro"' in html and 'data-bs-theme="light"' in html, url


def test_login_respeita_tema(client):
    client.set_cookie('tema', 'claro')
    assert 'data-tema="claro"' in client.get('/login').get_data(as_text=True)


def test_valor_desconhecido_fica_escuro(client):
    _logado(client).set_cookie('tema', '"><script>')
    html = client.get('/').get_data(as_text=True)
    assert 'data-bs-theme="dark"' in html and '<script>"' not in html
