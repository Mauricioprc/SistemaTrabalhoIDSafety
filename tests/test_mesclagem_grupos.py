"""Mesclagem de grupos econômicos sobrevive à reimportação mensal da Curva ABC por grupo.
Dados 100% sintéticos."""
from datetime import date
from io import BytesIO

import pytest

from app.models import Cliente, GrupoEconomico, RegistroAcao, RevisaoRaizCnpj
from app.services.grupos import (desmesclar_grupo, grupo_final, grupos_ativos, mesclar_grupos,
                                 reajustar_vinculos_grupo)
from app.services.importacao.curva_abc_grupo import CurvaABCGrupoImportador

CABECALHO = '#;Nº Grupo;Grupo Econômico;Razão Social;CNPJ/CPF;Classe;Total Vendas;% Individual;% Acumulado'


def exportacao(total1='R$ 100,00', total2='R$ 80,00', total3='R$ 50,00'):
    linhas = [
        CABECALHO,
        f'1;1;EMPRESA UM;;;A;{total1};50%;50%',
        ';;;Filial A;11111111000111;;;;',
        f'2;2;EMPRESA UM S.A.;;;B;{total2};40%;90%',
        ';;;Filial B;11111111000211;;;;',
        f'3;3;OUTRA EMPRESA;;;C;{total3};10%;100%',
        ';;;Filial C;22222222000122;;;;',
    ]
    return BytesIO('\n'.join(linhas).encode('utf-8-sig'))


def importar(**totais):
    resultado = CurvaABCGrupoImportador(date(2025, 7, 1), date(2026, 6, 30)).processar(exportacao(**totais))
    assert resultado.qtd_erros == 0
    from app.extensions import db
    db.session.commit()


def grupo(codigo):
    return GrupoEconomico.query.filter_by(codigo=codigo).one()


def cliente(cnpj):
    return Cliente.query.filter_by(cnpj=cnpj).one()


@pytest.fixture()
def importado(db):
    importar()
    return db


def test_reimportar_mesmo_csv_mantem_mesclagem_e_nao_dobra_total(importado):
    db = importado
    assert RevisaoRaizCnpj.query.count() == 1
    mesclar_grupos([grupo('2').id], grupo('1').id)
    db.session.commit()
    assert grupo('1').total_vendas_centavos == 18000

    for _ in range(2):  # duas importações seguidas: nada acumula
        importar()
        assert grupo('2').mesclado_em_id == grupo('1').id
        assert grupo('1').total_vendas_centavos == 18000
        assert grupo('2').total_vendas_centavos == 8000
        assert cliente('11111111000211').grupo_id == grupo('1').id
        assert cliente('11111111000211').origem_vinculo == 'abc_explicito'
        assert cliente('11111111000111').grupo_id == grupo('1').id
        assert RevisaoRaizCnpj.query.count() == 0  # (e) a revisão não reaparece


def test_reimportar_com_valores_novos_total_e_soma_dos_novos(importado):
    db = importado
    mesclar_grupos([grupo('2').id], grupo('1').id)
    db.session.commit()
    importar(total1='R$ 120,00', total2='R$ 30,00')
    assert grupo('1').total_proprio_centavos == 12000
    assert grupo('1').total_vendas_centavos == 15000
    assert grupo('2').total_vendas_centavos == 3000


def test_cadeia_a_b_c_resolve_grupo_final_e_soma_tudo(importado):
    db = importado
    mesclar_grupos([grupo('2').id], grupo('1').id)
    mesclar_grupos([grupo('1').id], grupo('3').id)
    db.session.commit()
    assert grupo_final(grupo('2')).id == grupo('3').id
    assert grupo('3').total_vendas_centavos == 23000
    for cnpj in ('11111111000111', '11111111000211', '22222222000122'):
        assert cliente(cnpj).grupo_id == grupo('3').id

    importar(total1='R$ 110,00', total2='R$ 70,00', total3='R$ 60,00')
    assert grupo('3').total_vendas_centavos == 24000
    assert cliente('11111111000211').grupo_id == grupo('3').id
    assert RevisaoRaizCnpj.query.count() == 0
    assert [g.codigo for g in grupos_ativos().all()] == ['3']


