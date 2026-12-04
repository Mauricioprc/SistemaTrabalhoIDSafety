from datetime import date
from io import BytesIO

import pytest

from app.models import ClasseABC, IndicadorRetencao
from app.services.importacao.curva_abc import CurvaABCImportador
from app.services.importacao.parsing import parse_centavos_brl
from app.services.importacao.retencao import RetencaoImportador
from tests.conftest import cria_cliente


@pytest.mark.parametrize('valor', ['', 'nan', 'R$ abc', '1.2,34', '1,234'])
def test_moeda_invalida_gera_erro(valor):
    with pytest.raises(ValueError):
        parse_centavos_brl(valor)


def test_centavos():
    assert parse_centavos_brl('R$ 1.234,56') == 123456


def test_abc_vincula_documento_e_acomoda_legado(db):
    por_doc = cria_cliente(db, '11111111000191', 'Cliente por documento')
    legado = cria_cliente(db, '22222222000100', 'Cliente Legado')
    inicio, fim = date(2025, 7, 1), date(2026, 6, 30)
    importador = CurvaABCImportador(inicio, fim)
    por_documento = 'Razão Social;CNPJ/CPF;Classe;Total Vendas\nNome antigo;11111111000191;A;R$ 100,00'
    sem_documento = 'Razão Social;Classe;Total Vendas\nCliente Legado;B;R$ 20,00'
    for csv in (por_documento, sem_documento):
        resultado = importador.processar(BytesIO(csv.encode('utf-8-sig')))
        assert resultado.qtd_erros == 0
    db.session.commit()
    registros = {a.cliente_id: a for a in ClasseABC.query.all()}
    assert registros[por_doc.id].janela_inicio == inicio
    assert registros[por_doc.id].janela_fim == fim
    assert registros[por_doc.id].importado_em is not None
    assert registros[legado.id].classe == 'B'


def test_retencao_sem_coluna_de_queda_registra_desconhecido(db, caplog):
    csv = ('Razão Social;CNPJ/CPF;Gauge;Previsão de Queda\n'
           'Empresa Sintética;11111111000191;Alerta;31/01/2026')
    resultado = RetencaoImportador().processar(BytesIO(csv.encode('utf-8-sig')))
    db.session.commit()
    indicador = IndicadorRetencao.query.one()
    assert indicador.ira_cair is None
    assert indicador.gauge == 'Alerta'
    assert indicador.previsao_queda == date(2026, 1, 31)
    assert 'Irá Cair?' in resultado.extra['avisos'][0]
    assert 'Irá Cair?' in caplog.text
