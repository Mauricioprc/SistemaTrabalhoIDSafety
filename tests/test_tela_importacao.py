"""Tela de Importação: ordem dos passos, filtros, situação da última importação
e envio de propostas direto pela tela."""
import io
from datetime import date, datetime, timedelta

import pytest

from app.models import LoteImportacao, Proposta, RegistroAcao
from app.services.importacao.catalogo import (FONTES, OUTRAS_FONTES, montar_passos, periodo_sugerido_abc,
                                              situacao)

PROPOSTAS = ('Nº Proposta,Cnpj/Cpf,Razão Social,Total,Data Criação,Vendedor,Contato,'
             'Celular,Telefone,Email Solicit.,Email Aprov.,Email NF\n'
             '1001,22222222000100,BETA LTDA,"R$ 100,00",01/01/2026 10:00,VEND,Fulano,111,222,a@b.com,c@d.com,e@f.com')


@pytest.fixture()
def logado(client):
    with client.session_transaction() as sessao:
        sessao['usuario_id'] = 1
    return client


def registro(db, entidade, dias, resultado='ok', acao='importacao'):
    db.session.add(RegistroAcao(usuario='reis', acao=acao, entidade=entidade, resultado=resultado,
                                momento=datetime.utcnow() - timedelta(days=dias)))
    db.session.commit()


def test_ordem_dos_passos():
    assert [f.chave for f in FONTES] == ['empresas', 'vendas', 'curva_abc_grupo', 'retencao', 'propostas']
    assert [f.chave for f in OUTRAS_FONTES] == ['curva_abc']


def test_curvas_abc_exigem_classificacao_todas():
    for fonte in FONTES + OUTRAS_FONTES:
        if fonte.chave.startswith('curva_abc'):
            assert any(f.rotulo == 'Classificação' and f.valor == 'Todas' and f.obrigatorio
                       for f in fonte.filtros)


def test_situacao_nunca_em_dia_e_desatualizada(db):
    assert situacao('empresas').estado == 'nunca'
    registro(db, 'empresas', 3)
    sit = situacao('empresas')
    assert sit.estado == 'em_dia' and sit.dias == 3 and sit.por == 'reis'
    registro(db, 'retencao', 40)
    assert situacao('retencao').estado == 'atualizar'


def test_falha_depois_do_sucesso_aparece(db):
    registro(db, 'retencao', 2)
    registro(db, 'retencao', 0, resultado='erro')
    sit = situacao('retencao')
    assert sit.estado == 'em_dia' and sit.falha_em is not None
    registro(db, 'curva_abc', 0, resultado='erro')
    assert situacao('curva_abc').estado == 'falhou'


def test_situacao_dos_pedidos_vem_do_lote_publicado(db):
    assert situacao('vendas').estado == 'nunca'
    db.session.add(LoteImportacao(hash_arquivo='a' * 64, nome_arquivo='v.csv', cobertura_inicio=date(2026, 1, 1),
                                  cobertura_fim=date(2026, 11, 30), importado_por='reis', status='publicado'))
    db.session.commit()
    sit = situacao('vendas')
    assert sit.estado == 'em_dia' and sit.cobertura == '01/01/2026 a 30/11/2026'


def test_propostas_usam_o_registro_proprio(db):
    registro(db, 'proposta', 1, acao='importacao_propostas')
    passos, _, em_dia, proximo = montar_passos()
    assert dict((f.chave, s.estado) for f, s in passos)['propostas'] == 'em_dia'
    assert em_dia == 1 and proximo.chave == 'empresas'


def test_periodo_sugerido_abc_sao_12_meses():
    assert periodo_sugerido_abc(date(2026, 12, 6)) == (date(2025, 12, 7), date(2026, 12, 6))
    assert periodo_sugerido_abc(date(2028, 2, 29)) == (date(2027, 3, 1), date(2028, 2, 29))


def test_tela_mostra_passos_filtros_e_status(db, logado):
    registro(db, 'empresas', 3)
    html = logado.get('/importacao').get_data(as_text=True)
    posicoes = [html.index(f'id="passo-{f.chave}"') for f in FONTES]
    assert posicoes == sorted(posicoes)
    assert 'Classificação' in html and 'Em dia' in html and 'Ainda não importado' in html
    assert '1 de 5 em dia' in html and 'Pedidos aprovados</a>' in html
    assert 'Importar pedidos de um ano' in html and 'name="cobertura_inicio"' not in html.split('passo-curva_abc_grupo')[0]
    assert 'Um ano inteiro' in html
    assert 'action="/importacao/propostas"' in html and 'name="planilha"' in html


def test_importar_propostas_pela_tela(db, logado):
    resposta = logado.post('/importacao/propostas', data={
        'planilha': (io.BytesIO(PROPOSTAS.encode('utf-8')), 'propostas.csv')},
        content_type='multipart/form-data')
    assert resposta.status_code == 302 and resposta.headers['Location'].endswith('/importacao')
    assert Proposta.query.count() == 1
    assert situacao('propostas').estado == 'em_dia'


def test_importar_propostas_sem_arquivo_avisa(db, logado):
    logado.post('/importacao/propostas', data={}, content_type='multipart/form-data')
    html = logado.get('/importacao').get_data(as_text=True)
    assert 'Selecione a planilha de propostas.' in html


def _propostas_csv(numeros):
    linhas = [f'{n},22222222000100,BETA LTDA,"R$ 100,00",01/01/2026 10:00,VEND,Fulano,111,222,a@b.com,c@d.com,e@f.com'
              for n in numeros]
    return '\n'.join([PROPOSTAS.split('\n')[0]] + linhas).encode('utf-8')


def _enviar(cliente, numeros, **extra):
    return cliente.post('/importacao/propostas', data={
        'planilha': (io.BytesIO(_propostas_csv(numeros)), 'propostas.csv'), **extra},
        content_type='multipart/form-data')


def test_trava_quando_apagaria_mais_da_metade(db, logado):
    _enviar(logado, range(1, 13))
    assert Proposta.query.count() == 12
    _enviar(logado, range(1, 6))  # apagaria 7 de 12
    assert Proposta.query.count() == 12
    html = logado.get('/importacao').get_data(as_text=True)
    assert 'apagaria 7 das 12' in html and 'name="confirmar_remocao"' in html
    _enviar(logado, range(1, 6), confirmar_remocao='sim')
    assert Proposta.query.count() == 5
    assert 'name="confirmar_remocao"' not in logado.get('/importacao').get_data(as_text=True)


def test_sem_trava_no_caso_normal(db, logado):
    _enviar(logado, range(1, 13))
    _enviar(logado, range(3, 15))  # sai 2, entra 2
    assert Proposta.query.count() == 12
    assert 'name="confirmar_remocao"' not in logado.get('/importacao').get_data(as_text=True)
