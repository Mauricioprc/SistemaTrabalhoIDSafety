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


# --- menu lateral recolhível ---

def test_menu_aberto_por_padrao_com_botao_de_recolher(client):
    html = _logado(client).get('/').get_data(as_text=True)
    assert 'id="menu-recolher"' in html and 'data-menu="recolhido"' not in html
    assert 'aria-label="Recolher menu"' in html


def test_cookie_recolhido_lembra_o_menu_em_todas_as_telas(client):
    _logado(client).set_cookie('menu', 'recolhido')
    for url in ('/', '/precos', '/raizen', '/cobranca'):
        html = client.get(url).get_data(as_text=True)
        assert 'data-menu="recolhido"' in html and 'aria-label="Expandir menu"' in html, url


def test_menu_valor_desconhecido_fica_aberto(client):
    _logado(client).set_cookie('menu', '"><script>')
    html = client.get('/').get_data(as_text=True)
    assert 'data-menu="recolhido"' not in html and '<script>"' not in html
