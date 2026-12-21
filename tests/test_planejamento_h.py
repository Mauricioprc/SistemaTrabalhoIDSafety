"""Etapa H — cache de métricas, telas /planejamento, plano por cliente, cronograma e metas. Só dados sintéticos."""
from datetime import date

import pytest

from app.models import (Cliente, CronogramaItem, GrupoEconomico, LoteImportacao, MetaAprovada, PedidoVenda,
                        PedidoVendaItem, PlanejamentoCache, PlanoCliente, PremissaMeta)
from app.routes.planejamento import _numero
from app.services.planejamento import cache, painel
from tests.conftest import cria_cliente, cria_proposta

_n = iter(range(1, 10**6))


def pedido(db, lote, cliente, data, centavos, pares=1):
    numero = str(next(_n))
    p = PedidoVenda(numero_externo=numero, cliente=cliente, empresa='Empresa', data_aprovacao=data,
                    total_com_ipi_centavos=centavos, diferenca_cabecalho_itens_centavos=0, lote_id=lote.id)
    p.itens.append(PedidoVendaItem(numero_externo=f'{numero}/1', item='Luva X', linha_produto='IDSAFETY', quantidade=pares,
                                   total_sem_ipi_centavos=centavos, total_com_ipi_centavos=centavos))
    db.session.add(p)


@pytest.fixture()
def dados(db):
    """A estável (A), B em queda, C parou em jun/2025; D só tem proposta. Corte padrão = 02/12/2026."""
    lote = LoteImportacao(hash_arquivo='h' * 64, nome_arquivo='x.csv', cobertura_inicio=date(2025, 1, 1),
                          cobertura_fim=date(2026, 12, 31), importado_por='teste', status='publicado')
    db.session.add(lote)
    db.session.flush()
    grupos = {}
    for codigo in 'ABC':
        grupo = GrupoEconomico(codigo=codigo, nome=f'Grupo {codigo}', total_vendas_centavos=1)
        db.session.add(grupo)
        db.session.flush()
        grupos[codigo] = (grupo, cria_cliente(db, {'A': '11111111000111', 'B': '22222222000122', 'C': '33333333000133'}[codigo],
                                              f'Cliente {codigo}', grupo_id=grupo.id,
                                              origem_vinculo='abc_explicito'))
    for mes in range(1, 13):
        pedido(db, lote, grupos['A'][1], date(2025, mes, 10), 100000, 10)
        pedido(db, lote, grupos['B'][1], date(2025, mes, 11), 50000, 5)
        if mes <= 6:
            pedido(db, lote, grupos['C'][1], date(2025, mes, 12), 10000, 1)
    for mes in range(1, 12):
        pedido(db, lote, grupos['A'][1], date(2026, mes, 10), 100000, 10)
        pedido(db, lote, grupos['B'][1], date(2026, mes, 11), 30000, 3)
    pedido(db, lote, grupos['A'][1], date(2026, 12, 3), 5000, 1)   # o último dia vem parcial: o corte é 02/12
    cria_proposta(db, grupos['A'][1], 'P-A', valor=500.0)
    novo = cria_cliente(db, '44444444000144', 'Cliente D')
    cria_proposta(db, novo, 'P-D', valor=800.0)
    db.session.commit()
    return {c: g for c, (g, _) in grupos.items()} | {'cliente_D': novo}


@pytest.fixture()
def logado(client):
    with client.session_transaction() as sessao:
        sessao['usuario_id'] = 1
    return client


def premissas_editadas():
    return PremissaMeta.query.filter(PremissaMeta.atualizado_por.isnot(None)).count()


# ---------------------------------------------------------------- cache pré-calculado

