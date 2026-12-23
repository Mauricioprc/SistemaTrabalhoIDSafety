import re
from urllib.parse import urlparse

from flask import Blueprint, abort, redirect, render_template, request, url_for
from sqlalchemy.orm import joinedload

from app.config import DIAS_MINIMOS_COBRANCA, DIAS_RETORNO_APOS_OK
from app.models import Cliente
from app.services.cobranca import (FUSO_BRASILIA, aguardando_retorno, data_de_retorno, data_do_ok, dias_desde_cobranca,
                                   dias_desde_criacao, hoje_brasilia, proposta_na_fila)

bp = Blueprint('clientes', __name__)


@bp.app_template_filter('dia_brasilia')
def dia_brasilia(momento_utc):
    return (momento_utc + FUSO_BRASILIA).strftime('%d/%m')

# Path -> (endpoint, rótulo do botão "Voltar") na ficha do cliente, que é aberta de vários lugares.
# Cobrimos pelo path porque request.referrer é uma URL completa (com querystring).
DESTINOS_VOLTAR = [
    ('/em-risco', 'dashboard.em_risco', 'Voltar para Em risco'),
    ('/clientes', 'clientes.lista', 'Voltar para Clientes'),
    ('/precos', 'precos.lista', 'Voltar para Preços'),
    ('/planejamento/plano-clientes', 'planejamento.plano_clientes', 'Voltar para Plano por cliente'),
    ('/raizen', 'raizen.raizen', 'Voltar para Raízen'),
    ('/cobranca', 'cobranca.cobranca', 'Voltar para Propostas pendentes'),
]


def _resolver_voltar():
    """Decide o destino do botão 'Voltar' da ficha a partir de quem encaminhou pra cá
    (request.referrer). Sem referrer confiável (acesso direto pela URL), volta para Clientes e grupos."""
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


def _cnpj_e_cidade(linhas):
    """CNPJ formatado e cidade de cada linha 'C:id' da lista por CNPJ."""
    from app.models import Cliente
    from app.services.ficha import cidades_dos_clientes
    from app.utils.formatters import formatar_cnpj

    ids = [int(l['entidade'][2:]) for l in linhas if l['entidade'].startswith('C:') and l['entidade'][2:].isdigit()]
    if not ids:
        return {}
    clientes = Cliente.query.filter(Cliente.id.in_(ids)).all()
    cidades = cidades_dos_clientes(clientes)
    return {f'C:{c.id}': {'cnpj': formatar_cnpj(c.cnpj), 'cidade': cidades.get(c.id)} for c in clientes}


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
    extras = _cnpj_e_cidade(linhas) if nivel == 'cnpj' else {}
    resumo = {'qtd': len(linhas), 'atual': sum(l['atual'] for l in linhas), 'anterior': sum(l['anterior'] for l in linhas)}
    return render_template('clientes_bi.html', bi=bi, linha=linha, desatualizado=desatualizado, linhas=linhas,
                           nomes=nomes, nivel=nivel, busca=busca, canal=canal, grupo=grupo, ordem=ordem,
                           resumo=resumo, extras=extras, CANAIS=CANAIS[1:], TERMOMETROS=TERMOMETROS, ORDENS=ordens(bi))


@bp.route('/cliente/<int:id>/propostas')
def propostas_cliente(id):
    """Propostas abertas do cliente (na fila, esperando retorno do OK e recentes), contato de cobrança e a
    mensagem de acompanhamento. É pra onde a lista de /cobranca leva."""
    c = Cliente.query.options(joinedload(Cliente.propostas)).get_or_404(id)
    hoje = hoje_brasilia()
    itens = sorted(({'p': p, 'dias': dias_desde_criacao(p, hoje), 'na_fila': proposta_na_fila(p, hoje),
                     'aguardando': aguardando_retorno(p, hoje), 'cobrada_em': data_do_ok(p),
                     'cobrada_ha': dias_desde_cobranca(p, hoje),
                     'volta_em': data_de_retorno(p)} for p in c.propostas),
                   key=lambda i: -(i['dias'] or 0))
    fila = [i['p'] for i in itens if i['na_fila']]
    # Os destinatários são os das propostas da mensagem; sem fila, os de qualquer proposta aberta.
    pendentes = fila or [i['p'] for i in itens]
    solicitantes = _emails_distintos(proposta.email_solicit for proposta in pendentes)
    cobranca = _emails_distintos([*(proposta.email_aprov for proposta in pendentes), c.emails_cobranca])
    para = solicitantes or cobranca
    copia = [email for chave, email in cobranca.items() if chave not in para]

    return render_template(
        'propostas_cliente.html', cliente=c, itens=itens, fila=fila,
        total_aberto=sum(i['p'].valor or 0 for i in itens), total_fila=sum(p.valor or 0 for p in fila),
        dias_minimos=DIAS_MINIMOS_COBRANCA, dias_retorno=DIAS_RETORNO_APOS_OK,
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


@bp.route('/ficha/<entidade>')
def ficha(entidade):
    """Ficha do cliente (CNPJ 'C:id') ou do grupo econômico ('G:id'): Resumo, Vendas, Preço, Propostas e Ações."""
    from app.permissoes import exigir
    from app.services import ficha as svc
    from app.services.planejamento import cache
    from app.services.planejamento_edicao import ROTULOS_STATUS, ROTULOS_TIPO

    exigir('ver')
    linha, desatualizado = cache.ler()
    dados_cache = (linha.dados or {}) if linha else {}
    f = svc.montar(entidade, dados_cache.get('bi'), dados_cache.get('nomes', {}), cache.ano_plano())
    if f is None:
        abort(404)
    voltar_url, voltar_rotulo = _resolver_voltar()
    return render_template('ficha.html', f=f, linha=linha, desatualizado=desatualizado,
                           TIPOS=ROTULOS_TIPO, STATUS=ROTULOS_STATUS, voltar_url=voltar_url, voltar_rotulo=voltar_rotulo)


@bp.route('/cliente/<int:id>')
def detalhe_cliente(id):
    """Endereço antigo da ficha (Cliente 360): leva para a ficha nova do CNPJ."""
    return redirect(url_for('clientes.ficha', entidade=f'C:{id}'))
