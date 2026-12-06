from app.models import RegistroAcao, Tarefa, Usuario
from tests.conftest import cria_cliente, cria_proposta


def test_login_individual_e_auditoria(client, db):
    usuario = Usuario(nome='comercial')
    usuario.definir_senha('senha-sintetica-2')
    cliente = cria_cliente(db, '00000000000')
    proposta = cria_proposta(db, cliente)
    db.session.add(usuario)
    db.session.commit()
    assert usuario.senha_hash != 'senha-sintetica-2'
    assert client.post('/login', data={'usuario': usuario.nome, 'senha': 'senha-sintetica-2'}).status_code == 302
    assert client.post('/nova_tarefa', data={'titulo': 'Teste'}).status_code == 302
    assert client.post(f'/proposta/{proposta.id}/status/Ok').status_code == 302
    registros = RegistroAcao.query.filter(RegistroAcao.usuario == 'comercial').order_by(RegistroAcao.id).all()
    resumo = [(r.acao, r.entidade) for r in registros]
    assert ('login', None) in resumo or any(r.acao == 'login' for r in registros)
    assert ('criou', 'tarefa') in resumo
    assert ('alterou', 'proposta') in resumo
    assert all(r.usuario_id == usuario.id for r in registros)
    usuario.ativo = False
    db.session.commit()
    assert client.get('/tarefas').location.startswith('/login')


def test_cli_usuarios_criar_e_politica_de_senha(app, db):
    runner = app.test_cli_runner()
    fraca = runner.invoke(args=['auth', 'usuarios', 'criar', 'gutierre'], input='curta\ncurta\n')
    assert fraca.exit_code != 0
    assert Usuario.query.filter_by(nome='gutierre').first() is None
    forte = runner.invoke(args=['auth', 'usuarios', 'criar', 'gutierre'],
                          input='Cavalo-Azul-2027x\nCavalo-Azul-2027x\n')
    assert forte.exit_code == 0, forte.output
    assert Usuario.query.filter_by(nome='gutierre').one().verifica_senha('Cavalo-Azul-2027x')


def test_migrar_credenciais_e_preservar_usuarios(app, db, monkeypatch):
    db.session.delete(db.session.get(Usuario, 1))
    db.session.commit()
    monkeypatch.setenv('AUTH_USER', 'mauricio')
    monkeypatch.setenv('AUTH_PASSWORD', 'Senha-Longa-Admin-2027')
    monkeypatch.setenv('AUTH_COMERCIAL_USER', 'gutierre')
    monkeypatch.setenv('AUTH_COMERCIAL_PASSWORD', 'Outra-Senha-Longa-2027')
    runner = app.test_cli_runner()
    resultado = runner.invoke(args=['auth', 'migrar-usuarios'])
    assert resultado.exit_code == 0, resultado.output
    assert Usuario.query.filter_by(nome='mauricio').one().verifica_senha('Senha-Longa-Admin-2027')
    assert Usuario.query.filter_by(nome='gutierre').one().verifica_senha('Outra-Senha-Longa-2027')
    assert runner.invoke(args=['auth', 'migrar-usuarios']).exit_code != 0


def test_senha_nao_tem_tamanho_minimo_mas_segue_as_outras_regras():
    from app.seguranca import validar_senha
    assert validar_senha('abc123', 'maria') is None          # curta, mas com letras e números: vale
    assert validar_senha('', 'maria') == 'Informe uma senha.'
    assert 'letras e números' in validar_senha('somenteletras', 'maria')
    assert 'nome de usuário' in validar_senha('maria123', 'maria')
    assert 'fraca' in validar_senha('aaaa1111', 'maria')
