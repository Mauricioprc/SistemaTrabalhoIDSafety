"""Premissas editáveis e metas aprovadas (banco). A matemática fica em planejamento/metas.py."""
from datetime import date, datetime

from app.extensions import db
from app.models import MetaAprovada, PremissaMeta
from app.services.planejamento.base import PropostaPendente, chave_entidade, sem_imposto
from app.services.planejamento.metas import (CENARIOS, IMPOSTO_META_PADRAO, PREMISSAS, ROTULOS, chave_de_texto, chave_texto,
                                             plano_completo, referencias_historicas)

LIMITES = {'fracao': (0.0, 1.0), 'qtd': (0.0, 100000.0), 'centavos': (0.0, 10**12)}


def garantir_premissas():
    """Cria as premissas x 3 cenários que ainda não existem (valor vazio = pendente)."""
    existentes = {(p.chave, p.cenario) for p in PremissaMeta.query.all()}
    for chave, (unidade, fonte, descricao) in PREMISSAS.items():
        for cenario in CENARIOS:
            if (chave, cenario) not in existentes:
                db.session.add(PremissaMeta(chave=chave, cenario=cenario, unidade=unidade, fonte=fonte,
                                            descricao=descricao,
                                            valor=IMPOSTO_META_PADRAO if chave == 'imposto_meta' else None))
    db.session.flush()


def atualizar_referencias(pedidos, corte, ano_meta, nivel='grupo'):
    """Recalcula a referência histórica de cada premissa e, nas que seguem o histórico, o valor.
    Premissa que alguém definiu (fonte 'premissa') mantém o valor; só a referência é atualizada."""
    garantir_premissas()
    referencias = referencias_historicas(sem_imposto(pedidos), corte, ano_meta - 1, nivel)
    for premissa in PremissaMeta.query.all():
        por_cenario = referencias.get(premissa.chave)
        if not isinstance(por_cenario, dict):
            continue
        premissa.referencia_historica = por_cenario[premissa.cenario]
        if premissa.fonte == 'historico':
            premissa.valor = por_cenario[premissa.cenario]
    db.session.flush()
    return referencias


def premissas_para_plano():
    """({cenario: {chave: valor|None}}, {cenario: {chave: fonte}})."""
    garantir_premissas()
    valores = {cenario: {} for cenario in CENARIOS}
    fontes = {cenario: {} for cenario in CENARIOS}
    for premissa in PremissaMeta.query.all():
        valores[premissa.cenario][premissa.chave] = premissa.valor
        fontes[premissa.cenario][premissa.chave] = premissa.fonte
    return valores, fontes


def definir_premissa(chave, cenario, valor, usuario):
    """Define o valor de uma premissa (vira fonte 'premissa'); valor None a deixa pendente.
    Não faz commit."""
    if chave not in PREMISSAS or cenario not in CENARIOS:
        raise ValueError('Premissa ou cenário desconhecido.')
    premissa = PremissaMeta.query.filter_by(chave=chave, cenario=cenario).first()
    if premissa is None:
        garantir_premissas()
        premissa = PremissaMeta.query.filter_by(chave=chave, cenario=cenario).one()
    if valor is not None:
        valor = float(valor)
        minimo, maximo = LIMITES[premissa.unidade]
        if not minimo <= valor <= maximo:
            raise ValueError(f'{ROTULOS[chave].capitalize()}: valor fora do intervalo permitido ({minimo:g} a {maximo:g}).')
    premissa.valor, premissa.fonte = valor, 'premissa'
    premissa.atualizado_por, premissa.atualizado_em = usuario, datetime.utcnow()
    return premissa


def voltar_ao_historico(chave, cenario, usuario):
    premissa = PremissaMeta.query.filter_by(chave=chave, cenario=cenario).first()
    if premissa is None or PREMISSAS[chave][1] != 'historico':
        raise ValueError('Esta premissa não tem referência histórica.')
    premissa.fonte, premissa.valor = 'historico', premissa.referencia_historica
    premissa.atualizado_por, premissa.atualizado_em = usuario, datetime.utcnow()
    return premissa


