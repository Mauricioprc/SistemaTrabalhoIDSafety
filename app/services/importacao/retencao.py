from datetime import datetime
from decimal import Decimal
import re

from flask import current_app, has_app_context

from app.extensions import db
from app.models import Cliente, IndicadorRetencao
from app.services.grupos import reajustar_vinculos_grupo
from app.services.importacao.base import ImportadorBase
from app.services.importacao.parsing import campo, cnpj_limpo, parse_data_br


CICLO = (
    ('1º Pedido do Ciclo', 'primeiro_pedido_ciclo'),
    ('2º Pedido do Ciclo', 'segundo_pedido_ciclo'),
    ('3º Pedido do Ciclo', 'terceiro_pedido_ciclo'),
    ('4º Pedido do Ciclo', 'quarto_pedido_ciclo'),
)
FREQUENCIA_DIAS = {'mensal': 30, 'trimestral': 90, 'semestral': 180, 'anual': 365}


def _gauge(texto):
    texto = texto.removesuffix('%').strip()
    if re.fullmatch(r'[0-9]{1,6}(?:[,.][0-9]{1,2})?', texto):
        return Decimal(texto.replace(',', '.'))
    return None


def _frequencia(texto):
    dias = re.fullmatch(r'([0-9]+)(?:\s*dias)?', texto.casefold())
    return int(dias[1]) if dias else FREQUENCIA_DIAS.get(texto.casefold())


def _estrelas(texto):
    if re.fullmatch(r'★{1,5}☆{0,4}', texto):
        return texto.count('★')
    return int(texto) if re.fullmatch(r'[0-5]', texto) else None


class RetencaoImportador(ImportadorBase):
    """Indicador de retenção — 1 registro por cliente, sobrescrito a cada importação."""
    nome_fonte = 'Retenção'

    def ler(self, arquivo):
        linhas = super().ler(arquivo)
        self.sem_flag_queda = bool(linhas) and 'Irá Cair?' not in linhas[0]
        return linhas

    def processar(self, arquivo):
        resultado = super().processar(arquivo)
        if self.sem_flag_queda:
            aviso = 'Retenção: coluna Irá Cair? ausente. O indicador foi registrado como desconhecido.'
            resultado.extra['avisos'] = [aviso]
            if has_app_context():
                current_app.logger.warning(aviso)
        reajustar_vinculos_grupo()
        return resultado

    def validar(self, linha: dict) -> list:
        erros = []
        if not cnpj_limpo(linha, 'CNPJ/CPF'):
            erros.append('CNPJ/CPF vazio ou inválido')
        for nome, _ in (*CICLO, ('Dt.Conversão', ''), ('Previsão de Queda', '')):
            valor = campo(linha, nome)
            if valor and not parse_data_br(valor):
                erros.append(f'{nome}: data inválida')
        gauge = campo(linha, 'Gauge')
        if gauge and re.search(r'[0-9%]', gauge) and _gauge(gauge) is None:
            erros.append('Gauge: percentual inválido')
        return erros

    def aplicar(self, linha: dict) -> None:
        cnpj = cnpj_limpo(linha, 'CNPJ/CPF')
        razao = campo(linha, 'Razão Social')

        cliente = Cliente.query.filter_by(cnpj=cnpj).first()
        if not cliente:
            cliente = Cliente(razao_social=razao, cnpj=cnpj)
            db.session.add(cliente)
            db.session.flush()

        indicador = IndicadorRetencao.query.filter_by(cliente_id=cliente.id).first()
        if not indicador:
            indicador = IndicadorRetencao(cliente_id=cliente.id)
            db.session.add(indicador)

        dias_str = campo(linha, 'Dias Desde o Último Pedido')
        indicador.frequencia_compra = campo(linha, 'Frequência de Compra')
        indicador.frequencia_compra_dias = _frequencia(indicador.frequencia_compra)
        indicador.classificacao = campo(linha, 'Classificação')
        indicador.classificacao_estrelas = _estrelas(indicador.classificacao)
        indicador.data_conversao = parse_data_br(campo(linha, 'Dt.Conversão'))
        for nome, atributo in CICLO:
            setattr(indicador, atributo, parse_data_br(campo(linha, nome)))
        indicador.dias_desde_ultimo_pedido = int(dias_str) if dias_str.isdigit() else None
        indicador.gauge = campo(linha, 'Gauge')
        indicador.gauge_percentual = _gauge(indicador.gauge)
        indicador.ira_cair = (campo(linha, 'Irá Cair?').upper() == 'SIM'
                              if 'Irá Cair?' in linha else None)
        indicador.previsao_queda = parse_data_br(campo(linha, 'Previsão de Queda'))
        indicador.atualizado_em = datetime.utcnow()
