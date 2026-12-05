from datetime import date
from decimal import Decimal
from io import BytesIO

import pytest

from app.models import Cliente, GrupoEconomico, IndicadorRetencao, RevisaoRaizCnpj, Segmento
from app.services.importacao.curva_abc_grupo import CurvaABCGrupoImportador
from app.services.importacao.empresas import EmpresasImportador
from app.services.importacao.retencao import RetencaoImportador
from app.services.priorizacao import calcular_score
from app.services.radar import clientes_sem_comprar, montar_radar, qtd_criticos_sem_comprar
from app.services.reconquista import contexto_atraso
from tests.conftest import cria_classe_abc, cria_cliente, cria_proposta


def csv(*linhas):
    return BytesIO('\n'.join(linhas).encode('utf-8-sig'))


def test_grupos_conflito_heranca_e_individuais(db, client):
    filial = cria_cliente(db, '11111111000311', 'Filial em revisão')
    herda = cria_cliente(db, '22222222000222', 'Filial sem vínculo explícito')
    individual = cria_cliente(db, '33333333000133', 'Individual')
    sem_documento = cria_cliente(db, None, 'Sem documento')
    exportacao = csv(
        '#;Nº Grupo;Grupo Econômico;Razão Social;CNPJ/CPF;Classe;Total Vendas;% Individual;% Acumulado',
        '1;1;Grupo Um;;;A;R$ 100,00;50%;50%',
        ';;;Filial A;11111111000111;;;;',
        ';;;Pessoa;00000000000;;;;',
        '2;2;Grupo Dois;;;B;R$ 80,00;40%;90%',
        ';;;Filial B;11111111000211;;;;',
        ';;;Empresa Dois;22222222000122;;;;',
        '3;3;—;;;C;R$ 20,00;10%;100%',
        ';;;Individual;33333333000133;;;;',
    )
    resultado = CurvaABCGrupoImportador(date(2025, 7, 1), date(2026, 6, 30)).processar(exportacao)
    assert resultado.qtd_erros == 0
    db.session.commit()
    assert GrupoEconomico.query.count() == 2
    revisao = RevisaoRaizCnpj.query.one()
    assert revisao.raiz == '11111111'
    assert filial.grupo_id is None
    assert herda.origem_vinculo == 'raiz_cnpj'
    for cadastro in (individual, sem_documento, Cliente.query.filter_by(cnpj='00000000000').one()):
        assert cadastro.origem_vinculo == 'individual_sem_grupo'
        assert cadastro.grupo_id is None
    with client.session_transaction() as sessao:
        sessao['usuario_id'] = 1
    escolhido = GrupoEconomico.query.filter_by(codigo='1').one()
    assert client.post('/importacao/grupos/revisar/11111111', data={
        'grupo_id': escolhido.id,
    }).status_code == 302
    assert filial.grupo_id == escolhido.id
    explicito = Cliente.query.filter_by(cnpj='11111111000211').one()
    assert explicito.origem_vinculo == 'abc_explicito'
    assert explicito.grupo.codigo == '2'
    assert revisao.revisado_por == 'teste'


def test_mesclar_grupos_soma_faturamento_e_funde_clientes(db, client):
    exportacao = csv(
        '#;Nº Grupo;Grupo Econômico;Razão Social;CNPJ/CPF;Classe;Total Vendas;% Individual;% Acumulado',
        '1;1;EMPRESA S.A.;;;A;R$ 100,00;50%;50%',
        ';;;Filial A;11111111000111;;;;',
        '2;2;EMPRESA S.A;;;B;R$ 80,00;40%;90%',
        ';;;Filial B;11111111000211;;;;',
    )
    resultado = CurvaABCGrupoImportador(date(2025, 7, 1), date(2026, 6, 30)).processar(exportacao)
    assert resultado.qtd_erros == 0
    db.session.commit()
    revisao = RevisaoRaizCnpj.query.one()
    grupo_um = GrupoEconomico.query.filter_by(codigo='1').one()
    grupo_dois = GrupoEconomico.query.filter_by(codigo='2').one()
    assert sorted(revisao.grupos_candidatos) == sorted([grupo_um.id, grupo_dois.id])

    with client.session_transaction() as sessao:
        sessao['usuario_id'] = 1
    resposta = client.post('/importacao/grupos/mesclar/11111111', data={
        'grupos_origem': [grupo_dois.id], 'grupo_destino': grupo_um.id,
    })
    assert resposta.status_code == 302

    db.session.refresh(grupo_um)
    db.session.refresh(grupo_dois)
    assert grupo_um.total_vendas_centavos == 18000
    assert grupo_dois.mesclado_em_id == grupo_um.id
    assert Cliente.query.filter_by(cnpj='11111111000211').one().grupo_id == grupo_um.id
    assert Cliente.query.filter_by(cnpj='11111111000111').one().grupo_id == grupo_um.id
    # Com um único candidato restante, a revisão pendente desaparece.
    assert RevisaoRaizCnpj.query.filter_by(raiz='11111111').first() is None


def test_mesclar_grupos_rejeita_grupo_fora_da_raiz(db, client):
    exportacao = csv(
        '#;Nº Grupo;Grupo Econômico;Razão Social;CNPJ/CPF;Classe;Total Vendas;% Individual;% Acumulado',
        '1;1;Grupo Um;;;A;R$ 100,00;50%;50%',
        ';;;Filial A;11111111000111;;;;',
        '2;2;Grupo Dois;;;B;R$ 80,00;40%;90%',
        ';;;Filial B;11111111000211;;;;',
        '3;3;Grupo Fora;;;C;R$ 10,00;5%;95%',
        ';;;Outra;99999999000199;;;;',
    )
    CurvaABCGrupoImportador(date(2025, 7, 1), date(2026, 6, 30)).processar(exportacao)
    db.session.commit()
    grupo_um = GrupoEconomico.query.filter_by(codigo='1').one()
    grupo_fora = GrupoEconomico.query.filter_by(codigo='3').one()

    with client.session_transaction() as sessao:
        sessao['usuario_id'] = 1
    resposta = client.post('/importacao/grupos/mesclar/11111111', data={
        'grupos_origem': [grupo_fora.id], 'grupo_destino': grupo_um.id,
    })
    assert resposta.status_code == 400


