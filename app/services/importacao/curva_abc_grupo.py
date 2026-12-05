from app.extensions import db
from app.models import Cliente, GrupoEconomico
from app.services.grupos import recalcular_grupos, reajustar_vinculos_grupo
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
        classes_csv = {}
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
                        classes_csv[grupo] = grupo.classe
                        # Total do CSV: o total do grupo (com origens mescladas) é recalculado ao final.
                        grupo.total_proprio_centavos = centavos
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

        db.session.flush()  # grupos novos precisam de id para grupo_abc_id
        for documento, grupo in atribuicoes.items():
            cliente = clientes[documento]
            # grupo_abc_id guarda o grupo do bloco do CSV; se ele foi mesclado, o
            # reajuste abaixo leva o cliente ao grupo final (abc_explicito).
            cliente.grupo_abc_id = grupo.id if grupo else None
            cliente.grupo = grupo
            cliente.origem_vinculo = 'abc_explicito' if grupo else 'individual_sem_grupo'
        db.session.flush()
        reajustar_vinculos_grupo()
        recalcular_grupos()  # totais com mesclagens + classe e % pela regra do sistema (A 80 / B 95)
        self._avisar_se_classe_diverge(resultado, classes_csv)
        return resultado

    @staticmethod
    def _avisar_se_classe_diverge(resultado, classes_csv):
        """Sem nenhuma mesclagem, a curva recalculada deveria repetir a do CSV. Se não repetir,
        a convenção de corte do exportador é outra: avisa para conferir, sem esconder a diferença."""
        if GrupoEconomico.query.filter(GrupoEconomico.mesclado_em_id.isnot(None)).count():
            return
        divergentes = [g for g, classe in classes_csv.items() if classe and g.classe != classe]
        if divergentes:
            resultado.extra.setdefault('avisos', []).append(
                f'{len(divergentes)} grupo(s) ficaram com classe ABC diferente da do CSV após o recálculo '
                f'(ex.: {divergentes[0].nome}). Confira a regra de corte A 80% / B 95%.')
