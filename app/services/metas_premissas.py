"""Premissas editáveis e metas aprovadas (banco). A matemática fica em planejamento/metas.py."""
from datetime import date, datetime

from app.auditoria import registrar
from app.extensions import db
from app.models import MetaAprovada, PremissaMeta
from app.services.planejamento.base import PropostaPendente, chave_entidade
from app.services.planejamento.metas import (CENARIOS, PREMISSAS, ROTULOS, chave_texto, plano_completo,
                                             referencias_historicas)

LIMITES = {'fracao': (0.0, 1.0), 'qtd': (0.0, 100000.0), 'centavos': (0.0, 10**12)}


def garantir_premissas():
    """Cria as 8 premissas x 3 cenários que ainda não existem (valor vazio = pendente)."""
    existentes = {(p.chave, p.cenario) for p in PremissaMeta.query.all()}
    for chave, (unidade, fonte, descricao) in PREMISSAS.items():
        for cenario in CENARIOS:
            if (chave, cenario) not in existentes:
                db.session.add(PremissaMeta(chave=chave, cenario=cenario, unidade=unidade, fonte=fonte,
                                            descricao=descricao))
    db.session.flush()


def atualizar_referencias(pedidos, corte, ano_meta, nivel='grupo'):
    """Recalcula a referência histórica de cada premissa e, nas que seguem o histórico, o valor.
    Premissa que alguém definiu (fonte 'premissa') mantém o valor; só a referência é atualizada."""
    garantir_premissas()
    referencias = referencias_historicas(pedidos, corte, ano_meta - 1, nivel)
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
    """Define o valor de uma premissa (vira fonte 'premissa'); valor None a deixa pendente. Audita
    quem mudou, de quê para quê. Não faz commit."""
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
    antes = {'valor': premissa.valor, 'fonte': premissa.fonte}
    premissa.valor, premissa.fonte = valor, 'premissa'
    premissa.atualizado_por, premissa.atualizado_em = usuario, datetime.utcnow()
    registrar('alterou_premissa_meta', entidade='premissa_meta', entidade_id=premissa.id, usuario=usuario,
              resumo=f'Premissa "{ROTULOS[chave]}" ({cenario}) definida', antes=antes,
              depois={'valor': valor, 'fonte': 'premissa'})
    return premissa


def voltar_ao_historico(chave, cenario, usuario):
    premissa = PremissaMeta.query.filter_by(chave=chave, cenario=cenario).first()
    if premissa is None or PREMISSAS[chave][1] != 'historico':
        raise ValueError('Esta premissa não tem referência histórica.')
    antes = {'valor': premissa.valor, 'fonte': premissa.fonte}
    premissa.fonte, premissa.valor = 'historico', premissa.referencia_historica
    premissa.atualizado_por, premissa.atualizado_em = usuario, datetime.utcnow()
    registrar('alterou_premissa_meta', entidade='premissa_meta', entidade_id=premissa.id, usuario=usuario,
              resumo=f'Premissa "{ROTULOS[chave]}" ({cenario}) volta ao histórico', antes=antes,
              depois={'valor': premissa.valor, 'fonte': 'historico'})
    return premissa


def propostas_por_entidade(propostas, nivel='grupo'):
    resultado = {}
    for proposta in propostas:
        chave = chave_entidade(proposta, nivel)
        resultado[chave] = resultado.get(chave, 0) + proposta.centavos
    return resultado


def calcular_plano(pedidos, propostas, corte, ano_meta, nivel='grupo'):
    valores, fontes = premissas_para_plano()
    return plano_completo(pedidos, propostas_por_entidade(propostas, nivel), valores, corte, ano_meta, nivel, fontes)


def _para_json(plano_cenario, plano):
    return {
        'ano': plano['ano_meta'], 'cenario': plano_cenario['cenario'], 'corte': plano['corte'].isoformat(),
        'base_centavos': plano_cenario['base_centavos'], 'base_estimada_centavos': plano_cenario['base_estimada_centavos'],
        'meses_estimados': plano_cenario['meses_estimados'], 'baldes': plano_cenario['baldes'],
        'meta_total_centavos': plano_cenario['meta_total_centavos'], 'pendencias': plano_cenario['pendencias'],
        'pesos': {str(m): p for m, p in plano['pesos'].items()}, 'contas': plano_cenario['contas'],
        'novos_mensal': {str(m): v for m, v in plano_cenario['novos_mensal'].items()},
        'linhas': [{'entidade': chave_texto(l['entidade']), 'classe_plano': l['classe_plano'],
                    'prioritario': l['prioritario'], 'base': l['base'], 'meta': l['meta'],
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
    registrar('aprovou_meta', entidade='meta_aprovada', entidade_id=meta.id, usuario=usuario,
              resumo=f'Meta {ano} ({cenario}) aprovada, versão {meta.versao}',
              depois={'meta_total_centavos': meta.meta_total_centavos, 'pendencias': plano_cenario['pendencias'],
                      'versao': meta.versao})
    return meta


def meta_vigente(ano, cenario):
    return (MetaAprovada.query.filter_by(ano=ano, cenario=cenario)
            .order_by(MetaAprovada.versao.desc()).first())