def test_recalcular_grava_as_tres_secoes_com_a_ponte_fechada(app, dados):
    linha = cache.recalcular('Maurício')
    assert linha.corte == date(2026, 12, 2) and linha.calculado_por == 'Maurício'
    d = linha.dados
    assert not any('erro' in d[s] for s in ('diagnostico', 'oportunidades', 'prospeccao', 'bi'))
    ponte = d['diagnostico']['ponte']
    assert ponte['total_comp'] - ponte['total_base'] == ponte['variacao']
    assert sum(ponte['baldes'].values()) == ponte['variacao']
    assert d['diagnostico']['conclusao'].startswith('Até 02/12/2026, 2026 faturou')
    assert d['nomes']['G:%d' % dados['A'].id] == 'Grupo A'


def test_recalcular_duas_vezes_mantem_uma_linha_so(app, dados):
    cache.recalcular()
    cache.recalcular()
    assert PlanejamentoCache.query.count() == 1


def test_recalcular_sem_pedidos_nao_grava(app, db):
    assert cache.recalcular() is None and PlanejamentoCache.query.count() == 0


def test_cache_fica_desatualizado_quando_os_dados_mudam(app, db, dados):
    cache.recalcular()
    assert cache.ler()[1] is False
    pedido(db, db.session.query(LoteImportacao).first(), db.session.get(Cliente, 1), date(2026, 12, 4), 1000)
    db.session.commit()
    assert cache.ler()[1] is True
    cache.recalcular()
    assert cache.ler()[1] is False


def test_assinatura_muda_quando_a_curva_de_grupos_muda(app, db, dados):
    antes = cache.assinatura()
    dados['B'].total_vendas_centavos = (dados['B'].total_vendas_centavos or 0) + 100
    db.session.commit()
    assert cache.assinatura() != antes


def test_uma_secao_quebrada_nao_derruba_as_outras(app, dados, monkeypatch):
    def quebra(*args, **kwargs):
        raise RuntimeError('falha sintética')
    monkeypatch.setattr(painel, 'prospeccao', quebra)
    d = cache.recalcular().dados
    assert 'erro' in d['prospeccao'] and 'RuntimeError' in d['prospeccao']['erro']
    assert 'erro' not in d['diagnostico'] and 'erro' not in d['oportunidades']


def test_atualizar_apos_importacao_nunca_levanta(app, dados, monkeypatch):
    def quebra(*args, **kwargs):
        raise RuntimeError('falha sintética')
    monkeypatch.setattr(cache, 'recalcular', quebra)
    assert 'Recalcular agora' in cache.atualizar_apos_importacao('Maurício')
    monkeypatch.undo()
    assert cache.atualizar_apos_importacao('Maurício') is None and PlanejamentoCache.query.count() == 1


def test_oportunidades_perdido_queda_proposta_e_valores(app, dados):
    d = cache.recalcular().dados['oportunidades']
    por = {l['entidade']: l for l in d['linhas']}
    c, b, a = (f'G:{dados[k].id}' for k in 'CBA')
    assert [s['tipo'] for s in por[c]['sinais']] == ['perdido'] and por[c]['recuperavel'] == 60000
    assert 'em_queda' in {s['tipo'] for s in por[b]['sinais']}
    assert por[b]['recuperavel'] == 550000 - 380000   # 12m anterior (jan-nov/25) contra 12m atual
    assert 'proposta' in {s['tipo'] for s in por[a]['sinais']}
    assert d['avisos']   # a janela anterior começa antes da cobertura importada: avisa
    assert [l['recuperavel'] for l in d['linhas']] == sorted((l['recuperavel'] for l in d['linhas']), reverse=True)


def test_prospeccao_sem_data_de_conversao_avisa_e_nao_inventa(app, dados):
    d = cache.recalcular().dados['prospeccao']
    assert d['novos']['2026']['qtd'] == 0 and d['sem_data_conversao'] == 2
    assert 'Sem clientes novos' in d['conclusao']
    assert any('lista de prospects' in t for t in d['nao_sustenta'])


# ---------------------------------------------------------------- painel (BI)