@pytest.mark.parametrize(('gauge', 'cor', 'risco'), [
    ('30%', 'verde', False), ('30,01%', 'amarelo', False),
    ('60,01%', 'vermelho', True), ('100%', 'preto', True),
])
def test_retencao_tipificada_e_consumidores(db, gauge, cor, risco):
    arquivo = csv(
        'Razão Social;CNPJ/CPF;Frequência de Compra;Classificação;Dt.Conversão;'
        '1º Pedido do Ciclo;2º Pedido do Ciclo;3º Pedido do Ciclo;4º Pedido do Ciclo;'
        'Dias Desde o Último Pedido;Gauge;Previsão de Queda',
        f'Empresa Sintética;11111111000111;Mensal;★★;01/01/2026;02/01/2026;'
        f'01/02/2026;01/03/2026;01/04/2026;55;{gauge};31/12/2099',
    )
    resultado = RetencaoImportador().processar(arquivo)
    assert resultado.qtd_erros == 0
    assert resultado.extra['avisos']
    indicador = IndicadorRetencao.query.one()
    cliente = Cliente.query.one()
    cria_classe_abc(db, cliente, classe='A')
    cria_proposta(db, cliente)
    db.session.commit()
    assert indicador.ira_cair is None
    assert indicador.termometro == cor
    assert indicador.gauge_percentual == Decimal(gauge.rstrip('%').replace(',', '.'))
    assert indicador.frequencia_compra_dias == 30
    assert indicador.classificacao_estrelas == 2
    assert indicador.data_conversao == date(2026, 1, 1)
    assert (indicador.primeiro_pedido_ciclo, indicador.segundo_pedido_ciclo,
            indicador.terceiro_pedido_ciclo, indicador.quarto_pedido_ciclo) == (
                date(2026, 1, 2), date(2026, 2, 1), date(2026, 3, 1), date(2026, 4, 1),
            )
    assert indicador.risco_queda is risco
    assert ('risco_queda' in {m['tipo'] for m in calcular_score(cliente).motivos}) is risco
    assert qtd_criticos_sem_comprar(clientes_sem_comprar([cliente])) == int(risco)
    assert (contexto_atraso(cliente)['sugestao'] == 'urgente') is risco


def test_previsao_vencida_e_flag_legada():
    indicador = IndicadorRetencao(gauge_percentual=20, previsao_queda=date(2026, 1, 31))
    assert indicador.risco_queda_em(date(2026, 1, 31))
    indicador.ira_cair = False
    assert not indicador.risco_queda_em(date(2026, 1, 31))


def test_canal_e_validacao_de_segmento_em_lote(db, client):
    arquivo = csv('Cnpj/Cpf;Razão Social;Categoria',
                  '11111111000111;Mineração Sintética;B2D',
                  '22222222000122;Papel Sintético;B2O')
    EmpresasImportador().processar(arquivo)
    db.session.commit()
    clientes = Cliente.query.order_by(Cliente.id).all()
    assert [c.canal for c in clientes] == ['B2D', 'B2O']
    assert [c.segmento.nome for c in clientes] == ['Mineração', 'Papel e Celulose']
    assert all(c.segmento_status == 'proposta' for c in clientes)

    with client.session_transaction() as sessao:
        sessao['usuario_id'] = 1
    agro = Segmento.query.filter_by(nome='Agro').one()
    resposta = client.post('/importacao/segmentos/validar', data={
        'cliente_id': [c.id for c in clientes],
        **{f'segmento_{c.id}': agro.id for c in clientes},
    })
    assert resposta.status_code == 302
    assert all(c.segmento_status == 'validado' and c.segmento.nome == 'Agro' for c in clientes)
    assert all(c.segmento_validado_por == 'teste' and c.segmento_validado_em for c in clientes)


def test_alerta_de_retencao_sem_atraso_estimado(db):
    cliente = cria_cliente(db, '11111111000111')
    indicador = IndicadorRetencao(cliente=cliente, gauge_percentual=100)
    db.session.add(indicador)
    db.session.commit()
    assert montar_radar([cliente], '')['em_risco'] == [cliente]
    assert contexto_atraso(cliente)['apenas_retencao']


def test_cabecalho_invalido_nao_apaga_vinculo_e_nova_filial_herda(db):
    grupo = GrupoEconomico(codigo='7', nome='Grupo Sintético')
    explicito = cria_cliente(db, '11111111000111')
    explicito.grupo = grupo
    explicito.origem_vinculo = 'abc_explicito'
    db.session.commit()

    invalido = csv('Razão Social;CNPJ/CPF', 'Empresa;11111111000111')
    resultado = CurvaABCGrupoImportador().processar(invalido)
    assert resultado.qtd_erros == 1
    assert explicito.grupo == grupo

    RetencaoImportador().processar(csv(
        'Razão Social;CNPJ/CPF;Gauge', 'Filial Sintética;11111111000211;20%',
    ))
    db.session.commit()
    filial = Cliente.query.filter_by(cnpj='11111111000211').one()
    assert filial.grupo == grupo
    assert filial.origem_vinculo == 'raiz_cnpj'
