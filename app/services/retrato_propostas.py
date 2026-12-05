from datetime import datetime

from app.extensions import db
from app.models import Proposta, RetratoPropostas, RetratoPropostaItem


def semana_iso(momento):
    ano, semana, _ = momento.isocalendar()
    return f'{ano}-W{semana:02d}'


def centavos(valor):
    return int(round((valor or 0) * 100))


def tirar_retrato(usuario=None, agora=None):
    """Grava a foto das propostas pendentes de agora. Uma por semana ISO: repetir na mesma semana
    substitui a foto anterior daquela semana (vale o estado mais recente). Não faz commit."""
    agora = agora or datetime.utcnow()
    semana = semana_iso(agora)
    anterior = RetratoPropostas.query.filter_by(semana=semana).first()
    if anterior is not None:
        db.session.delete(anterior)
        db.session.flush()
    propostas = Proposta.query.order_by(Proposta.numero_proposta).all()
    retrato = RetratoPropostas(
        semana=semana, tirado_em=agora, tirado_por=usuario, qtd=len(propostas),
        valor_centavos=sum(centavos(p.valor) for p in propostas),
        itens=[RetratoPropostaItem(numero_proposta=p.numero_proposta, cliente_id=p.cliente_id,
                                   valor_centavos=centavos(p.valor), data_criacao_proposta=p.data_criacao_proposta,
                                   status_cobranca=p.status_cobranca) for p in propostas])
    db.session.add(retrato)
    db.session.flush()
    return retrato
