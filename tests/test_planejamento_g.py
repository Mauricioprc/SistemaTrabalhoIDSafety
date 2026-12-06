"""Etapa G — metas em baldes exclusivos, cenários, distribuição mensal, acompanhamento. Só dados sintéticos."""
import json
from datetime import date

import pytest

from app.models import MetaAprovada, PremissaMeta, RegistroAcao
from app.services.metas_premissas import (_para_json, aprovar_meta, atualizar_referencias, definir_premissa,
                                          garantir_premissas, meta_vigente, voltar_ao_historico)
from app.services.planejamento.base import Pedido, corte_padrao
from app.services.planejamento.metas import (CENARIOS, PREMISSAS, acompanhamento, base_do_ano, distribuir,
                                             plano_cenario, plano_completo, referencias_historicas)

CORTE = date(2026, 12, 3)
_seq = iter(range(1, 10**6))


def pedido(data, centavos, grupo, **extras):
    return Pedido(id=next(_seq), data=data, cliente_id=grupo, grupo_id=grupo, total_centavos=centavos, **extras)


def todo_mes(ano, grupo, valor, ate=12):
    return [pedido(date(ano, mes, 10), valor, grupo) for mes in range(1, ate + 1)]


def cenario_base():
    """G1 estável (A), G2 em queda (não prioritário), G3 perdido em 2026, G4 só com proposta."""
    return (todo_mes(2025, 1, 100000) + todo_mes(2026, 1, 100000, 11)
            + todo_mes(2025, 2, 50000) + todo_mes(2026, 2, 30000, 11)
            + todo_mes(2025, 3, 10000, 6))


REALISTA = {'perda_base': 0.10, 'reajuste': 0.05, 'perda_volume_reajuste': 0.02, 'recuperacao_perdidos': 0.25,
            'recuperacao_queda': 0.5, 'novos_qtd': 2, 'novos_receita_media': 100000, 'conversao_propostas': 0.3}
PROPOSTAS = {('G', 4): 80000, ('G', 1): 5000}


def plano(pedidos=None, premissas=None, corte=CORTE):
    premissas = {c: dict(REALISTA) for c in CENARIOS} if premissas is None else premissas
    return plano_completo(pedidos if pedidos is not None else cenario_base(), PROPOSTAS, premissas, corte, 2027)


# ---------------------------------------------------------------- base do ano

def test_corte_padrao_e_o_ultimo_dia_completo():
    assert corte_padrao([]) is None
    assert corte_padrao([pedido(date(2026, 12, 3), 1, 1), pedido(date(2026, 11, 30), 1, 1)]) == date(2026, 12, 2)

def test_base_usa_real_nos_meses_fechados_e_dezembro_do_ano_anterior_rotulado():
    base = base_do_ano(cenario_base(), 2026, CORTE)
    assert base['meses_estimados'] == [12]
    assert base['meses'][12] == {'estimado': True, 'centavos': 150000}   # dez/2025 de G1 + G2
    assert base['meses'][11] == {'estimado': False, 'centavos': 130000}
    assert base['totais'][('G', 1)] == 1200000 and base['totais'][('G', 2)] == 11 * 30000 + 50000
    assert base['estimado_centavos'] == 150000 and base['total_centavos'] == 1200000 + 380000
    assert ('G', 3) not in base['totais']          # não faturou em 2026


def test_quando_dezembro_fecha_o_real_substitui_a_estimativa():
    pedidos = cenario_base() + [pedido(date(2026, 12, 20), 70000, 1), pedido(date(2026, 12, 21), 20000, 2)]
    base = base_do_ano(pedidos, 2026, date(2027, 1, 5))
    assert base['meses_estimados'] == [] and base['estimado_centavos'] == 0
    assert base['meses'][12] == {'estimado': False, 'centavos': 90000}
    assert base['totais'][('G', 1)] == 1100000 + 70000


