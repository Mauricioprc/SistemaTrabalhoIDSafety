"""Fila de cobrança: 30 dias da Data Criação e retorno 10 dias depois do OK (services/cobranca.py)."""
from datetime import date, datetime, timedelta

import pytest

from app.models import Proposta
from app.services.cobranca import (data_de_retorno, dias_desde_cobranca, filtro_fila_cobranca, hoje_brasilia, proposta_na_fila, resumo_abertas_e_fila)
from app.services.painel_acao import montar_painel, resumo_propostas_paradas
from tests.conftest import cria_cliente, cria_proposta

HOJE = date(2026, 12, 23)


def _ha(dias, hoje=HOJE, hora=12):
    return datetime(hoje.year, hoje.month, hoje.day, hora) - timedelta(days=dias)


def _proposta(db, cliente, criada, ok=None, status=None, numero='P1', valor=100.0, hoje=HOJE):
    p = cria_proposta(db, cliente, numero_proposta=numero, valor=valor, data_criacao_proposta=_ha(criada, hoje),
                      status_cobranca=status or ('Pendente' if ok is None else 'Ok'))
    if ok is not None:
        p.data_ultima_mudanca_status = _ha(ok, hoje)
    db.session.commit()
    return p


@pytest.fixture()
def cliente(db):
    return cria_cliente(db, cnpj='81000000000191')


@pytest.fixture()
def logado(client):
    with client.session_transaction() as sessao:
        sessao['usuario_id'] = 1
    return client


@pytest.mark.parametrize('criada, ok, status, esperado', [
    (29, None, None, False),
    (30, None, None, True),
    (45, 9, None, False),
    (45, 10, None, True),          # volta no 10º dia, mesmo sem ninguém importar a planilha
    (20, 15, None, False),         # OK antigo não antecipa a entrada
    (45, 2, 'Pendente', True),     # reaberta pela importação: a data gravada não é de OK
])
def test_regra_da_fila_igual_em_python_e_sql(db, cliente, criada, ok, status, esperado):
    p = _proposta(db, cliente, criada, ok, status)
    assert proposta_na_fila(p, HOJE) is esperado
    assert (Proposta.query.filter(filtro_fila_cobranca(HOJE)).count() == 1) is esperado


def test_ok_tarde_da_noite_conta_no_dia_de_brasilia(db, cliente):
    p = _proposta(db, cliente, 45, 10)
    p.data_ultima_mudanca_status = datetime(2026, 12, 14, 1, 0)   # 22h do dia 13 em Brasília
    db.session.commit()
    assert proposta_na_fila(p, HOJE) and Proposta.query.filter(filtro_fila_cobranca(HOJE)).count() == 1
    p.data_ultima_mudanca_status = datetime(2026, 12, 14, 3, 0)   # 0h do dia 14
    db.session.commit()
    assert not proposta_na_fila(p, HOJE) and Proposta.query.filter(filtro_fila_cobranca(HOJE)).count() == 0


def test_ok_antes_dos_30_dias_so_volta_quando_completar_30(db, cliente):
    p = _proposta(db, cliente, 15, 0)
    volta = data_de_retorno(p)
    assert volta == HOJE + timedelta(days=15)      # 30 dias da criação, não 10 do OK
    assert not proposta_na_fila(p, volta - timedelta(days=1)) and proposta_na_fila(p, volta)
    assert data_de_retorno(_proposta(db, cliente, 45, 3, numero='P2')) == HOJE + timedelta(days=7)


def test_sem_data_de_criacao_fica_fora_da_fila_mas_conta_no_total(db, cliente):
    p = _proposta(db, cliente, 45)
    p.data_criacao_proposta = None
    db.session.commit()
    assert not proposta_na_fila(p, HOJE)
    assert resumo_abertas_e_fila(HOJE) == {'abertas': {'qtd': 1, 'valor': 100.0}, 'fila': {'qtd': 0, 'valor': 0.0}}


def test_lista_soma_so_a_fila_e_ordena_da_mais_antiga(db, cliente):
    outro = cria_cliente(db, cnpj='81000000000272', razao_social='OUTRO')
    recente = cria_cliente(db, cnpj='81000000000353', razao_social='RECENTE')
    _proposta(db, cliente, 40, numero='A', valor=1000)
    _proposta(db, cliente, 100, ok=3, numero='B', valor=7)     # cobrada: não conta nem na idade
    _proposta(db, cliente, 10, numero='C', valor=9)
    _proposta(db, outro, 60, numero='D', valor=50)
    _proposta(db, recente, 20, numero='E', valor=5)
    todos = [cliente, outro, recente]

    linhas = montar_painel(todos, '', '', hoje=HOJE)
    assert [(l['cliente'].id, l['qtd'], l['valor'], l['dias']) for l in linhas] == [
        (outro.id, 1, 50, 60), (cliente.id, 1, 1000, 40)]
    assert [l['cliente'].id for l in montar_painel(todos, '', '', ordenar='valor', hoje=HOJE)] == [cliente.id, outro.id]
    assert [l['cliente'].id for l in montar_painel(todos, 'parada_15_30', '', hoje=HOJE)] == [recente.id]

    resumo = resumo_propostas_paradas(todos, HOJE)
    assert resumo['fila'] == {'qtd': 2, 'valor': 1050, 'clientes': 2, 'ja_cobradas': 0}
    assert sum(f['valor'] for f in resumo['faixas']) == resumo['abertas']['valor'] == 1071
    # O Painel usa a versão SQL: os totais têm de bater com os da tela.
    painel = resumo_abertas_e_fila(HOJE)
    assert painel['fila'] == {'qtd': 2, 'valor': 1050} and painel['abertas'] == resumo['abertas']


