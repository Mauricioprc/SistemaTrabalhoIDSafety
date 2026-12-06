"""Plano por cliente e cronograma: criar, editar e excluir, sempre com registro de quem fez e do antes/depois."""
import re
from datetime import date, datetime

from app.auditoria import registrar
from app.extensions import db
from app.models import CronogramaItem, PlanoCliente
from app.models.planejamento import STATUS_ACAO, TIPOS_ACAO
from app.services.planejamento.cache import nomes_das

PADRAO_ENTIDADE = re.compile(r'^[GC]:\d+$')
ROTULOS_TIPO = {'reter': 'Reter a base', 'reajustar': 'Reajustar preço', 'recuperar': 'Recuperar queda/perda',
                'expandir_unidades': 'Expandir para outras unidades', 'converter_proposta': 'Converter proposta',
                'outro': 'Outro'}
ROTULOS_STATUS = {'planejado': 'Planejado', 'em_andamento': 'Em andamento', 'concluido': 'Concluído', 'cancelado': 'Cancelado'}


def _texto(valor, rotulo, maximo, obrigatorio=False):
    valor = (valor or '').strip()
    if obrigatorio and not valor:
        raise ValueError(f'{rotulo} é obrigatório.')
    if len(valor) > maximo:
        raise ValueError(f'{rotulo} passa de {maximo} caracteres.')
    return valor or None


def _prazo(valor):
    valor = (valor or '').strip()
    if not valor:
        return None
    try:
        return date.fromisoformat(valor)
    except ValueError:
        raise ValueError('Prazo inválido (use o formato AAAA-MM-DD).') from None


def _estado(objeto, campos):
    return {c: (getattr(objeto, c).isoformat() if hasattr(getattr(objeto, c), 'isoformat') else getattr(objeto, c))
            for c in campos}


CAMPOS_ACAO = ('entidade', 'tipo', 'descricao', 'responsavel', 'prazo', 'status')
CAMPOS_MARCO = ('mes', 'titulo', 'descricao', 'responsavel', 'status')


def _dados_acao(form, entidade_fixa=None):
    entidade = entidade_fixa or (form.get('entidade') or '').strip()
    if not PADRAO_ENTIDADE.match(entidade) or entidade not in nomes_das([entidade]):
        raise ValueError('Cliente (grupo) desconhecido.')
    tipo, status = form.get('tipo', 'outro'), form.get('status', 'planejado')
    if tipo not in TIPOS_ACAO or status not in STATUS_ACAO:
        raise ValueError('Tipo ou status inválido.')
    return {'entidade': entidade, 'tipo': tipo, 'status': status, 'prazo': _prazo(form.get('prazo')),
            'descricao': _texto(form.get('descricao'), 'A ação', 500, True),
            'responsavel': _texto(form.get('responsavel'), 'O responsável', 100)}


def criar_acao(form, ano, usuario):
    dados = _dados_acao(form)
    acao = PlanoCliente(ano=ano, criado_por=usuario, **dados)
    db.session.add(acao)
    db.session.flush()
    registrar('criou_acao_plano', entidade='plano_cliente', entidade_id=acao.id, usuario=usuario,
              resumo=f'Ação de plano criada para {dados["entidade"]} ({dados["tipo"]})', depois=_estado(acao, CAMPOS_ACAO))
    return acao


def atualizar_acao(acao_id, form, usuario):
    acao = db.session.get(PlanoCliente, acao_id)
    if acao is None:
        raise LookupError('Ação não encontrada.')
    antes = _estado(acao, CAMPOS_ACAO)
    for campo, valor in _dados_acao(form, entidade_fixa=acao.entidade).items():
        setattr(acao, campo, valor)
    acao.atualizado_por, acao.atualizado_em = usuario, datetime.utcnow()
    registrar('alterou_acao_plano', entidade='plano_cliente', entidade_id=acao.id, usuario=usuario,
              resumo=f'Ação de plano {acao.id} alterada', antes=antes, depois=_estado(acao, CAMPOS_ACAO))
    return acao


def excluir_acao(acao_id, usuario):
    acao = db.session.get(PlanoCliente, acao_id)
    if acao is None:
        raise LookupError('Ação não encontrada.')
    registrar('excluiu_acao_plano', entidade='plano_cliente', entidade_id=acao.id, usuario=usuario,
              resumo=f'Ação de plano {acao.id} excluída', antes=_estado(acao, CAMPOS_ACAO))
    db.session.delete(acao)


def _dados_marco(form):
    try:
        mes = int(form.get('mes', ''))
    except ValueError:
        raise ValueError('Mês inválido.') from None
    status = form.get('status', 'planejado')
    if not 1 <= mes <= 12 or status not in STATUS_ACAO:
        raise ValueError('Mês ou status inválido.')
    return {'mes': mes, 'status': status, 'titulo': _texto(form.get('titulo'), 'O título', 150, True),
            'descricao': _texto(form.get('descricao'), 'A descrição', 500),
            'responsavel': _texto(form.get('responsavel'), 'O responsável', 100)}


def criar_marco(form, ano, usuario):
    dados = _dados_marco(form)
    marco = CronogramaItem(ano=ano, criado_por=usuario, **dados)
    db.session.add(marco)
    db.session.flush()
    registrar('criou_marco_cronograma', entidade='cronograma_item', entidade_id=marco.id, usuario=usuario,
              resumo=f'Marco "{dados["titulo"][:80]}" criado ({dados["mes"]:02d}/{ano})', depois=_estado(marco, CAMPOS_MARCO))
    return marco


def atualizar_marco(marco_id, form, usuario):
    marco = db.session.get(CronogramaItem, marco_id)
    if marco is None:
        raise LookupError('Marco não encontrado.')
    antes = _estado(marco, CAMPOS_MARCO)
    for campo, valor in _dados_marco(form).items():
        setattr(marco, campo, valor)
    marco.atualizado_por, marco.atualizado_em = usuario, datetime.utcnow()
    registrar('alterou_marco_cronograma', entidade='cronograma_item', entidade_id=marco.id, usuario=usuario,
              resumo=f'Marco {marco.id} alterado', antes=antes, depois=_estado(marco, CAMPOS_MARCO))
    return marco


def excluir_marco(marco_id, usuario):
    marco = db.session.get(CronogramaItem, marco_id)
    if marco is None:
        raise LookupError('Marco não encontrado.')
    registrar('excluiu_marco_cronograma', entidade='cronograma_item', entidade_id=marco.id, usuario=usuario,
              resumo=f'Marco {marco.id} excluído', antes=_estado(marco, CAMPOS_MARCO))
    db.session.delete(marco)