def test_cliente_que_so_comprou_em_dezembro_do_ano_anterior_entra_na_estimativa_de_dezembro():
    """Regra literal pedida: dezembro estimado = dezembro do ano anterior, por entidade."""
    pedidos = todo_mes(2025, 1, 100000) + todo_mes(2026, 1, 100000, 11) + [pedido(date(2025, 12, 5), 40000, 7)]
    base = base_do_ano(pedidos, 2026, CORTE)
    assert base['meses'][12]['centavos'] == 140000 and base['totais'][('G', 7)] == 40000


def test_sem_ano_anterior_avisa():
    base = base_do_ano(todo_mes(2026, 1, 1000, 11), 2026, CORTE)
    assert base['avisos'] and base['meses'][12]['centavos'] == 0


# ---------------------------------------------------------------- baldes exclusivos

def test_baldes_sao_exclusivos_e_fecham_com_a_meta():
    realista = plano()['cenarios']['realista']
    assert realista['baldes'] == {'retida': 1422000, 'reajuste': 41238, 'recuperacao': 125000,
                                  'novos': 200000, 'propostas': 24000}
    assert realista['meta_total_centavos'] == 1812238
    linhas = {l['entidade']: l for l in realista['linhas']}
    assert {e: l['classe_plano'] for e, l in linhas.items()} == {
        ('G', 1): 'ativo', ('G', 2): 'ativo', ('G', 3): 'perdido', ('G', 4): 'proposta'}
    # cada entidade só puxa dos baldes da sua classe
    assert linhas[('G', 3)]['retida'] == linhas[('G', 3)]['reajuste'] == linhas[('G', 3)]['propostas'] == 0
    assert linhas[('G', 3)]['recuperacao'] == 15000                      # 60000 x 25%
    assert linhas[('G', 4)]['retida'] == linhas[('G', 4)]['recuperacao'] == 0
    assert linhas[('G', 4)]['propostas'] == 24000                        # 80000 x 30%
    assert linhas[('G', 2)]['recuperacao'] == 110000                     # (600000-380000) x 50%
    assert linhas[('G', 1)]['recuperacao'] == 0 and linhas[('G', 1)]['propostas'] == 0
    # soma das linhas + novos = meta total
    assert sum(l['meta'] for l in realista['linhas']) + realista['novos_centavos'] == realista['meta_total_centavos']
    assert sum(realista['baldes'].values()) == realista['meta_total_centavos']


def test_reajuste_incide_so_sobre_a_base_retida_com_perda_de_volume():
    linhas = {l['entidade']: l for l in plano()['cenarios']['realista']['linhas']}
    assert linhas[('G', 1)]['retida'] == 1080000
    assert linhas[('G', 1)]['reajuste'] == 31320   # 1.080.000 x (1,05 x 0,98 - 1)
    assert linhas[('G', 3)]['reajuste'] == 0 and linhas[('G', 4)]['reajuste'] == 0


def test_proposta_de_cliente_ativo_nao_conta_de_novo():
    realista = plano()['cenarios']['realista']
    assert realista['propostas_de_ativos_ignoradas_centavos'] == 5000
    assert realista['baldes']['propostas'] == 24000


def test_prioritarios_sao_a_classe_a_da_base():
    linhas = {l['entidade']: l for l in plano()['cenarios']['realista']['linhas']}
    assert linhas[('G', 1)]['prioritario'] and not linhas[('G', 2)]['prioritario']
    assert not linhas[('G', 3)]['prioritario'] and not linhas[('G', 4)]['prioritario']


def test_premissa_pendente_zera_o_balde_e_aparece_nas_pendencias():
    pendentes = dict(REALISTA, reajuste=None, conversao_propostas=None, novos_qtd=None)
    realista = plano(premissas={c: dict(pendentes) for c in CENARIOS})['cenarios']['realista']
    assert realista['baldes']['reajuste'] == 0 and realista['baldes']['propostas'] == 0
    assert realista['baldes']['novos'] == 0
    assert set(realista['pendencias']) == {'reajuste', 'conversao_propostas', 'novos_qtd'}
    assert not realista['completo']
    rotulos = [c['insumos'] for c in realista['contas']]
    assert any('PENDENTE' in str(valor) for insumo in rotulos for valor in insumo.values())


