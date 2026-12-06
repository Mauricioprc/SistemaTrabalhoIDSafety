import pytest
from sqlalchemy.exc import DatabaseError, IntegrityError

from app.models import (Cliente, GrupoEconomico, Pedido, Proposta, RegistroAcao,
                        Tarefa, Unidade, Usuario)
from app.utils.texto import normalizar
from tests.conftest import cria_cliente, cria_proposta


@pytest.fixture()
def logado(client):
    with client.session_transaction() as sessao:
        sessao['usuario_id'] = 1
    return client


def acoes():
    return [(r.acao, r.entidade) for r in RegistroAcao.query.order_by(RegistroAcao.id)]


def test_tarefa_criar_alterar_excluir_e_restaurar(logado, db):
    logado.post('/nova_tarefa', data={'titulo': 'Ligar para o cliente'})
    tarefa = Tarefa.query.one()
    logado.post(f'/mover_tarefa/{tarefa.id}/doing')
    logado.post(f'/excluir_tarefa/{tarefa.id}')
    assert Tarefa.query.count() == 0
    assert [a for a in acoes() if a[1] == 'tarefa'] == [('criou', 'tarefa'), ('alterou', 'tarefa'), ('excluiu', 'tarefa')]
    registro = RegistroAcao.query.filter_by(acao='excluiu').one()
    assert registro.usuario == 'teste' and registro.usuario_id == 1
    assert logado.post(f'/auditoria/{registro.id}/restaurar').status_code == 302
    assert Tarefa.query.one().titulo == 'Ligar para o cliente'
    logado.post(f'/auditoria/{registro.id}/restaurar')  # segunda vez não duplica
    assert Tarefa.query.count() == 1


def test_proposta_status_e_exclusao_restauravel(logado, db):
    # a auditoria só registra dentro de requisição autenticada (CLI não tem usuário)
    cliente = cria_cliente(db, '00000000000')
    proposta = cria_proposta(db, cliente, numero_proposta='P-1')
    db.session.commit()
    logado.post(f'/proposta/{proposta.id}/status/Ok')
    assert ('alterou', 'proposta') in acoes()
    from flask import g
    with logado.application.test_request_context('/'):
        g.usuario = db.session.get(Usuario, 1)
        db.session.delete(db.session.get(Proposta, proposta.id))
        db.session.commit()
    registro = RegistroAcao.query.filter_by(acao='excluiu', entidade='proposta').one()
    logado.post(f'/auditoria/{registro.id}/restaurar')
    assert Proposta.query.filter_by(numero_proposta='P-1').count() == 1


def test_marcar_cobrado_em_massa_e_auditado(logado, db):
    cliente = cria_cliente(db, '00000000000')
    unidade = Unidade(nome='U', cliente_id=cliente.id) if hasattr(Unidade, 'cliente_id') else Unidade(nome='U')
    db.session.add(unidade)
    db.session.flush()
    pedido = Pedido(arquivo='1.pdf', unidade_id=unidade.id)
    db.session.add(pedido)
    db.session.commit()
    assert logado.post(f'/marcar_cobrado/{pedido.id}').status_code == 302
    registro = RegistroAcao.query.filter_by(acao='alterou', entidade='pedido').one()
    assert registro.depois['status'] == 'Cobrado'


def test_registro_e_somente_de_acrescimo(logado, db):
    logado.post('/nova_tarefa', data={'titulo': 'X'})
    registro = RegistroAcao.query.first()
    registro.resumo = 'adulterado'
    with pytest.raises(RuntimeError):
        db.session.commit()
    db.session.rollback()
    with pytest.raises(RuntimeError):
        db.session.delete(RegistroAcao.query.first())
        db.session.commit()
    db.session.rollback()
    with pytest.raises((DatabaseError, IntegrityError)):
        RegistroAcao.query.delete()
    db.session.rollback()
    with pytest.raises((DatabaseError, IntegrityError)):
        RegistroAcao.query.update({'resumo': 'x'})
    db.session.rollback()
    assert RegistroAcao.query.first().resumo != 'adulterado'


def test_nada_sensivel_e_gravado(client, db):
    usuario = Usuario(nome='ana')
    usuario.definir_senha('Senha-Forte-12345')
    db.session.add(usuario)
    db.session.commit()
    client.post('/login', data={'usuario': 'ana', 'senha': 'Senha-Forte-12345'})
    client.post('/login', data={'usuario': 'ana', 'senha': 'errada-errada-1'})
    cliente = cria_cliente(db, '12345678000199', email='segredo@exemplo.com', telefone='11999998888') \
        if hasattr(Cliente, 'email') else cria_cliente(db, '12345678000199')
    db.session.commit()
    cliente.razao_social = 'NOVA RAZAO'
    db.session.commit()
    texto = ' '.join(f'{r.resumo} {r.antes} {r.depois}' for r in RegistroAcao.query)
    for proibido in ('Senha-Forte-12345', 'errada-errada-1', 'segredo@exemplo.com', '11999998888', 'pbkdf2', 'scrypt'):
        assert proibido not in texto
    assert {'login', 'login_falhou'} <= {r.acao for r in RegistroAcao.query}


def test_login_falho_de_conta_inexistente_nao_grava_o_nome_digitado(client, db):
    client.post('/login', data={'usuario': 'Senha-Colada-Por-Engano-1', 'senha': 'x'})
    registro = RegistroAcao.query.filter_by(acao='login_falhou').one()
    assert registro.usuario == 'desconhecido'
    assert 'Senha-Colada' not in f'{registro.resumo}'


def test_pagina_de_auditoria_e_filtros(logado, db):
    logado.post('/nova_tarefa', data={'titulo': 'Filtrar'})
    resposta = logado.get('/auditoria?acao=criou&entidade=tarefa&usuario=teste')
    assert resposta.status_code == 200 and b'criou' in resposta.data
    assert b'excluiu' not in logado.get('/auditoria?acao=criou').data.split(b'<tbody>')[1]
    assert logado.get('/auditoria?de=lixo&ate=2999-01-01&pagina=abc').status_code == 200


def test_backup_exige_post_e_e_registrado(logado, app, tmp_path):
    assert logado.get('/backup').status_code == 405
    (tmp_path / 'copia.db').write_bytes(b'x')
    app.config['SQLALCHEMY_DATABASE_URI'] = f'sqlite:///{(tmp_path / "copia.db").as_posix()}'
    assert logado.post('/backup').status_code == 200
    assert ('backup', 'banco') in acoes()


def test_sem_login_nao_acessa_auditoria(client):
    assert client.get('/auditoria').status_code == 302
    assert client.post('/auditoria/1/restaurar').status_code in (302, 400)


def test_usuario_inativo_e_negado_e_registrado(app, db):
    from flask import g
    from app.permissoes import exigir, pode
    from werkzeug.exceptions import Forbidden
    inativo = Usuario(nome='fora', ativo=False)
    assert not pode(inativo, 'ver') and not pode(None, 'ver')
    with app.test_request_context('/'):
        g.usuario = inativo
        with pytest.raises(Forbidden):
            exigir('importar')
    assert RegistroAcao.query.filter_by(acao='acesso_negado', resultado='negado').count() == 1
    with pytest.raises(ValueError):
        pode(inativo, 'inexistente')


def test_normalizar():
    assert normalizar('  São Martinho S/A – Usina ') == 'sao martinho s a usina'