def test_bi_kpis_mensal_top_e_risco(app, dados):
    bi = cache.recalcular().dados['bi']
    assert bi['corte'] == '2026-12-02' and set(bi['por_canal']) == {'todos'}
    k = bi['por_canal']['todos']['kpis']
    # Jan-nov (meses fechados): 2026 = 11 x (1.000 + 300) = 14.300; 2025 = 11 x 1.500 + 6 x 100 = 17.100 -> -16,37%.
    # Dezembro (aberto) = dez/2025 (1.500) x (1 - 16,37%) = 1.254,39. 2025 inteiro = 12 x 1.500 + 6 x 100.
    taxa = 1430000 / 1710000 - 1
    assert k['faturamento']['taxa'] == pytest.approx(taxa)
    assert (k['faturamento']['real'], k['faturamento']['previsao']) == (1430000, round(150000 * (1 + taxa)))
    assert (k['faturamento']['valor'], k['faturamento']['anterior']) == (1430000 + round(150000 * (1 + taxa)), 1860000)
    # Pedidos: 22 x 28 em jan-nov (-21,4%); dez/2025 teve 2 -> previsão 2 (1,57 arredondado).
    assert (k['pedidos']['valor'], k['pedidos']['anterior']) == (24, 30)
    assert k['ticket']['valor'] == round(k['faturamento']['valor'] / 24)
    # Clientes não têm previsão: até 02/12 nos dois anos (2026: A e B; 2025: A, B e C).
    assert (k['clientes']['valor'], k['clientes']['anterior']) == (2, 3)
    mensal = bi['por_canal']['todos']['mensal']
    assert mensal['atual'][0] == 130000 and mensal['atual'][11] == 0 and mensal['anterior'][11] == 150000
    assert mensal['mes_parcial'] == 12  # o pedido de 03/12 fica fora: o corte é 02/12
    assert mensal['previsao'][:11] == [None] * 11 and mensal['previsao'][11] == round(150000 * (1 + taxa))
    top = bi['por_canal']['todos']['top']
    assert top[0]['entidade'] == f'G:{dados["A"].id}' and top[1]['variacao'] < 0
    linhas_produto = bi['por_canal']['todos']['linhas_produto']
    assert linhas_produto[0]['nome'].startswith('ID SAFETY') and linhas_produto[1]['centavos'] == 0
    risco = {l['entidade']: l for l in bi['risco']['linhas']}
    cliente_b = PedidoVenda.query.filter_by(total_com_ipi_centavos=30000).first().cliente_id
    cliente_c = PedidoVenda.query.filter_by(total_com_ipi_centavos=10000).first().cliente_id
    assert risco[f'C:{cliente_c}']['motivo'] == 'parou' and risco[f'C:{cliente_c}']['em_jogo'] == 60000
    # B usa a própria taxa (-40% em jan-nov): dez previsto = 500 x 0,6 = 300 -> 3.600 contra 6.000 em 2025.
    assert risco[f'C:{cliente_b}']['motivo'] == 'queda' and risco[f'C:{cliente_b}']['em_jogo'] == 600000 - 360000
    linha_b = next(l for l in bi['clientes']['cnpj'] if l['entidade'] == f'C:{cliente_b}')
    assert (linha_b['atual'], linha_b['real'], linha_b['previsao'], linha_b['anterior']) == (360000, 330000, 30000, 600000)
    assert linha_b['taxa_propria'] and linha_b['taxa'] == pytest.approx(-0.4)
    assert bi['periodo']['meses_fechados'] == 11 and bi['periodo']['primeiro_mes_previsto'] == 12
    assert bi['propostas']['qtd'] == 2 and bi['propostas']['centavos'] == 130000
    assert {l['entidade'] for l in bi['clientes']['grupo']} == {f'G:{dados[c].id}' for c in 'ABC'}