def propostas_por_entidade(propostas, nivel='grupo'):
    resultado = {}
    for proposta in propostas:
        chave = chave_entidade(proposta, nivel)
        resultado[chave] = resultado.get(chave, 0) + proposta.centavos
    return resultado


def reajustes_proprios():
    """{entidade (tupla): fração} definidos na tela Preços."""
    from app.models import ReajusteCliente
    return {chave_de_texto(r.entidade): r.fracao for r in ReajusteCliente.query.all()}


def prioritarios_do_ano(ano):
    from app.models import Prioritario
    return {chave_de_texto(p.entidade) for p in Prioritario.query.filter_by(ano=ano)}


def calcular_plano(pedidos, propostas, corte, ano_meta, nivel='grupo'):
    valores, fontes = premissas_para_plano()
    return plano_completo(pedidos, propostas_por_entidade(propostas, nivel), valores, corte, ano_meta, nivel, fontes,
                          reajustes_proprios=reajustes_proprios(), prioritarios=prioritarios_do_ano(ano_meta))


def _para_json(plano_cenario, plano):
    return {
        'ano': plano['ano_meta'], 'cenario': plano_cenario['cenario'], 'corte': plano['corte'].isoformat(),
        'base_centavos': plano_cenario['base_centavos'], 'base_estimada_centavos': plano_cenario['base_estimada_centavos'],
        'meses_estimados': plano_cenario['meses_estimados'], 'baldes': plano_cenario['baldes'],
        'meta_total_centavos': plano_cenario['meta_total_centavos'], 'pendencias': plano_cenario['pendencias'],
        'unidade': 'sem_imposto', 'fator_imposto': plano_cenario['fator_imposto'],
        'meta_com_imposto_centavos': plano_cenario['meta_com_imposto_centavos'],
        'pedidos_base': plano_cenario['pedidos_base'], 'pedidos_meta': plano_cenario['pedidos_meta'],
        'pedidos_mensal': {str(m): v for m, v in plano_cenario['pedidos_mensal'].items()},
        'pesos': {str(m): p for m, p in plano['pesos'].items()}, 'contas': plano_cenario['contas'],
        'novos_mensal': {str(m): v for m, v in plano_cenario['novos_mensal'].items()},
        'linhas': [{'entidade': chave_texto(l['entidade']), 'classe_plano': l['classe_plano'],
                    'prioritario': l['prioritario'], 'base': l['base'], 'meta': l['meta'],
                    'meta_com_imposto': l['meta_com_imposto'],
                    'pedidos_base': l['pedidos_base'], 'pedidos_meta': l['pedidos_meta'],
                    'mensal': {str(m): v for m, v in l['mensal'].items()}} for l in plano_cenario['linhas']],
    }


def aprovar_meta(plano, cenario, usuario, permitir_pendentes=False):
    """Congela uma versão da meta do cenário. Sem premissas pendentes, a menos que o chamador aceite
    aprovar um piso. Não faz commit."""
    plano_cenario = plano['cenarios'][cenario]
    if plano_cenario['pendencias'] and not permitir_pendentes:
        nomes = ', '.join(ROTULOS[c] for c in plano_cenario['pendencias'])
        raise ValueError(f'Há premissas pendentes ({nomes}); preencha-as ou aprove explicitamente como piso.')
    ano = plano['ano_meta']
    ultima = (db.session.query(db.func.max(MetaAprovada.versao))
              .filter_by(ano=ano, cenario=cenario).scalar() or 0)
    meta = MetaAprovada(ano=ano, cenario=cenario, versao=ultima + 1, aprovada_por=usuario,
                        corte=plano['corte'], meta_total_centavos=plano_cenario['meta_total_centavos'],
                        dados=_para_json(plano_cenario, plano) | {'versao': ultima + 1})
    db.session.add(meta)
    db.session.flush()
    return meta


def meta_vigente(ano, cenario):
    return (MetaAprovada.query.filter_by(ano=ano, cenario=cenario)
            .order_by(MetaAprovada.versao.desc()).first())
