import re
from urllib.parse import urlparse

from flask import Blueprint, render_template, request, url_for
from sqlalchemy.orm import joinedload, selectinload

from app.models import Cliente, Unidade
from app.services.priorizacao import CRITICO_DIAS, calcular_score
from app.services.radar import cliente_novo, cliente_sem_comprar
from app.services.reconquista import (
    contexto_atraso, contexto_cliente_novo, mensagem_primeiro_contato, mensagens_reconquista,
)

bp = Blueprint('clientes', __name__)

# Path -> (endpoint, rótulo do botão "Voltar") no Cliente 360. Cliente 360 é
# aberto a partir de vários lugares (Radar, Clientes, Raízen, Painel de
# Ação) — o botão de voltar tinha um link fixo pro Painel de Ação, então
# vindo do Radar ele te jogava pro lugar errado. Cobrimos pelo path porque
# request.referrer é uma URL completa (com querystring) e sempre bate no
# prefixo da rota de origem, mesmo com ?q=... etc.
DESTINOS_VOLTAR = [
    ('/em-risco', 'dashboard.em_risco', 'Voltar para Em risco'),
    ('/radar', 'dashboard.em_risco', 'Voltar para Em risco'),
    ('/clientes', 'clientes.lista', 'Voltar para Clientes'),
    ('/cliente', 'clientes.lista', 'Voltar para Clientes'),  # veio de outro Cliente 360 (raro, mas possível)
    ('/raizen', 'raizen.raizen', 'Voltar para Raízen'),
    ('/cobranca', 'cobranca.cobranca', 'Voltar para Propostas pendentes'),
]


def _resolver_voltar():
    """Decide o destino do botão 'Voltar' do Cliente 360 a partir de quem
    encaminhou pra cá (request.referrer). Sem referrer confiável (acesso
    direto pela URL, por exemplo), cai no Painel de Ação — home do sistema,
    mesmo fallback de sempre."""
    referrer = request.referrer
    if referrer:
        path = urlparse(referrer).path
        if path == '/':
            return url_for('dashboard.dashboard'), 'Voltar para o Painel'
        for prefixo, endpoint, rotulo in DESTINOS_VOLTAR:
            if path.startswith(prefixo):
                return url_for(endpoint), rotulo
    return url_for('clientes.lista'), 'Voltar para Clientes e grupos'


def ordens(bi):
    ano = (bi or {}).get('ano')
    return {'atual': str(ano) if ano else 'Ano atual', 'anterior': str(ano - 1) if ano else 'Ano anterior',
            'variacao': 'Variação', 'dias': 'Dias sem comprar'}


@bp.route('/clientes')
def lista():
    """Clientes e grupos: ranking por faturamento (ano x mesmo período do ano anterior), por grupo econômico ou
    por CNPJ, a partir das métricas calculadas na importação."""
    from app.permissoes import exigir
    from app.routes.dashboard import CANAIS, TERMOMETROS
    from app.services.planejamento import cache

    exigir('ver')
    linha, desatualizado = cache.ler()
    dados = (linha.dados or {}) if linha else {}
    bi, nomes = dados.get('bi'), dados.get('nomes', {})
    nivel = 'cnpj' if request.args.get('nivel') == 'cnpj' or request.args.get('grupo') else 'grupo'
    busca = request.args.get('q', '').strip().lower()
    canal = request.args.get('canal', '')
    grupo = request.args.get('grupo', '')
    ordem = request.args.get('ordem', 'atual')
    linhas = list(((bi or {}).get('clientes') or {}).get(nivel, []))
    if grupo:
        linhas = [l for l in linhas if l.get('grupo') == grupo]
    if canal in CANAIS[1:] and nivel == 'cnpj':
        linhas = [l for l in linhas if l.get('canal') == canal]
    if busca:
        linhas = [l for l in linhas if busca in nomes.get(l['entidade'], '').lower()
                  or busca in nomes.get(l.get('grupo') or '', '').lower()]
    if ordem == 'variacao':
        linhas.sort(key=lambda l: (l['variacao'] is None, l['variacao'] if l['variacao'] is not None else 0))
    elif ordem in ('anterior', 'dias'):
        linhas.sort(key=lambda l: -l[ordem])
    else:
        ordem = 'atual'
    resumo = {'qtd': len(linhas), 'atual': sum(l['atual'] for l in linhas), 'anterior': sum(l['anterior'] for l in linhas)}
    return render_template('clientes_bi.html', bi=bi, linha=linha, desatualizado=desatualizado, linhas=linhas,
                           nomes=nomes, nivel=nivel, busca=busca, canal=canal, grupo=grupo, ordem=ordem,
                           resumo=resumo, CANAIS=CANAIS[1:], TERMOMETROS=TERMOMETROS, ORDENS=ordens(bi))


