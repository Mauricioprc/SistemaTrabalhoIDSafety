"""Grupos econômicos: o sistema segue a Curva ABC por grupo exatamente como vem do sistema da ID.

Não há mesclagem nem correção manual aqui: se um grupo estiver errado (ex.: a mesma empresa
espalhada em vários grupos), a correção é feita no sistema da ID e a planilha é reimportada.
"""
from collections import defaultdict

from sqlalchemy import func

from app.extensions import db
from app.models import Cliente, GrupoEconomico
from app.services.segmentos import normalizar


def reajustar_vinculos_grupo():
    """Liga ao grupo os clientes que a Curva ABC não colocou explicitamente em nenhum bloco
    (vieram de pedidos, propostas ou do cadastro), pela raiz do CNPJ (8 primeiros dígitos):
    - a raiz tem clientes em um único grupo na planilha: o cliente vai para esse grupo;
    - a raiz aparece em mais de um grupo (ou em nenhum): o cliente fica sem grupo.
    Nada é decidido à mão; quem resolve a ambiguidade é a planilha corrigida na origem.
    Clientes 'abc_explicito' não são tocados: o grupo deles é o do bloco do CSV."""
    por_raiz = defaultdict(list)
    for cliente in Cliente.query.all():
        documento = cliente.cnpj or ''
        if len(documento) == 14 and documento.isascii() and documento.isdigit():
            por_raiz[documento[:8]].append(cliente)
        else:
            cliente.grupo_id = None
            cliente.origem_vinculo = 'individual_sem_grupo'

    for clientes in por_raiz.values():
        candidatos = {c.grupo_id for c in clientes if c.origem_vinculo == 'abc_explicito' and c.grupo_id is not None}
        grupo = next(iter(candidatos)) if len(candidatos) == 1 else None
        for cliente in clientes:
            if cliente.origem_vinculo != 'abc_explicito':
                cliente.grupo_id = grupo
                cliente.origem_vinculo = 'raiz_cnpj' if grupo is not None else 'individual_sem_grupo'


def raizes_em_varios_grupos():
    """{raiz: [grupos]} das raízes de CNPJ que a planilha coloca em mais de um grupo.
    Só informativo: mostra o que vale corrigir no sistema da ID."""
    por_raiz = defaultdict(set)
    for cnpj, grupo_id in (db.session.query(Cliente.cnpj, Cliente.grupo_id)
                           .filter(Cliente.origem_vinculo == 'abc_explicito', Cliente.grupo_id.isnot(None))):
        if cnpj and len(cnpj) == 14:
            por_raiz[cnpj[:8]].add(grupo_id)
    conflitos = {raiz: ids for raiz, ids in por_raiz.items() if len(ids) > 1}
    if not conflitos:
        return {}
    grupos = {g.id: g for g in GrupoEconomico.query.filter(
        GrupoEconomico.id.in_({i for ids in conflitos.values() for i in ids}))}
    return {raiz: sorted((grupos[i] for i in ids), key=lambda g: normalizar(g.nome))
            for raiz, ids in sorted(conflitos.items())}


def resumo_grupos(busca=None):
    """Grupos com quantidade de CNPJs, do maior total para o menor (grupos fora da última
    Curva ABC, sem total, vão para o fim). `busca` compara o nome normalizado ou o código."""
    qtd = dict(db.session.query(Cliente.grupo_id, func.count(Cliente.id))
               .filter(Cliente.grupo_id.isnot(None)).group_by(Cliente.grupo_id).all())
    termo = normalizar(busca or '')
    itens = []
    for grupo in GrupoEconomico.query.all():
        if termo and termo not in normalizar(grupo.nome) and termo != normalizar(grupo.codigo):
            continue
        itens.append({'grupo': grupo, 'qtd_cnpjs': qtd.get(grupo.id, 0)})
    itens.sort(key=lambda i: (i['grupo'].total_vendas_centavos is None,
                              -(i['grupo'].total_vendas_centavos or 0), normalizar(i['grupo'].nome)))
    return itens