def test_tela_do_cliente_separa_situacoes_e_mensagem_so_traz_a_fila(logado, db, cliente):
    hoje = hoje_brasilia()
    _proposta(db, cliente, 45, numero='NAFILA', hoje=hoje)
    _proposta(db, cliente, 50, ok=3, numero='COBRADA', hoje=hoje)
    nova = _proposta(db, cliente, 15, numero='NOVA', hoje=hoje)

    html = logado.get(f'/cliente/{cliente.id}/propostas').get_data(as_text=True)
    cobrada, volta = hoje - timedelta(days=3), hoje + timedelta(days=7)
    assert f'cobrada em {cobrada:%d/%m}, volta em {volta:%d/%m}' in html
    assert 'ainda não está na fila' in html and f'/proposta/{nova.id}/status/Ok' in html
    mensagem = html.split('<textarea')[1].split('</textarea>')[0]
    assert '#NAFILA' in mensagem and '#COBRADA' not in mensagem and '#NOVA' not in mensagem


def test_proposta_de_15_dias_aceita_ok(logado, db, cliente):
    p = _proposta(db, cliente, 15, hoje=hoje_brasilia())
    assert logado.post(f'/proposta/{p.id}/status/Ok').status_code == 302
    assert db.session.get(Proposta, p.id).status_cobranca == 'Ok'


def test_todas_ok_marca_so_a_fila_inclusive_quem_ja_teve_ok(logado, db, cliente):
    hoje = hoje_brasilia()
    voltou = _proposta(db, cliente, 45, ok=12, numero='VOLTOU', hoje=hoje)
    nova = _proposta(db, cliente, 15, numero='NOVA', hoje=hoje)
    logado.post(f'/cliente/{cliente.id}/propostas/status/Ok')
    assert not proposta_na_fila(db.session.get(Proposta, voltou.id), hoje)
    assert db.session.get(Proposta, nova.id).status_cobranca == 'Pendente'


def test_ok_todas_ok_e_remover_so_por_post(logado, db, cliente):
    p = _proposta(db, cliente, 45)
    for url in (f'/proposta/{p.id}/status/Ok', f'/cliente/{cliente.id}/propostas/status/Ok',
                '/importacao/vendas/ano/2025/remover'):
        assert logado.get(url).status_code == 405
    assert db.session.get(Proposta, p.id).status_cobranca == 'Pendente'


def test_data_da_cobranca_sobrevive_a_reabertura_pela_importacao(logado, db, cliente):
    from app.services.importacao.propostas import importar_propostas
    from tests.test_importacao import _arquivo, _csv_propostas

    hoje = hoje_brasilia()
    p = _proposta(db, cliente, 90, numero='1001', hoje=hoje)
    logado.post(f'/proposta/{p.id}/status/Ok')
    p = db.session.get(Proposta, p.id)
    assert p.data_ultima_cobranca == p.data_ultima_mudanca_status
    p.data_ultima_cobranca = p.data_ultima_mudanca_status = _ha(12, hoje)   # o OK foi há 12 dias
    db.session.commit()

    criada = p.data_criacao_proposta
    importar_propostas(_arquivo(_csv_propostas([
        f'1001,{cliente.cnpj},CLIENTE,"R$ 100,00",{criada:%d/%m/%Y %H:%M},V,F,1,2,a@b.com,c@d.com,e@f.com']), 'p.csv'))
    p = db.session.get(Proposta, p.id)
    assert p.status_cobranca == 'Pendente' and dias_desde_cobranca(p, hoje) == 12

    linha, = montar_painel([cliente], '', '', hoje=hoje)
    assert (linha['dias'], linha['cobrada_ha'], linha['sem_cobranca']) == (90, 12, 0)
    assert 'há 12 dias' in logado.get('/cobranca').get_data(as_text=True)
    assert 'cobrada há 12 dias' in logado.get(f'/cliente/{cliente.id}/propostas').get_data(as_text=True)


def test_ficha_conta_da_criacao_e_mostra_a_cobranca(db, cliente):
    from app.services.ficha import _propostas

    hoje = hoje_brasilia()
    p = _proposta(db, cliente, 90, ok=3, hoje=hoje)
    p.data_ultima_cobranca = p.data_ultima_mudanca_status
    db.session.commit()
    dados = _propostas([cliente.id], {})
    assert (dados['qtd'], dados['mais_antiga']['dias'], dados['mais_antiga']['cobrada_ha']) == (1, 90, 3)
    assert dados['mais_antiga_na_fila'] is None      # cobrada há 3 dias: não vira alerta
