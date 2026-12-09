"""Métricas do planejamento pré-calculadas a cada importação (e sob demanda), guardadas no banco."""
import hashlib
import logging
from datetime import date, datetime

from flask import current_app
from sqlalchemy import func

from app.extensions import db
from app.models import (Cliente, GrupoEconomico, IndicadorRetencao, PedidoVenda, PlanejamentoCache, Proposta)
from app.services.metas_premissas import atualizar_referencias
from app.services.planejamento.base import (carregar_pedidos, carregar_propostas, carregar_retencao,
                                            carregar_unidades, corte_padrao)
from app.services.planejamento.metas import chave_de_texto
from app.services.planejamento.painel import entidades_do_pacote, montar

CHAVE = 'painel'
ANO_PLANEJAMENTO_PADRAO = 2027
log = logging.getLogger(__name__)


def ano_plano():
    return int(current_app.config.get('ANO_PLANEJAMENTO', ANO_PLANEJAMENTO_PADRAO))


# Suba quando o formato ou a regra dos números mudar: o cache antigo passa a aparecer como desatualizado
# (botão "recalcular") em vez de mostrar números calculados pela regra antiga. 2 = ano contra ano com previsão.
VERSAO_CALCULO = 4


def assinatura():
    """Resumo do estado dos dados de que as métricas dependem; muda quando qualquer um muda."""
    q = db.session.query
    partes = (
        (VERSAO_CALCULO,),
        q(func.count(PedidoVenda.id), func.coalesce(func.sum(PedidoVenda.total_com_ipi_centavos), 0),
          func.count(PedidoVenda.lote_ausencia_id), func.max(PedidoVenda.data_aprovacao)).one(),
        q(func.count(Proposta.id), func.coalesce(func.sum(Proposta.valor), 0)).one(),
        q(func.count(GrupoEconomico.id), func.count(GrupoEconomico.classe),
          func.coalesce(func.sum(GrupoEconomico.total_vendas_centavos), 0)).one(),
        q(func.count(Cliente.id), func.count(Cliente.grupo_id), func.count(Cliente.canal)).one(),
        q(func.count(IndicadorRetencao.id), func.max(IndicadorRetencao.data_conversao)).one(),
    )
    return hashlib.sha256(repr([tuple(map(str, p)) for p in partes]).encode()).hexdigest()[:32]


def nomes_das(chaves):
    """{'G:12': nome do grupo, 'C:7': razão social} para as chaves pedidas."""
    grupos, clientes = set(), set()
    for chave in chaves:
        tipo, valor = chave_de_texto(chave)
        if valor is not None:
            (grupos if tipo == 'G' else clientes).add(valor)
    nomes = {}
    if grupos:
        nomes.update({f'G:{i}': n for i, n in db.session.query(GrupoEconomico.id, GrupoEconomico.nome)
                      .filter(GrupoEconomico.id.in_(grupos))})
    if clientes:
        nomes.update({f'C:{i}': n for i, n in db.session.query(Cliente.id, Cliente.razao_social)
                      .filter(Cliente.id.in_(clientes))})
    return nomes


def recalcular(usuario=None, hoje=None):
    """Recalcula e grava as métricas. Devolve a linha de cache, ou None se não há pedidos. Faz commit."""
    pedidos, info = carregar_pedidos()
    corte = corte_padrao(pedidos)
    if corte is None:
        return None
    hoje = hoje or date.today()
    pacote = montar(pedidos, info, carregar_retencao(), carregar_propostas(), carregar_unidades(), corte, hoje)
    atualizar_referencias(pedidos, corte, ano_plano())
    pacote['nomes'] = nomes_das(entidades_do_pacote(pacote))
    pacote['corte'] = corte.isoformat()
    pacote['hoje'] = hoje.isoformat()
    linha = PlanejamentoCache.query.filter_by(chave=CHAVE).first() or PlanejamentoCache(chave=CHAVE)
    linha.corte, linha.assinatura = corte, assinatura()
    linha.calculado_em, linha.calculado_por, linha.dados = datetime.utcnow(), usuario, pacote
    db.session.add(linha)
    db.session.commit()
    return linha


def ler():
    """(linha de cache | None, desatualizado)."""
    linha = PlanejamentoCache.query.filter_by(chave=CHAVE).first()
    return linha, linha is None or linha.assinatura != assinatura()


def atualizar_apos_importacao(usuario=None):
    """Chamado depois de importações, já comitadas. Nunca levanta: se o cálculo falhar, a importação
    continua valendo e a tela de planejamento avisa que está desatualizada. Devolve um aviso ou None."""
    try:
        recalcular(usuario)
        return None
    except Exception as erro:  # a importação já foi gravada; não pode falhar por causa das métricas
        db.session.rollback()
        log.warning('Falha ao recalcular métricas do planejamento: %s', type(erro).__name__)
        return 'As métricas do planejamento não foram recalculadas; abra Planejamento e use "Recalcular agora".'
