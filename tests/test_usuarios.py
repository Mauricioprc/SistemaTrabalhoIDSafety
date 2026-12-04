from app.models import AlteracaoOperacional, Tarefa, Usuario
from tests.conftest import cria_cliente, cria_proposta


def test_login_individual_e_auditoria(client, db):
    usuario = Usuario(nome='comercial', papel='comercial')
    usuario.definir_senha('senha-sintetica-2')
    cliente = cria_cliente(db, '00000000000')
    proposta = cria_proposta(db, cliente)
    db.session.add(usuario)
    db.session.commit()
    assert usuario.senha_hash != 'senha-sintetica-2'
    assert client.post('/login', data={'usuario': usuario.nome, 'senha': 'senha-sintetica-2'}).status_code == 302
    assert client.post('/nova_tarefa', data={'titulo': 'Teste'}).status_code == 302
    assert client.post(f'/proposta/{proposta.id}/status/Ok').status_code == 302
    alteracoes = AlteracaoOperacional.query.order_by(AlteracaoOperacional.id).all()
    assert [(a.usuario_id, a.entidade, a.acao, a.registro_id) for a in alteracoes] == [
        (usuario.id, 'tarefa', 'criou', Tarefa.query.one().id),
        (usuario.id, 'proposta', 'alterou', proposta.id),
    ]
    usuario.ativo = False
    db.session.commit()
    assert client.get('/tarefas').location.startswith('/login')


def test_migrar_credenciais_e_preservar_usuarios(app, db, monkeypatch):
    db.session.delete(db.session.get(Usuario, 1))
    db.session.commit()
    monkeypatch.setenv('AUTH_USER', 'admin-legado')
    monkeypatch.setenv('AUTH_PASSWORD', 'senha-admin')
    monkeypatch.setenv('AUTH_COMERCIAL_USER', 'comercial')
    monkeypatch.setenv('AUTH_COMERCIAL_PASSWORD', 'senha-comercial')
    runner = app.test_cli_runner()
    assert runner.invoke(args=['auth', 'migrar-usuarios']).exit_code == 0
    assert {u.papel for u in Usuario.query.all()} == {'admin', 'comercial'}
    assert Usuario.query.filter_by(nome='admin-legado').one().verifica_senha('senha-admin')
    assert runner.invoke(args=['auth', 'migrar-usuarios']).exit_code != 0
