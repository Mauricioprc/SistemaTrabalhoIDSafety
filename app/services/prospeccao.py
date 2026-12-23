"""Prospecção: cadastro manual de alvos, regras de etapa e a detecção automática de "virou cliente"."""
import re
from datetime import date, datetime

from app.extensions import db
from app.models import Cliente, GrupoEconomico, PedidoVenda
from app.models.prospeccao import (DIAS_PARADO, ETAPAS, LIMITE_ANDAMENTO, ORIGENS, ROTULOS_ETAPA, SEGMENTOS,
                                   AlvoProspeccao, AlvoRegistro)

ETAPAS_COM_CNPJ = ('proposta', 'cliente')   # a partir daqui o CNPJ é obrigatório


def so_digitos(texto):
    return re.sub(r'\D', '', texto or '')


def _texto(valor, rotulo, maximo, obrigatorio=False):
    valor = (valor or '').strip()
    if obrigatorio and not valor:
        raise ValueError(f'{rotulo} é obrigatório.')
    if len(valor) > maximo:
        raise ValueError(f'{rotulo} passa de {maximo} caracteres.')
    return valor or None


def _data(valor, rotulo):
    valor = (valor or '').strip()
    if not valor:
        return None
    try:
        return date.fromisoformat(valor)
    except ValueError:
        raise ValueError(f'{rotulo} inválido.') from None


def _inteiro(valor, rotulo):
    valor = so_digitos(valor)
    return int(valor) if valor else None


def _reais(valor):
    """'R$ 45.000,50' -> centavos."""
    valor = (valor or '').replace('R$', '').replace('.', '').replace(' ', '').replace(',', '.').strip()
    if not valor:
        return None
    try:
        numero = float(valor)
    except ValueError:
        raise ValueError('Potencial inválido (use só números).') from None
    if numero < 0:
        raise ValueError('Potencial não pode ser negativo.')
    return int(round(numero * 100))


def em_andamento():
    return AlvoProspeccao.query.filter(AlvoProspeccao.descartado_em.is_(None), AlvoProspeccao.etapa != 'cliente')


def ja_compra(cnpj, hoje):
    """CNPJ com pedido no ano passado ou neste: não é alvo, é cliente. Ex-cliente antigo pode."""
    cliente = Cliente.query.filter_by(cnpj=cnpj).first()
    if cliente is None:
        return False
    return db.session.query(PedidoVenda.id).filter(
        PedidoVenda.cliente_id == cliente.id, PedidoVenda.lote_ausencia_id.is_(None),
        PedidoVenda.data_aprovacao >= date(hoje.year - 1, 1, 1)).first() is not None


def _dados(form, alvo=None, hoje=None):
    hoje = hoje or date.today()
    cnpj = so_digitos(form.get('cnpj'))
    if cnpj and len(cnpj) != 14:
        raise ValueError('CNPJ deve ter 14 dígitos.')
    segmento = form.get('segmento') or None
    if segmento and segmento not in SEGMENTOS:
        raise ValueError('Segmento inválido.')
    origem = form.get('origem', 'lista')
    if origem not in ORIGENS:
        raise ValueError('Origem inválida.')
    grupo_id = _inteiro(form.get('grupo_id'), 'Grupo')
    if grupo_id and db.session.get(GrupoEconomico, grupo_id) is None:
        raise ValueError('Grupo desconhecido.')
    if origem == 'grupo' and not grupo_id:
        raise ValueError('Diga de qual grupo é a unidade nova.')
    if cnpj and (alvo is None or alvo.cnpj != cnpj):
        repetido = AlvoProspeccao.query.filter(AlvoProspeccao.cnpj == cnpj, AlvoProspeccao.descartado_em.is_(None))
        if alvo is not None:
            repetido = repetido.filter(AlvoProspeccao.id != alvo.id)
        if repetido.first():
            raise ValueError('Já existe um alvo com esse CNPJ.')
        if ja_compra(cnpj, hoje):
            raise ValueError('Esse CNPJ já compra (tem pedido desde o ano passado): é cliente, não alvo.')
    return {'empresa': _texto(form.get('empresa'), 'A empresa', 150, True), 'cnpj': cnpj or None,
            'segmento': segmento, 'cidade': _texto(form.get('cidade'), 'A cidade', 80), 'origem': origem,
            'grupo_id': grupo_id if origem == 'grupo' else None,
            'funcionarios': _inteiro(form.get('funcionarios'), 'Funcionários'),
            'potencial_centavos': _reais(form.get('potencial')),
            'responsavel': _texto(form.get('responsavel'), 'O responsável', 100),
            'contato': _texto(form.get('contato'), 'O contato', 200)}


