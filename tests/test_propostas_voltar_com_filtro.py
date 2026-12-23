"""Lista de propostas pendentes -> detalhe do cliente -> voltar mantém o
filtro de dias, a busca e a ordenação (antes o "voltar" caía na lista sem
filtro e o usuário tinha que filtrar de novo)."""
import html

from tests.conftest import cria_cliente, cria_proposta, dias_atras


def _logar(client):
    with client.session_transaction() as sess:
        sess['usuario_id'] = 1


def _cliente_parado(db):
    cliente = cria_cliente(db, cnpj='71000000000191')
    cria_proposta(db, cliente, data_criacao_proposta=dias_atras(90))
    db.session.commit()
    return cliente


def test_lista_filtrada_leva_o_filtro_no_link_do_cliente(client, db):
    cliente = _cliente_parado(db)
    _logar(client)

    pagina = html.unescape(client.get('/cobranca?filtro=parada_60_mais&q=Teste&ordenar=valor').get_data(as_text=True))

    link = f'/cliente/{cliente.id}/propostas?'
    assert link in pagina
    trecho = pagina[pagina.index(link):pagina.index(link) + 120]
    assert 'filtro=parada_60_mais' in trecho and 'q=Teste' in trecho and 'ordenar=valor' in trecho


def test_lista_sem_filtro_nao_suja_o_link(client, db):
    cliente = _cliente_parado(db)
    _logar(client)

    pagina = client.get('/cobranca').get_data(as_text=True)

    assert f'href="/cliente/{cliente.id}/propostas"' in pagina


def test_voltar_do_detalhe_preserva_filtro_busca_e_ordem(client, db):
    cliente = _cliente_parado(db)
    _logar(client)

    pagina = html.unescape(client.get(
        f'/cliente/{cliente.id}/propostas?filtro=parada_60_mais&q=Raízen&ordenar=valor').get_data(as_text=True))

    voltar = pagina.split('class="pp-voltar"')[0].rsplit('href="', 1)[1].split('"')[0]
    assert voltar.startswith('/cobranca?')
    assert 'filtro=parada_60_mais' in voltar and 'ordenar=valor' in voltar and 'q=Ra%C3%ADzen' in voltar


def test_voltar_do_detalhe_sem_filtro_vai_para_lista_limpa(client, db):
    cliente = _cliente_parado(db)
    _logar(client)

    pagina = client.get(f'/cliente/{cliente.id}/propostas').get_data(as_text=True)

    assert '<a href="/cobranca" class="pp-voltar">' in pagina


def test_voltar_nao_aceita_endereco_externo(client, db):
    cliente = _cliente_parado(db)
    _logar(client)

    pagina = html.unescape(client.get(
        f'/cliente/{cliente.id}/propostas?filtro=https://mal.com/x').get_data(as_text=True))

    voltar = pagina.split('class="pp-voltar"')[0].rsplit('href="', 1)[1].split('"')[0]
    assert voltar.startswith('/cobranca?')


def test_marcar_ok_no_detalhe_volta_para_o_detalhe_com_o_filtro(client, db):
    cliente = _cliente_parado(db)
    proposta = cliente.propostas[0]
    _logar(client)
    detalhe = f'http://localhost/cliente/{cliente.id}/propostas?filtro=parada_60_mais'

    resposta = client.post(f'/proposta/{proposta.id}/status/Ok', headers={'Referer': detalhe})

    assert resposta.status_code == 302
    assert resposta.headers['Location'].endswith(f'/cliente/{cliente.id}/propostas?filtro=parada_60_mais')
