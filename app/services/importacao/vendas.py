import csv
import io
import re
from collections import defaultdict
from datetime import date
from decimal import Decimal
from hashlib import sha256

from sqlalchemy import extract, func
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import Cliente, LoteImportacao, PedidoVenda, PedidoVendaItem
from app.services.grupos import reajustar_vinculos_grupo
from app.services.importacao.parsing import campo, cnpj_limpo, parse_centavos_brl, parse_data_br

COLUNAS = {
    'Nº Pedido', 'Tipo', 'CNPJ/CPF', 'Empresa', 'Vendedor', 'Linhas do pedido',
    'Item', 'Linha do item', 'Qtd', 'Valor', 'Data Aprovação',
}
FATOR_IPI = Decimal('1.0325')


def sugerir_cobertura(arquivo):
    try:
        leitor = csv.DictReader(io.StringIO(arquivo.read().decode('utf-8-sig')),
                                delimiter=';', strict=True)
        leitor.fieldnames = [nome.strip() for nome in leitor.fieldnames or []]
        datas = [data for linha in leitor if campo(linha, 'Tipo').upper() == 'PEDIDO'
                 if (data := parse_data_br(campo(linha, 'Data Aprovação')))]
    except (UnicodeDecodeError, csv.Error) as erro:
        raise ValueError('Não foi possível ler as datas do CSV') from erro
    if not datas:
        raise ValueError('O arquivo não contém datas válidas nos cabeçalhos PEDIDO')
    return min(datas), max(datas)


def cobertura_por_ano(arquivo):
    """O sistema da ID exporta os pedidos por ano: a cobertura é o ano (ou anos) inteiro das datas do
    arquivo, de 1º/jan a 31/dez. Assim importar 2024, 2025 e 2026 em arquivos separados não mexe nos
    outros anos, e reimportar um ano atualiza só aquele ano."""
    inicio, fim = sugerir_cobertura(arquivo)
    arquivo.seek(0)
    return date(inicio.year, 1, 1), date(fim.year, 12, 31)


def anos_carregados():
    """[{ano, pedidos, centavos, primeiro, ultimo, importado_em, arquivo}] do mais recente ao mais antigo,
    só com pedidos válidos (sem os marcados como ausentes)."""
    linhas = (db.session.query(extract('year', PedidoVenda.data_aprovacao), func.count(PedidoVenda.id),
                               func.coalesce(func.sum(PedidoVenda.total_com_ipi_centavos), 0),
                               func.min(PedidoVenda.data_aprovacao), func.max(PedidoVenda.data_aprovacao))
              .filter(PedidoVenda.lote_ausencia_id.is_(None))
              .group_by(extract('year', PedidoVenda.data_aprovacao)).all())
    lotes = LoteImportacao.query.filter_by(status='publicado').order_by(LoteImportacao.importado_em).all()
    resultado = []
    for ano, qtd, centavos, primeiro, ultimo in linhas:
        ano = int(ano)
        lote = next((l for l in reversed(lotes) if l.cobertura_inicio and l.cobertura_inicio.year <= ano
                     <= l.cobertura_fim.year), None)
        resultado.append({'ano': ano, 'pedidos': qtd, 'centavos': centavos, 'primeiro': primeiro, 'ultimo': ultimo,
                          'importado_em': lote.importado_em if lote else None,
                          'arquivo': lote.nome_arquivo if lote else None})
    return sorted(resultado, key=lambda l: -l['ano'])


