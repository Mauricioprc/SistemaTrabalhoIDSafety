"""Registro de ações por usuário (somente de acréscimo).

Duas fontes de registro:
  1. Escuta automática do ORM (criar/alterar/excluir nas entidades abaixo).
  2. Chamadas explícitas `registrar()` nas rotas (login, importação, backup...).

Nunca grava senha, token, conteúdo de CSV, e-mail ou telefone.
"""
import json
from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal

from flask import g, has_request_context, request
from sqlalchemy import event, inspect
from sqlalchemy.orm import Session

from app.extensions import db
from app.models import RegistroAcao

ENTIDADES_AUDITADAS = {'tarefa', 'proposta', 'unidade', 'pedido', 'contato', 'cliente'}
RESTAURAVEIS = {'tarefa', 'proposta'}
CAMPOS_DERIVADOS = {'score_prioridade', 'motivo_prioridade', 'data_atualizacao'}
FRAGMENTOS_SENSIVEIS = ('senha', 'token', 'email', 'e_mail', 'telefone', 'celular', 'csv', 'conteudo', 'hash')
LIMITE_TEXTO = 200
LIMITE_JSON = 4000


def sensivel(chave):
    chave = str(chave).lower()
    return any(trecho in chave for trecho in FRAGMENTOS_SENSIVEIS)


def _valor(valor):
    if isinstance(valor, (datetime, date)):
        return valor.isoformat()
    if isinstance(valor, Decimal):
        return str(valor)
    if isinstance(valor, str) and len(valor) > LIMITE_TEXTO:
        return valor[:LIMITE_TEXTO] + '…'
    return valor


def limpar(dados):
    """Remove campos sensíveis, trunca textos e limita o tamanho total."""
    if dados is None:
        return None
    if isinstance(dados, dict):
        saida = {str(k): limpar(v) for k, v in dados.items() if not sensivel(k)}
    elif isinstance(dados, (list, tuple)):
        saida = [limpar(v) for v in dados[:50]]
    else:
        saida = _valor(dados)
    if len(json.dumps(saida, default=str, ensure_ascii=False)) > LIMITE_JSON:
        return {'_truncado': True, 'campos': sorted(saida) if isinstance(saida, dict) else None}
    return saida


def _contexto():
    if not has_request_context():
        return None, None, None
    usuario = g.get('usuario')
    return (usuario.nome if usuario else None, usuario.id if usuario else None, request.remote_addr)


def _novo(acao, entidade=None, entidade_id=None, resumo=None, antes=None, depois=None,
          resultado='ok', referencia_id=None, usuario=None):
    nome, usuario_id, ip = _contexto()
    return RegistroAcao(
        usuario=(usuario or nome or 'sistema')[:100], usuario_id=usuario_id, ip=ip,
        acao=acao, entidade=entidade, entidade_id=None if entidade_id is None else str(entidade_id),
        resumo=(resumo or '')[:300] or None, antes=limpar(antes), depois=limpar(depois),
        resultado=resultado, referencia_id=referencia_id,
    )


def registrar(acao, **campos):
    """Adiciona o registro à sessão; quem chama faz o commit."""
    registro = _novo(acao, **campos)
    db.session.add(registro)
    return registro


def registrar_agora(acao, **campos):
    """Registra e comita já (para eventos sem transação própria: login, backup, negado)."""
    registro = registrar(acao, **campos)
    db.session.commit()
    return registro


@contextmanager
def sem_detalhe():
    """Importações em massa: suprime o registro linha a linha (grava-se um resumo)."""
    anterior = g.get('auditoria_silenciosa', False)
    g.auditoria_silenciosa = True
    try:
        yield
    finally:
        g.auditoria_silenciosa = anterior


def _snapshot(objeto):
    mapa = inspect(objeto).mapper
    return {a.key: _valor(getattr(objeto, a.key)) for a in mapa.column_attrs if not sensivel(a.key)}


def _auditavel(objeto):
    return (has_request_context() and g.get('usuario') is not None and not g.get('auditoria_silenciosa')
            and getattr(objeto, '__tablename__', None) in ENTIDADES_AUDITADAS)


@event.listens_for(Session, 'before_flush')
def registrar_alteracoes(sessao, contexto, instancias):
    for objeto in list(sessao.new):
        if _auditavel(objeto):
            sessao.info.setdefault('auditoria_novos', []).append(objeto)
    for objeto in list(sessao.dirty):
        if not _auditavel(objeto) or not sessao.is_modified(objeto, include_collections=False):
            continue
        antes, depois = {}, {}
        for atributo in inspect(objeto).mapper.column_attrs:
            if atributo.key in CAMPOS_DERIVADOS or sensivel(atributo.key):
                continue
            historico = inspect(objeto).attrs[atributo.key].history
            if historico.has_changes():
                antes[atributo.key] = _valor(historico.deleted[0]) if historico.deleted else None
                depois[atributo.key] = _valor(historico.added[0]) if historico.added else None
        if depois:
            sessao.add(_novo('alterou', objeto.__tablename__, objeto.id, antes=antes, depois=depois))
    for objeto in list(sessao.deleted):
        if _auditavel(objeto):
            sessao.add(_novo('excluiu', objeto.__tablename__, objeto.id, antes=_snapshot(objeto)))


@event.listens_for(Session, 'after_flush_postexec')
def registrar_novos(sessao, contexto):
    for objeto in sessao.info.pop('auditoria_novos', []):
        sessao.add(_novo('criou', objeto.__tablename__, objeto.id, depois=_snapshot(objeto)))


@event.listens_for(Session, 'after_rollback')
def limpar_pendencias(sessao):
    sessao.info.pop('auditoria_novos', None)


def restaurar(registro):
    """Recria tarefa/proposta a partir do snapshot de uma exclusão. Não restaura dados de contato
    (nunca gravados no registro); numa proposta eles voltam na próxima importação de propostas."""
    from sqlalchemy import Date, DateTime
    from app.models import Proposta, Tarefa
    modelos = {'tarefa': Tarefa, 'proposta': Proposta}
    if registro.acao != 'excluiu' or registro.entidade not in modelos or not registro.antes:
        raise ValueError('Este registro não pode ser restaurado.')
    if RegistroAcao.query.filter_by(acao='restaurou', referencia_id=registro.id).first():
        raise ValueError('Este item já foi restaurado.')
    modelo = modelos[registro.entidade]
    dados = dict(registro.antes)
    colunas = modelo.__table__.columns
    for nome in list(dados):
        if nome not in colunas:
            del dados[nome]
            continue
        tipo, valor = colunas[nome].type, dados[nome]
        if isinstance(valor, str) and isinstance(tipo, DateTime):
            dados[nome] = datetime.fromisoformat(valor)
        elif isinstance(valor, str) and isinstance(tipo, Date):
            dados[nome] = date.fromisoformat(valor)
    antigo_id = dados.get('id')
    if antigo_id is not None and db.session.get(modelo, antigo_id) is not None:
        dados.pop('id')
    if registro.entidade == 'proposta' and Proposta.query.filter_by(
            numero_proposta=dados.get('numero_proposta')).first():
        raise ValueError('Já existe uma proposta com este número.')
    objeto = modelo(**dados)
    db.session.add(objeto)
    db.session.flush()
    registrar('restaurou', entidade=registro.entidade, entidade_id=objeto.id,
              resumo=f'Restaurado a partir do registro {registro.id}', referencia_id=registro.id)
    return objeto
