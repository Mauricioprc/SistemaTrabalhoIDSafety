import csv
import io
from datetime import date
from pathlib import Path

import pytest
from flask_migrate import upgrade
from sqlalchemy import inspect
from werkzeug.datastructures import FileStorage

from app import create_app
from app.extensions import db as banco
from app.models import LoteImportacao, PedidoVenda, PedidoVendaItem
from app.services.importacao.vendas import importar_vendas

COLUNAS = ('Nº Pedido', 'Tipo', 'CNPJ/CPF', 'Empresa', 'Vendedor', 'Linhas do pedido',
           'Item', 'Linha do item', 'Qtd', 'Valor', 'Data Aprovação')
INICIO = date(2026, 1, 1)
FIM = date(2026, 1, 31)


def cabecalho(numero='100', valor='103,25', data='15/01/2026'):
    return (numero, 'PEDIDO', '00000000000', 'Empresa Sintética', 'Vendedor Teste',
            '', '', '', '', valor, data)


def item(numero='100/1', valor='100,00', qtd='1', linha='IDSAFETY'):
    return (numero, 'ITEM', '', '', '', '', 'Óculos sintéticos', linha, qtd, valor, '')


def arquivo(*linhas):
    texto = io.StringIO()
    writer = csv.writer(texto, delimiter=';')
    writer.writerow(COLUNAS)
    writer.writerows(linhas)
    return FileStorage(stream=io.BytesIO(texto.getvalue().encode('utf-8-sig')), filename='vendas.csv')


def importar(*linhas, inicio=INICIO, fim=FIM):
    return importar_vendas(arquivo(*linhas), inicio, fim, 'admin-teste')


def test_pedido_simples_com_item_antes_do_cabecalho(db):
    lote, duplicado = importar(item(), cabecalho())
    pedido = PedidoVenda.query.one()
    assert (lote.status, duplicado, lote.importado_por) == ('publicado', False, 'admin-teste')
    assert pedido.total_com_ipi_centavos == 10325
    assert pedido.diferenca_cabecalho_itens_centavos == 0
    assert pedido.qtd_pares == 1


def test_qtd_maior_que_um_sem_multiplicar_valor(db):
    importar(cabecalho(), item(qtd='30'))
    pedido = PedidoVenda.query.one()
    assert pedido.qtd_pares == 30
    assert pedido.itens[0].total_sem_ipi_centavos == 10000
    assert pedido.diferenca_cabecalho_itens_centavos == 0


def test_pedido_misto_com_sobra_no_maior_item(db):
    importar(cabecalho(valor='3,11'), item(valor='2,00'),
             item('100/2', valor='1,01', linha='ONE', qtd='20'))
    pedido = PedidoVenda.query.one()
    por_linha = {i.linha_produto: i.total_com_ipi_centavos for i in pedido.itens}
    assert por_linha == {'IDSAFETY': 207, 'ONE': 104}
    assert pedido.qtd_pares == 21
    assert pedido.diferenca_cabecalho_itens_centavos == 0


def test_divergencia_preserva_cabecalho_e_itens(db):
    lote, _ = importar(cabecalho(valor='110,00'), item())
    pedido = PedidoVenda.query.one()
    assert (pedido.total_com_ipi_centavos, pedido.diferenca_cabecalho_itens_centavos) == (11000, 675)
    assert pedido.itens[0].total_com_ipi_centavos == 10325
    assert lote.divergencias == [{'pedido': '100', 'oficial': 11000,
                                'calculado': 10325, 'diferenca': 675}]


@pytest.mark.parametrize(('linhas', 'linha', 'mensagem'), [
    ((item(),), 2, 'órfão'),
    ((cabecalho(), cabecalho(), item()), 3, 'duplicado'),
    ((cabecalho(), item(), item()), 4, 'duplicado'),
    ((cabecalho(), item(), cabecalho('200', valor='inválido'), item('200/1')), 4, 'monetário'),
    ((cabecalho(data='31/02/2026'), item()), 2, 'Data Aprovação'),
    ((cabecalho(),), 2, 'sem itens'),
])
def test_carga_com_erro_nao_publica(db, linhas, linha, mensagem):
    lote, _ = importar(*linhas)
    assert lote.status == 'rejeitado'
    assert any(e['linha'] == linha and mensagem in e['mensagem'] for e in lote.erros)
    assert PedidoVenda.query.count() == PedidoVendaItem.query.count() == 0