def test_cenarios_diferem_pela_perda_da_base():
    premissas = {c: dict(REALISTA) for c in CENARIOS}
    premissas['conservador']['perda_base'], premissas['agressivo']['perda_base'] = 0.2, 0.0
    metas = {c: v['meta_total_centavos'] for c, v in plano(premissas=premissas)['cenarios'].items()}
    assert metas['conservador'] < metas['realista'] < metas['agressivo']


def test_contas_mostram_formula_e_fonte_da_premissa():
    contas = {c['balde']: c for c in plano()['cenarios']['realista']['contas']}
    assert set(contas) == {'retida', 'reajuste', 'recuperacao', 'novos', 'propostas'}
    assert all(c['formula'] for c in contas.values())
    assert '(estimativa)' in contas['propostas']['insumos']['conversão']      # sem histórico = estimativa
    assert '(histórico)' in contas['retida']['insumos']['perda da base']
    assert contas['retida']['resultado'] == 1422000


# ---------------------------------------------------------------- distribuição mensal

@pytest.mark.parametrize('total', [0, 1, 7, 100001, 1812238, -12345])
def test_distribuir_soma_exata(total):
    pesos = {m: (m % 5 + 1) / 37 for m in range(1, 13)}
    partes = distribuir(total, pesos)
    assert sum(partes.values()) == total and set(partes) == set(pesos)
    assert distribuir(total, pesos) == partes   # determinístico


def test_distribuir_segue_os_pesos():
    partes = distribuir(1200, {1: 1, 2: 2, 3: 1})
    assert partes == {1: 300, 2: 600, 3: 300}


def test_meta_mensal_de_cada_linha_e_do_cenario_fecham():
    p = plano()
    realista = p['cenarios']['realista']
    for linha in realista['linhas']:
        assert sum(linha['mensal'].values()) == linha['meta']
    assert sum(realista['novos_mensal'].values()) == realista['novos_centavos']
    assert sum(realista['mensal'].values()) == realista['meta_total_centavos']
    assert abs(sum(p['pesos'].values()) - 1) < 1e-9


def test_sazonalidade_incompleta_distribui_igual_e_avisa():
    p = plano(pedidos=todo_mes(2026, 1, 100000, 3) + todo_mes(2025, 1, 100000, 3))
    assert any('Sazonalidade incompleta' in aviso for aviso in p['avisos'])
    assert all(abs(v - 1 / 12) < 1e-12 for v in p['pesos'].values())


# ---------------------------------------------------------------- referências históricas

def pedidos_historia():
    c = 100000
    return [pedido(date(2024, 3, 1), 2 * c, 1), pedido(date(2024, 3, 1), c, 2), pedido(date(2024, 3, 1), c, 3),
            pedido(date(2024, 3, 1), c, 4),
            pedido(date(2025, 3, 1), c, 1), pedido(date(2025, 3, 1), c, 2, data_conversao=date(2025, 1, 10)),
            pedido(date(2025, 3, 1), c, 3),
            pedido(date(2026, 3, 1), 1.5 * c if False else 150000, 1), pedido(date(2026, 3, 1), 50000, 4)]


def test_referencias_perda_da_base_vai_do_pior_ao_melhor_par_de_anos():
    ref = referencias_historicas(pedidos_historia(), CORTE, 2026)
    perda = ref['perda_base']
    assert perda['conservador'] == pytest.approx(2 / 3) and perda['agressivo'] == pytest.approx(0.2)
    assert perda['realista'] == pytest.approx((0.2 + 2 / 3) / 2)
    assert perda['agressivo'] <= perda['realista'] <= perda['conservador']


def test_referencias_de_recuperacao_e_novos():
    ref = referencias_historicas(pedidos_historia(), CORTE, 2026)
    assert ref['recuperacao_perdidos']['realista'] == pytest.approx(0.5)    # G4: 100000 -> 50000
    assert ref['recuperacao_queda']['realista'] == pytest.approx(0.5)       # G1 caiu 100000 e voltou 50000
    assert ref['novos_receita_media']['realista'] == 100000                  # G2 entrou em 2025
    assert ref['novos_qtd'] == {c: None for c in CENARIOS}                  # nunca inventada


