from app.extensions import db
from app.models import Cliente, GrupoEconomico
from app.services.grupos import reajustar_vinculos_grupo
from app.services.importacao.base import ImportadorBase, ResultadoImportacao
from app.services.importacao.parsing import campo, cnpj_limpo, parse_centavos_brl, parse_percentual


class CurvaABCGrupoImportador(ImportadorBase):
    nome_fonte = 'Curva ABC por grupo'

    def __init__(self, janela_inicio=None, janela_fim=None):
        self.janela_inicio = janela_inicio
        self.janela_fim = janela_fim

    def processar(self, arquivo):
        linhas = self.ler(arquivo)
        resultado = ResultadoImportacao(self.nome_fonte, total_linhas=len(linhas))
        obrigatorias = {'#', 'Nº Grupo', 'Grupo Econômico', 'Razão Social', 'CNPJ/CPF'}
        if not linhas or not obrigatorias.issubset(linhas[0]):
            resultado.erros.append((1, ['CSV de grupos vazio ou com cabeçalho incompleto']))
            return resultado
        grupo = None
        clientes = {c.cnpj: c for c in Cliente.query.filter(Cliente.cnpj.isnot(None))}
        grupos = {g.codigo: g for g in GrupoEconomico.query.all()}
        vistos = set()
        atribuicoes = {}

        for numero, linha in enumerate(linhas, 2):
            try:
                if campo(linha, '#'):
                    codigo = campo(linha, 'Nº Grupo')
                    nome = campo(linha, 'Grupo Econômico')
                    grupo = None
                    if codigo and nome:
                        total = campo(linha, 'Total Vendas')
                        centavos = parse_centavos_brl(total) if total else None
                        grupo = grupos.get(codigo)
                        if grupo is None:
                            grupo = GrupoEconomico(codigo=codigo)
                            grupos[codigo] = grupo
                            db.session.add(grupo)
                        grupo.nome = nome
                        grupo.classe = campo(linha, 'Classe') or None
                        vistos.add(codigo)
                        # Total, classe e percentuais valem exatamente como vêm do CSV.
                        grupo.total_vendas_centavos = centavos
                        grupo.percentual_individual = parse_percentual(campo(linha, '% Individual'))
                        grupo.percentual_acumulado = parse_percentual(campo(linha, '% Acumulado'))
                        grupo.janela_inicio = self.janela_inicio
                        grupo.janela_fim = self.janela_fim
                else:
                    documento = cnpj_limpo(linha, 'CNPJ/CPF')
                    if documento:
                        if len(documento) not in (11, 14):
                            raise ValueError('Documento deve ter 11 ou 14 dígitos')
                        atribuido = grupo if len(documento) == 14 else None
                        if documento in atribuicoes and atribuicoes[documento] is not atribuido:
                            raise ValueError('Documento repetido em blocos diferentes no mesmo CSV')
                        cliente = clientes.get(documento)
                        if cliente is None:
                            nome = campo(linha, 'Razão Social')
                            if not nome:
                                raise ValueError('Razão Social obrigatória para novo cliente')
                            cliente = Cliente(cnpj=documento, razao_social=nome)
                            clientes[documento] = cliente
                            db.session.add(cliente)
                        atribuicoes[documento] = atribuido
                resultado.sucesso += 1
            except ValueError as erro:
                resultado.erros.append((numero, [str(erro)]))

        if resultado.erros:
            db.session.rollback()
            resultado.sucesso = 0
            return resultado

        # Grupo que não veio nesta Curva ABC (ex.: renomeado ou juntado no sistema da ID) deixa de
        # ter faturamento/classe: assim não fica somado em dobro com o grupo novo.
        for codigo, grupo in grupos.items():
            if codigo not in vistos:
                grupo.classe = grupo.total_vendas_centavos = None
                grupo.percentual_individual = grupo.percentual_acumulado = None
        # Cliente que ficou fora desta planilha mantém o último grupo (ex.: não comprou nos 12 meses),
        # a não ser que esse grupo também tenha sumido: aí passa a seguir a raiz do CNPJ.
        sumidos = {grupo.id for codigo, grupo in grupos.items() if codigo not in vistos and grupo.id is not None}
        for documento, cliente in clientes.items():
            if documento not in atribuicoes and cliente.origem_vinculo == 'abc_explicito' and cliente.grupo_id in sumidos:
                cliente.origem_vinculo = 'individual_sem_grupo'
        for documento, grupo in atribuicoes.items():
            cliente = clientes[documento]
            cliente.grupo = grupo
            cliente.origem_vinculo = 'abc_explicito' if grupo else 'individual_sem_grupo'
        db.session.flush()
        reajustar_vinculos_grupo()
        return resultado
