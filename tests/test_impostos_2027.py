"""Reforma tributária: valor sem imposto nos pedidos, meta calculada sem imposto e mostrada com imposto,
acompanhamento na mesma unidade da meta aprovada. Dados sintéticos."""
import json
from datetime import date

import pytest

from app.models import Cliente, MetaAprovada, PedidoVendaItem
from app.services.metas_premissas import _para_json, aprovar_meta, definir_premissa, garantir_premissas, premissas_para_plano
from app.services.planejamento.base import (Pedido, carregar_pedidos, carregar_pedidos_leves, imposto_do_pedido,
                                            sem_imposto)
from app.services.planejamento.metas import CENARIOS, IMPOSTO_META_PADRAO, acompanhamento, plano_completo
from tests.test_planejamento_carregador import lote, novo_pedido
from tests.test_planejamento_h import dados, logado  # noqa: F401  (fixtures das telas)

CORTE = date(2026, 12, 3)
_seq = iter(range(1, 10**6))
IPI = 0.0325


def pedido(data, sem, grupo, imposto=IPI):
    """Pedido com o total do cabeçalho = sem imposto x (1 + imposto)."""
    total = round(sem * (1 + imposto))
    return Pedido(id=next(_seq), data=data, cliente_id=grupo, grupo_id=grupo, total_centavos=total,
                  imposto_centavos=total - sem)


def historia():
    return ([pedido(date(2025, m, 10), 100000, 1) for m in range(1, 13)]
            + [pedido(date(2026, m, 10), 110000, 1) for m in range(1, 12)])


PREMISSAS = {'perda_base': 0.0, 'reajuste': 0.0, 'perda_volume_reajuste': 0.0, 'recuperacao_perdidos': 0.0,
             'recuperacao_queda': 0.0, 'novos_qtd': 0, 'novos_receita_media': 0, 'conversao_propostas': 0.0}


def plano(imposto_meta=None):
    premissas = {c: dict(PREMISSAS, imposto_meta=imposto_meta) for c in CENARIOS}
    return plano_completo(historia(), {}, premissas, CORTE, 2027)


def test_imposto_do_pedido_e_o_total_menos_os_itens():
    assert imposto_do_pedido(10325, 10000) == 325
    assert imposto_do_pedido(10000, 10000) == 0       # 2027 se o cabeçalho vier sem imposto
    assert imposto_do_pedido(10845, 10000) == 845     # 2027 se vier com CBS/IBS
    assert imposto_do_pedido(10325, None) == 0 and imposto_do_pedido(10325, 0) == 0   # sem itens: não separa


def test_sem_imposto_troca_o_total_e_mantem_o_resto():
    original = pedido(date(2026, 3, 1), 10000, 7)
    [convertido] = sem_imposto([original])
    assert convertido.total_centavos == 10000 and convertido.imposto_centavos == 0
    assert (convertido.id, convertido.data, convertido.grupo_id) == (original.id, original.data, original.grupo_id)
    assert original.sem_imposto_centavos == 10000 and original.total_centavos == 10325


def test_base_e_meta_sem_imposto_e_meta_mostrada_com_imposto():
    p = plano()
    cen = p['cenarios']['realista']
    base_sem = 11 * 110000 + 100000                      # dezembro estimado pelo de 2025
    assert p['base']['total_centavos'] == base_sem
    assert p['base_com_imposto_centavos'] == 11 * round(110000 * 1.0325) + round(100000 * 1.0325)
    assert p['imposto_base_centavos'] == p['base_com_imposto_centavos'] - base_sem
    assert cen['meta_total_centavos'] == base_sem         # sem perda nem reajuste: meta = base
    assert cen['fator_imposto'] == IMPOSTO_META_PADRAO
    assert cen['meta_com_imposto_centavos'] == round(base_sem * (1 + IMPOSTO_META_PADRAO))
    assert cen['imposto_meta_centavos'] == cen['meta_com_imposto_centavos'] - base_sem
    assert sum(cen['mensal_com_imposto'].values()) == cen['meta_com_imposto_centavos']
    [linha] = cen['linhas']
    assert linha['meta_com_imposto'] == cen['meta_com_imposto_centavos']
    assert cen['crescimento_sobre_base'] == 0         # crescimento sem imposto: o IPI que sai não vira queda


def test_premissa_de_imposto_muda_so_o_valor_mostrado():
    padrao, outro = plano()['cenarios']['realista'], plano(0.10)['cenarios']['realista']
    assert outro['meta_total_centavos'] == padrao['meta_total_centavos']
    assert outro['meta_com_imposto_centavos'] == round(padrao['meta_total_centavos'] * 1.10)
    assert outro['pendencias'] == padrao['pendencias'] == []


def test_imposto_vazio_nao_vira_pendencia():
    cen = plano(None)['cenarios']['realista']
    assert 'imposto_meta' not in cen['pendencias'] and cen['fator_imposto'] == IMPOSTO_META_PADRAO


def aprovados(p=None):
    p = p or plano()
    return json.loads(json.dumps(_para_json(p['cenarios']['realista'], p) | {'versao': 1}, default=str))


