"""Trava contra envio duplicado: o mesmo POST (mesmo usuário, endereço e dados)
repetido em poucos segundos é ignorado. Protege contra duplo clique, botão
"voltar" e reenvio quando a página demora.

A memória é do processo: com mais de um worker no servidor, a trava vale para
cada worker. A tela já trava o botão no navegador; isto é a segunda camada."""
import threading
import time
from hashlib import sha256
from urllib.parse import urlsplit

from flask import current_app, flash, g, redirect, request

from app.seguranca import destino_interno

# Ações que podem ser repetidas de propósito ou que não mudam dados.
LIVRES = {'auth.login', 'auth.logout', 'dashboard.backup',
          'precos.salvar_reajuste', 'planejamento.definir_prioridade', 'planejamento.acao_status'}  # definir um valor é idempotente; repetir de propósito (5 -> 3 -> 5) precisa valer

_vistos = {}
_trava = threading.Lock()


def _chave():
    usuario = getattr(g, 'usuario', None)
    partes = [str(getattr(usuario, 'id', '')), request.path, request.query_string.decode('latin-1'),
              str(request.content_length or 0)]
    for nome in sorted(request.form):
        if nome != 'csrf_token':
            partes.append(f'{nome}={"|".join(request.form.getlist(nome))}')
    for nome, arquivo in sorted(request.files.items(multi=True), key=lambda par: par[0]):
        partes.append(f'arquivo:{nome}={arquivo.filename}')
    return sha256('\x1f'.join(partes).encode('utf-8', 'replace')).hexdigest()


def bloquear_reenvio():
    if request.method != 'POST' or request.endpoint in LIVRES or request.endpoint is None:
        return None
    janela = current_app.config.get('ANTI_DUPLO_SEGUNDOS')
    if janela is None:
        janela = 0 if current_app.config.get('TESTING') else 8
    if not janela:
        return None
    agora = time.monotonic()
    chave = _chave()
    with _trava:
        for k in [k for k, t in _vistos.items() if agora - t > janela]:
            del _vistos[k]
        if chave in _vistos:
            repetido = True
        else:
            _vistos[chave] = agora
            repetido = False
    if not repetido:
        return None
    flash('Essa ação já tinha sido enviada há poucos segundos, então o segundo envio foi ignorado. '
          'Se o resultado não aparecer, atualize a página em instantes.', 'info')
    origem = urlsplit(request.referrer or '')
    destino = destino_interno(origem.path + (f'?{origem.query}' if origem.query else '')) if origem.path else None
    return redirect(destino or '/')
