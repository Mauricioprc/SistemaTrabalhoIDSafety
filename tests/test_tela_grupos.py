"""Tela /grupos: lista de grupos ativos, sugestões e mesclagem livre. Dados sintéticos."""
from datetime import date
from io import BytesIO

import pytest

from app.extensions import db as _db
from app.models import Cliente, GrupoEconomico, RegistroAcao
from app.services.importacao.curva_abc_grupo import CurvaABCGrupoImportador

CABECALHO = '#;Nº Grupo;Grupo Econômico;Razão Social;CNPJ/CPF;Classe;Total Vendas;% Individual;% Acumulado'


@pytest.fixture()
def grupos_importados(db, client):
    # Três empresas de raízes diferentes (como a Raízen espalhada) e dois grupos com nome quase igual.
    linhas = [
        CABECALHO,
        '1;1;Raízen Energia;;;A;R$ 500,00;50%;50%',
        ';;;Unidade 1;10000000000110;;;;',
        ';;;Unidade 2;10000000000210;;;;',
        '2;2;Bioenergia Barra;;;A;R$ 300,00;30%;80%',
        ';;;Barra;20000000000120;;;;',
        '3;3;Usina Maracaju;;;B;R$ 100,00;10%;90%',
        ';;;Maracaju;30000000000130;;;;',
        '4;4;EMPRESA SOLO S.A.;;;C;R$ 60,00;6%;96%',
        ';;;Solo A;40000000000140;;;;',
        '5;5;Empresa Solo S.A;;;C;R$ 40,00;4%;100%',
        ';;;Solo B;50000000000150;;;;',
    ]
    arquivo = BytesIO('\n'.join(linhas).encode('utf-8-sig'))
    assert CurvaABCGrupoImportador(date(2025, 7, 1), date(2026, 6, 30)).processar(arquivo).qtd_erros == 0
    _db.session.commit()
    with client.session_transaction() as sessao:
        sessao['usuario_id'] = 1
    return {g.codigo: g for g in GrupoEconomico.query.all()}


def test_lista_so_ativos_com_cnpjs_e_ordem_por_total(grupos_importados, client):
    g = grupos_importados
    html = client.get('/grupos').get_data(as_text=True)
    assert html.index('Raízen Energia') < html.index('Bioenergia Barra') < html.index('Usina Maracaju')
    assert 'Grupos econômicos' in html

    client.post('/grupos/mesclar', data={'grupos_origem': [g['2'].id, g['3'].id], 'grupo_destino': g['1'].id})
    html = client.get('/grupos').get_data(as_text=True)
    assert 'Bioenergia Barra' not in html and 'Usina Maracaju' not in html  # mesclados saem da lista
    assert '<td class="text-end">4</td>' in html  # 2 + 1 + 1 CNPJs no destino


def test_busca_ignora_acento_e_caixa(grupos_importados, client):
    html = client.get('/grupos?busca=RAIZEN').get_data(as_text=True)
    assert 'Raízen Energia' in html
    assert 'Bioenergia Barra' not in html


def test_sugestao_e_marcada_mas_nunca_aplicada(grupos_importados, client):
    g = grupos_importados
    html = client.get('/grupos').get_data(as_text=True)
    assert 'SUGESTÃO' in html and 'id="sugestoes"' in html
    assert GrupoEconomico.query.filter(GrupoEconomico.mesclado_em_id.isnot(None)).count() == 0
    marcado = client.get(f'/grupos?busca=empresa+solo&marcar={g["4"].id},{g["5"].id}').get_data(as_text=True)
    assert marcado.count('checked aria-label') == 2
    assert GrupoEconomico.query.filter(GrupoEconomico.mesclado_em_id.isnot(None)).count() == 0


def test_mesclagem_livre_entre_raizes_diferentes_com_auditoria(grupos_importados, client):
    g = grupos_importados
    resposta = client.post('/grupos/mesclar', data={
        'grupos_origem': [g['1'].id, g['2'].id, g['3'].id],  # inclui o próprio destino: é ignorado
        'grupo_destino': g['1'].id})
    assert resposta.status_code == 302
    _db.session.expire_all()
    assert g['1'].total_vendas_centavos == 90000
    assert g['2'].mesclado_em_id == g['1'].id and g['3'].mesclado_em_id == g['1'].id
    assert {c.grupo_id for c in Cliente.query.filter(Cliente.cnpj.like('1%') | Cliente.cnpj.like('2%')
                                                     | Cliente.cnpj.like('3%'))} == {g['1'].id}
    acao = RegistroAcao.query.filter_by(acao='mesclou_grupos').one()
    assert {o['id'] for o in acao.antes['origens']} == {g['2'].id, g['3'].id}
    assert acao.antes['destino']['total_vendas_centavos'] == 50000
    assert acao.depois['total_vendas_centavos'] == 90000


def test_mesclar_exige_post_csrf_e_destino_valido(grupos_importados, client, app):
    g = grupos_importados
    assert client.get('/grupos/mesclar').status_code == 405
    app.config['WTF_CSRF_ENABLED'] = True
    assert client.post('/grupos/mesclar', data={'grupos_origem': [g['2'].id], 'grupo_destino': g['1'].id}).status_code == 400
    app.config['WTF_CSRF_ENABLED'] = False

    assert client.post('/grupos/mesclar', data={'grupos_origem': [g['2'].id]}).status_code == 400  # sem destino
    for dados in ({'grupos_origem': [g['1'].id], 'grupo_destino': g['1'].id},     # só o destino
                  {'grupos_origem': [999], 'grupo_destino': g['1'].id},           # origem inexistente
                  {'grupos_origem': [g['2'].id], 'grupo_destino': 999}):          # destino inexistente
        assert client.post('/grupos/mesclar', data=dados).status_code == 302
    assert GrupoEconomico.query.filter(GrupoEconomico.mesclado_em_id.isnot(None)).count() == 0
    assert RegistroAcao.query.filter_by(acao='mesclou_grupos').count() == 0


def test_destino_ja_mesclado_e_recusado(grupos_importados, client):
    g = grupos_importados
    client.post('/grupos/mesclar', data={'grupos_origem': [g['2'].id], 'grupo_destino': g['1'].id})
    client.post('/grupos/mesclar', data={'grupos_origem': [g['3'].id], 'grupo_destino': g['2'].id})
    _db.session.expire_all()
    assert g['3'].mesclado_em_id is None
    assert RegistroAcao.query.filter_by(acao='mesclou_grupos').count() == 1


def test_menu_tem_link_para_grupos(grupos_importados, client):
    assert 'href="/grupos"' in client.get('/grupos').get_data(as_text=True)
