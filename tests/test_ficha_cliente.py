"""Ficha única do cliente/grupo (Resumo, Vendas, Preço, Propostas, Ações) e menu em três grupos. Só dados sintéticos."""
from app.models import Cliente, PlanoCliente
from app.services import ficha
from app.services.planejamento import cache
from tests.conftest import cria_cliente
from tests.test_planejamento_h import dados, logado  # noqa: F401  (fixtures)


def _cache():
    linha = cache.recalcular('teste')
    return linha.dados['bi'], linha.dados['nomes']


def test_ficha_do_grupo_abre_com_as_cinco_abas(logado, app, dados):
    _cache()
    html = logado.get(f'/ficha/G:{dados["A"].id}').get_data(as_text=True)
    assert 'Grupo A' in html
    for aba in ('#resumo', '#vendas', '#preco', '#propostas', '#acoes'):
        assert f'href="{aba}"' in html
    assert 'Últimos 24 meses' in html and 'O que olhar' in html
    assert 'Por unidade (CNPJ)' in html and 'Cliente A' in html
    # a proposta pendente do cliente do grupo aparece, com o link para a cobrança
    assert 'P-A' in html
    cliente_a = Cliente.query.filter_by(razao_social='Cliente A').one()
    assert f'/cliente/{cliente_a.id}/propostas' in html


def test_queda_por_preco_aparece_no_que_olhar(logado, app, dados):
    bi, nomes = _cache()
    cliente_b = Cliente.query.filter_by(razao_social='Cliente B').one()
    f = ficha.montar(f'C:{cliente_b.id}', bi, nomes, 2027)
    ponte = f['vendas']['ponte']
    # B fez 1 pedido por mês nos dois anos, mas de R$ 500 caiu para R$ 300: a queda é toda de preço.
    assert ponte['total'] == 11 * (30000 - 50000)
    assert ponte['volume'] == 0 and ponte['preco'] == ponte['total']
    assert any(a['titulo'] == 'A queda vem do preço ou do mix' for a in f['alertas'])
    assert f['risco']['motivo'] == 'queda'
    html = logado.get(f'/ficha/C:{cliente_b.id}').get_data(as_text=True)
    assert 'Em risco: comprando menos' in html
    assert 'A queda vem do preço ou do mix' in html


def test_queda_por_volume_e_unidade_parada(app, db, dados):
    """Grupo C: o único CNPJ parou em junho de 2025, então a queda é de volume e a unidade aparece como parada."""
    bi, nomes = _cache()
    f = ficha.montar(f'G:{dados["C"].id}', bi, nomes, 2027)
    assert f['vendas']['ponte']['volume'] == f['vendas']['ponte']['total'] < 0
    titulos = [a['titulo'] for a in f['alertas']]
    assert 'A queda é de volume, não de preço' in titulos
    assert 'Cliente C parou' in titulos
    assert len(f['alertas']) <= ficha.MAX_ALERTAS


def test_mes_em_andamento_fica_sem_variacao_e_meses_futuros_vazios(app, dados):
    bi, nomes = _cache()
    f = ficha.montar(f'G:{dados["A"].id}', bi, nomes, 2027)
    meses = f['vendas']['meses']
    assert meses[11]['parcial'] is True          # corte 02/12/2026
    assert meses[10]['atual'] == 100000 and meses[10]['anterior'] == 100000
    assert sum(f['vendas']['serie']) > 0 and len(f['vendas']['serie']) == 24


def test_endereco_antigo_leva_para_a_ficha(logado, app, dados):
    cliente_a = Cliente.query.filter_by(razao_social='Cliente A').one()
    resposta = logado.get(f'/cliente/{cliente_a.id}')
    assert resposta.status_code == 302
    assert resposta.headers['Location'].endswith(f'/ficha/C:{cliente_a.id}')


def test_ficha_abre_sem_calculo_e_sem_pedidos(logado, app, db):
    cliente = cria_cliente(db, '55555555000155', 'Sem Pedido LTDA')
    db.session.commit()
    resposta = logado.get(f'/ficha/C:{cliente.id}')
    assert resposta.status_code == 200
    assert 'Sem Pedido LTDA' in resposta.get_data(as_text=True)


def test_ficha_inexistente_ou_invalida_da_404(logado, app, dados):
    for url in ('/ficha/G:999999', '/ficha/C:999999', '/ficha/X:1', '/ficha/C:abc', '/ficha/G:'):
        assert logado.get(url).status_code == 404, url


def test_ficha_exige_login(client, app, dados):
    resposta = client.get(f'/ficha/G:{dados["A"].id}')
    assert resposta.status_code in (302, 401)


def test_nome_do_cliente_e_escapado(logado, app, db):
    cliente = cria_cliente(db, '66666666000166', 'Cia <script>alert(1)</script>')
    db.session.commit()
    html = logado.get(f'/ficha/C:{cliente.id}').get_data(as_text=True)
    assert '<script>alert(1)</script>' not in html


