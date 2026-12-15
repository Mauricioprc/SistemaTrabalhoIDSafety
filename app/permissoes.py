"""Ponto único de decisão de permissões.

Decisão de produto: todo usuário ativo tem os mesmos poderes (ver, operar,
importar, excluir, backup). Para restringir algo no futuro, altere
APENAS `pode()` — as rotas chamam `exigir()` e não conhecem papéis.
"""
from flask import abort, g

ACOES = frozenset({'ver', 'operar', 'importar', 'excluir', 'backup', 'usuarios'})


def pode(usuario, acao):
    if acao not in ACOES:
        raise ValueError(f'Ação desconhecida: {acao}')
    return usuario is not None and bool(usuario.ativo)


def exigir(acao):
    usuario = g.get('usuario')
    if not pode(usuario, acao):
        abort(403)
    return usuario
