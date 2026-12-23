"""Prospecção: cadastro de alvos, regras de etapa, teto, descarte e "virou cliente" pelo CNPJ."""
from datetime import date, datetime, timedelta

import pytest

from app.models import AlvoProspeccao, GrupoEconomico, LoteImportacao
from app.models.prospeccao import LIMITE_ANDAMENTO
from app.services import prospeccao as svc
from tests.conftest import cria_cliente
from tests.test_planejamento_h import pedido

CNPJ = '12345678000190'


@pytest.fixture()
def logado(client):
    with client.session_transaction() as sessao:
        sessao['usuario_id'] = 1
    return client


@pytest.fixture()
def lote(db):
    l = LoteImportacao(hash_arquivo='p' * 64, nome_arquivo='p.csv', cobertura_inicio=date(2025, 1, 1),
                       cobertura_fim=date(2027, 12, 31), importado_por='t', status='publicado')
    db.session.add(l)
    db.session.flush()
    return l


def _novo(logado, **campos):
    base = {'empresa': 'Celulose Ômega', 'origem': 'lista', 'segmento': 'Papel e celulose', 'responsavel': 'Gutierre'}
    return logado.post('/prospeccao/novo', data=base | campos, follow_redirects=True)


def test_cadastra_e_mostra_no_funil(logado, db):
    r = _novo(logado, cnpj='12.345.678/0001-90', potencial='45.000', funcionarios='800')
    assert 'Alvo cadastrado' in r.get_data(as_text=True)
    a = AlvoProspeccao.query.one()
    assert (a.cnpj, a.potencial_centavos, a.funcionarios, a.etapa, a.criado_por) == (CNPJ, 4_500_000, 800, 'alvo', 'teste')
    assert 'Cadastrado em "Alvo"' in a.historico[0].texto
    html = logado.get('/prospeccao/').get_data(as_text=True)
    assert 'Celulose Ômega' in html and '1 <small class="pc-de">de 30</small>' in html
    assert 'Celulose Ômega' in logado.get('/prospeccao/?vis=lista').get_data(as_text=True)
    assert 'Celulose Ômega' not in logado.get('/prospeccao/?segmento=Mineração').get_data(as_text=True)


@pytest.mark.parametrize('campos', [{'empresa': ''}, {'cnpj': '123'}, {'origem': 'x'}, {'segmento': 'x'},
                                    {'origem': 'grupo'}, {'etapa': 'contato'}, {'etapa': 'cliente'},
                                    {'potencial': 'abc'}])
def test_cadastro_invalido_nao_grava(logado, db, campos):
    _novo(logado, **campos)
    assert AlvoProspeccao.query.count() == 0


def test_etapa_exige_passo_e_cnpj_a_partir_da_proposta(logado, db):
    _novo(logado)
    a = AlvoProspeccao.query.one()
    logado.post(f'/prospeccao/{a.id}/etapa', data={'etapa': 'contato'})
    assert a.etapa == 'alvo'                                         # sem próximo passo
    logado.post(f'/prospeccao/{a.id}/etapa', data={'etapa': 'contato', 'proximo_passo': 'Enviar apresentação',
                                                    'proximo_prazo': '2027-01-10'})
    db.session.refresh(a)
    assert a.etapa == 'contato' and a.proximo_prazo == date(2027, 1, 10)
    r = logado.post(f'/prospeccao/{a.id}/etapa', follow_redirects=True,
                    data={'etapa': 'proposta', 'proximo_passo': 'Cobrar', 'proximo_prazo': '2027-01-20'})
    assert 'CNPJ é obrigatório' in r.get_data(as_text=True)
    db.session.refresh(a)
    assert a.etapa == 'contato'
    assert any('Contato feito' in h.texto for h in a.historico)


def test_cnpj_que_ja_compra_nao_vira_alvo(logado, db, lote):
    c = cria_cliente(db, CNPJ, 'Já Cliente')
    pedido(db, lote, c, date(date.today().year - 1, 3, 1), 10_000)
    db.session.commit()
    r = _novo(logado, cnpj=CNPJ)
    assert 'é cliente, não alvo' in r.get_data(as_text=True)
    assert AlvoProspeccao.query.count() == 0


