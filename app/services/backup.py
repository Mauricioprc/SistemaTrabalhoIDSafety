import os

from sqlalchemy.engine import make_url


def arquivo_sqlite_da_uri(uri, instance_path):
    """Caminho do arquivo SQLite que a URI configurada usa (relativo = a partir da
    pasta instance, como o Flask-SQLAlchemy resolve). Só SQLite: com outro banco, ou
    com SQLite em memória, levanta ValueError com mensagem própria para o usuário."""
    url = make_url(uri)
    if url.drivername not in ('sqlite', 'sqlite+pysqlite'):
        raise ValueError('Backup indisponível: o banco configurado não é SQLite. '
                         'Faça o backup pelo próprio servidor de banco de dados.')
    if url.database in (None, '', ':memory:') or 'memory' in str(url.query.get('mode', '')):
        raise ValueError('Backup indisponível: o banco configurado está em memória, não há arquivo.')
    caminho = url.database
    if not os.path.isabs(caminho):
        caminho = os.path.join(instance_path, caminho)
    return os.path.normpath(caminho)
