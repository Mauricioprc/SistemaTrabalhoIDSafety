"""Ficha do cliente: uma tela por cliente (CNPJ) ou grupo econômico, com Resumo, Vendas, Preço, Propostas e Ações.

Os números de cabeçalho (ano com previsão x ano anterior inteiro, termômetro, risco) vêm do cache do painel,
para baterem com as listas. O detalhe (mês a mês, últimos 24 meses, volume x preço) é lido na hora dos pedidos
do cliente, sempre comparando o MESMO período (1º de janeiro até o dia do corte) dos dois anos."""
from datetime import date

from app.extensions import db
from app.models import Cliente, GrupoEconomico, PedidoVenda, PlanoCliente, Proposta, Unidade
from app.utils.formatters import formatar_cnpj
from app.services.cobranca import dias_desde_cobranca, dias_desde_criacao, hoje_brasilia, proposta_na_fila
from app.services.planejamento.base import corte_no_ano
from app.services.planejamento.metas import chave_de_texto

MAX_ALERTAS = 4
DIAS_UNIDADE_PARADA = 90
PESO_MINIMO_UNIDADE = 0.10      # unidade com 10% ou mais das compras do ano anterior
SEM_REAJUSTE_DIAS = 365


def entidade_valida(texto):
    """('G'|'C', id) ou None se o texto não é uma entidade."""
    try:
        tipo, valor = chave_de_texto(texto or '')
    except ValueError:
        return None
    return (tipo, valor) if tipo in ('G', 'C') and valor is not None else None


def _mes_indice(d):
    return d.year * 12 + d.month - 1


def _vendas(cliente_ids, corte):
    """Mês a mês dos dois anos (real), últimos 24 meses e o mesmo período dos dois anos."""
    ano = corte.year
    mensal = {a: {'valor': [0] * 12, 'pedidos': [0] * 12} for a in (ano - 1, ano)}
    serie = [0] * 24
    fim_idx = _mes_indice(corte)
    inicio_ant, fim_ant = date(ano - 1, 1, 1), corte_no_ano(corte, ano - 1)
    periodo = {'atual': [0, 0], 'anterior': [0, 0]}  # [centavos, pedidos]
    consulta = (db.session.query(PedidoVenda.data_aprovacao, PedidoVenda.total_com_ipi_centavos)
                .filter(PedidoVenda.cliente_id.in_(cliente_ids), PedidoVenda.lote_ausencia_id.is_(None),
                        PedidoVenda.data_aprovacao <= corte))
    for data, centavos in consulta:
        if data.year in mensal:
            mensal[data.year]['valor'][data.month - 1] += centavos
            mensal[data.year]['pedidos'][data.month - 1] += 1
        idx = 23 - (fim_idx - _mes_indice(data))
        if 0 <= idx < 24:
            serie[idx] += centavos
        if data.year == ano:
            periodo['atual'][0] += centavos
            periodo['atual'][1] += 1
        elif inicio_ant <= data <= fim_ant:
            periodo['anterior'][0] += centavos
            periodo['anterior'][1] += 1
    meses = []
    for m in range(12):
        futuro = m + 1 > corte.month
        meses.append({'mes': m + 1, 'anterior': mensal[ano - 1]['valor'][m], 'pedidos_anterior': mensal[ano - 1]['pedidos'][m],
                      'atual': None if futuro else mensal[ano]['valor'][m],
                      'pedidos_atual': None if futuro else mensal[ano]['pedidos'][m],
                      'parcial': m + 1 == corte.month})
    (v_ant, n_ant), (v_atu, n_atu) = periodo['anterior'], periodo['atual']
    ponte = None
    if n_ant:
        # Volume: pedidos a mais/menos ao valor médio por pedido do ano anterior. Preço/mix: o resto.
        volume = round((n_atu - n_ant) * v_ant / n_ant)
        ponte = {'total': v_atu - v_ant, 'volume': volume, 'preco': (v_atu - v_ant) - volume,
                 'ticket_anterior': round(v_ant / n_ant), 'ticket_atual': round(v_atu / n_atu) if n_atu else None}
    return {'meses': meses, 'serie': serie, 'serie_inicio': fim_idx - 23,
            'periodo': {'valor_atual': v_atu, 'valor_anterior': v_ant, 'pedidos_atual': n_atu, 'pedidos_anterior': n_ant,
                        'variacao': (v_atu - v_ant) / v_ant if v_ant else None,
                        'variacao_pedidos': (n_atu - n_ant) / n_ant if n_ant else None},
            'ponte': ponte}