def test_sem_historico_nao_inventa_numero():
    ref = referencias_historicas(todo_mes(2026, 1, 1000, 3), CORTE, 2026)
    assert all(v is None for chave in ('perda_base', 'recuperacao_perdidos', 'recuperacao_queda', 'novos_receita_media')
               for v in ref[chave].values())


# ---------------------------------------------------------------- premissas no banco

def test_garantir_cria_todas_pendentes_ou_do_historico(app):
    garantir_premissas()
    garantir_premissas()   # idempotente
    assert PremissaMeta.query.count() == len(PREMISSAS) * len(CENARIOS)
    assert all(p.valor is None for p in PremissaMeta.query.all())
    assert {p.fonte for p in PremissaMeta.query.filter_by(chave='conversao_propostas')} == {'premissa'}
    assert {p.fonte for p in PremissaMeta.query.filter_by(chave='perda_base')} == {'historico'}


def test_atualizar_referencias_preenche_historicas_e_respeita_premissa_do_usuario(app, db):
    atualizar_referencias(pedidos_historia(), CORTE, 2027)
    db.session.commit()
    perda = {p.cenario: p for p in PremissaMeta.query.filter_by(chave='perda_base')}
    assert perda['conservador'].valor == pytest.approx(2 / 3)
    assert PremissaMeta.query.filter_by(chave='conversao_propostas').first().valor is None   # sem histórico: pendente
    definir_premissa('perda_base', 'realista', 0.3, 'Maurício')
    db.session.commit()
    atualizar_referencias(pedidos_historia(), CORTE, 2027)
    perda = {p.cenario: p for p in PremissaMeta.query.filter_by(chave='perda_base')}
    assert perda['realista'].valor == 0.3 and perda['realista'].fonte == 'premissa'
    assert perda['realista'].referencia_historica == pytest.approx((0.2 + 2 / 3) / 2)   # só a referência se atualiza
    voltar_ao_historico('perda_base', 'realista', 'Gutierre')
    assert perda['realista'].valor == pytest.approx((0.2 + 2 / 3) / 2) and perda['realista'].fonte == 'historico'


def test_editar_premissa_audita_quem_mudou_de_que_para_que(app, db):
    definir_premissa('reajuste', 'realista', 0.06, 'Maurício')
    definir_premissa('reajuste', 'realista', 0.08, 'Gutierre')
    db.session.commit()
    premissa = PremissaMeta.query.filter_by(chave='reajuste', cenario='realista').one()
    assert premissa.valor == 0.08 and premissa.atualizado_por == 'Gutierre' and premissa.fonte == 'premissa'
    registros = RegistroAcao.query.filter_by(acao='alterou_premissa_meta').order_by(RegistroAcao.id).all()
    assert [(r.usuario, r.antes['valor'], r.depois['valor']) for r in registros] == [
        ('Maurício', None, 0.06), ('Gutierre', 0.06, 0.08)]


@pytest.mark.parametrize('chave,cenario,valor', [('reajuste', 'realista', 1.5), ('reajuste', 'realista', -0.1),
                                                  ('novos_qtd', 'realista', -1), ('nao_existe', 'realista', 0.1),
                                                  ('reajuste', 'outro', 0.1)])
def test_premissa_invalida_e_recusada_sem_gravar(app, db, chave, cenario, valor):
    with pytest.raises(ValueError):
        definir_premissa(chave, cenario, valor, 'Maurício')
    assert RegistroAcao.query.filter_by(acao='alterou_premissa_meta').count() == 0


# ---------------------------------------------------------------- aprovação versionada

