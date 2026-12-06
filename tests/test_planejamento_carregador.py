"""Carregador de pedidos do banco para as análises do planejamento. Dados sintéticos."""
from datetime import date

from app.extensions import db as _db
from app.models import Cliente, GrupoEconomico, IndicadorRetencao, LoteImportacao, PedidoVenda, Segmento
from app.services.grupos import mesclar_grupos
from app.services.planejamento.base import carregar_pedidos, carregar_retencao
from app.services.planejamento.faturamento import faturamento_por_periodo
from app.services.planejamento.ponte import ponte
from tests.test_vendas import cabecalho, importar, item


def novo_pedido(numero, cliente, data, centavos, lote, ausente=None):
    pedido = PedidoVenda(numero_externo=numero, cliente=cliente, empresa='Empresa', data_aprovacao=data,
                         total_com_ipi_centavos=centavos, diferenca_cabecalho_itens_centavos=0,
                         lote_id=lote.id, lote_ausencia_id=ausente)
    _db.session.add(pedido)
    return pedido


def lote(db):
    registro = LoteImportacao(hash_arquivo='h' * 64, nome_arquivo='x.csv', cobertura_inicio=date(2025, 1, 1),
                              cobertura_fim=date(2026, 12, 31), importado_por='teste', status='publicado')
    db.session.add(registro)
    db.session.flush()
    return registro


def test_pedidos_ausentes_ficam_fora_e_voltam_em_excluidos(db):
    cliente = Cliente(razao_social='Cliente', cnpj='11111111000111')
    db.session.add(cliente)
    registro = lote(db)
    novo_pedido('1', cliente, date(2026, 1, 5), 1000, registro)
    novo_pedido('2', cliente, date(2026, 1, 6), 400, registro, ausente=registro.id)
    novo_pedido('3', None, date(2026, 1, 7), 50, registro)
    db.session.commit()

    pedidos, excluidos = carregar_pedidos()
    assert sorted(p.total_centavos for p in pedidos) == [50, 1000]
    assert excluidos['ausentes'] == {'pedidos': 1, 'centavos': 400}
    assert [p.cliente_id for p in pedidos if p.total_centavos == 50] == [None]
    assert len(carregar_pedidos(incluir_ausentes=True)[0]) == 3


def test_grupo_do_pedido_segue_a_mesclagem(db):
    um, dois = (GrupoEconomico(codigo=c, nome=f'Grupo {c}', total_proprio_centavos=10, total_vendas_centavos=10)
                for c in '12')
    db.session.add_all([um, dois])
    db.session.flush()
    a = Cliente(razao_social='A', cnpj='11111111000111', grupo_id=um.id, grupo_abc_id=um.id, origem_vinculo='abc_explicito')
    b = Cliente(razao_social='B', cnpj='22222222000122', grupo_id=dois.id, grupo_abc_id=dois.id, origem_vinculo='abc_explicito')
    db.session.add_all([a, b])
    registro = lote(db)
    novo_pedido('1', a, date(2026, 1, 5), 100, registro)
    novo_pedido('2', b, date(2026, 1, 6), 200, registro)
    db.session.commit()
    assert {p.grupo_id for p in carregar_pedidos()[0]} == {um.id, dois.id}

    mesclar_grupos([dois.id], um.id)
    db.session.commit()
    pedidos = carregar_pedidos()[0]
    assert {p.grupo_id for p in pedidos} == {um.id}
    janeiro = faturamento_por_periodo(pedidos, [2026], date(2026, 12, 3), 1, 'grupo')[2026][0]
    assert (janeiro['centavos'], janeiro['clientes']) == (300, 1)  # dois CNPJs, um grupo


def test_ponte_fecha_com_pedidos_vindos_do_importador_real(db):
    importar(cabecalho('100', '103,24', '10/03/2025'), item('100/1', '100,00', '1'),
             inicio=date(2025, 1, 1), fim=date(2025, 12, 31))
    importar(cabecalho('200', '206,50', '10/03/2026'), item('200/1', '200,00', '2'),
             inicio=date(2026, 1, 1), fim=date(2026, 12, 31))
    pedidos, _ = carregar_pedidos()
    assert sorted(p.diferenca_centavos for p in pedidos) == [-1, 0]
    resultado = ponte(pedidos, 2025, 2026, date(2026, 12, 3))
    assert (resultado['total_base'], resultado['total_comp']) == (10324, 20650)
    assert resultado['arredondamento'] == 1
    assert (resultado['novas'] + resultado['perdidas'] + resultado['volume'] + resultado['preco_mix']
            + resultado['arredondamento']) == resultado['variacao'] == 10326


def test_carregador_traz_segmento_canal_conversao_retencao_e_cobertura(db):
    segmento = Segmento(nome='Usinas')
    db.session.add(segmento)
    db.session.flush()
    validado = Cliente(razao_social='A', cnpj='11111111000111', canal='B2B', segmento_id=segmento.id,
                       segmento_status='validado')
    proposta = Cliente(razao_social='B', cnpj='22222222000122', canal='B2O', segmento_id=segmento.id,
                       segmento_status='proposta')
    db.session.add_all([validado, proposta])
    db.session.flush()
    db.session.add_all([
        IndicadorRetencao(cliente_id=validado.id, data_conversao=date(2026, 2, 1), gauge_percentual=75),
        IndicadorRetencao(cliente_id=proposta.id, gauge_percentual=10)])
    registro = lote(db)
    novo_pedido('1', validado, date(2026, 1, 5), 100, registro)
    novo_pedido('2', proposta, date(2026, 1, 6), 200, registro)
    db.session.commit()

    pedidos, info = carregar_pedidos()
    por_valor = {p.total_centavos: p for p in pedidos}
    assert (por_valor[100].segmento, por_valor[100].segmento_validado, por_valor[100].canal) == ('Usinas', True, 'B2B')
    assert (por_valor[200].segmento, por_valor[200].segmento_validado, por_valor[200].canal) == ('Usinas', False, 'B2O')
    assert por_valor[100].data_conversao == date(2026, 2, 1) and por_valor[200].data_conversao is None
    assert (info['cobertura_inicio'], info['cobertura_fim']) == (date(2025, 1, 1), date(2026, 12, 31))
    retencao = carregar_retencao()
    assert retencao[validado.id].termometro == 'vermelho' and retencao[validado.id].gauge == 75.0
    assert retencao[proposta.id].termometro == 'verde'
