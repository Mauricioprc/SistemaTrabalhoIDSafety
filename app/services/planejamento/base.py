"""Tipos puros, carregador de pedidos e a definição de "entidade" (grupo ou CNPJ)."""
import calendar
from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta

from sqlalchemy.orm import selectinload

from app.extensions import db
from app.models import (Cliente, IndicadorRetencao, LoteImportacao, PedidoVenda, PedidoVendaItem, Proposta,
                        RetratoPropostas)
from app.utils.texto import normalizar

NIVEIS = ('grupo', 'cnpj')


@dataclass(frozen=True)
class ItemVenda:
    modelo: str          # linha do produto + texto do Item normalizado
    quantidade: int      # pares
    centavos: int        # total da linha, com imposto (IPI até 2026)


@dataclass(frozen=True)
class Pedido:
    id: int
    data: date
    cliente_id: int | None
    grupo_id: int | None
    total_centavos: int          # total OFICIAL (cabeçalho), com imposto (IPI até 2026)
    diferenca_centavos: int = 0  # cabeçalho - soma dos itens (arredondamento do importador)
    itens: tuple = field(default_factory=tuple)
    canal: str | None = None             # B2B, B2O, B2D, B2C (categoria do cadastro de empresas)
    data_conversao: date | None = None   # Dt. Conversão do cliente (retenção)
    imposto_centavos: int = 0            # imposto dentro do total: IPI até 2026, CBS/IBS a partir de 2027

    @property
    def pares(self):
        return sum(item.quantidade for item in self.itens)

    @property
    def sem_imposto_centavos(self):
        """Preço do produto, sem imposto: compara anos com impostos diferentes (IPI até 2026, CBS/IBS
        depois) sem misturar mudança de imposto com venda."""
        return self.total_centavos - self.imposto_centavos


def imposto_do_pedido(total_centavos, soma_itens_sem_imposto):
    """Imposto dentro do total do cabeçalho = total oficial - soma dos itens, que vêm sem imposto no
    relatório da ID. Sem itens (soma None ou 0) não há como separar: imposto 0."""
    return total_centavos - soma_itens_sem_imposto if soma_itens_sem_imposto else 0


def sem_imposto(pedidos):
    """Os mesmos pedidos com o total trocado pelo valor sem imposto (base das metas)."""
    return [replace(p, total_centavos=p.sem_imposto_centavos, imposto_centavos=0) for p in pedidos]


@dataclass(frozen=True)
class PropostaPendente:
    numero: str
    cliente_id: int
    grupo_id: int | None
    centavos: int
    criada_em: datetime | None
    status_cobranca: str | None = None


@dataclass(frozen=True)
class Unidade:
    cliente_id: int
    nome: str
    cnpj: str | None
    grupo_id: int


@dataclass(frozen=True)
class Retencao:
    gauge: float | None           # termômetro numérico (0 a 100+)
    termometro: str | None        # verde / amarelo / vermelho / preto


def chave_modelo(linha_produto, texto_item):
    return f'{(linha_produto or "").upper()}|{normalizar(texto_item)}'


def chave_entidade(pedido, nivel='grupo'):
    """Quem comprou, no nível pedido. 'grupo': o grupo econômico ativo do cliente (ou o próprio
    cliente quando não tem grupo). 'cnpj': o cliente. Pedido sem cliente vira ('S', None)."""
    if nivel not in NIVEIS:
        raise ValueError(f'Nível desconhecido: {nivel}')
    if pedido.cliente_id is None:
        return ('S', None)
    if nivel == 'grupo' and pedido.grupo_id is not None:
        return ('G', pedido.grupo_id)
    return ('C', pedido.cliente_id)


def corte_no_ano(corte, ano):
    """O mesmo dia/mês do corte em outro ano (29/02 cai em 28/02 se o ano não for bissexto)."""
    return date(ano, corte.month, min(corte.day, calendar.monthrange(ano, corte.month)[1]))


def ultimo_dia(ano, mes):
    return date(ano, mes, calendar.monthrange(ano, mes)[1])


def no_intervalo(pedidos, inicio, fim):
    return [p for p in pedidos if inicio <= p.data <= fim]


def corte_padrao(pedidos):
    """Último dia COMPLETO: o último dia com pedido menos um (o dia mais recente de um export vem
    parcial). None se não há pedidos."""
    ultimo = max((p.data for p in pedidos), default=None)
    return None if ultimo is None else ultimo - timedelta(days=1)