def _passo(form):
    return _texto(form.get('proximo_passo'), 'O próximo passo', 200), _data(form.get('proximo_prazo'), 'Prazo')


def _validar_etapa(etapa, cnpj, passo, prazo):
    if etapa not in ETAPAS or etapa == 'cliente':
        raise ValueError('Etapa inválida. "Cliente" é marcado sozinho quando o CNPJ aparece num pedido.')
    if etapa != 'alvo' and not (passo and prazo):
        raise ValueError(f'Em "{ROTULOS_ETAPA[etapa]}" o próximo passo e o prazo são obrigatórios.')
    if etapa in ETAPAS_COM_CNPJ and not cnpj:
        raise ValueError(f'Em "{ROTULOS_ETAPA[etapa]}" o CNPJ é obrigatório: sem ele o sistema não percebe quando vira cliente.')


def registrar(alvo, usuario, texto):
    alvo.historico.append(AlvoRegistro(usuario=usuario, texto=texto[:500]))


def criar(form, usuario, hoje=None):
    hoje = hoje or date.today()
    if em_andamento().count() >= LIMITE_ANDAMENTO:
        raise ValueError(f'Já são {LIMITE_ANDAMENTO} alvos em andamento. Descarte um antes de incluir outro.')
    dados = _dados(form, hoje=hoje)
    etapa = form.get('etapa', 'alvo')
    passo, prazo = _passo(form)
    _validar_etapa(etapa, dados['cnpj'], passo, prazo)
    alvo = AlvoProspeccao(etapa=etapa, etapa_desde=hoje, proximo_passo=passo, proximo_prazo=prazo,
                          criado_por=usuario, **dados)
    db.session.add(alvo)
    registrar(alvo, usuario, f'Cadastrado em "{ROTULOS_ETAPA[etapa]}" (origem: {ORIGENS[dados["origem"]].lower()}).')
    db.session.flush()
    return alvo


def _buscar(alvo_id):
    alvo = db.session.get(AlvoProspeccao, alvo_id)
    if alvo is None:
        raise LookupError('Alvo não encontrado.')
    return alvo


def editar(alvo_id, form, usuario, hoje=None):
    alvo = _buscar(alvo_id)
    dados = _dados(form, alvo, hoje)
    if alvo.etapa in ETAPAS_COM_CNPJ and not dados['cnpj']:
        raise ValueError('Nesta etapa o CNPJ é obrigatório.')
    for campo, valor in dados.items():
        setattr(alvo, campo, valor)
    alvo.atualizado_por, alvo.atualizado_em = usuario, datetime.utcnow()
    return alvo


def mudar_etapa(alvo_id, form, usuario, hoje=None):
    hoje = hoje or date.today()
    alvo = _buscar(alvo_id)
    if alvo.descartado_em or alvo.etapa == 'cliente':
        raise ValueError('Alvo descartado ou que já virou cliente não muda de etapa.')
    etapa = form.get('etapa', '')
    passo, prazo = _passo(form)
    _validar_etapa(etapa, alvo.cnpj, passo, prazo)
    if etapa != alvo.etapa:
        registrar(alvo, usuario, f'Etapa: {ROTULOS_ETAPA[alvo.etapa]} → {ROTULOS_ETAPA[etapa]}.')
        alvo.etapa, alvo.etapa_desde = etapa, hoje
    alvo.proximo_passo, alvo.proximo_prazo = passo, prazo
    alvo.atualizado_por, alvo.atualizado_em = usuario, datetime.utcnow()
    return alvo


