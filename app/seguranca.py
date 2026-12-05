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
        from app.auditoria import registrar_agora
        registrar_agora('csrf_invalido', resumo=request.path, resultado='negado')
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


POLITICA_SENHA = 'mínimo de 12 caracteres, diferente do nome de usuário, com letras e números'
SENHAS_COMUNS = {'123456789012', 'senha1234567', 'password1234', 'administrador1', 'trocar-isso-1'}


def validar_senha(senha, usuario=''):
    """Retorna None se a senha é aceitável, ou a mensagem de erro."""
    if len(senha or '') < 12:
        return 'A senha precisa ter pelo menos 12 caracteres.'
    if usuario and usuario.lower() in senha.lower():
        return 'A senha não pode conter o nome de usuário.'
    if senha.lower() in SENHAS_COMUNS or len(set(senha)) < 5:
        return 'Senha fraca demais. Escolha outra.'
    if not any(c.isalpha() for c in senha) or not any(c.isdigit() for c in senha):
        return 'Use letras e números na senha.'
    return None