def test_grupo_mesclado_nunca_e_candidato_nem_ativo(importado):
    db = importado
    mesclar_grupos([grupo('2').id], grupo('1').id)
    db.session.commit()
    reajustar_vinculos_grupo()
    assert RevisaoRaizCnpj.query.count() == 0
    assert grupo('2').id not in {g.id for g in grupos_ativos()}
    assert not Cliente.query.filter_by(grupo_id=grupo('2').id).count()


def test_desfazer_restaura_vinculos_totais_e_revisao(importado):
    db = importado
    mesclar_grupos([grupo('2').id], grupo('1').id)
    db.session.commit()
    importar()
    desmesclar_grupo(grupo('2').id)
    db.session.commit()
    assert grupo('2').mesclado_em_id is None
    assert grupo('1').total_vendas_centavos == 10000
    assert grupo('2').total_vendas_centavos == 8000
    assert cliente('11111111000211').grupo_id == grupo('2').id
    assert RevisaoRaizCnpj.query.one().raiz == '11111111'  # conflito real volta para decisão
    with pytest.raises(ValueError):
        desmesclar_grupo(grupo('2').id)  # já desfeito
    # e dá para mesclar de novo (raiz não fica travada)
    mesclar_grupos([grupo('2').id], grupo('1').id)
    assert grupo('1').total_vendas_centavos == 18000


def test_desfazer_elo_do_meio_da_cadeia(importado):
    db = importado
    mesclar_grupos([grupo('2').id], grupo('1').id)
    mesclar_grupos([grupo('1').id], grupo('3').id)
    desmesclar_grupo(grupo('1').id)
    db.session.commit()
    assert grupo('1').mesclado_em_id is None
    assert grupo('2').mesclado_em_id == grupo('1').id
    assert grupo('1').total_vendas_centavos == 18000
    assert grupo('3').total_vendas_centavos == 5000
    assert cliente('11111111000211').grupo_id == grupo('1').id
    assert cliente('22222222000122').grupo_id == grupo('3').id


def test_rota_desmesclar_exige_post_csrf_e_audita(importado, client, app):
    db = importado
    mesclar_grupos([grupo('2').id], grupo('1').id)
    db.session.commit()
    with client.session_transaction() as sessao:
        sessao['usuario_id'] = 1
    assert client.get(f'/importacao/grupos/desmesclar/{grupo("2").id}').status_code == 405
    app.config['WTF_CSRF_ENABLED'] = True
    assert client.post(f'/importacao/grupos/desmesclar/{grupo("2").id}').status_code == 400
    app.config['WTF_CSRF_ENABLED'] = False
    assert grupo('2').mesclado_em_id is not None

    assert client.post(f'/importacao/grupos/desmesclar/{grupo("2").id}').status_code == 302
    db.session.expire_all()
    assert grupo('2').mesclado_em_id is None
    acao = RegistroAcao.query.filter_by(acao='desmesclou_grupo').one()
    assert acao.antes and acao.depois
    # repetir não explode nem duplica o efeito
    assert client.post(f'/importacao/grupos/desmesclar/{grupo("2").id}').status_code == 302
    assert RegistroAcao.query.filter_by(acao='desmesclou_grupo').count() == 1


def test_cadeia_circular_e_rejeitada(importado):
    db = importado
    grupo('1').mesclado_em_id = grupo('2').id
    grupo('2').mesclado_em_id = grupo('1').id
    db.session.flush()
    with pytest.raises(ValueError):
        reajustar_vinculos_grupo()
    db.session.rollback()


def test_tela_lista_grupos_mesclados_com_botao_de_desfazer(importado, client):
    db = importado
    mesclar_grupos([grupo('2').id], grupo('1').id)
    db.session.commit()
    with client.session_transaction() as sessao:
        sessao['usuario_id'] = 1
    html = client.get('/importacao').get_data(as_text=True)
    assert 'Grupos mesclados' in html
    assert f'/importacao/grupos/desmesclar/{grupo("2").id}' in html
