from hmac import compare_digest
from secrets import token_urlsafe
from urllib.parse import unquote, urlsplit

from flask import abort, current_app, request, session


def csrf_token():
    if 'csrf_token' not in session:
        session['csrf_token'] = token_urlsafe(32)
    return session['csrf_token']


def validar_csrf():
    if request.method not in {'POST', 'PUT', 'PATCH', 'DELETE'}:
        return
    if not current_app.config['WTF_CSRF_ENABLED']:
        return
    esperado = session.get('csrf_token')
    recebido = request.form.get('csrf_token') or request.headers.get('X-CSRF-Token', '')
    if esperado is None or not compare_digest(esperado.encode(), recebido.encode()):
        abort(400, 'Token CSRF ausente ou inválido.')


def destino_interno(destino):
    if not destino:
        return None
    # Navegadores podem normalizar barras invertidas e remover controles.
    verificado = unquote(destino)
    if not verificado.startswith('/') or verificado.startswith('//'):
        return None
    if any(ord(c) < 32 or ord(c) == 127 for c in verificado) or '\\' in verificado:
        return None
    partes = urlsplit(verificado)
    if partes.netloc or partes.scheme:
        return None
    return destino if destino.startswith('/') and not destino.startswith('//') else None
