"""Ponto único de decisão de permissões.

Decisão de produto: todo usuário ativo tem os mesmos poderes (ver, operar,
importar, excluir, backup, auditoria). Para restringir algo no futuro, altere
APENAS `pode()` — as rotas chamam `exigir()` e não conhecem papéis.
"""
from flask import abort, g

ACOES = frozenset({'ver', 'operar', 'importar', 'excluir', 'backup', 'auditoria', 'usuarios'})


def pode(usuario, acao):
    if acao not in ACOES:
        raise ValueError(f'Ação desconhecida: {acao}')
    return usuario is not None and bool(usuario.ativo)


def exigir(acao):
    usuario = g.get('usuario')
    if not pode(usuario, acao):
        from app.auditoria import registrar_agora
        registrar_agora('acesso_negado', resumo=f'Sem permissão para {acao}', resultado='negado')
        abort(403)
    return usuario