def registrar_contato(alvo_id, form, usuario):
    alvo = _buscar(alvo_id)
    texto = _texto(form.get('texto'), 'O registro', 500, True)
    registrar(alvo, usuario, texto)
    alvo.atualizado_por, alvo.atualizado_em = usuario, datetime.utcnow()
    return alvo


def descartar(alvo_id, form, usuario, hoje=None):
    alvo = _buscar(alvo_id)
    if alvo.etapa == 'cliente':
        raise ValueError('Já virou cliente.')
    motivo = _texto(form.get('motivo'), 'O motivo', 200, True)
    alvo.descartado_em, alvo.motivo_descarte = hoje or date.today(), motivo
    registrar(alvo, usuario, f'Descartado: {motivo}')
    return alvo


def reabrir(alvo_id, usuario, hoje=None):
    hoje = hoje or date.today()
    alvo = _buscar(alvo_id)
    if alvo.descartado_em is None:
        return alvo
    if em_andamento().count() >= LIMITE_ANDAMENTO:
        raise ValueError(f'Já são {LIMITE_ANDAMENTO} alvos em andamento. Descarte um antes de reabrir outro.')
    alvo.descartado_em, alvo.motivo_descarte = None, None
    alvo.etapa, alvo.etapa_desde, alvo.proximo_passo, alvo.proximo_prazo = 'alvo', hoje, None, None
    registrar(alvo, usuario, 'Reaberto como alvo.')
    return alvo


def excluir(alvo_id):
    db.session.delete(_buscar(alvo_id))


def detectar_clientes():
    """Alvo com CNPJ que aparece num pedido aprovado a partir do dia do cadastro vira 'cliente'.
    Devolve quantos mudaram. Não faz commit."""
    mudaram = 0
    for alvo in em_andamento().filter(AlvoProspeccao.cnpj.isnot(None)):
        cliente = Cliente.query.filter_by(cnpj=alvo.cnpj).first()
        if cliente is None:
            continue
        primeiro = (db.session.query(db.func.min(PedidoVenda.data_aprovacao))
                    .filter(PedidoVenda.cliente_id == cliente.id, PedidoVenda.lote_ausencia_id.is_(None),
                            PedidoVenda.data_aprovacao >= alvo.criado_em.date()).scalar())
        if primeiro is None:
            continue
        alvo.etapa, alvo.etapa_desde, alvo.cliente_id, alvo.primeiro_pedido = 'cliente', primeiro, cliente.id, primeiro
        alvo.proximo_passo, alvo.proximo_prazo = None, None
        registrar(alvo, 'sistema', f'Primeiro pedido em {primeiro:%d/%m/%Y}: virou cliente.')
        mudaram += 1
    return mudaram


def situacao(alvo, hoje):
    """'vencido' (próximo passo vencido), 'parado' (sem passo fora de Alvo, ou +30 dias na etapa) ou ''."""
    if alvo.descartado_em or alvo.etapa == 'cliente':
        return ''
    if alvo.proximo_prazo and alvo.proximo_prazo < hoje:
        return 'vencido'
    if (alvo.etapa != 'alvo' and not alvo.proximo_passo) or (hoje - alvo.etapa_desde).days > DIAS_PARADO:
        return 'parado'
    return ''


def faturado_no_ano(alvos, ano):
    ids = [a.cliente_id for a in alvos if a.cliente_id]
    if not ids:
        return {}
    linhas = (db.session.query(PedidoVenda.cliente_id, db.func.sum(PedidoVenda.total_com_ipi_centavos))
              .filter(PedidoVenda.cliente_id.in_(ids), PedidoVenda.lote_ausencia_id.is_(None),
                      db.extract('year', PedidoVenda.data_aprovacao) == ano)
              .group_by(PedidoVenda.cliente_id))
    return {cid: int(total or 0) for cid, total in linhas}
