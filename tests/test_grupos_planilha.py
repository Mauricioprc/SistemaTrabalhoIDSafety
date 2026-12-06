"""Grupos econômicos seguem a Curva ABC por grupo como vem do sistema da ID: sem mesclagem,
sem revisão manual de raiz. Dados 100% sintéticos."""
from datetime import date
from io import BytesIO
from pathlib import Path

import pytest
from flask_migrate import upgrade
from sqlalchemy import inspect, text

from app import create_app
from app.extensions import db as _db
from app.models import Cliente, GrupoEconomico
from app.services.grupos import raizes_em_varios_grupos, reajustar_vinculos_grupo
from app.services.importacao.curva_abc_grupo import CurvaABCGrupoImportador
from tests.conftest import cria_cliente

CABECALHO = '#;Nº Grupo;Grupo Econômico;Razão Social;CNPJ/CPF;Classe;Total Vendas;% Individual;% Acumulado'
RAIZEN_ESPALHADA = [
    CABECALHO,
    '1;1;Raízen Energia;;;A;R$ 500,00;50%;50%',
    ';;;Unidade 1;10000000000110;;;;',
    ';;;Unidade 2;10000000000210;;;;',
    '2;2;Bioenergia Barra;;;B;R$ 300,00;30%;80%',
    ';;;Barra;20000000000120;;;;',
    '3;3;Usina Maracaju;;;B;R$ 100,00;10%;90%',
    ';;;Maracaju;30000000000130;;;;',
    ';;;Filial com grupo errado;10000000000310;;;;',
    '4;4;Outra Empresa;;;C;R$ 100,00;10%;100%',
    ';;;Outra;40000000000140;;;;',
    ';;;Outra B;40000000000240;;;;',
]
# Mesma carteira depois de juntar a Raízen no sistema da ID (grupo novo 9).
RAIZEN_CORRIGIDA = [
    CABECALHO,
    '9;9;Raízen;;;A;R$ 900,00;90%;90%',
    ';;;Unidade 1;10000000000110;;;;',
    ';;;Unidade 2;10000000000210;;;;',
    ';;;Barra;20000000000120;;;;',
    ';;;Maracaju;30000000000130;;;;',
    '4;4;Outra Empresa;;;C;R$ 100,00;10%;100%',
    ';;;Outra;40000000000140;;;;',
]


def importar(linhas):
    arquivo = BytesIO('\n'.join(linhas).encode('utf-8-sig'))
    resultado = CurvaABCGrupoImportador(date(2025, 7, 1), date(2026, 6, 30)).processar(arquivo)
    assert resultado.qtd_erros == 0
    _db.session.commit()
    return resultado


def grupo(codigo):
    return GrupoEconomico.query.filter_by(codigo=codigo).one()


def cliente(cnpj):
    return Cliente.query.filter_by(cnpj=cnpj).one()


@pytest.fixture()
def logado(client):
    with client.session_transaction() as sessao:
        sessao['usuario_id'] = 1
    return client


def test_total_classe_e_percentuais_sao_os_do_csv(db):
    resultado = importar(RAIZEN_ESPALHADA)
    raizen, barra = grupo('1'), grupo('2')
    assert (raizen.total_vendas_centavos, raizen.classe, raizen.percentual_individual,
            raizen.percentual_acumulado) == (50000, 'A', 50.0, 50.0)
    assert barra.classe == 'B'  # 80% acumulado: o sistema não recalcula, vale a classe do CSV
    assert 'avisos' not in resultado.extra


def test_reimportar_substitui_valores_sem_acumular(db):
    importar(RAIZEN_ESPALHADA)
    novo = [linha.replace('R$ 500,00', 'R$ 600,00') for linha in RAIZEN_ESPALHADA]
    for _ in range(2):
        importar(novo)
        assert grupo('1').total_vendas_centavos == 60000


def test_grupo_corrigido_na_origem_substitui_os_antigos(db):
    importar(RAIZEN_ESPALHADA)
    importar(RAIZEN_CORRIGIDA)
    raizen = grupo('9')
    for cnpj in ('10000000000110', '10000000000210', '20000000000120', '30000000000130'):
        assert cliente(cnpj).grupo_id == raizen.id
    assert raizen.total_vendas_centavos == 90000
    for antigo in ('1', '2', '3'):  # fora da planilha nova: não somam em dobro
        assert grupo(antigo).total_vendas_centavos is None and grupo(antigo).classe is None
    assert grupo('4').total_vendas_centavos == 10000
    total = sum(g.total_vendas_centavos or 0 for g in GrupoEconomico.query)
    assert total == 100000


def test_filial_fora_da_curva_herda_grupo_so_quando_a_raiz_e_unica(db):
    importar(RAIZEN_ESPALHADA)
    unica = cria_cliente(db, '20000000000999', 'Filial nova da Barra')
    ambigua = cria_cliente(db, '10000000000999', 'Filial nova da raiz 10000000')
    reajustar_vinculos_grupo()
    _db.session.commit()
    assert (unica.grupo_id, unica.origem_vinculo) == (grupo('2').id, 'raiz_cnpj')
    # raiz 10000000 aparece nos grupos 1 e 3 da planilha: fica sem grupo, sem decisão manual
    assert (ambigua.grupo_id, ambigua.origem_vinculo) == (None, 'individual_sem_grupo')
    assert {raiz: [g.codigo for g in gs] for raiz, gs in raizes_em_varios_grupos().items()} == {'10000000': ['1', '3']}

    importar(RAIZEN_CORRIGIDA)  # corrigido na origem: a raiz passa a ter um grupo só
    assert ambigua.grupo_id == grupo('9').id
    # a filial que estava no grupo 3 (sumiu da planilha) e não veio na nova segue a raiz
    assert (cliente('10000000000310').grupo_id, cliente('10000000000310').origem_vinculo) == (grupo('9').id, 'raiz_cnpj')
    assert raizes_em_varios_grupos() == {}


