"""Painel com escolha do ano e do ano de comparação. Só dados sintéticos."""
from datetime import date

import pytest

from app.models import GrupoEconomico, LoteImportacao
from app.services.planejamento import cache
from tests.conftest import cria_cliente
from tests.test_planejamento_h import logado, pedido  # noqa: F401  (fixture e ajudante)


@pytest.fixture()
def tres_anos(db):
    """Grupo A: R$ 100 por mês em 2024, R$ 200 em 2025 e R$ 300 em 2026 (até nov). Corte = 02/12/2026."""
    lote = LoteImportacao(hash_arquivo='a' * 64, nome_arquivo='x.csv', cobertura_inicio=date(2024, 1, 1),
                          cobertura_fim=date(2026, 12, 31), importado_por='teste', status='publicado')
    db.session.add(lote)
    db.session.flush()
    grupo = GrupoEconomico(codigo='A', nome='Grupo A', total_vendas_centavos=1)
    db.session.add(grupo)
    db.session.flush()
    cliente = cria_cliente(db, '11111111000111', 'Cliente A', grupo_id=grupo.id, origem_vinculo='abc_explicito', canal='B2B')
    for mes in range(1, 13):
        pedido(db, lote, cliente, date(2024, mes, 10), 10000)
        pedido(db, lote, cliente, date(2025, mes, 10), 20000)
        if mes <= 11:
            pedido(db, lote, cliente, date(2026, mes, 10), 30000)
    pedido(db, lote, cliente, date(2026, 12, 3), 500)
    db.session.commit()
    return cache.recalcular('teste').dados['bi']


def test_historico_tem_os_pares_de_anos_menos_o_padrao(app, tres_anos):
    hist = tres_anos['historico']
    assert hist['anos'] == [2024, 2025, 2026]
    assert set(hist['secoes']) == {'2025-2024', '2026-2024'}   # 2026-2025 é o painel padrão (por_canal)


def test_ano_fechado_contra_o_anterior_usa_o_ano_inteiro_sem_previsao(app, tres_anos):
    s = tres_anos['historico']['secoes']['2025-2024']['todos']
    fat = s['kpis']['faturamento']
    assert fat['valor'] == 12 * 20000 and fat['anterior'] == 12 * 10000 and fat['previsao'] == 0
    assert s['mensal']['atual'] == [20000] * 12 and s['mensal']['anterior'] == [10000] * 12
    assert 'B2B' in tres_anos['historico']['secoes']['2025-2024']


def test_comparar_com_ano_nao_vizinho(app, tres_anos):
    s = tres_anos['historico']['secoes']['2026-2024']['todos']
    assert s['mensal']['anterior'] == [10000] * 12           # 2024 no lugar do "ano anterior"
    assert s['mensal']['ano_comparacao'] == 2024
    assert s['kpis']['faturamento']['anterior'] == 12 * 10000
    assert s['novos'] is None                                  # novos só vale contra o ano imediatamente anterior


def test_painel_mostra_o_ano_escolhido(logado, app, tres_anos):
    html = logado.get('/?ano=2025&comp=2024').get_data(as_text=True)
    assert '2025 contra 2024' in html
    assert '<option value="2025" selected>' in html and '<option value="2024" selected>' in html
    html = logado.get('/?ano=2026&comp=2024').get_data(as_text=True)
    assert '2026 contra 2024' in html and 'previsão sobre 2024' in html


def test_painel_ignora_escolha_invalida(logado, app, tres_anos):
    for url in ('/?ano=2030', '/?ano=abc&comp=x', '/?ano=2025&comp=2026', '/?ano=2024'):
        html = logado.get(url).get_data(as_text=True)
        assert 'contra' in html, url
    assert '2026 contra 2025' in logado.get('/?ano=2030').get_data(as_text=True)
    assert '2025 contra 2024' in logado.get('/?ano=2025&comp=2026').get_data(as_text=True)


def test_canal_mantem_os_anos(logado, app, tres_anos):
    html = logado.get('/?ano=2025&comp=2024').get_data(as_text=True)
    assert 'canal=B2B' in html and 'ano=2025' in html
    html = logado.get('/?ano=2025&comp=2024&canal=B2B').get_data(as_text=True)
    assert '2025 contra 2024' in html


def test_painel_resume_propostas_e_risco_sem_tabela(logado, app, tres_anos):
    html = logado.get('/').get_data(as_text=True)
    assert 'Propostas pendentes hoje' in html and 'Clientes em risco hoje' in html
    assert 'Últimos 24 meses (real)' not in html
