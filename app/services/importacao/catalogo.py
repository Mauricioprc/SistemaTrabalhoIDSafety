"""O que a tela de Importação mostra: os relatórios do sistema da ID, na ordem
em que devem ser importados, com o filtro de cada um e a situação da última
importação. Textos para quem não é técnico: o detalhe fica em "Ver detalhes".

Para mudar um filtro ou uma explicação, mude só a lista FONTES abaixo.
"""
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from sqlalchemy import func

from app.extensions import db
from app.models import ClasseABC, GrupoEconomico, LoteImportacao, RegistroAcao

# Sem horário de verão desde 2019: o horário de Brasília é sempre UTC-3.
FUSO_BRASILIA = timedelta(hours=-3)
# Os relatórios são atualizados uma vez por mês; passou disso, a tela pede de novo.
DIAS_PARA_ATUALIZAR = 35


@dataclass(frozen=True)
class Filtro:
    rotulo: str
    valor: str
    obrigatorio: bool = False   # destaca em amarelo: errar este filtro estraga os números


@dataclass(frozen=True)
class Fonte:
    chave: str
    titulo: str
    resumo: str                 # uma frase: o que é e para que serve
    filtros: tuple
    endpoint: str               # rota que recebe o arquivo
    campo_arquivo: str = 'arquivo'
    aceita: str = '.csv'
    pede_periodo: bool = False  # mostra as datas inicial e final do relatório
    alerta: str = ''            # aviso curto que aparece sempre (o que pode dar errado)
    detalhes: tuple = ()        # frases que só aparecem em "Ver detalhes"
    endpoint_args: dict = field(default_factory=dict)


FONTES = (
    Fonte(
        chave='empresas', titulo='Cadastro de empresas',
        resumo='Lista de clientes com canal (B2B, B2C...) e vendedor. Importe primeiro: '
               'os outros relatórios usam este cadastro.',
        filtros=(Filtro('Filtro', 'Nenhum, exporte tudo'),),
        endpoint='importacao.importar', endpoint_args={'fonte': 'empresas'},
        detalhes=('Colunas usadas: Cnpj/Cpf, Razão Social, Categoria (canal), Representante, '
                  'telefone e e-mails.',
                  'Atualiza clientes que já existem e cria os novos. Nada é apagado.'),
    ),
    Fonte(
        chave='vendas', titulo='Pedidos aprovados',
        resumo='A base do faturamento, dos pedidos, do ticket e das metas. Exporte um arquivo por ano '
               'e importe cada um aqui. Um ano não apaga o outro.',
        filtros=(Filtro('Período', 'Um ano inteiro (01/01 a 31/12)', obrigatorio=True),
                 Filtro('Detalhe', 'Pedido com itens')),
        endpoint='importacao.importar_pedidos_venda',
        alerta='Para ter a comparação com o ano anterior, importe pelo menos os dois últimos anos.',
        detalhes=('O sistema descobre o ano pelas datas do arquivo. Reimportar um ano atualiza só aquele ano.',
                  'Pedido daquele ano que já estava no sistema e não veio no arquivo fica marcado como '
                  'ausente e sai dos números (o sistema entende que foi cancelado).',
                  'Se o arquivo tiver erro, nada é gravado: o sistema mostra o que corrigir.',
                  'Importar o mesmo arquivo duas vezes não duplica nada.',
                  'Colunas usadas: Nº Pedido, Tipo, CNPJ/CPF, Empresa, Vendedor, Item, Qtd, Valor e Data Aprovação.'),
    ),
    Fonte(
        chave='curva_abc_grupo', titulo='Curva ABC por grupo econômico',
        resumo='Diz a qual grupo econômico cada CNPJ pertence. É o que junta as unidades no painel.',
        filtros=(Filtro('Período', 'Anual'), Filtro('Canal', 'Todos'),
                 Filtro('Classificação', 'Todas', obrigatorio=True),
                 Filtro('Grupo econômico', 'Ver por grupo')),
        endpoint='importacao.importar', endpoint_args={'fonte': 'curva_abc_grupo'},
        pede_periodo=True,
        alerta='Use Classificação "Todas". Com A, B ou C sozinho, os outros grupos ficam zerados.',
        detalhes=('Colunas usadas: #, Nº Grupo, Grupo Econômico, Classe, Total Vendas, '
                  '% Individual, % Acumulado, Razão Social e CNPJ/CPF.',
                  'O "Anual" do sistema da ID são os últimos 12 meses até o dia da exportação, '
                  'não o ano-calendário.',
                  'Os grupos seguem o relatório como vem. Se um grupo estiver errado, '
                  'corrija no sistema da ID e importe de novo.'),
    ),
    Fonte(
        chave='retencao', titulo='Retenção',
        resumo='Termômetro de cada cliente: quem está no ritmo de sempre e quem parou. Alimenta a tela Em risco.',
        filtros=(Filtro('Período', 'Não tem: vem todo o histórico até hoje'),
                 Filtro('Canal', 'Todos'), Filtro('Termômetro', 'Todos'),
                 Filtro('Estrelas', 'Todas'), Filtro('Situação', 'Todas')),
        endpoint='importacao.importar', endpoint_args={'fonte': 'retencao'},
        detalhes=('Colunas usadas: Cnpj/Cpf, Gauge (termômetro), Frequência, Classificação '
                  '(estrelas), Irá Cair? e as datas do ciclo de pedidos.',
                  'Cada importação substitui o termômetro anterior de cada cliente.',
                  'O termômetro só mostra quem parou de comprar. Queda de volume aparece '
                  'nos pedidos e na Curva ABC.'),
    ),
    Fonte(
        chave='propostas', titulo='Propostas pendentes',
        resumo='Propostas ainda não aprovadas. Alimenta o painel e a tela de Propostas pendentes.',
        filtros=(Filtro('Filtro', 'Nenhum: o relatório já traz todas as pendentes'),),
        endpoint='importacao.importar_propostas', campo_arquivo='planilha',
        aceita='.csv,.xlsx,.xls',
        alerta='Proposta que não vier no arquivo sai da lista (o sistema entende que foi '
               'aprovada ou cancelada). Se o arquivo apagaria mais da metade, o sistema pede confirmação.',
        detalhes=('Colunas usadas: Nº Proposta, Cnpj/Cpf, Razão Social, Total, Data Criação, '
                  'Vendedor e contatos.',
                  'Aceita CSV ou Excel. A cada importação o sistema guarda uma foto das '
                  'propostas, porque o relatório da ID não tem histórico.'),
    ),
)