def janela_12_meses(corte, anterior=False):
    """(início, fim) dos 12 meses que terminam no corte; `anterior=True` dá os 12 meses antes."""
    fim = corte_no_ano(corte, corte.year - (1 if anterior else 0))
    return corte_no_ano(corte, fim.year - 1) + timedelta(days=1), fim


def janela_ano(corte, anterior=False):
    """(início, fim) do ano do corte, de 1º de janeiro até o dia do corte; `anterior=True` dá o mesmo
    período do ano anterior (ex.: corte 03/12/2026 -> 01/01/2026 a 03/12/2026 e 01/01/2025 a 03/12/2025).
    Comparar o ano parcial com o ano anterior inteiro faria todo mundo parecer que caiu."""
    ano = corte.year - (1 if anterior else 0)
    return date(ano, 1, 1), corte_no_ano(corte, ano)


def agregar_entidades(pedidos, inicio, fim, nivel='grupo', incluir_sem_cliente=False):
    """{entidade: {'centavos','pares','pedidos'}} dos pedidos do intervalo. Pedido sem cliente
    só entra com incluir_sem_cliente (como a entidade ('S', None))."""
    por_entidade = defaultdict(lambda: {'centavos': 0, 'pares': 0, 'pedidos': 0})
    for pedido in no_intervalo(pedidos, inicio, fim):
        chave = chave_entidade(pedido, nivel)
        if chave == ('S', None) and not incluir_sem_cliente:
            continue
        acumulado = por_entidade[chave]
        acumulado['centavos'] += pedido.total_centavos
        acumulado['pares'] += pedido.pares
        acumulado['pedidos'] += 1
    return dict(por_entidade)


def total_sem_cliente(pedidos, inicio, fim):
    return sum(p.total_centavos for p in no_intervalo(pedidos, inicio, fim) if p.cliente_id is None)


def ordenar_por_valor(valores, chave_valor='centavos'):
    """[(entidade, dados)] do maior para o menor valor; desempate estável por repr da entidade."""
    return sorted(valores.items(), key=lambda kv: (-kv[1][chave_valor], repr(kv[0])))


def carregar_pedidos(incluir_ausentes=False):
    """Lê os pedidos do banco como `Pedido` puros. Por padrão, pedidos marcados como ausentes
    (sumiram de uma exportação posterior que cobria a data deles) ficam FORA e voltam em
    `info['ausentes']`, para a tela mostrar o efeito. `info` traz também a cobertura declarada
    pelos lotes publicados (menor início e maior fim), usada para avisar de janela incompleta.
    Devolve (pedidos, info)."""
    consulta = (db.session.query(PedidoVenda, Cliente.grupo_id, Cliente.canal, IndicadorRetencao.data_conversao)
                .outerjoin(Cliente, PedidoVenda.cliente_id == Cliente.id)
                .outerjoin(IndicadorRetencao, IndicadorRetencao.cliente_id == Cliente.id)
                .options(selectinload(PedidoVenda.itens)))
    pedidos, ausentes = [], {'pedidos': 0, 'centavos': 0}
    for pedido, grupo_id, canal, conversao in consulta:
        if pedido.lote_ausencia_id is not None and not incluir_ausentes:
            ausentes['pedidos'] += 1
            ausentes['centavos'] += pedido.total_com_ipi_centavos
            continue
        pedidos.append(Pedido(
            id=pedido.id, data=pedido.data_aprovacao, cliente_id=pedido.cliente_id,
            grupo_id=grupo_id,
            total_centavos=pedido.total_com_ipi_centavos,
            diferenca_centavos=pedido.diferenca_cabecalho_itens_centavos,
            itens=tuple(ItemVenda(chave_modelo(i.linha_produto, i.item), i.quantidade, i.total_com_ipi_centavos)
                        for i in pedido.itens),
            canal=canal, data_conversao=conversao,
            imposto_centavos=imposto_do_pedido(pedido.total_com_ipi_centavos,
                                               sum(i.total_sem_ipi_centavos for i in pedido.itens))))
    lotes = LoteImportacao.query.filter_by(status='publicado').all()
    return pedidos, {
        'ausentes': ausentes,
        'cobertura_inicio': min((lote.cobertura_inicio for lote in lotes), default=None),
        'cobertura_fim': max((lote.cobertura_fim for lote in lotes), default=None),
    }