def test_meta_aprovada_guarda_unidade_e_valor_com_imposto():
    d = aprovados()
    assert d['unidade'] == 'sem_imposto' and d['fator_imposto'] == IMPOSTO_META_PADRAO
    assert d['meta_com_imposto_centavos'] == plano()['cenarios']['realista']['meta_com_imposto_centavos']
    assert d['linhas'][0]['meta_com_imposto'] == d['meta_com_imposto_centavos']


def test_acompanhamento_compara_sem_imposto_e_mostra_com_imposto_a_parte():
    reais = [pedido(date(2027, 1, 15), 100000, 1, imposto=0.0845)]
    r = acompanhamento(aprovados(), reais, date(2027, 2, 10))
    assert r['sem_imposto'] is True
    assert r['realizado_ate_corte'] == 100000
    assert r['realizado_com_imposto'] == round(100000 * 1.0845)
    assert r['meta_ano_com_imposto'] == aprovados()['meta_com_imposto_centavos']


def test_acompanhamento_de_meta_antiga_segue_com_imposto():
    antiga = aprovados()
    for chave in ('unidade', 'fator_imposto', 'meta_com_imposto_centavos'):
        antiga.pop(chave)
    reais = [pedido(date(2027, 1, 15), 100000, 1)]
    r = acompanhamento(antiga, reais, date(2027, 2, 10))
    assert r['sem_imposto'] is False
    assert r['realizado_ate_corte'] == round(100000 * 1.0325) and r['meta_ano_com_imposto'] == r['meta_ano']


def _itens(pedido_db, *valores):
    for n, valor in enumerate(valores, 1):
        pedido_db.itens.append(PedidoVendaItem(numero_externo=f'{pedido_db.numero_externo}/{n}', item='Óculos',
                                               linha_produto='IDSAFETY', quantidade=1, total_sem_ipi_centavos=valor,
                                               total_com_ipi_centavos=round(valor * 1.0325)))


def test_carregadores_trazem_o_imposto_de_cada_pedido(db):
    cliente = Cliente(razao_social='Cliente', cnpj='11111111000111')
    db.session.add(cliente)
    registro = lote(db)
    a = novo_pedido('1', cliente, date(2026, 1, 5), 20650, registro)
    _itens(a, 10000, 10000)
    novo_pedido('2', cliente, date(2026, 1, 6), 999, registro)      # sem itens
    db.session.commit()
    for carregar in (lambda: carregar_pedidos()[0], carregar_pedidos_leves):
        por_total = {p.total_centavos: p for p in carregar()}
        assert por_total[20650].imposto_centavos == 650 and por_total[20650].sem_imposto_centavos == 20000
        assert por_total[999].imposto_centavos == 0


def test_premissa_de_imposto_nasce_com_o_exemplo_do_financeiro_e_aceita_troca(app, db):
    garantir_premissas()
    valores, fontes = premissas_para_plano()
    assert {valores[c]['imposto_meta'] for c in CENARIOS} == {IMPOSTO_META_PADRAO}
    definir_premissa('imposto_meta', 'realista', 0.09, 'Reis')
    with pytest.raises(ValueError):
        definir_premissa('imposto_meta', 'realista', 1.5, 'Reis')
    db.session.commit()
    assert premissas_para_plano()[0]['realista']['imposto_meta'] == 0.09


def test_aprovar_guarda_a_meta_sem_imposto_na_coluna(app, db):
    p = plano()
    meta = aprovar_meta(p, 'realista', 'Reis')
    assert meta.meta_total_centavos == p['cenarios']['realista']['meta_total_centavos']
    assert meta.dados['meta_com_imposto_centavos'] == p['cenarios']['realista']['meta_com_imposto_centavos']


# ---------------------------------------------------------------- telas


@pytest.fixture()
def com_ipi(db, dados):
    """Os pedidos sintéticos da etapa H, agora com cabeçalho = itens + 3,25% de IPI."""
    from app.models import PedidoVenda
    for p in PedidoVenda.query.all():
        p.total_com_ipi_centavos = round(sum(i.total_sem_ipi_centavos for i in p.itens) * 1.0325)
    db.session.commit()
    return dados


def test_tela_de_metas_mostra_com_impostos_e_cresce_sem_impostos(logado, app, db, com_ipi):
    from app.services.planejamento import cache
    cache.recalcular()
    db.session.commit()
    texto = logado.get('/planejamento/metas').get_data(as_text=True)
    for trecho in ('R$ com impostos (IPI até 2026, CBS/IBS a partir de 2027)', 'sobre 2026 sem impostos',
                   'sem impostos +', 'de impostos (8,45%)', 'Sem impostos, para não confundir', 'imposto sobre o preço'):
        assert trecho in texto, trecho
    logado.post('/planejamento/metas/aprovar', data={'cenario': 'realista', 'permitir_pendentes': 'sim'})
    meta = MetaAprovada.query.one()
    assert meta.dados['unidade'] == 'sem_imposto'
    texto = logado.get('/planejamento/metas').get_data(as_text=True)
    assert 'com impostos.' in texto and 'A tabela abaixo compara sem impostos' in texto
    assert logado.get('/planejamento/plano-clientes').status_code == 200
    painel = logado.get('/').get_data(as_text=True)
    assert 'Sem impostos:' in painel
