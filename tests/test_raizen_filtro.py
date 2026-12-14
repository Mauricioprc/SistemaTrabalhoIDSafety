"""Filtros da lista Raízen e pedidos do detalhe da unidade."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

from app.models import Pedido, Unidade
from tests.conftest import cria_cliente, cria_proposta


def cria_unidade(db, nome, cnpj, cidade='Cidade Teste'):
    u = Unidade(nome=nome, cnpj=cnpj, cidade=cidade)
    db.session.add(u)
    db.session.flush()
    return u


def cria_pedido(db, unidade, status='Pendente'):
    p = Pedido(arquivo=f'pedido-{unidade.id}-{status}.pdf', unidade_id=unidade.id, status=status,
               data_upload=date.today())
    db.session.add(p)
    db.session.flush()
    return p


def _login(client):
    with client.session_transaction() as sess:
        sess['usuario_id'] = 1


# --- /raizen (lista) ---

def test_raizen_sem_filtro_mostra_todas_unidades(client, db):
    cria_unidade(db, 'Unidade A', '10000000000191')
    cria_unidade(db, 'Unidade B', '10000000000272')
    db.session.commit()
    _login(client)

    resposta = client.get('/raizen')
    corpo = resposta.get_data(as_text=True)
    assert 'Unidade A' in corpo
    assert 'Unidade B' in corpo


def test_raizen_filtro_pedidos_mostra_so_unidade_com_pedido_pendente(client, db):
    com_pedido = cria_unidade(db, 'Unidade Com Pedido', '10000000000353')
    cria_pedido(db, com_pedido, status='Pendente')
    sem_pedido = cria_unidade(db, 'Unidade Sem Pedido', '10000000000434')
    db.session.commit()
    _login(client)

    resposta = client.get('/raizen?filtro=pedidos')
    corpo = resposta.get_data(as_text=True)
    assert f'/unidade/{com_pedido.id}"' in corpo
    # A unidade sem pedido pendente não deve aparecer como CARD — ela ainda
    # aparece como <option> no modal "Lançar Pedido" (comportamento
    # intencional, ver test_raizen_modal_lancar_pedido_...), então checamos
    # especificamente o link do card, não o nome cru.
    assert f'/unidade/{sem_pedido.id}"' not in corpo


def test_raizen_filtros_antigos_de_proposta_caem_em_todas(client, db):
    unidade = cria_unidade(db, 'Unidade com pedidos', '10000000000515')
    cria_pedido(db, unidade)
    outra = cria_unidade(db, 'Outra unidade', '10000000000606')
    db.session.commit()
    _login(client)

    for filtro in ('propostas', 'ambos'):
        resposta = client.get('/raizen', query_string={'filtro': filtro})
        corpo = resposta.get_data(as_text=True)
        assert f'/unidade/{unidade.id}"' in corpo
        assert f'/unidade/{outra.id}"' in corpo
        assert 'Filtros de proposta' not in corpo


def test_raizen_filtro_invalido_cai_em_todas(client, db):
    cria_unidade(db, 'Unidade Qualquer', '10000000000930')
    db.session.commit()
    _login(client)

    resposta = client.get('/raizen?filtro=lixo')
    assert resposta.status_code == 200
    assert 'Unidade Qualquer' in resposta.get_data(as_text=True)


def test_raizen_modal_lancar_pedido_lista_todas_unidades_mesmo_com_filtro_ativo(client, db):
    """O select do modal 'Lançar Pedido' não pode ficar restrito às unidades
    visíveis no filtro — senão não dá pra lançar pedido pra quem sumiu da tela."""
    com_pedido = cria_unidade(db, 'Unidade Visivel No Filtro', '10000000001011')
    cria_pedido(db, com_pedido, status='Pendente')
    fora_do_filtro = cria_unidade(db, 'Unidade Fora Do Filtro', '10000000001092')
    db.session.commit()
    _login(client)

    resposta = client.get('/raizen?filtro=pedidos')
    corpo = resposta.get_data(as_text=True)
    # A unidade sem pedido pendente não aparece como card, mas precisa
    # continuar como opção no <select> do modal de lançar pedido.
    assert f'value="{fora_do_filtro.id}">Unidade Fora Do Filtro' in corpo


# --- /unidade/<id> (detalhe) ---

def test_detalhe_unidade_mostra_so_pedidos_mesmo_com_filtro_antigo(client, db):
    cnpj = '10000000001173'
    unidade = cria_unidade(db, 'Unidade Detalhe', cnpj)
    for status in ('Pendente', 'Cobrado', 'Concluído'):
        cria_pedido(db, unidade, status=status)
    cliente = cria_cliente(db, cnpj=cnpj)
    cria_proposta(db, cliente, numero_proposta='PROPOSTA-COMERCIAL-999')
    db.session.commit()
    _login(client)

    for filtro in ('', 'pedidos', 'propostas', 'ambos'):
        resposta = client.get(f'/unidade/{unidade.id}', query_string={'filtro': filtro})
        assert resposta.status_code == 200
        corpo = resposta.get_data(as_text=True)
        assert 'Pedidos pendentes (1)' in corpo
        assert 'Aguardando retorno (1)' in corpo
        assert 'Data da cobrança não registrada' in corpo
        assert 'Histórico recente (1)' in corpo
        assert 'PROPOSTA-COMERCIAL-999' not in corpo


def test_ja_cobrei_registra_a_data_e_mostra_no_detalhe(client, db):
    unidade = cria_unidade(db, 'Unidade Cobrança', '10000000001578')
    pedido = cria_pedido(db, unidade)
    db.session.commit()
    _login(client)

    detalhe = f'/unidade/{unidade.id}'
    resposta = client.post(f'/marcar_cobrado/{pedido.id}', headers={'Referer': detalhe}, follow_redirects=True)
    assert resposta.status_code == 200
    assert pedido.status == 'Cobrado'
    assert pedido.data_cobranca == datetime.now(ZoneInfo('America/Sao_Paulo')).date()
    assert f'Cobrado em <time datetime="{pedido.data_cobranca.isoformat()}">' in resposta.get_data(as_text=True)

    pedido.data_cobranca = date(2025, 12, 15)
    db.session.commit()
    client.post(f'/marcar_cobrado/{pedido.id}')
    assert pedido.data_cobranca == date(2025, 12, 15)


def test_pdf_pedido_exige_login_e_preserva_arquivo_legado(app, client, db, tmp_path):
    app.static_folder = str(tmp_path / 'static')
    destino = tmp_path / 'privado'
    app.config['PASTA_PDFS'] = str(destino)
    unidade = cria_unidade(db, 'Unidade PDF', '10000000001659')
    pedido = cria_pedido(db, unidade)
    db.session.commit()

    origem = tmp_path / 'static' / 'pedidos_pdfs'
    origem.mkdir(parents=True)
    conteudo = b'%PDF-1.7\nArquivo ficticio de teste\n'
    (origem / pedido.arquivo).write_bytes(conteudo)

    url = f'/pedido/{pedido.id}/pdf'
    resposta = client.get(url)
    assert resposta.status_code == 302
    assert resposta.location.startswith('/login?')
    assert client.get(f'/static/pedidos_pdfs/{pedido.arquivo}').status_code == 404

    runner = app.test_cli_runner()
    assert runner.invoke(args=['mover-pdfs-pedidos']).exit_code == 0
    assert runner.invoke(args=['mover-pdfs-pedidos']).exit_code == 0
    assert not (origem / pedido.arquivo).exists()

    _login(client)
    resposta = client.get(url)
    assert resposta.status_code == 200
    assert resposta.mimetype == 'application/pdf'
    assert resposta.cache_control.no_store
    assert resposta.data == conteudo


def test_upload_pdf_com_mesmo_nome_preserva_ambos(app, client, db, tmp_path):
    from io import BytesIO

    app.config['PASTA_PDFS'] = str(tmp_path / 'privado')
    unidade = cria_unidade(db, 'Unidade Upload', '10000000001730')
    db.session.commit()
    _login(client)

    conteudos = [b'%PDF-1.7\nPrimeiro', b'%PDF-1.7\nSegundo']
    for conteudo in conteudos:
        resposta = client.post('/lancar_pedido', data={
            'unidade_id': str(unidade.id),
            'arquivo': (BytesIO(conteudo), '123.pdf'),
        })
        assert resposta.status_code == 302

    pedidos = Pedido.query.order_by(Pedido.id).all()
    assert len(pedidos) == 2
    assert [pedido.numero for pedido in pedidos] == ['123', '123']
    assert [client.get(f'/pedido/{pedido.id}/pdf').data for pedido in pedidos] == conteudos


# --- menu lateral ---

def test_menu_lateral_tem_raizen_e_marca_ativo(client, db):
    _login(client)
    painel = client.get('/').get_data(as_text=True)
    assert 'href="/raizen"' in painel
    assert 'Raízen: pendentes' in painel

    u = cria_unidade(db, 'Unidade Menu', '')
    db.session.commit()
    detalhe = client.get(f'/unidade/{u.id}').get_data(as_text=True)
    assert 'aria-current="page"' in detalhe.split('href="/raizen"')[1][:40]


def test_raizen_sem_cnpj_mostra_traco(client, db):
    cria_unidade(db, 'Unidade Sem CNPJ', None)
    db.session.commit()
    _login(client)
    corpo = client.get('/raizen').get_data(as_text=True)
    assert 'CNPJ: None' not in corpo


def test_mensagem_de_cobranca_lista_pedido_sem_data_de_envio(client, db):
    unidade = cria_unidade(db, 'Unidade Mensagem', '10000000001740')
    pedido = cria_pedido(db, unidade)
    db.session.commit()
    _login(client)

    corpo = client.get(f'/unidade/{unidade.id}').get_data(as_text=True)
    inicio = corpo.index('id="mensagem-pedidos"')
    mensagem = corpo[inicio:corpo.index('</textarea>', inicio)]
    assert f'• Pedido nº {pedido.numero}\n' in mensagem
    assert 'enviado em' not in corpo
    assert 'Poderiam confirmar o número da proposta correspondente a cada pedido? Assim podemos dar andamento.' in mensagem
    assert 'houve algum retorno' not in corpo


# --- busca pelo número do pedido de compra (nome do PDF) ---

def _cria_pedido_arquivo(db, unidade, arquivo, status='Pendente'):
    p = Pedido(arquivo=arquivo, unidade_id=unidade.id, status=status, data_upload=date.today())
    db.session.add(p)
    db.session.flush()
    return p


def test_raizen_busca_pelo_numero_do_pedido_no_nome_do_arquivo(client, db):
    alvo = cria_unidade(db, 'Usina Alvo', '10000000000515')
    _cria_pedido_arquivo(db, alvo, '3f2a9c1e0b7d4e6f8a1b2c3d4e5f6a7b/4500987654.pdf')
    outra = cria_unidade(db, 'Usina Outra', '10000000000606')
    _cria_pedido_arquivo(db, outra, 'aaaabbbbccccddddeeeeffff00001111/4500111222.pdf')
    db.session.commit()
    _login(client)

    corpo = client.get('/raizen?q=4500987654').get_data(as_text=True)
    assert f'/unidade/{alvo.id}"' in corpo
    assert f'/unidade/{outra.id}"' not in corpo
    assert 'Pedido nº 4500987654' in corpo


def test_raizen_busca_pedido_com_prefixo_e_parte_do_numero(client, db):
    alvo = cria_unidade(db, 'Usina Prefixo', '10000000000787')
    _cria_pedido_arquivo(db, alvo, 'abc123/PO_4500.555.333_Raizen.pdf', status='Cobrado')
    db.session.commit()
    _login(client)

    # Parte do número, e o número sem os pontos que estão no nome do arquivo.
    for termo in ('555333', '4500555333', 'po_4500'):
        corpo = client.get(f'/raizen?q={termo}').get_data(as_text=True)
        assert f'/unidade/{alvo.id}"' in corpo, termo


def test_raizen_busca_nao_casa_com_a_pasta_aleatoria_do_arquivo(client, db):
    u = cria_unidade(db, 'Usina Pasta', '10000000000868')
    _cria_pedido_arquivo(db, u, '99887766554433221100ffeeddccbbaa/4500000001.pdf')
    db.session.commit()
    _login(client)

    corpo = client.get('/raizen?q=99887766').get_data(as_text=True)
    assert f'/unidade/{u.id}"' not in corpo


def test_raizen_busca_texto_nao_traz_unidade_sem_cnpj(client, db):
    sem_cnpj = cria_unidade(db, 'Unidade Sem Cnpj', '')
    db.session.commit()
    _login(client)

    corpo = client.get('/raizen?q=Inexistente').get_data(as_text=True)
    assert f'/unidade/{sem_cnpj.id}"' not in corpo


def test_raizen_busca_por_pedido_respeita_filtro_de_pendencia(client, db):
    u = cria_unidade(db, 'Usina Concluida', '10000000000949')
    _cria_pedido_arquivo(db, u, 'pasta/4500777888.pdf', status='Concluído')
    db.session.commit()
    _login(client)

    corpo = client.get('/raizen?q=4500777888').get_data(as_text=True)
    assert f'/unidade/{u.id}"' in corpo
    corpo = client.get('/raizen?q=4500777888&filtro=pedidos').get_data(as_text=True)
    assert f'/unidade/{u.id}"' not in corpo
