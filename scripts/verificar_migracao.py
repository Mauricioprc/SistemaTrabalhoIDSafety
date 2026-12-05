"""Testa a migração SOBRE UMA CÓPIA do banco (nunca o original).

Uso:  SECRET_KEY=x python scripts/verificar_migracao.py caminho/da/copia.db
"""
import os
import sqlite3
import sys
from pathlib import Path

from flask_migrate import upgrade

raiz = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(raiz))
os.environ.setdefault('SECRET_KEY', 'verificacao')

from app import create_app  # noqa: E402

if len(sys.argv) != 2 or not Path(sys.argv[1]).is_file():
    sys.exit('Informe o caminho de uma CÓPIA do banco.')
copia = Path(sys.argv[1]).resolve()
if copia.name == 'raizen_gestao.db':
    sys.exit('Recuse: use uma cópia com outro nome, nunca o arquivo real.')


def resumo(rotulo):
    con = sqlite3.connect(copia)
    tabelas = [t for (t,) in con.execute("select name from sqlite_master where type='table'")]
    if 'usuario' in tabelas:
        colunas = [c[1] for c in con.execute('pragma table_info(usuario)')]
        usuarios = con.execute('select count(*) from usuario').fetchone()[0]
        print(f'{rotulo}: {usuarios} usuario(s); colunas {colunas}; registro_acao={"registro_acao" in tabelas}')
    else:
        print(f'{rotulo}: sem tabela usuario ainda; registro_acao={"registro_acao" in tabelas}')
    con.close()


resumo('Antes')
app = create_app({'SQLALCHEMY_DATABASE_URI': f'sqlite:///{copia.as_posix()}'})
with app.app_context():
    upgrade(directory=str(raiz / 'migrations'))
resumo('Depois')
con = sqlite3.connect(copia)
con.execute("insert into registro_acao (usuario, momento, acao, resultado) values ('teste', '2026-01-01', 'teste', 'ok')")
try:
    con.execute('delete from registro_acao')
    print('ATENÇÃO: a trava de auditoria NÃO bloqueou o delete.')
except sqlite3.DatabaseError:
    print('Trava de auditoria OK (delete bloqueado).')
con.rollback()
con.close()
