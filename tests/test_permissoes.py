import pytest

from app.models import Pedido, Unidade, Usuario
from app.utils.texto import normalizar
from tests.conftest import cria_cliente


@pytest.fixture()
def logado(client):
    with client.session_transaction() as sessao:
        sessao['usuario_id'] = 1
    return client


def test_marcar_cobrado(logado, db):
    cliente = cria_cliente(db, '00000000000')
    unidade = Unidade(nome='U', cliente_id=cliente.id) if hasattr(Unidade, 'cliente_id') else Unidade(nome='U')
    db.session.add(unidade)
    db.session.flush()
    pedido = Pedido(arquivo='1.pdf', unidade_id=unidade.id)
    db.session.add(pedido)
    db.session.commit()
    assert logado.post(f'/marcar_cobrado/{pedido.id}').status_code == 302
    db.session.expire_all()
    assert db.session.get(Pedido, pedido.id).status == 'Cobrado'


def test_backup_exige_post(logado, app, tmp_path):
    assert logado.get('/backup').status_code == 405
    (tmp_path / 'copia.db').write_bytes(b'x')
    app.config['SQLALCHEMY_DATABASE_URI'] = f'sqlite:///{(tmp_path / "copia.db").as_posix()}'
    assert logado.post('/backup').status_code == 200


def test_tela_de_auditoria_nao_existe_mais(logado):
    assert logado.get('/auditoria').status_code == 404


def test_usuario_inativo_e_negado(app, db):
    from flask import g
    from app.permissoes import exigir, pode
    from werkzeug.exceptions import Forbidden
    inativo = Usuario(nome='fora', ativo=False)
    assert not pode(inativo, 'ver') and not pode(None, 'ver')
    with app.test_request_context('/'):
        g.usuario = inativo
        with pytest.raises(Forbidden):
            exigir('importar')
    with pytest.raises(ValueError):
        pode(inativo, 'inexistente')


def test_normalizar():
    assert normalizar('  São Martinho S/A – Usina ') == 'sao martinho s a usina'