def test_reenvio_mesmo_arquivo(db):
    original, _ = importar(cabecalho(), item())
    reenvio, duplicado = importar(cabecalho(), item())
    assert duplicado and reenvio.id == original.id
    assert LoteImportacao.query.count() == PedidoVenda.query.count() == 1


def test_intervalo_sobreposto_sinaliza_ausente_e_atualiza_itens(db):
    importar(cabecalho('100', data='10/01/2026'), item('100/1'),
             cabecalho('200'), item('200/1'), cabecalho('300'), item('300/1'))
    lote, _ = importar(cabecalho('300', '206,50'), item('300/2', '200,00'),
                       inicio=date(2026, 1, 12))
    pedidos = {p.numero_externo: p for p in PedidoVenda.query.all()}
    assert lote.pedidos_ausentes == ['200']
    assert pedidos['100'].lote_ausencia_id is None
    assert pedidos['200'].lote_ausencia_id == lote.id
    assert pedidos['300'].total_com_ipi_centavos == 20650
    assert [i.numero_externo for i in pedidos['300'].itens] == ['300/2']
    assert PedidoVenda.query.count() == 3


def test_todos_os_usuarios_tem_os_mesmos_poderes(client, db):
    from app.models import Usuario

    for nome, senha in (('mauricio-teste', 'senha-mauricio-teste'), ('gutierre-teste', 'senha-gutierre-teste')):
        usuario = Usuario(nome=nome)
        usuario.definir_senha(senha)
        db.session.add(usuario)
    db.session.commit()
    for nome, senha in (('mauricio-teste', 'senha-mauricio-teste'), ('gutierre-teste', 'senha-gutierre-teste')):
        assert client.post('/login', data={'usuario': nome, 'senha': senha}).status_code == 302
        assert 'Importar pedidos de um ano' in client.get('/importacao').get_data(as_text=True)
        resposta = client.post('/importacao/vendas', data={
            'arquivo': (arquivo(cabecalho(), item()).stream, 'vendas.csv'),
        }, follow_redirects=True)
        assert resposta.status_code == 200
        assert b'pedido(s) publicado(s)' in resposta.data
        client.post('/logout')


def test_upgrade_em_banco_vazio(tmp_path):
    app = create_app({'SQLALCHEMY_DATABASE_URI': f'sqlite:///{(tmp_path / "upgrade.db").as_posix()}'})
    with app.app_context():
        assert not inspect(banco.engine).get_table_names()
        upgrade(directory=str(Path(__file__).resolve().parents[1] / 'migrations'))
        tabelas = inspect(banco.engine).get_table_names()
        assert set(banco.metadata.tables).issubset(tabelas)
        lote, _ = importar(cabecalho(), item())
        assert lote.status == 'publicado'
        assert PedidoVenda.query.one().qtd_pares == 1


def test_arredondamento_e_metricas(db, caplog):
    lote, _ = importar(cabecalho(valor='103,24'), item(qtd='30'),
                       cabecalho('101', '103,26'), item('101/1'),
                       cabecalho('102', '103,23'), item('102/1'))
    assert lote.qtd_arredondamentos == 2
    assert len(lote.divergencias_relevantes) == 1
    assert lote.soma_diferencas_centavos == -2
    assert (lote.qtd_pedidos, lote.qtd_itens, lote.qtd_pares, lote.total_com_ipi_centavos) == (3, 3, 32, 30973)
    assert PedidoVenda.query.first().cliente.tipo_documento == 'CPF'
    assert '11 dígitos' not in caplog.text