@bp.route('/cliente/<int:id>/propostas')
def propostas_cliente(id):
    """Tela enxuta de Propostas Paradas do cliente — só propostas
    pendentes, valores totais, contato de cobrança e a mensagem de acompanhamento.
    É pra onde o Painel de Ação (/cobranca) leva ao clicar em "Ver
    proposta"; o Cliente 360 completo continua em /cliente/<id>."""
    c = Cliente.query.options(joinedload(Cliente.propostas)).get_or_404(id)
    pendentes = sorted(
        (proposta for proposta in c.propostas if proposta.status_cobranca == 'Pendente'),
        key=lambda proposta: proposta.dias_parado,
        reverse=True,
    )
    solicitantes = _emails_distintos(proposta.email_solicit for proposta in pendentes)
    cobranca = _emails_distintos([*(proposta.email_aprov for proposta in pendentes), c.emails_cobranca])
    para = solicitantes or cobranca
    copia = [email for chave, email in cobranca.items() if chave not in para]

    return render_template(
        'propostas_cliente.html', cliente=c, critico_dias=CRITICO_DIAS, pendentes=pendentes,
        emails_para=', '.join(para.values()), emails_copia=', '.join(copia),
        emails_cobranca=', '.join(cobranca.values()),
        url_voltar=_url_voltar_propostas(),
    )


def _url_voltar_propostas():
    """Volta para a lista de propostas pendentes com o mesmo filtro, busca e
    ordenação de onde o usuário veio (a lista passa esses parâmetros no link)."""
    estado = {chave: request.args.get(chave, '').strip() for chave in ('filtro', 'q', 'ordenar')}
    return url_for('cobranca.cobranca', **{chave: valor for chave, valor in estado.items() if valor})


def _emails_distintos(campos):
    emails = {}
    for campo in campos:
        for email in re.split(r'[,;\n]+', campo or ''):
            email = email.strip()
            if email:
                emails.setdefault(email.casefold(), email)
    return emails


def _numeros_do_cliente(cliente_id):
    """Linha do cliente no painel (ano x mesmo período do ano anterior, último pedido, risco), se já calculada."""
    from app.services.planejamento import cache

    linha, _ = cache.ler()
    bi = ((linha.dados or {}).get('bi') or {}) if linha else {}
    chave = f'C:{cliente_id}'
    dados = next((l for l in (bi.get('clientes') or {}).get('cnpj', []) if l['entidade'] == chave), None)
    risco = next((l for l in (bi.get('risco') or {}).get('linhas', []) if l['entidade'] == chave), None)
    return {'linha': dados, 'risco': risco, 'corte': bi.get('corte'), 'ano': bi.get('ano')} if dados else None


@bp.route('/cliente/<int:id>')
def detalhe_cliente(id):
    """Cliente 360: dados cadastrais + contatos, propostas, retenção, NPS,
    classe ABC e score/motivo de prioridade em um único lugar."""
    c = Cliente.query.options(
        joinedload(Cliente.propostas),
        joinedload(Cliente.indicador_retencao),
        selectinload(Cliente.classes_abc),
        selectinload(Cliente.notas_nps),
    ).get_or_404(id)

    unidade_vinculada = Unidade.query.filter_by(cnpj=c.cnpj).first() if c.cnpj else None
    contatos = unidade_vinculada.contatos_lista if unidade_vinculada else []
    motivos_prioridade = calcular_score(c).motivos
    no_radar = cliente_sem_comprar(c) or cliente_novo(c)

    # Contexto + mensagens de reconquista (cliente comprando abaixo do
    # esperado) ou de primeiro contato (cliente novo sem proposta) — no
    # máximo um dos dois se aplica, nunca os dois (ver services/radar.py).
    ctx_atraso = contexto_atraso(c)
    msgs_reconquista = mensagens_reconquista(c, ctx_atraso) if ctx_atraso else None

    ctx_novo = contexto_cliente_novo(c)
    msg_primeiro_contato = mensagem_primeiro_contato(c, ctx_novo) if ctx_novo else None

    voltar_url, voltar_rotulo = _resolver_voltar()
    numeros = _numeros_do_cliente(c.id)

    return render_template('detalhe_cliente.html', cliente=c, critico_dias=CRITICO_DIAS, numeros=numeros,
                           unidade_vinculada=unidade_vinculada, contatos=contatos,
                           indicador_retencao=c.indicador_retencao,
                           notas_nps=c.notas_nps, classe_abc_atual=c.classe_abc_atual,
                           motivos_prioridade=motivos_prioridade, no_radar=no_radar,
                           ctx_atraso=ctx_atraso, msgs_reconquista=msgs_reconquista,
                           ctx_novo=ctx_novo, msg_primeiro_contato=msg_primeiro_contato,
                           voltar_url=voltar_url, voltar_rotulo=voltar_rotulo)
