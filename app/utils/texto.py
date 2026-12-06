import re
from unicodedata import normalize as _unicode


def normalizar(texto):
    """Minúsculas, sem acento, só letras/números/espaço."""
    texto = _unicode('NFKD', texto or '').encode('ascii', 'ignore').decode().lower()
    return re.sub(r'\s+', ' ', re.sub(r'[^a-z0-9 ]', ' ', texto)).strip()
