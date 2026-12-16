"""Histórico de saídas de propostas e conversão aproximada — dados sintéticos."""
import io
from datetime import date, datetime
from types import SimpleNamespace as NS

from werkzeug.datastructures import FileStorage

from app.models import Proposta, PropostaSaida
from app.services.importacao.propostas import importar_propostas
from app.services.planejamento.propostas import classificar_saida, conversao_aproximada
from tests.conftest import cria_cliente

HEADER = ('Nº Proposta,Cnpj/Cpf,Razão Social,Total,Data Criação,Vendedor,Contato,Celular,Telefone,'
          'Email Solicit.,Email Aprov.,Email NF')


def _arquivo(numeros):
    linhas = [f'{n},22222222000100,BETA LTDA,"R$ {v},00",01/12/2026 10:00,VEND,Fulano,111,222,a@b.com,c@d.com,e@f.com'
              for n, v in numeros]
    conteudo = '\n'.join([HEADER] + linhas)
    return FileStorage(stream=io.BytesIO(conteudo.encode('utf-8-sig')), filename='propostas.csv')


def test_importacao_registra_saida_com_valor_e_usuario(db):
    cria_cliente(db, cnpj='22222222000100', razao_social='BETA LTDA')
    db.session.commit()
    importar_propostas(_arquivo([('1001', 100), ('1002', 200)]), 'reis')
    importar_propostas(_arquivo([('1001', 100)]), 'reis')

    saidas = PropostaSaida.query.all()
    assert [s.numero_proposta for s in saidas] == ['1002']
    assert saidas[0].valor_centavos == 20000
    assert saidas[0].registrado_por == 'reis'
    assert saidas[0].data_criacao_proposta == datetime(2026, 12, 1, 10, 0)
    assert {p.numero_proposta for p in Proposta.query.all()} == {'1001'}


def test_proposta_que_volta_para_a_lista_apaga_a_saida(db):
    cria_cliente(db, cnpj='22222222000100', razao_social='BETA LTDA')
    db.session.commit()
    importar_propostas(_arquivo([('1001', 100), ('1002', 200)]))
    importar_propostas(_arquivo([('1001', 100)]))
    assert PropostaSaida.query.count() == 1
    importar_propostas(_arquivo([('1001', 100), ('1002', 200)]))
    assert PropostaSaida.query.count() == 0


def test_saida_nao_e_registrada_quando_a_trava_cancela_a_importacao(db):
    cria_cliente(db, cnpj='22222222000100', razao_social='BETA LTDA')
    db.session.commit()
    importar_propostas(_arquivo([(str(1000 + i), 100) for i in range(12)]))
    try:
        importar_propostas(_arquivo([('1000', 100)]))
    except Exception:
        pass
    assert PropostaSaida.query.count() == 0


def _saida(cliente_id=1, saiu=date(2027, 1, 10), criada=None, centavos=100_00):
    return NS(cliente_id=cliente_id, saiu_em=datetime.combine(saiu, datetime.min.time()),
              data_criacao_proposta=criada, valor_centavos=centavos)


def test_classificar_saida_aprovada_aguardando_perdida():
    s = _saida()
    assert classificar_saida(s, [date(2027, 2, 1)], hoje=date(2027, 2, 5)) == 'aprovada'
    assert classificar_saida(s, [date(2026, 12, 20)], hoje=date(2027, 2, 5)) == 'aprovada'  # até 30 dias antes
    assert classificar_saida(s, [], hoje=date(2027, 2, 5)) == 'aguardando'                  # janela de 60 dias aberta
    assert classificar_saida(s, [], hoje=date(2027, 3, 12)) == 'perdida'
    assert classificar_saida(s, [date(2027, 3, 20)], hoje=date(2027, 4, 1)) == 'perdida'    # pedido fora da janela


def test_pedido_anterior_a_criacao_da_proposta_nao_conta():
    s = _saida(criada=datetime(2027, 1, 5, 9, 0))
    assert classificar_saida(s, [date(2027, 1, 2)], hoje=date(2027, 4, 1)) == 'perdida'
    assert classificar_saida(s, [date(2027, 1, 6)], hoje=date(2027, 4, 1)) == 'aprovada'


def test_conversao_aproximada_taxas_e_periodo():
    pedidos = [NS(cliente_id=1, data=date(2027, 1, 20)), NS(cliente_id=None, data=date(2027, 1, 20))]
    saidas = [_saida(1, centavos=300_00), _saida(2, centavos=100_00), _saida(3, saiu=date(2027, 3, 1)),
              _saida(1, saiu=date(2026, 11, 1))]
    r = conversao_aproximada(saidas, pedidos, hoje=date(2027, 3, 20), desde=date(2027, 1, 1))
    assert r['aprovada'] == {'qtd': 1, 'centavos': 300_00}
    assert r['perdida'] == {'qtd': 1, 'centavos': 100_00}
    assert r['aguardando']['qtd'] == 1
    assert r['taxa_qtd'] == 0.5 and r['taxa_valor'] == 0.75
    assert conversao_aproximada([], pedidos, hoje=date(2027, 3, 20))['taxa_qtd'] is None
