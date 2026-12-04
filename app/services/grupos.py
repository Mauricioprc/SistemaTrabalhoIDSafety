from collections import defaultdict

from app.extensions import db
from app.models import Cliente, RevisaoRaizCnpj


def reajustar_vinculos_grupo():
    por_raiz = defaultdict(list)
    for cliente in Cliente.query.all():
        documento = cliente.cnpj or ''
        if len(documento) == 14 and documento.isascii() and documento.isdigit():
            por_raiz[documento[:8]].append(cliente)
        else:
            cliente.grupo_id = None
            cliente.origem_vinculo = 'individual_sem_grupo'

    revisoes = {r.raiz: r for r in RevisaoRaizCnpj.query.all()}
    for raiz, clientes in por_raiz.items():
        candidatos = sorted({
            c.grupo_id for c in clientes if c.origem_vinculo == 'abc_explicito' and c.grupo_id is not None
        })
        revisao = revisoes.pop(raiz, None)
        grupo = candidatos[0] if len(candidatos) == 1 else None
        if len(candidatos) > 1:
            if revisao is None:
                revisao = RevisaoRaizCnpj(raiz=raiz, grupos_candidatos=candidatos)
                db.session.add(revisao)
            if revisao.grupos_candidatos != candidatos:
                revisao.grupo_escolhido_id = None
                revisao.revisado_por = None
            revisao.grupos_candidatos = candidatos
            grupo = revisao.grupo_escolhido_id
        elif revisao is not None:
            db.session.delete(revisao)

        for cliente in clientes:
            if cliente.origem_vinculo != 'abc_explicito':
                cliente.grupo_id = grupo
                cliente.origem_vinculo = 'raiz_cnpj' if grupo is not None else 'individual_sem_grupo'

    for revisao in revisoes.values():
        db.session.delete(revisao)