def carregar_pedidos_leves():
    """Pedidos sem itens e canal (só o que as metas usam): leitura rápida, sempre atual.
    Pedidos marcados como ausentes ficam fora, como em `carregar_pedidos`. Traz o imposto de cada
    pedido (total - soma dos itens sem imposto)."""
    itens = (db.session.query(PedidoVendaItem.pedido_venda_id.label('pid'),
                              db.func.sum(PedidoVendaItem.total_sem_ipi_centavos).label('sem'))
             .group_by(PedidoVendaItem.pedido_venda_id).subquery())
    consulta = (db.session.query(PedidoVenda.id, PedidoVenda.data_aprovacao, PedidoVenda.cliente_id,
                                 PedidoVenda.total_com_ipi_centavos, Cliente.grupo_id, IndicadorRetencao.data_conversao,
                                 itens.c.sem)
                .outerjoin(Cliente, PedidoVenda.cliente_id == Cliente.id)
                .outerjoin(IndicadorRetencao, IndicadorRetencao.cliente_id == Cliente.id)
                .outerjoin(itens, itens.c.pid == PedidoVenda.id)
                .filter(PedidoVenda.lote_ausencia_id.is_(None)))
    return [Pedido(id=pid, data=data, cliente_id=cliente_id,
                   grupo_id=grupo_id,
                   total_centavos=total, data_conversao=conversao,
                   imposto_centavos=imposto_do_pedido(total, int(sem) if sem is not None else None))
            for pid, data, cliente_id, total, grupo_id, conversao, sem in consulta]


def carregar_retencao():
    """{cliente_id: Retencao} do último import de retenção (foto de hoje, não histórico)."""
    return {i.cliente_id: Retencao(float(i.gauge_percentual) if i.gauge_percentual is not None else None,
                                   i.termometro)
            for i in IndicadorRetencao.query.all()}


def aviso_janela_incompleta(inicio_janela, cobertura_inicio):
    """Texto de aviso se a janela começa antes de qualquer pedido/cobertura importados; senão None.
    Sem isso, todo cliente pareceria "novo" e a carteira, em alta."""
    if cobertura_inicio is not None and inicio_janela < cobertura_inicio:
        return (f'A janela anterior começa em {inicio_janela:%d/%m/%Y}, mas os pedidos importados só '
                f'cobrem a partir de {cobertura_inicio:%d/%m/%Y}: novos, perdidos, altas e quedas '
                'ficam distorcidos até haver histórico completo.')
    return None


def _propostas_de(linhas):
    """linhas: (numero, cliente_id, grupo_id, centavos, criada_em, status)."""
    return [PropostaPendente(numero, cliente_id, grupo_id, centavos, criada_em, status)
            for numero, cliente_id, grupo_id, centavos, criada_em, status in linhas]


def carregar_propostas():
    """Propostas pendentes de hoje (o relatório do ERP só traz pendentes; a importação apaga o resto)."""
    from app.services.retrato_propostas import centavos
    consulta = (db.session.query(Proposta, Cliente.grupo_id)
                .join(Cliente, Proposta.cliente_id == Cliente.id).order_by(Proposta.numero_proposta))
    return _propostas_de([(p.numero_proposta, p.cliente_id, grupo_id, centavos(p.valor), p.data_criacao_proposta,
                           p.status_cobranca) for p, grupo_id in consulta])


def listar_retratos():
    """[(id, semana, tirado_em, qtd, valor_centavos)] do mais antigo para o mais novo."""
    return [(r.id, r.semana, r.tirado_em, r.qtd, r.valor_centavos)
            for r in RetratoPropostas.query.order_by(RetratoPropostas.semana).all()]


def carregar_retrato(retrato_id):
    """Propostas de um retrato semanal, já com o grupo ATUAL do cliente."""
    retrato = db.session.get(RetratoPropostas, retrato_id)
    grupos = dict(db.session.query(Cliente.id, Cliente.grupo_id)
                  .filter(Cliente.id.in_({i.cliente_id for i in retrato.itens})).all()) if retrato.itens else {}
    return _propostas_de([(i.numero_proposta, i.cliente_id, grupos.get(i.cliente_id), i.valor_centavos,
                           i.data_criacao_proposta, i.status_cobranca) for i in retrato.itens])


def carregar_unidades():
    """Todos os cadastros (CNPJs) que pertencem a um grupo, com ou sem compra."""
    return [Unidade(c.id, c.razao_social, c.cnpj, c.grupo_id)
            for c in Cliente.query.filter(Cliente.grupo_id.isnot(None)).order_by(Cliente.razao_social)]