OUTRAS_FONTES = (
    Fonte(
        chave='curva_abc', titulo='Curva ABC por cliente (opcional)',
        resumo='A mesma curva, cliente por cliente. O painel não precisa dela: o faturamento por CNPJ sai dos pedidos.',
        filtros=(Filtro('Período', 'Anual'), Filtro('Canal', 'Todos'),
                 Filtro('Classificação', 'Todas', obrigatorio=True)),
        endpoint='importacao.importar', endpoint_args={'fonte': 'curva_abc'},
        pede_periodo=True,
        alerta='Use Classificação "Todas", senão os clientes B e C ficam de fora.',
        detalhes=('Colunas usadas: Razão Social, CNPJ/CPF (quando houver), Classe, Total Vendas, '
                  '% Individual e % Acumulado.',
                  'Quando o nome não bate com nenhum cliente, ele aparece em '
                  '"Precisa da sua atenção" para você escolher o cliente certo.'),
    ),
    Fonte(
        chave='nps', titulo='NPS (opcional)',
        resumo='Notas de satisfação dos clientes. Não entra no planejamento.',
        filtros=(), endpoint='importacao.importar', endpoint_args={'fonte': 'nps'},
        detalhes=('Colunas usadas: Cnpj/Cpf, Empresa, Nota e Comentário.',
                  'As notas se acumulam: importar de novo o mesmo arquivo duplica as notas.'),
    ),
)

# Como cada fonte aparece no registro de ações (auditoria).
_ACAO_DA_FONTE = {'propostas': ('importacao_propostas', 'proposta')}


@dataclass
class Situacao:
    estado: str                  # nunca / em_dia / atualizar / falhou
    quando: datetime | None = None   # horário de Brasília
    por: str = ''
    cobertura: str = ''          # período coberto pelo relatório, quando se sabe
    falha_em: datetime | None = None

    @property
    def dias(self):
        return (_agora() - self.quando).days if self.quando else None