def test_nova_acao_pela_ficha_volta_para_a_ficha(logado, app, db, dados):
    _cache()
    entidade = f'G:{dados["A"].id}'
    resposta = logado.post('/planejamento/plano-clientes/nova', data={
        'entidade': entidade, 'descricao': 'Visitar a matriz', 'tipo': 'reter', 'status': 'planejado',
        'voltar': f'/ficha/{entidade}#acoes'})
    assert resposta.status_code == 302
    assert resposta.headers['Location'].endswith(f'/ficha/{entidade}#acoes')
    assert PlanoCliente.query.filter_by(entidade=entidade).one().descricao == 'Visitar a matriz'
    assert 'Visitar a matriz' in logado.get(f'/ficha/{entidade}').get_data(as_text=True)


def test_voltar_de_fora_da_ficha_e_ignorado(logado, app, dados):
    resposta = logado.post('/planejamento/plano-clientes/nova', data={
        'entidade': f'G:{dados["A"].id}', 'descricao': 'X', 'tipo': 'reter', 'status': 'planejado',
        'voltar': 'https://mal.com/ficha/G:1#acoes'})
    assert '/planejamento/plano-clientes' in resposta.headers['Location']


def test_cnpj_com_grupo_usa_preco_e_acoes_do_grupo(app, dados):
    bi, nomes = _cache()
    cliente_a = Cliente.query.filter_by(razao_social='Cliente A').one()
    f = ficha.montar(f'C:{cliente_a.id}', bi, nomes, 2027)
    assert f['entidade_plano'] == f'G:{dados["A"].id}'
    assert f['preco_do_grupo'] and f['acoes_do_grupo']


def test_listas_levam_para_a_ficha(logado, app, dados):
    _cache()
    html = logado.get('/clientes').get_data(as_text=True)
    assert f'/ficha/G:{dados["A"].id}' in html
    html = logado.get('/clientes?nivel=cnpj').get_data(as_text=True)
    assert '/ficha/C:' in html


def test_menu_em_tres_grupos_e_importar_no_rodape(logado, app):
    html = logado.get('/').get_data(as_text=True)
    for secao in ('Dia a dia', 'Análise', 'Oportunidades', 'Plano por cliente', 'Metas'):
        assert secao in html
    principal, rodape = html.split('aria-label="Sistema"', 1)
    assert 'Importar relatórios' in rodape.split('</nav>')[0]
    assert 'Cronograma' not in principal.split('aria-label="Menu principal"', 1)[1]
    assert 'Conferência' not in principal.split('aria-label="Menu principal"', 1)[1]


def test_importar_e_conferencia_tem_abas(logado, app):
    for url in ('/importacao', '/conferencia'):
        html = logado.get(url).get_data(as_text=True)
        assert 'href="/conferencia"' in html and 'href="/importacao"' in html


def test_cnpj_parado_sem_termometro_tambem_aparece(app, dados):
    """Sem retenção importada, o CNPJ que parou ainda aparece no O que olhar pelos dias sem pedido."""
    bi, nomes = _cache()
    cliente_c = Cliente.query.filter_by(razao_social='Cliente C').one()
    f = ficha.montar(f'C:{cliente_c.id}', bi, nomes, 2027)
    if f['risco'] is None:
        assert any(a['titulo'].startswith('Sem pedido há') for a in f['alertas'])
    else:
        assert f['alertas'][0]['titulo'] == 'Parou de comprar'


def test_unidades_do_grupo_mostram_cnpj_e_cidade(logado, app, db, dados):
    from app.models import Unidade
    _cache()
    clientes = Cliente.query.filter_by(grupo_id=dados['A'].id).order_by(Cliente.id).all()
    clientes[0].cidade, clientes[0].uf = 'Piracicaba', 'SP'
    if len(clientes) > 1:
        clientes[1].cidade = None
        c = clientes[1].cnpj
        # sem cidade no cadastro: usa a cidade da unidade da tela Raízen com o mesmo CNPJ (pontuado lá)
        db.session.add(Unidade(nome='Unidade X', cnpj=f'{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}', cidade='Jaú'))
    db.session.commit()
    html = logado.get(f'/ficha/G:{dados["A"].id}').get_data(as_text=True)
    c0 = clientes[0].cnpj
    assert f'{c0[:2]}.{c0[2:5]}.{c0[5:8]}/{c0[8:12]}-{c0[12:]}' in html
    assert '· Piracicaba/SP' in html
    if len(clientes) > 1:
        assert '· Jaú' in html
    lista = logado.get(f'/clientes?grupo=G:{dados["A"].id}').get_data(as_text=True)
    assert '· Piracicaba/SP' in lista and f'{c0[:2]}.{c0[2:5]}.{c0[5:8]}' in lista