def test_bi_concentracao_so_top3_e_maior_cliente(app, dados):
    s = cache.recalcular().dados['bi']['por_canal']['todos']
    c = s['concentracao']
    a, b = f'G:{dados["A"].id}', f'G:{dados["B"].id}'
    # Em 2026 só A e B faturam (C parou em 2025): os 3 maiores são A e B, com 100% do ano.
    assert c['top3_entidades'] == [a, b] and c['top3'] == pytest.approx(1.0)
    top = {g['entidade']: g['centavos'] for g in s['top']}
    assert c['top1'] == pytest.approx(top[a] / (top[a] + top[b])) and c['entidades'] == 2
    # A barra por faixas e o "N de M grupos fazem 80%" saíram; clientes novos virou um card próprio.
    assert not {'n80', 'faixas', 'novos'} & set(c)
    assert 'novos' in s


def test_painel_mostra_card_de_concentracao_simplificado(app, dados, logado):
    cache.recalcular()
    html = logado.get('/').get_data(as_text=True)
    assert 'Top 3 clientes' in html and 'Maior cliente sozinho' in html
    assert 'Grupo A, Grupo B' in html
    assert 'fazem 80% do faturamento' not in html and 'bi-pilha' not in html


TELAS = ['/planejamento/', '/planejamento/oportunidades', '/planejamento/prospeccao', '/planejamento/plano-clientes',
         '/planejamento/metas', '/planejamento/cronograma', '/', '/em-risco', '/clientes', '/conferencia']


@pytest.mark.parametrize('url', TELAS)
def test_telas_exigem_login(client, url):
    resposta = client.get(url)
    assert resposta.status_code == 302 and '/login' in resposta.headers['Location']


@pytest.mark.parametrize('url', ['/', '/em-risco', '/clientes', '/clientes?nivel=cnpj', '/conferencia',
                                 '/planejamento/plano-clientes', '/planejamento/metas', '/planejamento/cronograma'])
def test_telas_abrem_sem_dados_e_sem_calculo(logado, app, url):
    assert logado.get(url).status_code == 200


def test_painel_pede_importacao_quando_nao_ha_cache(logado, app, dados):
    for url in ('/', '/em-risco', '/clientes'):
        assert 'Importar relatórios' in logado.get(url).get_data(as_text=True)


def test_telas_do_bi_com_dados(logado, app, dados):
    cache.recalcular()
    texto = logado.get('/').get_data(as_text=True)
    assert 'Visão geral comercial' in texto and 'Grupo A' in texto and 'Clientes em risco hoje' in texto
    assert 'Dados mudaram' not in texto
    texto = logado.get('/em-risco').get_data(as_text=True)
    assert 'Cliente C' in texto and 'Parou de comprar' in texto and 'Cliente B' in texto
    assert 'Cliente B' not in logado.get('/em-risco?motivo=parou').get_data(as_text=True)
    assert 'Cliente C' not in logado.get('/em-risco?busca=cliente b').get_data(as_text=True)
    texto = logado.get('/clientes').get_data(as_text=True)
    assert 'Grupo A' in texto and 'Grupo B' in texto
    texto = logado.get(f'/clientes?grupo=G:{dados["A"].id}').get_data(as_text=True)
    assert 'Cliente A' in texto and 'Cliente B' not in texto
    texto = logado.get('/conferencia').get_data(as_text=True)
    assert '2025' in texto and 'Totais já validados' in texto


def test_painel_avisa_quando_os_dados_mudaram_depois_do_calculo(logado, app, db, dados):
    cache.recalcular()
    pedido(db, db.session.query(LoteImportacao).first(), db.session.get(Cliente, 1), date(2026, 12, 4), 1000)
    db.session.commit()
    assert 'Dados mudaram' in logado.get('/').get_data(as_text=True)


def test_recalcular_pela_tela_e_post_com_csrf(logado, app, dados):
    assert logado.get('/planejamento/recalcular').status_code == 405
    resposta = logado.post('/planejamento/recalcular', follow_redirects=True)
    assert 'Métricas recalculadas' in resposta.get_data(as_text=True)
    app.config['WTF_CSRF_ENABLED'] = True
    assert logado.post('/planejamento/recalcular').status_code == 400