def _preco(entidade_preco):
    from app.services import precos as svc
    pacote = svc.analisar()
    linha = next((l for l in (pacote or {}).get('linhas', []) if l['entidade'] == entidade_preco), None)
    if not linha:
        return None
    principal = linha['principal']
    tabela = principal.get('tabela_unitario')
    return {'linha': linha, 'principal': principal, 'ano': pacote['ano'],
            'dias': linha['dias_principal'], 'meses_sem_reajuste': linha['dias_principal'] // 30,
            'para_tabela': (tabela / principal['preco'] - 1) if tabela and principal['preco'] else None,
            'abaixo_tabela': (1 - principal['preco'] / tabela) if tabela else None}


def _so_digitos(valor):
    return ''.join(ch for ch in (valor or '') if ch.isdigit())


def cidades_dos_clientes(clientes):
    """Cidade de cada cliente, por id: "Cidade/UF" do Cadastro de empresas; se o cadastro não tiver, a cidade
    digitada na unidade da tela Raízen com o mesmo CNPJ. Sem nenhuma das duas, o cliente fica de fora."""
    cidades = {}
    faltam = {}
    for c in clientes:
        if c.cidade:
            cidades[c.id] = f'{c.cidade}/{c.uf}' if c.uf else c.cidade
        elif c.uf:
            cidades[c.id] = c.uf
        elif c.cnpj:
            faltam[_so_digitos(c.cnpj)] = c.id
    if faltam:
        for u in Unidade.query.filter(Unidade.cidade.isnot(None), Unidade.cidade != '').all():
            cliente_id = faltam.get(_so_digitos(u.cnpj))
            if cliente_id is not None:
                cidades.setdefault(cliente_id, u.cidade.strip())
    return cidades


def _propostas(cliente_ids, nomes_clientes):
    """Todas as propostas abertas, com a idade pela Data Criação (não zera no OK) e a última cobrança."""
    hoje = hoje_brasilia()
    lista = sorted(({'numero': p.numero_proposta, 'cliente_id': p.cliente_id, 'cliente': nomes_clientes.get(p.cliente_id),
                     'solicitante': p.email_solicit, 'dias': dias_desde_criacao(p, hoje) or 0,
                     'cobrada_ha': dias_desde_cobranca(p, hoje), 'na_fila': proposta_na_fila(p, hoje),
                     'valor': round((p.valor or 0) * 100)}
                    for p in Proposta.query.filter(Proposta.cliente_id.in_(cliente_ids))), key=lambda p: -p['dias'])
    return {'lista': lista, 'qtd': len(lista), 'valor': sum(p['valor'] for p in lista),
            'mais_antiga': lista[0] if lista else None,
            'mais_antiga_na_fila': next((p for p in lista if p['na_fila']), None)}


def _alertas(dados):
    """Até MAX_ALERTAS frases curtas do que olhar, cada uma apontando para a aba que explica."""
    alertas = []
    risco = dados['risco']
    if risco:
        texto = {'parou': 'Parou de comprar', 'atrasado': 'Está atrasado para a próxima compra',
                 'queda': f'Vai comprar bem menos que em {dados["ano"] - 1}'}[risco['motivo']]
        alertas.append({'titulo': texto, 'detalhe': f'último pedido em {date.fromisoformat(risco["ultimo"]):%d/%m/%Y}',
                        'aba': 'vendas'})
    numeros = dados['numeros']
    if (not risco and dados['tipo'] == 'C' and numeros and numeros['anterior']
            and numeros['dias'] >= DIAS_UNIDADE_PARADA):
        alertas.append({'titulo': f'Sem pedido há {numeros["dias"]} dias', 'aba': 'vendas',
                        'detalhe': f'último pedido em {date.fromisoformat(numeros["ultimo"]):%d/%m/%Y}'})
    ponte = dados['vendas']['ponte']
    if ponte and ponte['total'] < 0:
        per = dados['vendas']['periodo']
        if ponte['volume'] < 0 and abs(ponte['volume']) >= abs(ponte['preco']):
            delta = per['pedidos_atual'] - per['pedidos_anterior']
            alertas.append({'titulo': 'A queda é de volume, não de preço',
                            'detalhe': f'{delta:+d} pedidos no mesmo período de {dados["ano"] - 1}'.replace('-', '−'),
                            'aba': 'vendas'})
        else:
            alertas.append({'titulo': 'A queda vem do preço ou do mix', 'detalhe': 'o número de pedidos se manteve',
                            'aba': 'vendas'})
    for u in dados['unidades']:
        if (dados['total_anterior'] and u['anterior'] >= PESO_MINIMO_UNIDADE * dados['total_anterior']
                and u['dias'] >= DIAS_UNIDADE_PARADA):
            peso = u['anterior'] / dados['total_anterior']
            alertas.append({'titulo': f'{u["nome"]} parou', 'aba': 'vendas',
                            'detalhe': f'sem pedido há {u["dias"]} dias; era {round(peso * 100)}% das compras de {dados["ano"] - 1}'})
    preco = dados['preco']
    if preco and preco['dias'] >= SEM_REAJUSTE_DIAS:
        alertas.append({'titulo': f'Preço sem reajuste há {preco["meses_sem_reajuste"]} meses', 'aba': 'preco',
                        'detalhe': (f'{round(preco["abaixo_tabela"] * 100)}% abaixo da tabela'
                                    if preco['abaixo_tabela'] and preco['abaixo_tabela'] > 0 else 'veja a aba Preço')})
    antiga = dados['propostas']['mais_antiga_na_fila']
    if antiga:
        cobranca = '' if antiga['cobrada_ha'] is None else f', cobrada há {antiga["cobrada_ha"]} dias'
        alertas.append({'titulo': f'Proposta para cobrar: aberta há {antiga["dias"]} dias{cobranca}', 'aba': 'propostas',
                        'detalhe': f'{dados["propostas"]["qtd"]} em aberto no total'})
    return alertas[:MAX_ALERTAS]