def _ler_vendas(conteudo, inicio, fim):
    pedidos = {}
    itens = defaultdict(dict)
    erros = []

    def erro(linha, mensagem):
        erros.append({'linha': linha, 'mensagem': mensagem})

    try:
        leitor = csv.DictReader(io.StringIO(conteudo.decode('utf-8-sig'), newline=''),
                                delimiter=';', strict=True)
        campos = [nome.strip() for nome in leitor.fieldnames or []]
        if len(campos) != len(set(campos)) or not COLUNAS.issubset(campos):
            return pedidos, itens, [{'linha': 1, 'mensagem': 'Cabeçalho CSV inválido ou incompleto'}]
        leitor.fieldnames = campos

        while True:
            linha_csv = leitor.line_num + 1
            linha = next(leitor, None)
            if linha is None:
                break
            try:
                if None in linha or any(valor is None for valor in linha.values()):
                    raise ValueError('Número de campos incompatível com o cabeçalho CSV')
                numero = campo(linha, 'Nº Pedido')
                tipo = campo(linha, 'Tipo').upper()
                valor = parse_centavos_brl(campo(linha, 'Valor'))
                texto_data = campo(linha, 'Data Aprovação')
                data = parse_data_br(texto_data)
                if (tipo == 'PEDIDO' or texto_data) and not data:
                    raise ValueError('Data Aprovação inválida')
                if tipo == 'PEDIDO':
                    if not numero or '/' in numero or len(numero) > 50:
                        raise ValueError('Número de pedido inválido')
                    if numero in pedidos:
                        raise ValueError('Cabeçalho de pedido duplicado')
                    if not inicio <= data <= fim:
                        raise ValueError('Data Aprovação fora da cobertura informada')
                    empresa = campo(linha, 'Empresa')
                    if not empresa:
                        raise ValueError('Empresa obrigatória no cabeçalho do pedido')
                    pedidos[numero] = (linha_csv, {
                        'data_aprovacao': data,
                        'documento_origem': campo(linha, 'CNPJ/CPF') or None,
                        'empresa': empresa,
                        'vendedor': campo(linha, 'Vendedor'),
                        'linhas_pedido': campo(linha, 'Linhas do pedido'),
                        'total_com_ipi_centavos': valor,
                    }, cnpj_limpo(linha, 'CNPJ/CPF'))
                elif tipo == 'ITEM':
                    partes = numero.split('/')
                    if len(partes) != 2 or not partes[0] or not re.fullmatch(r'[0-9]+', partes[1]):
                        raise ValueError('Número de item deve seguir pedido/n')
                    pai = partes[0]
                    if numero in itens[pai]:
                        raise ValueError('Número de item duplicado')
                    qtd = campo(linha, 'Qtd')
                    if not re.fullmatch(r'[0-9]+', qtd) or not 0 < int(qtd) <= 9_223_372_036_854_775_807:
                        raise ValueError('Qtd deve ser um inteiro positivo dentro do limite')
                    linha_produto = campo(linha, 'Linha do item').upper()
                    if linha_produto not in ('IDSAFETY', 'ONE'):
                        raise ValueError('Linha do item deve ser IDSAFETY ou ONE')
                    itens[pai][numero] = (linha_csv, {
                        'item': campo(linha, 'Item'),
                        'linha_produto': linha_produto,
                        'quantidade': int(qtd),
                        'total_sem_ipi_centavos': valor,
                    })
                else:
                    raise ValueError('Tipo deve ser PEDIDO ou ITEM')
            except ValueError as exc:
                erro(linha_csv, str(exc))
    except UnicodeDecodeError:
        erro(1, 'Arquivo deve estar em UTF-8')
    except csv.Error as exc:
        erro(leitor.line_num or 1, f'CSV inválido: {exc}')

    for numero, linhas in itens.items():
        if numero not in pedidos:
            for linha_csv, _ in linhas.values():
                erro(linha_csv, f'Item órfão: pedido {numero} ausente')
    for numero, (linha_csv, _, _) in pedidos.items():
        if not itens[numero]:
            erro(linha_csv, f'Pedido {numero} sem itens')

    return pedidos, itens, sorted(erros, key=lambda entrada: entrada['linha'])


def _conciliar(numero, dados, itens):
    esperado = round(sum(item['total_sem_ipi_centavos'] for item in itens.values()) * FATOR_IPI)
    for item in itens.values():
        item['total_com_ipi_centavos'] = round(item['total_sem_ipi_centavos'] * FATOR_IPI)
    maior = max(sorted(itens), key=lambda chave: itens[chave]['total_sem_ipi_centavos'])
    sobra = esperado - sum(item['total_com_ipi_centavos'] for item in itens.values())
    itens[maior]['total_com_ipi_centavos'] += sobra
    oficial = dados['total_com_ipi_centavos']
    diferenca = oficial - esperado
    dados['diferenca_cabecalho_itens_centavos'] = diferenca
    return {'pedido': numero, 'oficial': oficial, 'calculado': esperado, 'diferenca': diferenca}