# ---------------------------------------------------------------- plano por cliente

def test_prioritarios_e_acoes_criar_editar_excluir(logado, app, db, dados):
    chave = f'G:{dados["A"].id}'
    texto = logado.get('/planejamento/plano-clientes').get_data(as_text=True)
    assert 'Grupo A' in texto and 'sem ação' in texto and 'classe A de 2026' in texto

    resposta = logado.post('/planejamento/plano-clientes/nova', follow_redirects=True, data={
        'entidade': chave, 'tipo': 'reajustar', 'descricao': 'Propor reajuste de 8% em março', 'responsavel': 'Gutierre',
        'prazo': '2027-03-15', 'status': 'planejado'})
    assert 'Ação criada' in resposta.get_data(as_text=True)
    acao = PlanoCliente.query.one()
    assert (acao.ano, acao.entidade, acao.criado_por, acao.prazo) == (2027, chave, 'teste', date(2027, 3, 15))
    assert 'Propor reajuste' in logado.get('/planejamento/plano-clientes').get_data(as_text=True)

    logado.post(f'/planejamento/plano-clientes/{acao.id}/editar', data={
        'entidade': 'G:999', 'tipo': 'reajustar', 'descricao': 'Reajuste de 8% fechado', 'responsavel': 'Gutierre',
        'prazo': '2027-03-15', 'status': 'concluido'})
    db.session.refresh(acao)
    assert acao.status == 'concluido' and acao.entidade == chave and acao.atualizado_por == 'teste'  # a entidade não muda

    logado.post(f'/planejamento/plano-clientes/{acao.id}/excluir')
    assert PlanoCliente.query.count() == 0


@pytest.mark.parametrize('campos', [{'entidade': 'G:99999'}, {'entidade': 'lixo'}, {'descricao': ''}, {'tipo': 'x'},
                                    {'status': 'x'}, {'prazo': '31/12/2027'}, {'descricao': 'x' * 501}])
def test_acao_invalida_nao_grava(logado, app, dados, campos):
    base = {'entidade': f'G:{dados["A"].id}', 'tipo': 'outro', 'descricao': 'ok', 'status': 'planejado'}
    logado.post('/planejamento/plano-clientes/nova', data=base | campos)
    assert PlanoCliente.query.count() == 0


def test_acao_inexistente_da_404(logado, app):
    assert logado.post('/planejamento/plano-clientes/99/editar', data={'descricao': 'x'}).status_code == 404
    assert logado.post('/planejamento/plano-clientes/99/excluir').status_code == 404


def test_edicoes_exigem_post_csrf_e_login(client, app, dados):
    assert client.post('/planejamento/plano-clientes/nova').status_code == 302
    assert client.post('/planejamento/cronograma/novo').status_code == 302
    with client.session_transaction() as sessao:
        sessao['usuario_id'] = 1
    app.config['WTF_CSRF_ENABLED'] = True
    for url in ('/planejamento/plano-clientes/nova', '/planejamento/cronograma/novo', '/planejamento/metas/premissa',
                '/planejamento/metas/aprovar', '/planejamento/plano-clientes/1/excluir'):
        assert client.post(url).status_code == 400
        assert client.get(url).status_code == 405


# ---------------------------------------------------------------- cronograma

def test_cronograma_criar_editar_excluir(logado, app, db):
    texto = logado.post('/planejamento/cronograma/novo', follow_redirects=True, data={
        'titulo': 'Reajuste da tabela', 'mes': '3', 'status': 'planejado', 'responsavel': 'Maurício',
        'descricao': 'Nova tabela vale a partir de 1º de março'}).get_data(as_text=True)
    assert 'Marco criado' in texto and 'Reajuste da tabela' in texto and 'Nenhum marco' not in texto
    marco = CronogramaItem.query.one()
    assert (marco.ano, marco.mes, marco.criado_por) == (2027, 3, 'teste')
    logado.post(f'/planejamento/cronograma/{marco.id}/editar', data={'titulo': 'Reajuste da tabela', 'mes': '4', 'status': 'em_andamento'})
    db.session.refresh(marco)
    assert (marco.mes, marco.status) == (4, 'em_andamento')
    logado.post(f'/planejamento/cronograma/{marco.id}/excluir')
    assert CronogramaItem.query.count() == 0


