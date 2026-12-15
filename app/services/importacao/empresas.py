from datetime import datetime

from app.extensions import db
from app.models import Cliente
from app.services.grupos import reajustar_vinculos_grupo
from app.services.importacao.base import ImportadorBase
from app.services.importacao.parsing import campo, cnpj_limpo


class EmpresasImportador(ImportadorBase):
    """Cadastro de clientes (dados cadastrais/comerciais base)."""
    nome_fonte = 'Empresas'

    def processar(self, arquivo):
        resultado = super().processar(arquivo)
        reajustar_vinculos_grupo()
        return resultado

    def validar(self, linha: dict) -> list:
        erros = []
        if not cnpj_limpo(linha, 'Cnpj/Cpf'):
            erros.append('CNPJ/CPF vazio ou inválido')
        if not campo(linha, 'Razão Social'):
            erros.append('Razão Social vazia')
        return erros

    def aplicar(self, linha: dict) -> None:
        cnpj = cnpj_limpo(linha, 'Cnpj/Cpf')
        razao = campo(linha, 'Razão Social')
        telefone = campo(linha, 'Celular') or campo(linha, 'Telefone')
        vendedor = campo(linha, 'Representante')
        canal = campo(linha, 'Categoria').upper()
        emails = (campo(linha, 'E-mails Aprovação (Empresa)')
                  or campo(linha, 'E-mails Fatura') or campo(linha, 'E-mails'))

        cliente = Cliente.query.filter_by(cnpj=cnpj).first()
        if not cliente:
            cliente = Cliente(razao_social=razao, cnpj=cnpj, data_cadastro=datetime.utcnow())
            db.session.add(cliente)

        cliente.razao_social = razao
        if canal in ('B2B', 'B2O', 'B2D', 'B2C'):
            cliente.canal = canal
        cliente.telefone = telefone or cliente.telefone
        cliente.vendedor = vendedor or cliente.vendedor
        cliente.emails_cobranca = emails or cliente.emails_cobranca
        cidade = campo(linha, 'Cidade') or campo(linha, 'Município') or campo(linha, 'Municipio')
        uf = (campo(linha, 'UF') or campo(linha, 'Estado')).upper()
        cliente.cidade = cidade or cliente.cidade
        cliente.uf = uf if len(uf) == 2 else cliente.uf
        cliente.data_atualizacao = datetime.utcnow()
