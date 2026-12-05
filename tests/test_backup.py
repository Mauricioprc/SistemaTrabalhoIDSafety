"""O /backup envia o arquivo do banco que a URI configurada usa, só para SQLite."""
import pytest

from app.models import RegistroAcao
from app.services.backup import arquivo_sqlite_da_uri


@pytest.fixture()
def logado(client):
    with client.session_transaction() as sessao:
        sessao['usuario_id'] = 1
    return client


def usar_uri(app, uri):
    app.config['SQLALCHEMY_DATABASE_URI'] = uri  # só a rota lê; o engine de teste já está criado


def test_envia_o_arquivo_da_uri_e_nao_o_raizen_gestao(logado, app, tmp_path):
    (tmp_path / 'raizen_gestao.db').write_bytes(b'ERRADO')
    (tmp_path / 'outro.db').write_bytes(b'conteudo-do-banco-configurado')
    app.config['BASEDIR'] = str(tmp_path)
    usar_uri(app, f'sqlite:///{(tmp_path / "outro.db").as_posix()}')
    resposta = logado.post('/backup')
    assert resposta.status_code == 200
    assert resposta.data == b'conteudo-do-banco-configurado'
    assert 'backup_sistema_' in resposta.headers['Content-Disposition']
    assert RegistroAcao.query.filter_by(acao='backup', resultado='ok').count() == 1


def test_uri_relativa_e_resolvida_na_pasta_instance(logado, app, tmp_path):
    app.instance_path = str(tmp_path)
    (tmp_path / 'relativo.db').write_bytes(b'rel')
    usar_uri(app, 'sqlite:///relativo.db')
    assert logado.post('/backup').data == b'rel'


@pytest.mark.parametrize('uri', ['postgresql://usuario:segredo-sintetico@servidor/banco',
                                 'mysql+pymysql://usuario:segredo-sintetico@servidor/banco'])
def test_outro_banco_e_recusado_com_mensagem_clara_sem_vazar_credencial(logado, app, uri):
    usar_uri(app, uri)
    resposta = logado.post('/backup', follow_redirects=True)
    texto = resposta.get_data(as_text=True)
    assert resposta.headers.get('Content-Disposition') is None
    assert 'não é SQLite' in texto
    assert 'segredo-sintetico' not in texto
    registro = RegistroAcao.query.filter_by(acao='backup').one()
    assert registro.resultado == 'erro' and 'segredo-sintetico' not in (registro.resumo or '')


def test_sqlite_em_memoria_e_recusado(logado, app):
    usar_uri(app, 'sqlite://')
    texto = logado.post('/backup', follow_redirects=True).get_data(as_text=True)
    assert 'em memória' in texto


def test_arquivo_inexistente_nao_quebra(logado, app, tmp_path):
    usar_uri(app, f'sqlite:///{(tmp_path / "nao_existe.db").as_posix()}')
    resposta = logado.post('/backup', follow_redirects=True)
    assert 'Banco de dados não encontrado' in resposta.get_data(as_text=True)
    assert RegistroAcao.query.filter_by(acao='backup', resultado='erro').count() == 1


def test_exige_post_csrf_e_login(client, app, tmp_path):
    assert client.post('/backup').status_code == 302  # sem login
    with client.session_transaction() as sessao:
        sessao['usuario_id'] = 1
    assert client.get('/backup').status_code == 405
    app.config['WTF_CSRF_ENABLED'] = True
    assert client.post('/backup').status_code == 400


def test_funcao_de_derivacao(tmp_path):
    assert arquivo_sqlite_da_uri('sqlite:////abs/dir/x.db', '/inst').replace(chr(92), '/').endswith('/abs/dir/x.db')
    assert arquivo_sqlite_da_uri('sqlite:///x.db', str(tmp_path)) == str(tmp_path / 'x.db')
    for invalida in ('postgresql://u@h/d', 'sqlite://', 'sqlite:///:memory:', 'sqlite:///file.db?mode=memory'):
        with pytest.raises(ValueError):
            arquivo_sqlite_da_uri(invalida, '/inst')