@pytest.mark.parametrize('campos', [{'mes': '13'}, {'mes': '0'}, {'mes': 'x'}, {'titulo': ''}, {'status': 'x'}])
def test_marco_invalido_nao_grava(logado, app, campos):
    logado.post('/planejamento/cronograma/novo', data={'titulo': 'ok', 'mes': '1', 'status': 'planejado'} | campos)
    assert CronogramaItem.query.count() == 0


def test_ano_do_plano_vem_da_configuracao(logado, app):
    app.config['ANO_PLANEJAMENTO'] = 2028
    logado.post('/planejamento/cronograma/novo', data={'titulo': 'ok', 'mes': '1', 'status': 'planejado'})
    assert CronogramaItem.query.one().ano == 2028


# ---------------------------------------------------------------- metas

def test_numero_aceita_formato_brasileiro():
    assert _numero('10,5', 'fracao') == pytest.approx(0.105) and _numero(' 12% ', 'fracao') == pytest.approx(0.12)
    assert _numero('R$ 1.500,50', 'centavos') == 150050 and _numero('3', 'qtd') == 3.0 and _numero('  ', 'qtd') is None
    with pytest.raises(ValueError):
        _numero('abc', 'qtd')


def test_metas_mostra_tres_cenarios_calculo_e_premissas_pendentes(logado, app, dados):
    texto = logado.get('/planejamento/metas').get_data(as_text=True)
    for trecho in ('Metas 2027', 'Conservador', 'Realista', 'Agressivo', 'aguarda tabela 2027', 'De onde vem a meta · Realista',
                   'Meta em pedidos', 'não aprovada', 'estimados'):
        assert trecho in texto
    assert logado.get('/planejamento/metas?cenario=outro').status_code == 404


def test_premissa_salva_e_muda_a_meta(logado, app, db, dados):
    antes = logado.get('/planejamento/metas').get_data(as_text=True)
    resposta = logado.post('/planejamento/metas/premissa', follow_redirects=True, data={
        'chave': 'reajuste', 'valor_conservador': '3', 'valor_realista': '6,5', 'valor_agressivo': '',
        'atual_conservador': '', 'atual_realista': '', 'atual_agressivo': ''})
    assert 'salva' in resposta.get_data(as_text=True)
    por = {p.cenario: p for p in PremissaMeta.query.filter_by(chave='reajuste')}
    assert por['conservador'].valor == pytest.approx(0.03) and por['realista'].valor == pytest.approx(0.065)
    assert por['agressivo'].valor is None and por['realista'].atualizado_por == 'teste'
    assert logado.get('/planejamento/metas').get_data(as_text=True) != antes


def test_salvar_sem_editar_nao_muda_a_fonte_historica_e_editar_vira_estimativa(logado, app, db, dados):
    cache.recalcular()   # preenche as referências históricas (pares 2025 -> 2026 dos dados sintéticos)
    perda = {p.cenario: p for p in PremissaMeta.query.filter_by(chave='perda_base')}
    assert perda['realista'].fonte == 'historico' and perda['realista'].valor is not None
    texto = logado.get('/planejamento/metas').get_data(as_text=True)
    assert '>histórico<' in texto
    mostrado = f'{perda["realista"].valor * 100:.2f}'.replace('.', ',')
    logado.post('/planejamento/metas/premissa', data={'chave': 'perda_base', 'valor_realista': mostrado, 'atual_realista': mostrado})
    assert perda['realista'].fonte == 'historico' and not premissas_editadas()
    logado.post('/planejamento/metas/premissa', data={'chave': 'perda_base', 'valor_realista': '12', 'atual_realista': mostrado})
    assert perda['realista'].fonte == 'premissa' and perda['realista'].valor == pytest.approx(0.12)
    logado.post('/planejamento/metas/premissa/historico', data={'chave': 'perda_base', 'cenario': 'realista'})
    assert perda['realista'].fonte == 'historico'


