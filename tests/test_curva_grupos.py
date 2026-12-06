"""Curva ABC dos grupos ativos recalculada a partir dos totais. Dados sintéticos."""
from datetime import date
from io import BytesIO

import pytest

from app.extensions import db as _db
from app.models import GrupoEconomico
from app.services.grupos import desmesclar_grupo, mesclar_grupos, recalcular_curva_grupos
from app.services.importacao.curva_abc_grupo import CurvaABCGrupoImportador

CABECALHO = '#;Nº Grupo;Grupo Econômico;Razão Social;CNPJ/CPF;Classe;Total Vendas;% Individual;% Acumulado'


def criar(totais):
    grupos = []
    for i, total in enumerate(totais, 1):
        grupo = GrupoEconomico(codigo=str(i), nome=f'Grupo {i}', total_vendas_centavos=total, total_proprio_centavos=total)
        _db.session.add(grupo)
        grupos.append(grupo)
    _db.session.flush()
    return grupos


def csv(blocos):
    """blocos: [(codigo, nome, classe, total, cnpj)] — um cliente por grupo."""
    linhas = [CABECALHO]
    for codigo, nome, classe, total, cnpj in blocos:
        linhas += [f'{codigo};{codigo};{nome};;;{classe};{total};0%;0%', f';;;Cliente {codigo};{cnpj};;;;']
    return BytesIO('\n'.join(linhas).encode('utf-8-sig'))


def importar(blocos):
    resultado = CurvaABCGrupoImportador(date(2025, 7, 1), date(2026, 6, 30)).processar(csv(blocos))
    assert resultado.qtd_erros == 0
    _db.session.commit()
    return resultado


def classes():
    return {g.codigo: g.classe for g in GrupoEconomico.query.all()}


def test_cortes_80_e_95_sao_inclusivos_e_percentuais_fecham(db):
    # soma 10.000: acumulados 50, 80, 90, 95, 98, 100 (%)
    criar([5000, 3000, 1000, 500, 300, 200])
    recalcular_curva_grupos()
    assert [g.classe for g in GrupoEconomico.query.order_by(GrupoEconomico.id)] == ['A', 'A', 'B', 'B', 'C', 'C']
    g1, g2, g6 = (GrupoEconomico.query.filter_by(codigo=c).one() for c in '126')
    assert (g1.percentual_individual, g1.percentual_acumulado) == (50.0, 50.0)
    assert g2.percentual_acumulado == 80.0
    assert g6.percentual_acumulado == 100.0
    assert sum(g.percentual_individual for g in GrupoEconomico.query) == pytest.approx(100.0)


def test_ordem_independe_da_ordem_de_insercao_e_empate_e_deterministico(db):
    criar([2500, 5000, 2500])  # empate entre 1 e 3 desempata pelo nome
    recalcular_curva_grupos()
    primeiro = classes()
    for g in GrupoEconomico.query:  # recalcular de novo não muda nada
        g.classe = None
    recalcular_curva_grupos()
    assert classes() == primeiro == {'2': 'A', '1': 'A', '3': 'C'}  # 50%, 75%, 100%


def test_grupo_sem_total_nao_e_tocado_e_total_zero_vira_c(db):
    sem_total, zero, grande, pequeno = criar([None, 0, 900, 100])
    sem_total.classe = 'A'
    recalcular_curva_grupos()
    assert sem_total.classe == 'A' and sem_total.percentual_individual is None
    assert (zero.classe, zero.percentual_individual) == ('C', None)
    assert (grande.percentual_individual, pequeno.percentual_individual) == (90.0, 10.0)  # só totais > 0 contam


def test_mesclagem_reclassifica_e_desmesclagem_restaura(db):
    importar([('1', 'Um', 'A', 'R$ 30,00', '11111111000111'),
              ('2', 'Dois', 'B', 'R$ 30,00', '22222222000122'),
              ('3', 'Tres', 'A', 'R$ 40,00', '33333333000133')])
    antes = classes()
    assert antes == {'3': 'A', '2': 'A', '1': 'C'}  # 40 (40%), 30 (70%), 30 (100%); empate pelo nome
    um, dois, tres = (GrupoEconomico.query.filter_by(codigo=c).one() for c in '123')

    mesclar_grupos([dois.id], um.id)
    assert (um.total_vendas_centavos, um.classe, um.percentual_individual, um.percentual_acumulado) == (6000, 'A', 60.0, 60.0)
    assert (tres.classe, tres.percentual_individual, tres.percentual_acumulado) == ('C', 40.0, 100.0)

    desmesclar_grupo(dois.id)
    assert classes() == antes
    assert tres.percentual_acumulado == 40.0


def test_reimportar_com_mesclagem_mantem_curva_recalculada_e_nao_a_do_csv(db):
    blocos = [('1', 'Um', 'B', 'R$ 30,00', '11111111000111'),
              ('2', 'Dois', 'B', 'R$ 30,00', '22222222000122'),
              ('3', 'Tres', 'A', 'R$ 40,00', '33333333000133')]
    importar(blocos)
    um, dois, tres = (GrupoEconomico.query.filter_by(codigo=c).one() for c in '123')
    mesclar_grupos([dois.id], um.id)
    _db.session.commit()
    for _ in range(2):
        resultado = importar(blocos)
        assert (um.classe, um.percentual_individual) == ('A', 60.0)
        assert tres.classe == 'C'
        assert 'avisos' not in resultado.extra  # com mesclagem, divergir do CSV é esperado


def test_importacao_sem_mesclagem_avisa_quando_a_classe_difere_do_csv(db):
    consistente = [('1', 'Um', 'A', 'R$ 50,00', '11111111000111'), ('2', 'Dois', 'A', 'R$ 30,00', '22222222000122'),
                   ('3', 'Tres', 'C', 'R$ 20,00', '33333333000133')]  # 50%, 80%, 100%
    assert 'avisos' not in importar(consistente).extra
    divergente = [('1', 'Um', 'A', 'R$ 50,00', '11111111000111'), ('2', 'Dois', 'B', 'R$ 30,00', '22222222000122'),
                  ('3', 'Tres', 'C', 'R$ 20,00', '33333333000133')]
    resultado = importar(divergente)
    assert len(resultado.extra['avisos']) == 1 and 'Dois' in resultado.extra['avisos'][0]
    assert classes() == {'1': 'A', '2': 'A', '3': 'C'}  # vale a regra do sistema, e a diferença é avisada
