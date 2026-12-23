"""Importação de Propostas — comportamento idêntico ao antigo app.py,
apenas movido para a camada de serviço. Mantido fora da interface comum de
ImportadorBase porque seu fluxo (planilha inteira substitui o conjunto de
propostas ativas, com remoção do que não veio mais) é particular e já
existia em produção antes da Fase 1 — não deve mudar de comportamento."""
import io
from datetime import datetime

import pandas as pd

from app.config import DIAS_RETORNO_APOS_OK
from app.extensions import db
from app.models import Cliente, Proposta, PropostaSaida
from app.services.grupos import reajustar_vinculos_grupo
from app.utils.formatters import limpar_cnpj
from app.services.importacao.parsing import parse_valor_brl
from app.services.retrato_propostas import centavos, tirar_retrato


def _parse_data_proposta(data_str):
    if not data_str or (isinstance(data_str, float) and pd.isna(data_str)):
        return None
    try:
        return datetime.strptime(str(data_str).strip(), '%d/%m/%Y %H:%M')
    except (ValueError, TypeError):
        return None


def _campo(row, nome):
    valor = row.get(nome, '')
    if valor is None or (isinstance(valor, float) and pd.isna(valor)):
        return ''
    return str(valor).strip()


# Trava contra arquivo errado ou cortado: se a importação apagaria mais da metade
# das propostas atuais, pede confirmação antes. Abaixo de MINIMO_PARA_TRAVA
# propostas a trava não vale (a lista pequena oscila muito de verdade).
MINIMO_PARA_TRAVA = 10


class RemocaoGrandeDemais(Exception):
    def __init__(self, removidas, total):
        super().__init__(f'A importação apagaria {removidas} de {total} propostas')
        self.removidas = removidas
        self.total = total


def importar_propostas(arquivo, usuario=None, confirmar_remocao=False):
    """Processa a planilha de propostas. Retorna dict com as contagens do
    resultado (clientes_novos, propostas_novas, propostas_atualizadas,
    propostas_removidas), igual à mensagem de flash original."""
    # Lê o conteúdo para um BytesIO puro antes de passar pro pandas: alguns
    # objetos file-like (ex: werkzeug.FileStorage, o que o Flask entrega em
    # request.files) fazem o sniffer de delimitador do pandas (sep=None,
    # engine='python') quebrar com "cannot use a string pattern on a
    # bytes-like object" — bug de interação entre o tipo do stream e o
    # csv.Sniffer, não do conteúdo em si.
    conteudo = io.BytesIO(arquivo.read())
    if arquivo.filename.endswith('.csv'):
        df = pd.read_csv(conteudo, encoding='utf-8-sig', sep=None, engine='python', dtype=str)
    else:
        df = pd.read_excel(conteudo, dtype=str)
    df.columns = [str(c).strip() for c in df.columns]

    propostas_novas = 0
    propostas_atualizadas = 0
    clientes_novos = 0
    numeros_no_import = set()

    for _, row in df.iterrows():
        cnpj_raw = _campo(row, 'Cnpj/Cpf')
        cnpj_limpo = limpar_cnpj(cnpj_raw)
        if not cnpj_limpo:
            continue

        numero_proposta = _campo(row, 'Nº Proposta')
        if not numero_proposta:
            continue
        numeros_no_import.add(numero_proposta)

        razao = _campo(row, 'Razão Social')
        valor = parse_valor_brl(row.get('Total'))
        data_criacao = _parse_data_proposta(row.get('Data Criação'))
        vendedor = _campo(row, 'Vendedor')
        contato = _campo(row, 'Contato')
        celular = _campo(row, 'Celular')
        telefone = _campo(row, 'Telefone')
        email_solicit = _campo(row, 'Email Solicit.')
        email_aprov = _campo(row, 'Email Aprov.')
        email_nf = _campo(row, 'Email NF')

        cliente = Cliente.query.filter_by(cnpj=cnpj_limpo).first()
        if not cliente:
            cliente = Cliente(razao_social=razao, cnpj=cnpj_limpo, emails_cobranca=email_aprov,
                               telefone=celular or telefone, vendedor=vendedor,
                               data_cadastro=datetime.utcnow())
            db.session.add(cliente)
            db.session.flush()
            clientes_novos += 1

        proposta = Proposta.query.filter_by(numero_proposta=numero_proposta).first()
        if proposta:
            proposta.valor = valor
            proposta.data_criacao_proposta = data_criacao
            proposta.contato = contato
            proposta.celular = celular
            proposta.telefone = telefone
            proposta.email_solicit = email_solicit
            proposta.email_aprov = email_aprov
            proposta.email_nf = email_nf
            proposta.vendedor = vendedor
            # A planilha importada traz apenas propostas ainda pendentes na
            # Raizen. Se aqui ela já estava marcada Ok há mais de
            # DIAS_RETORNO_APOS_OK dias e
            # continua aparecendo como pendente na origem, o Ok era engano
            # (ou a proposta voltou a ficar parada) — volta para Pendente.
            if proposta.status_cobranca == 'Ok' and proposta.dias_parado > DIAS_RETORNO_APOS_OK:
                proposta.status_cobranca = 'Pendente'
                proposta.data_ultima_mudanca_status = datetime.utcnow()
            propostas_atualizadas += 1
        else:
            db.session.add(Proposta(numero_proposta=numero_proposta, valor=valor,
                                     data_criacao_proposta=data_criacao, status_cobranca='Pendente',
                                     contato=contato, celular=celular, telefone=telefone,
                                     email_solicit=email_solicit, email_aprov=email_aprov,
                                     email_nf=email_nf, vendedor=vendedor, cliente_id=cliente.id))
            propostas_novas += 1

        cliente.data_atualizacao = datetime.utcnow()

    total_atual = Proposta.query.count() - propostas_novas  # as novas já entraram na sessão
    removidas = Proposta.query.filter(~Proposta.numero_proposta.in_(numeros_no_import)).all()
    if (not confirmar_remocao and total_atual >= MINIMO_PARA_TRAVA
            and len(removidas) * 2 > total_atual):
        db.session.rollback()
        raise RemocaoGrandeDemais(len(removidas), total_atual)
    agora = datetime.utcnow()
    for proposta in removidas:
        db.session.add(PropostaSaida(numero_proposta=proposta.numero_proposta, cliente_id=proposta.cliente_id,
                                     valor_centavos=centavos(proposta.valor),
                                     data_criacao_proposta=proposta.data_criacao_proposta,
                                     status_cobranca=proposta.status_cobranca, saiu_em=agora,
                                     registrado_por=usuario))
        db.session.delete(proposta)
    # Voltou para a lista de pendentes: a saída registrada antes não era saída de verdade.
    if numeros_no_import:
        PropostaSaida.query.filter(PropostaSaida.numero_proposta.in_(numeros_no_import)).delete(
            synchronize_session=False)
    propostas_removidas = len(removidas)

    if clientes_novos:
        reajustar_vinculos_grupo()
    db.session.flush()
    tirar_retrato(usuario)  # o relatório só traz pendentes: a foto semanal é o único histórico
    db.session.commit()

    return {
        'clientes_novos': clientes_novos,
        'propostas_novas': propostas_novas,
        'propostas_atualizadas': propostas_atualizadas,
        'propostas_removidas': propostas_removidas,
    }