def test_premissa_invalida_ou_fora_do_intervalo_e_recusada(logado, app, db, dados):
    for texto in ('150', '-5', 'abc'):
        logado.post('/planejamento/metas/premissa', data={'chave': 'reajuste', 'valor_realista': texto, 'atual_realista': ''})
    assert not premissas_editadas()
    assert logado.post('/planejamento/metas/premissa', data={'chave': 'nao_existe'}).status_code == 400


def test_aprovar_exige_premissas_ou_aceite_de_piso_e_versiona(logado, app, db, dados):
    resposta = logado.post('/planejamento/metas/aprovar', data={'cenario': 'realista'}, follow_redirects=True)
    assert 'premissas pendentes' in resposta.get_data(as_text=True) and MetaAprovada.query.count() == 0
    logado.post('/planejamento/metas/aprovar', data={'cenario': 'realista', 'permitir_pendentes': 'sim'})
    logado.post('/planejamento/metas/aprovar', data={'cenario': 'realista', 'permitir_pendentes': 'sim'})
    versoes = [(m.versao, m.aprovada_por) for m in MetaAprovada.query.order_by(MetaAprovada.versao)]
    assert versoes == [(1, 'teste'), (2, 'teste')]
    texto = logado.get('/planejamento/metas').get_data(as_text=True)
    assert 'Aprovada: realista v2' in texto and 'Meta aprovada x realizado' in texto
    assert logado.post('/planejamento/metas/aprovar', data={'cenario': 'x'}).status_code == 400


def test_acompanhamento_aparece_com_meta_aprovada_e_pedidos_do_ano(logado, app, db, dados):
    logado.post('/planejamento/metas/aprovar', data={'cenario': 'realista', 'permitir_pendentes': 'sim'})
    pedido(db, db.session.query(LoteImportacao).first(), db.session.query(Cliente).filter_by(razao_social='Cliente A').one(),
           date(2027, 1, 15), 90000, 9)
    pedido(db, db.session.query(LoteImportacao).first(), db.session.query(Cliente).filter_by(razao_social='Cliente A').one(),
           date(2027, 2, 20), 1000, 1)
    db.session.commit()
    texto = logado.get('/planejamento/metas').get_data(as_text=True)
    assert 'Meta aprovada x realizado (versão 1)' in texto and 'Grupo A' in texto
    assert 'é parcial' not in texto or 'Até 19/02/2027' in texto


def test_janela_ano_compara_mesmo_periodo():
    from datetime import date
    from app.services.planejamento.base import janela_ano
    assert janela_ano(date(2026, 12, 3)) == (date(2026, 1, 1), date(2026, 12, 3))
    assert janela_ano(date(2026, 12, 3), anterior=True) == (date(2025, 1, 1), date(2025, 12, 3))
    assert janela_ano(date(2028, 2, 29), anterior=True) == (date(2027, 1, 1), date(2027, 2, 28))