def test_vira_cliente_sozinho_quando_o_cnpj_aparece(logado, db, lote):
    _novo(logado, cnpj=CNPJ)
    a = AlvoProspeccao.query.one()
    c = cria_cliente(db, CNPJ, 'Celulose Ômega SA')
    pedido(db, lote, c, a.criado_em.date() - timedelta(days=400), 5_000)   # pedido antigo (ex-cliente): não conta
    db.session.commit()
    logado.get('/prospeccao/')
    db.session.refresh(a)
    assert a.etapa == 'alvo'
    novo = a.criado_em.date() + timedelta(days=2)
    pedido(db, lote, c, novo, 1_800_000)
    db.session.commit()
    html = logado.get(f'/prospeccao/?a={a.id}').get_data(as_text=True)
    db.session.refresh(a)
    assert (a.etapa, a.cliente_id, a.primeiro_pedido) == ('cliente', c.id, novo)
    assert 'virou cliente' in a.historico[0].texto and a.historico[0].usuario == 'sistema'
    assert 'Primeiro pedido em' in html


def test_teto_de_alvos_em_andamento(logado, db):
    for i in range(LIMITE_ANDAMENTO):
        db.session.add(AlvoProspeccao(empresa=f'E{i}', origem='lista', etapa='alvo', etapa_desde=date.today(), criado_por='x'))
    db.session.commit()
    r = _novo(logado, empresa='Trigésima primeira')
    assert 'Já são 30' in r.get_data(as_text=True)
    assert AlvoProspeccao.query.count() == LIMITE_ANDAMENTO


def test_descartar_reabrir_e_excluir(logado, db):
    _novo(logado)
    a = AlvoProspeccao.query.one()
    logado.post(f'/prospeccao/{a.id}/descartar', data={'motivo': ''})
    assert a.descartado_em is None
    logado.post(f'/prospeccao/{a.id}/descartar', data={'motivo': 'Contrato com outro fornecedor'})
    db.session.refresh(a)
    assert a.descartado_em == date.today()
    html = logado.get('/prospeccao/').get_data(as_text=True)
    assert 'Descartados: 1' in html and '0 <small class="pc-de">de 30</small>' in html
    logado.post(f'/prospeccao/{a.id}/reabrir')
    db.session.refresh(a)
    assert a.descartado_em is None and a.etapa == 'alvo'
    logado.post(f'/prospeccao/{a.id}/contato', data={'texto': 'Ligou, pediu retorno em fevereiro'})
    assert any('fevereiro' in h.texto for h in a.historico)
    logado.post(f'/prospeccao/{a.id}/excluir')
    assert AlvoProspeccao.query.count() == 0


def test_situacao_vencido_e_parado():
    hoje = date(2027, 2, 1)
    a = AlvoProspeccao(etapa='contato', etapa_desde=hoje - timedelta(days=5), proximo_passo='x', proximo_prazo=hoje - timedelta(days=1))
    assert svc.situacao(a, hoje) == 'vencido'
    a.proximo_prazo = hoje + timedelta(days=3)
    assert svc.situacao(a, hoje) == ''
    a.etapa_desde = hoje - timedelta(days=31)
    assert svc.situacao(a, hoje) == 'parado'
    b = AlvoProspeccao(etapa='contato', etapa_desde=hoje, proximo_passo=None)
    assert svc.situacao(b, hoje) == 'parado'
    assert svc.situacao(AlvoProspeccao(etapa='alvo', etapa_desde=hoje), hoje) == ''


def test_origem_grupo_guarda_o_grupo(logado, db):
    g = GrupoEconomico(codigo='Z', nome='Usina Alfa', total_vendas_centavos=1)
    db.session.add(g)
    db.session.commit()
    _novo(logado, empresa='Usina Alfa Santa Rita', origem='grupo', grupo_id=str(g.id))
    assert AlvoProspeccao.query.one().grupo_id == g.id


def test_edicoes_exigem_login_e_404(client, logado):
    assert logado.post('/prospeccao/99/etapa', data={'etapa': 'alvo'}).status_code == 404
    assert logado.post('/prospeccao/99/excluir').status_code == 404
    with client.session_transaction() as sessao:
        sessao.clear()
    assert client.post('/prospeccao/novo').status_code == 302