def test_cliente_fora_da_planilha_mantem_grupo_que_continua_existindo(db):
    importar(RAIZEN_ESPALHADA)
    importar(RAIZEN_CORRIGIDA)  # "Outra B" não veio (sem compra nos 12 meses), mas o grupo 4 continua
    assert (cliente('40000000000240').grupo_id, cliente('40000000000240').origem_vinculo) == (grupo('4').id,
                                                                                               'abc_explicito')


def test_tela_de_grupos_so_consulta(db, logado):
    importar(RAIZEN_ESPALHADA)
    html = logado.get('/grupos').get_data(as_text=True)
    assert 'Grupos econômicos' in html and 'sistema da ID' in html
    tabela = html.split('class="grupos-tabela"')[1]
    assert tabela.index('Raízen Energia') < tabela.index('Bioenergia Barra') < tabela.index('Usina Maracaju')
    assert 'method="post"' not in html.split('id="conteudo"')[1].split('</main>')[0]
    assert 'id="conflitos"' in html and '10.000.000' in html
    busca = logado.get('/grupos?busca=RAIZEN').get_data(as_text=True)
    assert 'Raízen Energia' in busca and 'Bioenergia Barra' not in busca

    importar(RAIZEN_CORRIGIDA)
    html = logado.get('/grupos').get_data(as_text=True)
    assert 'fora da última Curva ABC' in html and 'id="conflitos"' not in html


def test_importacao_avisa_raiz_em_varios_grupos(db, logado):
    importar(RAIZEN_ESPALHADA)
    html = logado.get('/importacao').get_data(as_text=True)
    assert '/grupos#conflitos' in html
    assert 'Grupos mesclados' not in html and 'canônico' not in html


@pytest.mark.parametrize('rota', ['/grupos/mesclar', '/importacao/grupos/mesclar/10000000',
                                  '/importacao/grupos/revisar/10000000', '/importacao/grupos/desmesclar/1'])
def test_rotas_de_mesclagem_nao_existem_mais(db, logado, rota):
    importar(RAIZEN_ESPALHADA)
    assert logado.post(rota, data={'grupos_origem': [2], 'grupo_destino': 1, 'grupo_id': 1}).status_code in (404, 405)
    assert all(g.total_vendas_centavos is not None for g in GrupoEconomico.query)


def test_migracao_desfaz_mesclagens_e_remove_colunas(tmp_path):
    app = create_app({'SQLALCHEMY_DATABASE_URI': f'sqlite:///{(tmp_path / "migra.db").as_posix()}'})
    pasta = str(Path(__file__).resolve().parents[1] / 'migrations')
    with app.app_context():
        upgrade(directory=pasta, revision='c8d9e0f1a2b3')
        executar = lambda sql: _db.session.execute(text(sql))
        executar("INSERT INTO grupo_economico (id, codigo, nome, classe, total_proprio_centavos, total_vendas_centavos,"
                 " percentual_individual, mesclado_em_id) VALUES"
                 " (1, '1', 'Destino', 'A', 500, 800, 80.0, NULL), (2, '2', 'Origem', 'B', 300, 300, 30.0, 1),"
                 " (3, '3', 'Solto', 'C', 200, 200, 20.0, NULL)")
        executar("INSERT INTO cliente (id, razao_social, cnpj, grupo_id, grupo_abc_id, origem_vinculo) VALUES"
                 " (1, 'Da origem', '22222222000122', 1, 2, 'abc_explicito'),"
                 " (2, 'Por raiz', '22222222000222', 1, NULL, 'raiz_cnpj')")
        executar("INSERT INTO revisao_raiz_cnpj (raiz, grupos_candidatos) VALUES ('22222222', '[1, 2]')")
        _db.session.commit()

        upgrade(directory=pasta)
        colunas = lambda tabela: {c['name'] for c in inspect(_db.engine).get_columns(tabela)}
        assert 'revisao_raiz_cnpj' not in inspect(_db.engine).get_table_names()
        assert not {'mesclado_em_id', 'total_proprio_centavos'} & colunas('grupo_economico')
        assert 'grupo_abc_id' not in colunas('cliente')
        grupos = {r.id: r for r in executar('SELECT id, classe, total_vendas_centavos FROM grupo_economico')}
        assert grupos[1].total_vendas_centavos == 500 and grupos[1].classe is None
        assert grupos[2].total_vendas_centavos == 300 and grupos[2].classe is None
        assert grupos[3].classe == 'C'
        clientes = {r.id: r for r in executar('SELECT id, grupo_id, origem_vinculo FROM cliente')}
        assert clientes[1].grupo_id == 2
        assert (clientes[2].grupo_id, clientes[2].origem_vinculo) == (None, 'individual_sem_grupo')