def montar(texto, bi, nomes, ano_plano):
    """Dados da ficha para a entidade 'G:id' ou 'C:id'. None se não existe."""
    chave = entidade_valida(texto)
    if chave is None:
        return None
    tipo, ident = chave
    if tipo == 'G':
        grupo = db.session.get(GrupoEconomico, ident)
        if grupo is None:
            return None
        clientes = Cliente.query.filter_by(grupo_id=ident).order_by(Cliente.razao_social).all()
        nome, cliente = grupo.nome, None
    else:
        cliente = db.session.get(Cliente, ident)
        if cliente is None:
            return None
        grupo, clientes, nome = cliente.grupo, [cliente], cliente.razao_social
    entidade = f'{tipo}:{ident}'
    # Preço e ações são do grupo quando o CNPJ tem grupo (é assim que as telas Preços e Ações agrupam).
    entidade_grupo = f'G:{grupo.id}' if grupo else entidade
    ids = [c.id for c in clientes]
    nomes_clientes = {c.id: c.razao_social for c in clientes}
    bi = bi or {}
    listas = bi.get('clientes') or {}
    lista_nivel = listas.get('grupo' if tipo == 'G' else 'cnpj', [])
    numeros = next((l for l in lista_nivel if l['entidade'] == entidade), None)
    risco_linhas = (bi.get('risco') or {}).get('linhas', [])
    chaves_ids = {f'C:{i}' for i in ids}
    risco = next((l for l in risco_linhas if l['entidade'] == entidade), None) if tipo == 'C' else None
    unidades_em_risco = [l for l in risco_linhas if l['entidade'] in chaves_ids] if tipo == 'G' else []
    por_id = {c.id: c for c in clientes}
    cidades = cidades_dos_clientes(clientes) if tipo == 'G' else {}
    unidades = sorted(({**l, 'nome': nomes_clientes.get(int(l['entidade'][2:]), l['entidade']),
                        'cnpj': formatar_cnpj(getattr(por_id.get(int(l['entidade'][2:])), 'cnpj', None)),
                        'cidade': cidades.get(int(l['entidade'][2:]))}
                       for l in listas.get('cnpj', []) if l['entidade'] in chaves_ids),
                      key=lambda l: (-l['anterior'] - l['atual'], l['entidade'])) if tipo == 'G' else []
    canais = sorted({c.canal for c in clientes if c.canal})
    corte = date.fromisoformat(bi['corte']) if bi.get('corte') else None
    dados = {
        'entidade': entidade, 'tipo': tipo, 'nome': nome, 'grupo': grupo, 'cliente': cliente, 'clientes': clientes,
        'canais': canais, 'classe': grupo.classe if tipo == 'G' else cliente.classe_abc_atual,
        'ano': bi.get('ano'), 'periodo': bi.get('periodo') or {}, 'corte': corte, 'numeros': numeros, 'risco': risco, 'unidades_em_risco': unidades_em_risco,
        'unidades': unidades, 'total_anterior': sum(u['anterior'] for u in unidades),
        'vendas': _vendas(ids, corte) if corte and ids else None,
        'preco': _preco(entidade_grupo), 'preco_do_grupo': tipo == 'C' and grupo is not None,
        'propostas': _propostas(ids, nomes_clientes) if ids else {'lista': [], 'qtd': 0, 'valor': 0, 'mais_antiga': None},
        'acoes': PlanoCliente.query.filter_by(ano=ano_plano, entidade=entidade_grupo)
                 .order_by(PlanoCliente.prazo.is_(None), PlanoCliente.prazo, PlanoCliente.id).all(),
        'acoes_do_grupo': tipo == 'C' and grupo is not None, 'entidade_plano': entidade_grupo,
        'ano_plano': ano_plano,
    }
    if dados['vendas']:
        dados['alertas'] = _alertas(dados)
    else:
        dados['alertas'] = []
    return dados
