from pathlib import Path
import re
import shutil
import subprocess


RAIZ = Path(__file__).resolve().parents[1]


def test_ignora_bancos_backups_e_instance(tmp_path):
    subprocess.run(['git', 'init', '-q', str(tmp_path)], check=True)
    shutil.copy(RAIZ / '.gitignore', tmp_path / '.gitignore')
    caminhos = ['dados.db', 'dados.db-wal', 'dados.db.antes_2027', 'backup_sistema_2027.db',
                'backups/export.csv', 'instance/teste.txt']
    ignorados = subprocess.run(['git', '-C', str(tmp_path), 'check-ignore', *caminhos],
                               check=True, capture_output=True, text=True)
    assert ignorados.stdout.splitlines() == caminhos
    resultado = subprocess.run(
        ['git', '-C', str(tmp_path), 'check-ignore', 'README.md'], capture_output=True,
    )
    assert resultado.returncode == 1


def test_dependencias_fixadas_e_pytest_apenas_no_ambiente_de_testes():
    producao = (RAIZ / 'requirements.txt').read_text().splitlines()
    testes = (RAIZ / 'requirements-test.txt').read_text().splitlines()
    assert all(re.fullmatch(r'[\w-]+==[\w.]+', linha) for linha in producao if linha)
    assert all(not linha.lower().startswith('pytest') for linha in producao)
    assert testes[0] == '-r requirements.txt'
    assert re.fullmatch(r'pytest==[\w.]+', testes[1])