def test_um_arquivo_por_ano_nao_apaga_os_outros_anos(client, db):
    from app.services.importacao.vendas import anos_carregados

    with client.session_transaction() as sessao:
        sessao['usuario_id'] = 1
    for numero, data in (('500', '20/06/2025'), ('600', '15/03/2026')):
        client.post('/importacao/vendas', data={
            'arquivo': (arquivo(cabecalho(numero, data=data), item(f'{numero}/1')).stream, f'{numero}.csv')})
    lotes = LoteImportacao.query.order_by(LoteImportacao.id).all()
    assert [(l.cobertura_inicio, l.cobertura_fim) for l in lotes] == [
        (date(2025, 1, 1), date(2025, 12, 31)), (date(2026, 1, 1), date(2026, 12, 31))]
    assert {p.numero_externo: p.lote_ausencia_id for p in PedidoVenda.query} == {'500': None, '600': None}
    # Reimportar 2026 sem o pedido 600 marca só ele como ausente; 2025 fica intacto.
    client.post('/importacao/vendas', data={
        'arquivo': (arquivo(cabecalho('601', data='16/03/2026'), item('601/1')).stream, '2026b.csv')})
    ausentes = {p.numero_externo for p in PedidoVenda.query if p.lote_ausencia_id is not None}
    assert ausentes == {'600'}
    assert [(a['ano'], a['pedidos']) for a in anos_carregados()] == [(2026, 1), (2025, 1)]


def test_sugere_datas_apenas_pelos_cabecalhos():
    from app.services.importacao.vendas import sugerir_cobertura

    csv = arquivo(cabecalho(data='25/01/2026'), item(),
                  cabecalho('101', data='03/01/2026'), item('101/1'))
    assert sugerir_cobertura(csv) == (date(2026, 1, 3), date(2026, 1, 25))


def test_cliente_de_venda_fica_fora_ate_validacao(db):
    from app.services.priorizacao import calcular_score
    from app.services.radar import cliente_novo, cliente_sem_comprar
    from tests.conftest import cria_indicador_retencao, dias_atras

    importar(cabecalho(), item())
    cliente = PedidoVenda.query.one().cliente
    cliente.data_cadastro = dias_atras(1)
    cria_indicador_retencao(db, cliente, dias_desde_ultimo_pedido=60)
    assert cliente.origem == 'pedido_venda'
    assert not cliente_novo(cliente)
    assert not cliente_sem_comprar(cliente)
    assert calcular_score(cliente).score == 0
    cliente.cadastro_validado_em = dias_atras(0)
    assert cliente_novo(cliente)
    assert cliente_sem_comprar(cliente)
    assert calcular_score(cliente).score > 0


def test_remover_ano_apaga_so_aquele_ano_e_deixa_reimportar(client, db):
    from app.models import PedidoVendaItem, RegistroAcao

    with client.session_transaction() as sessao:
        sessao['usuario_id'] = 1
    conteudo_2025 = (cabecalho('500', data='20/06/2025'), item('500/1'))
    for linhas, nome in ((conteudo_2025, '2025.csv'), ((cabecalho('600', data='15/03/2026'), item('600/1')), '2026.csv')):
        client.post('/importacao/vendas', data={'arquivo': (arquivo(*linhas).stream, nome)})

    assert 'Remover' in client.get('/importacao').get_data(as_text=True)
    tela = client.get('/importacao/vendas/ano/2025/remover').get_data(as_text=True)
    assert 'todos os 1 pedidos de 2025' in tela and '2025.csv' in tela

    # Sem digitar o ano, nada é apagado.
    client.post('/importacao/vendas/ano/2025/remover', data={'confirmacao': ''})
    assert PedidoVenda.query.count() == 2

    client.post('/importacao/vendas/ano/2025/remover', data={'confirmacao': '2025'})
    assert [p.numero_externo for p in PedidoVenda.query] == ['600']
    assert PedidoVendaItem.query.count() == 1
    status = {l.nome_arquivo: l.status for l in LoteImportacao.query}
    assert status == {'2025.csv': 'removido', '2026.csv': 'publicado'}
    assert RegistroAcao.query.filter_by(acao='remocao_vendas_ano').count() == 1

    # O mesmo arquivo pode ser importado de novo (não é tratado como "já publicado").
    client.post('/importacao/vendas', data={'arquivo': (arquivo(*conteudo_2025).stream, '2025.csv')})
    assert {p.numero_externo for p in PedidoVenda.query} == {'500', '600'}


def test_remover_ano_sem_pedidos_volta_para_importacao(client, db):
    with client.session_transaction() as sessao:
        sessao['usuario_id'] = 1
    resposta = client.get('/importacao/vendas/ano/2019/remover')
    assert resposta.status_code == 302 and resposta.headers['Location'].endswith('/importacao')