def test_aprovar_recusa_com_pendencia_e_versiona(app, db):
    pendente = plano(premissas={c: dict(REALISTA, reajuste=None) for c in CENARIOS})
    with pytest.raises(ValueError, match='pendentes'):
        aprovar_meta(pendente, 'realista', 'Maurício')
    piso = aprovar_meta(pendente, 'realista', 'Maurício', permitir_pendentes=True)
    completa = plano()
    v2 = aprovar_meta(completa, 'realista', 'Gutierre')
    v3 = aprovar_meta(completa, 'conservador', 'Gutierre')
    db.session.commit()
    assert (piso.versao, v2.versao, v3.versao) == (1, 2, 1)
    assert meta_vigente(2027, 'realista').id == v2.id and meta_vigente(2027, 'agressivo') is None
    assert v2.meta_total_centavos == 1812238 and v2.aprovada_por == 'Gutierre'
    assert RegistroAcao.query.filter_by(acao='aprovou_meta').count() == 3
    assert piso.dados['pendencias'] == ['reajuste']


def test_meta_aprovada_nao_muda_quando_a_premissa_muda_depois(app, db):
    aprovada = aprovar_meta(plano(), 'realista', 'Maurício')
    db.session.commit()
    total = aprovada.meta_total_centavos
    otimista = plano(premissas={c: dict(REALISTA, perda_base=0.0) for c in CENARIOS})
    assert otimista['cenarios']['realista']['meta_total_centavos'] > total
    assert meta_vigente(2027, 'realista').meta_total_centavos == total


# ---------------------------------------------------------------- acompanhamento

def dados_aprovados():
    p = plano()
    return json.loads(json.dumps(_para_json(p['cenarios']['realista'], p) | {'versao': 1}, default=str))


def test_dados_aprovados_guardam_o_calculo_inteiro():
    dados = dados_aprovados()
    assert dados['ano'] == 2027 and dados['corte'] == '2026-12-03' and dados['baldes']['novos'] == 200000
    assert {l['entidade'] for l in dados['linhas']} == {'G:1', 'G:2', 'G:3', 'G:4'}
    assert dados['contas'] and dados['pesos'] and dados['meses_estimados'] == [12]


def test_acompanhamento_distingue_fechado_parcial_e_futuro():
    dados = dados_aprovados()
    reais = [pedido(date(2027, 1, 15), 90000, 1), pedido(date(2027, 2, 15), 120000, 1),
             pedido(date(2027, 3, 5), 40000, 1), pedido(date(2027, 2, 2), 30000, 2), pedido(date(2027, 1, 9), 11111, 99)]
    resultado = acompanhamento(dados, reais, date(2027, 3, 10))
    linhas = {l['linha']: l for l in resultado['linhas']}
    assert set(linhas) == {'G:1', 'demais', 'novos_fora_do_plano'}      # só G1 é prioritário
    meses = {m['mes']: m for m in linhas['G:1']['meses']}
    assert [meses[m]['status'] for m in (1, 2, 3, 4)] == ['fechado', 'fechado', 'parcial', 'futuro']
    assert meses[1]['realizado'] == 90000 and meses[2]['realizado'] == 120000 and meses[3]['realizado'] == 40000
    assert meses[1]['atingimento'] == pytest.approx(90000 / meses[1]['meta'])
    assert meses[3]['atingimento'] is None and meses[4]['atingimento'] is None   # parcial/futuro não se compara
    assert linhas['G:1']['realizado_fechados'] == 210000
    assert linhas['G:1']['meta_fechados'] == meses[1]['meta'] + meses[2]['meta']
    assert linhas['demais']['meses'][0]['realizado'] == 0 and linhas['demais']['meses'][0]['meta'] > 0
    assert {m['mes']: m['realizado'] for m in linhas['demais']['meses']}[2] == 30000
    assert {m['mes']: m['realizado'] for m in linhas['novos_fora_do_plano']['meses']}[1] == 11111
    assert resultado['parcial'] == [3]
    assert resultado['meta_ano'] == dados['meta_total_centavos']
    assert resultado['realizado_ate_corte'] == 90000 + 120000 + 40000 + 30000 + 11111


def test_acompanhamento_ignora_pedidos_depois_do_corte_e_de_outros_anos():
    dados = dados_aprovados()
    reais = [pedido(date(2027, 5, 1), 5000, 1), pedido(date(2026, 12, 30), 7000, 1)]
    resultado = acompanhamento(dados, reais, date(2027, 3, 10))
    assert resultado['realizado_ate_corte'] == 0
