"""Fila de cobrança de propostas: a regra mora só aqui.

Uma proposta está na fila hoje quando:
- foi criada há DIAS_MINIMOS_COBRANCA dias ou mais (Data Criação do ID PRO), E
- não recebeu OK nos últimos DIAS_RETORNO_APOS_OK dias.

O OK grava status_cobranca='Ok' e data_ultima_mudanca_status. A importação grava essa mesma data quando
reabre a proposta (status volta a 'Pendente'), por isso a data só conta como OK se o status for 'Ok'.
Assim a proposta volta no 10º dia mesmo que ninguém importe a planilha nesse dia.

A Data Criação vem da planilha em horário de Brasília; data_ultima_mudanca_status é gravada em UTC."""
from datetime import datetime, time, timedelta

from sqlalchemy import and_, case, func, or_

from app.config import DIAS_MINIMOS_COBRANCA, DIAS_RETORNO_APOS_OK
from app.extensions import db
from app.models import Proposta

FUSO_BRASILIA = timedelta(hours=-3)


def hoje_brasilia():
    return (datetime.utcnow() + FUSO_BRASILIA).date()


def dias_desde_criacao(proposta, hoje):
    """Idade pela Data Criação, sem zerar no OK. None quando a planilha veio sem a data."""
    criada = proposta.data_criacao_proposta
    return None if criada is None else max((hoje - criada.date()).days, 0)


def data_do_ok(proposta):
    """Dia (Brasília) do último OK, ou None se a proposta não está com OK."""
    if proposta.status_cobranca != 'Ok' or proposta.data_ultima_mudanca_status is None:
        return None
    return (proposta.data_ultima_mudanca_status + FUSO_BRASILIA).date()


def dias_desde_cobranca(proposta, hoje):
    """Dias desde o último OK, mesmo que a proposta já tenha voltado para a fila. None = sem registro."""
    if proposta.data_ultima_cobranca is None:
        return None
    return max((hoje - (proposta.data_ultima_cobranca + FUSO_BRASILIA).date()).days, 0)


def data_de_retorno(proposta):
    """Dia em que a proposta com OK entra (de novo) na fila. Se o OK veio antes dos 30 dias da criação, ela
    só entra quando completar os 30."""
    cobrada = data_do_ok(proposta)
    if cobrada is None:
        return None
    retorno = cobrada + timedelta(days=DIAS_RETORNO_APOS_OK)
    if proposta.data_criacao_proposta is None:
        return retorno
    return max(retorno, proposta.data_criacao_proposta.date() + timedelta(days=DIAS_MINIMOS_COBRANCA))


def aguardando_retorno(proposta, hoje):
    """Recebeu OK há menos de DIAS_RETORNO_APOS_OK dias."""
    cobrada = data_do_ok(proposta)
    return cobrada is not None and (hoje - cobrada).days < DIAS_RETORNO_APOS_OK


def proposta_na_fila(proposta, hoje):
    dias = dias_desde_criacao(proposta, hoje)
    return dias is not None and dias >= DIAS_MINIMOS_COBRANCA and not aguardando_retorno(proposta, hoje)


def filtro_fila_cobranca(hoje):
    """A mesma regra de proposta_na_fila como expressão SQLAlchemy."""
    criada_antes_de = datetime.combine(hoje - timedelta(days=DIAS_MINIMOS_COBRANCA - 1), time.min)
    ok_antes_de = datetime.combine(hoje - timedelta(days=DIAS_RETORNO_APOS_OK - 1), time.min) - FUSO_BRASILIA
    return and_(
        Proposta.data_criacao_proposta < criada_antes_de,
        or_(Proposta.status_cobranca.is_(None), Proposta.status_cobranca != 'Ok',
            Proposta.data_ultima_mudanca_status.is_(None),
            Proposta.data_ultima_mudanca_status < ok_antes_de))


def resumo_abertas_e_fila(hoje):
    """{'abertas': {qtd, valor}, 'fila': {qtd, valor}}: tudo que está no arquivo do ID PRO x a fila de hoje."""
    na_fila = filtro_fila_cobranca(hoje)
    valor = func.coalesce(Proposta.valor, 0.0)
    qtd, total, qtd_fila, total_fila = db.session.query(
        func.count(Proposta.id), func.coalesce(func.sum(valor), 0.0),
        func.coalesce(func.sum(case((na_fila, 1), else_=0)), 0),
        func.coalesce(func.sum(case((na_fila, valor), else_=0.0)), 0.0)).one()
    return {'abertas': {'qtd': qtd, 'valor': total}, 'fila': {'qtd': qtd_fila, 'valor': total_fila}}