def _agora():
    return datetime.utcnow() + FUSO_BRASILIA


def _br(momento):
    return momento + FUSO_BRASILIA if momento else None


def _periodo(inicio, fim):
    if not (inicio and fim):
        return ''
    return f'{inicio:%d/%m/%Y} a {fim:%d/%m/%Y}'


def _ultimo_registro(chave, resultado=None):
    acao, entidade = _ACAO_DA_FONTE.get(chave, ('importacao', chave))
    consulta = RegistroAcao.query.filter_by(acao=acao, entidade=entidade)
    if resultado:
        consulta = consulta.filter_by(resultado=resultado)
    return consulta.order_by(RegistroAcao.momento.desc(), RegistroAcao.id.desc()).first()


def _situacao_vendas():
    lote = (LoteImportacao.query.filter_by(status='publicado')
            .order_by(LoteImportacao.importado_em.desc(), LoteImportacao.id.desc()).first())
    falhas = [momento for momento in (
        db.session.query(func.max(RegistroAcao.momento))
        .filter_by(acao='importacao_vendas', resultado='erro').scalar(),
        db.session.query(func.max(LoteImportacao.importado_em)).filter_by(status='rejeitado').scalar(),
    ) if momento]
    falha = max(falhas) if falhas else None
    if lote is None:
        return Situacao('falhou' if falha else 'nunca', falha_em=_br(falha))
    menor, maior = db.session.query(func.min(LoteImportacao.cobertura_inicio),
                                    func.max(LoteImportacao.cobertura_fim)).filter_by(status='publicado').one()
    situacao = Situacao('em_dia', _br(lote.importado_em), lote.importado_por, _periodo(menor, maior))
    if falha and falha > lote.importado_em:
        situacao.falha_em = _br(falha)
    return situacao


def _cobertura_abc(chave):
    if chave == 'curva_abc_grupo':
        linha = (db.session.query(GrupoEconomico.janela_inicio, GrupoEconomico.janela_fim)
                 .filter(GrupoEconomico.janela_fim.isnot(None))
                 .order_by(GrupoEconomico.janela_fim.desc()).first())
    elif chave == 'curva_abc':
        linha = (db.session.query(ClasseABC.janela_inicio, ClasseABC.janela_fim)
                 .filter(ClasseABC.janela_fim.isnot(None))
                 .order_by(ClasseABC.janela_fim.desc()).first())
    else:
        return ''
    return _periodo(*linha) if linha else ''


def situacao(chave):
    if chave == 'vendas':
        sit = _situacao_vendas()
    else:
        ok = _ultimo_registro(chave, 'ok')
        ultimo = _ultimo_registro(chave)
        falhou_depois = ultimo is not None and ultimo.resultado != 'ok'
        if ok is None:
            return Situacao('falhou' if falhou_depois else 'nunca',
                            falha_em=_br(ultimo.momento) if falhou_depois else None)
        sit = Situacao('em_dia', _br(ok.momento), ok.usuario, _cobertura_abc(chave))
        if falhou_depois:
            sit.falha_em = _br(ultimo.momento)
    if sit.quando and sit.dias > DIAS_PARA_ATUALIZAR:
        sit.estado = 'atualizar'
    return sit


def montar_passos():
    """Lista (fonte, situação) na ordem de importação, mais o resumo do topo."""
    passos = [(fonte, situacao(fonte.chave)) for fonte in FONTES]
    outros = [(fonte, situacao(fonte.chave)) for fonte in OUTRAS_FONTES]
    em_dia = sum(1 for _, sit in passos if sit.estado == 'em_dia')
    proximo = next((fonte for fonte, sit in passos if sit.estado != 'em_dia'), None)
    return passos, outros, em_dia, proximo


def periodo_sugerido_abc(hoje=None):
    """O "Anual" da Curva ABC são os 12 meses até o dia da exportação."""
    hoje = hoje or _agora().date()
    try:
        inicio = hoje.replace(year=hoje.year - 1) + timedelta(days=1)
    except ValueError:  # 29/02
        inicio = date(hoje.year - 1, 3, 1)
    return inicio, hoje