def importar_vendas(arquivo, inicio, fim, usuario):
    if not inicio or not fim or inicio > fim:
        raise ValueError('Informe as datas inicial e final válidas da cobertura')
    conteudo = arquivo.read()
    hash_arquivo = sha256(conteudo).hexdigest()
    lote = LoteImportacao.query.filter_by(hash_arquivo=hash_arquivo).first()
    if lote and lote.status == 'publicado':
        return lote, True

    pedidos, itens, erros = _ler_vendas(conteudo, inicio, fim)
    try:
        if lote is None:
            lote = LoteImportacao(hash_arquivo=hash_arquivo)
            db.session.add(lote)
        lote.nome_arquivo = arquivo.filename
        lote.cobertura_inicio = inicio
        lote.cobertura_fim = fim
        lote.importado_por = usuario
        lote.status = 'rejeitado' if erros else 'publicado'
        lote.erros = erros
        # Obtém a escrita antes das consultas que determinam o estado dos pedidos.
        db.session.flush()

        if not erros:
            existentes = PedidoVenda.query.filter(
                PedidoVenda.data_aprovacao.between(inicio, fim),
            ).all()
            lote.pedidos_ausentes = sorted(
                pedido.numero_externo for pedido in existentes if pedido.numero_externo not in pedidos
            )
            for pedido in existentes:
                if pedido.numero_externo not in pedidos:
                    pedido.lote_ausencia_id = lote.id
            por_numero = {pedido.numero_externo: pedido for pedido in existentes}
            clientes = {cliente.cnpj: cliente for cliente in Cliente.query.filter(Cliente.cnpj.isnot(None))}
            divergencias = []
            lote.qtd_arredondamentos = 0
            for numero, (_, dados, documento) in pedidos.items():
                pedido = por_numero.get(numero)
                if pedido is None:
                    pedido = PedidoVenda.query.filter_by(numero_externo=numero).first()
                if pedido is None:
                    pedido = PedidoVenda(numero_externo=numero)
                    db.session.add(pedido)

                cliente = clientes.get(documento)
                if documento and cliente is None:
                    cliente = Cliente(cnpj=documento, razao_social=dados['empresa'], origem='pedido_venda')
                    db.session.add(cliente)
                    clientes[documento] = cliente
                pedido.cliente = cliente

                itens_pedido = {chave: item for chave, (_, item) in itens[numero].items()}
                conciliacao = _conciliar(numero, dados, itens_pedido)
                if abs(conciliacao['diferenca']) > 1:
                    divergencias.append(conciliacao)
                elif conciliacao['diferenca']:
                    lote.qtd_arredondamentos += 1
                for campo_pedido, valor in dados.items():
                    setattr(pedido, campo_pedido, valor)
                pedido.lote_id = lote.id
                pedido.lote_ausencia_id = None
                itens_atuais = {item.numero_externo: item for item in pedido.itens}
                for chave, dados_item in itens_pedido.items():
                    item = itens_atuais.pop(chave, None)
                    if item is None:
                        item = PedidoVendaItem(numero_externo=chave)
                        pedido.itens.append(item)
                    for campo_item, valor in dados_item.items():
                        setattr(item, campo_item, valor)
                for item in itens_atuais.values():
                    pedido.itens.remove(item)
            lote.qtd_pedidos = len(pedidos)
            lote.qtd_itens = sum(len(itens[numero]) for numero in pedidos)
            lote.qtd_pares = sum(item['quantidade'] for linhas in itens.values() for _, item in linhas.values())
            lote.total_com_ipi_centavos = sum(dados['total_com_ipi_centavos'] for _, dados, _ in pedidos.values())
            lote.divergencias = divergencias
            reajustar_vinculos_grupo()
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        lote = LoteImportacao.query.filter_by(hash_arquivo=hash_arquivo, status='publicado').first()
        if lote:
            return lote, True
        raise
    except Exception:
        db.session.rollback()
        raise
    return lote, False


def resumo_do_ano(ano):
    """Quantos pedidos (e quanto) um ano tem no sistema, contando também os marcados como ausentes."""
    inicio, fim = date(ano, 1, 1), date(ano, 12, 31)
    qtd, centavos = (db.session.query(func.count(PedidoVenda.id), func.coalesce(func.sum(PedidoVenda.total_com_ipi_centavos), 0))
                     .filter(PedidoVenda.data_aprovacao.between(inicio, fim)).one())
    lotes = LoteImportacao.query.filter(LoteImportacao.status == 'publicado',
                                        LoteImportacao.cobertura_inicio <= fim,
                                        LoteImportacao.cobertura_fim >= inicio).all()
    return {'ano': ano, 'pedidos': qtd, 'centavos': centavos, 'lotes': lotes}


def remover_ano(ano):
    """Apaga todos os pedidos aprovados do ano (com os itens) e marca como 'removido' os lotes que só
    cobriam aquele ano, para o mesmo arquivo poder ser importado de novo. Não mexe nos outros anos nem
    nos clientes. Devolve o resumo do que foi apagado; quem chama faz o commit."""
    resumo = resumo_do_ano(ano)
    inicio, fim = date(ano, 1, 1), date(ano, 12, 31)
    ids = [i for (i,) in db.session.query(PedidoVenda.id).filter(PedidoVenda.data_aprovacao.between(inicio, fim))]
    for pedido in PedidoVenda.query.filter(PedidoVenda.id.in_(ids)).all() if ids else []:
        db.session.delete(pedido)   # os itens vão junto (cascade)
    removidos = []
    for lote in resumo['lotes']:
        if inicio <= lote.cobertura_inicio and lote.cobertura_fim <= fim:
            lote.status = 'removido'
            removidos.append(lote.id)
    db.session.flush()
    return {'ano': ano, 'pedidos': resumo['pedidos'], 'centavos': resumo['centavos'], 'lotes_removidos': removidos}