def test_projecao_taxa_propria_ou_geral_e_mes_em_andamento():
    from datetime import date
    from app.services.planejamento.projecao import projetar
    regs = [(date(2025, m, 5), 'grande', 100000) for m in range(1, 13)]          # 1.000/mês em 2025
    regs += [(date(2026, m, 5), 'grande', 120000) for m in range(1, 11)]         # +20% em jan-out/2026
    regs += [(date(2025, 11, 5), 'pequeno', 5000), (date(2026, 1, 5), 'pequeno', 5000)]  # pouco histórico
    regs += [(date(2026, 11, 3), 'grande', 200000)]                              # nov em andamento já passou da previsão
    linhas, geral = projetar(regs, date(2026, 11, 4), base_minima=100_000)
    g = linhas['grande']
    assert g['taxa_propria'] and g['taxa'] == pytest.approx(0.2)
    # nov: real 2.000 > previsto 1.200 -> fica o real; dez: 1.000 x 1,2.
    assert g['projetado'] == 10 * 120000 + 200000 + 120000 and g['previsao'] == 120000
    p = linhas['pequeno']
    assert not p['taxa_propria'] and p['taxa'] == geral['taxa']
    assert p['projetado'] == 5000 + round(5000 * (1 + geral['taxa']))


def test_projecao_ano_fechado_nao_preve_nada():
    from datetime import date
    from app.services.planejamento.projecao import projetar
    linhas, geral = projetar([(date(2025, 3, 1), 'x', 100), (date(2026, 3, 1), 'x', 300)], date(2026, 12, 31))
    assert geral['meses_fechados'] == 12 and linhas['x']['previsao'] == 0 and linhas['x']['projetado'] == 300
    assert linhas['x']['taxa'] == 1.0  # limitada a +100%


def test_telas_mostram_anos_no_lugar_de_12_meses(logado, app, dados):
    cache.recalcular()
    for url in ('/', '/em-risco', '/clientes'):
        corpo = logado.get(url).get_data(as_text=True)
        assert '12 meses antes' not in corpo and 'Últimos 12 meses' not in corpo
        assert '2025' in corpo and '2026' in corpo


def test_projecao_sem_previsao_para_quem_parou():
    from datetime import date
    from app.services.planejamento.projecao import projetar
    regs = [(date(2025, m, 5), 'x', 100000) for m in range(1, 13)] + [(date(2026, 1, 5), 'x', 100000)]
    linhas, _ = projetar(regs, date(2026, 11, 30), sem_previsao={'x'})
    assert linhas['x']['previsao'] == 0 and linhas['x']['projetado'] == 100000


def test_cache_de_versao_antiga_aparece_desatualizado(app, dados, monkeypatch):
    cache.recalcular()
    assert cache.ler()[1] is False
    monkeypatch.setattr(cache, 'VERSAO_CALCULO', cache.VERSAO_CALCULO + 1)
    assert cache.ler()[1] is True


def test_tela_oportunidades_com_dados_mostra_queda_parou_e_cria_acao(logado, dados, db):
    from datetime import timedelta
    from app.models import Proposta
    Proposta.query.filter_by(numero_proposta='P-D').first().data_criacao_proposta = date.today() - timedelta(days=45)
    db.session.commit()
    cache.recalcular()
    html = logado.get('/planejamento/oportunidades').get_data(as_text=True)
    assert 'Grupo B' in html and 'Volume caiu' in html          # B caiu 40%
    assert 'Grupo C' in html and 'Parou de comprar' in html     # C parou em jun/2025
    assert 'Cliente D' in html and 'Proposta parada' in html    # só proposta, 45 dias
    filtrado = logado.get('/planejamento/oportunidades?motivo=parou').get_data(as_text=True)
    assert 'Grupo C' in filtrado and 'Grupo B' not in filtrado
    grupo_b = GrupoEconomico.query.filter_by(codigo='B').first()
    r = logado.post('/planejamento/plano-clientes/nova', data={
        'entidade': f'G:{grupo_b.id}', 'descricao': 'Entender a queda', 'tipo': 'recuperar', 'status': 'planejado',
        'voltar': '/planejamento/oportunidades?motivo=queda#op-G-1'})
    assert r.headers['Location'].endswith('/planejamento/oportunidades?motivo=queda#op-G-1')
    assert PlanoCliente.query.filter_by(entidade=f'G:{grupo_b.id}').count() == 1
