"""Tipos puros, carregador de pedidos e a definição de "entidade" (grupo ou CNPJ)."""
import calendar
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy.orm import selectinload

from app.extensions import db
from app.models import Cliente, PedidoVenda
from app.services.grupos import mapa_grupo_final
from app.services.segmentos import normalizar

NIVEIS = ('grupo', 'cnpj')


@dataclass(frozen=True)
class ItemVenda:
    modelo: str          # linha do produto + texto do Item normalizado
    quantidade: int      # pares
    centavos: int        # total da linha, com IPI


@dataclass(frozen=True)
class Pedido:
    id: int
    data: date
    cliente_id: int | None
    grupo_id: int | None
    total_centavos: int          # total OFICIAL (cabeçalho), com IPI
    diferenca_centavos: int = 0  # cabeçalho - soma dos itens (arredondamento do importador)
    itens: tuple = field(default_factory=tuple)

    @property
    def pares(self):
        return sum(item.quantidade for item in self.itens)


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


def carregar_pedidos(incluir_ausentes=False):
    """Lê os pedidos do banco como `Pedido` puros. Por padrão, pedidos marcados como ausentes
    (sumiram de uma exportação posterior que cobria a data deles) ficam FORA e voltam em
    `excluidos`, para a tela mostrar o efeito. Devolve (pedidos, excluidos)."""
    final = mapa_grupo_final()
    consulta = (db.session.query(PedidoVenda, Cliente.grupo_id)
                .outerjoin(Cliente, PedidoVenda.cliente_id == Cliente.id)
                .options(selectinload(PedidoVenda.itens)))
    pedidos, ausentes = [], {'pedidos': 0, 'centavos': 0}
    for pedido, grupo_id in consulta:
        if pedido.lote_ausencia_id is not None and not incluir_ausentes:
            ausentes['pedidos'] += 1
            ausentes['centavos'] += pedido.total_com_ipi_centavos
            continue
        pedidos.append(Pedido(
            id=pedido.id, data=pedido.data_aprovacao, cliente_id=pedido.cliente_id,
            grupo_id=final.get(grupo_id, grupo_id) if grupo_id is not None else None,
            total_centavos=pedido.total_com_ipi_centavos,
            diferenca_centavos=pedido.diferenca_cabecalho_itens_centavos,
            itens=tuple(ItemVenda(chave_modelo(i.linha_produto, i.item), i.quantidade, i.total_com_ipi_centavos)
                        for i in pedido.itens)))
    return pedidos, {'ausentes': ausentes}
