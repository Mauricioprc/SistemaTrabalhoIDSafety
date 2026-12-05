"""Inferência de segmento por nome. Sempre gera PROPOSTA; só vira definitivo quando alguém valida.

Ordem de decisão para cada cliente:
  1. Segmento já validado por uma pessoa: nunca é alterado.
  2. Dicionário editável marca/grupo -> segmento, comparado ao nome do grupo e à razão social de
     TODAS as filiais do grupo; o resultado vale para o grupo inteiro.
  3. Palavras-chave genéricas na razão social (mecanismo original).
  4. "Outros".
"""
import json
import re
from collections import defaultdict
from pathlib import Path
from unicodedata import normalize as _unicode

import click

from app.extensions import db
from app.models import Cliente, Segmento, SegmentoRegra

REGRAS = (
    ('Usinas e Bioenergia', r'\b(usina|bioenergia|etanol|acucareira)\b'),
    ('Papel e Celulose', r'\b(papel|celulose|papeleira)\b'),
    ('Mineração', r'\b(mineracao|mineradora|minerios|mina)\b'),
    ('Alimentos e Bebidas', r'\b(alimentos|bebidas|laticinios|cervejaria|frigorifico)\b'),
    ('Metalurgia e Siderurgia', r'\b(metalurgica|metalurgia|siderurgia|siderurgica|fundicao)\b'),
    ('Automotivo e Autopeças', r'\b(automotiva|automotivo|autopecas|montadora)\b'),
    ('Químico e Farmacêutico', r'\b(quimica|quimico|farmaceutica|farmaceutico|farma)\b'),
    ('Embalagens e Plásticos', r'\b(embalagens|plasticos|plastico)\b'),
    ('Agro', r'\b(agro|agricola|agropecuaria|agroindustrial)\b'),
    ('Energia e Utilities', r'\b(energia|saneamento|eletricidade|utilities)\b'),
    ('Madeira e Florestal', r'\b(madeira|florestal|florestais)\b'),
    ('Serviços Industriais e Engenharia', r'\b(servicos industriais|engenharia)\b'),
    ('Máquinas e Equipamentos', r'\b(maquinas|equipamentos)\b'),
    ('Outros', r''),
)


def normalizar(texto):
    """Minúsculas, sem acento, só letras/números/espaço."""
    texto = _unicode('NFKD', texto or '').encode('ascii', 'ignore').decode().lower()
    return re.sub(r'\s+', ' ', re.sub(r'[^a-z0-9 ]', ' ', texto)).strip()


def catalogo_segmentos():
    existentes = {item.nome: item for item in Segmento.query.all()}
    for nome, _ in REGRAS:
        if nome not in existentes:
            existentes[nome] = Segmento(nome=nome)
            db.session.add(existentes[nome])
    return existentes


def _por_dicionario(textos, regras):
    """Primeiro termo do dicionário (mais longo primeiro) que aparece como palavra inteira."""
    for termo, segmento in regras:
        padrao = r'(?<![a-z0-9])' + re.escape(termo) + r'(?![a-z0-9])'
        if any(re.search(padrao, t) for t in textos):
            return segmento
    return None


def _por_palavras_chave(nome_normalizado, catalogo):
    nome = next(n for n, regra in REGRAS if re.search(regra, nome_normalizado))
    return catalogo[nome]


def _regras_ordenadas():
    regras = [(r.termo, r.segmento) for r in SegmentoRegra.query.all()]
    return sorted(regras, key=lambda item: -len(item[0]))


def _aplicar(cliente, segmento):
    if cliente.segmento_status == 'validado':
        return False
    if cliente.segmento_id == segmento.id and cliente.segmento_status == 'proposta':
        return False
    cliente.segmento = segmento
    cliente.segmento_status = 'proposta'
    return True


def sugerir_segmento(cliente, catalogo=None, regras=None):
    """Proposta para um único cliente (usa o grupo dele só pelo nome do grupo)."""
    if cliente.segmento_status == 'validado':
        return
    catalogo = catalogo if catalogo is not None else catalogo_segmentos()
    regras = _regras_ordenadas() if regras is None else regras
    textos = [normalizar(cliente.razao_social)] + ([normalizar(cliente.grupo.nome)] if cliente.grupo else [])
    segmento = _por_dicionario(textos, regras) or _por_palavras_chave(textos[0], catalogo)
    _aplicar(cliente, segmento)


def inferir_todos():
    """Gera propostas para todos os clientes; o dicionário vale para o grupo inteiro. Retorna quantos mudaram."""
    catalogo = catalogo_segmentos()
    db.session.flush()
    regras = _regras_ordenadas()
    clientes = Cliente.query.all()
    por_grupo = defaultdict(list)
    for cliente in clientes:
        if cliente.grupo_id is not None:
            por_grupo[cliente.grupo_id].append(cliente)

    segmento_do_grupo = {}
    for grupo_id, membros in por_grupo.items():
        textos = [normalizar(membros[0].grupo.nome)] + [normalizar(m.razao_social) for m in membros]
        segmento = _por_dicionario(textos, regras)
        if segmento is not None:
            segmento_do_grupo[grupo_id] = segmento

    alterados = 0
    for cliente in clientes:
        segmento = segmento_do_grupo.get(cliente.grupo_id)
        if segmento is None:
            textos = [normalizar(cliente.razao_social)]
            segmento = _por_dicionario(textos, regras) or _por_palavras_chave(textos[0], catalogo)
        alterados += _aplicar(cliente, segmento)
    return alterados


DICIONARIO_INICIAL = Path(__file__).resolve().parent.parent / 'data' / 'segmentos_dicionario.json'


def carregar_dicionario_inicial(caminho=DICIONARIO_INICIAL):
    """Idempotente: só acrescenta termos que ainda não existem; nunca altera o que alguém já editou."""
    conteudo = json.loads(Path(caminho).read_text(encoding='utf-8'))
    catalogo = catalogo_segmentos()
    existentes = {r.termo for r in SegmentoRegra.query.all()}
    novos = 0
    for nome_segmento, termos in conteudo.items():
        if nome_segmento.startswith('_'):
            continue
        segmento = catalogo.get(nome_segmento)
        if segmento is None:
            segmento = catalogo[nome_segmento] = Segmento(nome=nome_segmento)
            db.session.add(segmento)
        for termo in termos:
            termo = normalizar(termo)
            if termo and termo not in existentes:
                db.session.add(SegmentoRegra(termo=termo, segmento=segmento, criado_por='dicionario-inicial'))
                existentes.add(termo)
                novos += 1
    db.session.commit()
    return novos


@click.group('segmentos')
def segmentos_cli():
    """Comandos de segmentos."""


@segmentos_cli.command('carregar-dicionario')
def carregar_dicionario_cmd():
    """Carrega o dicionário inicial marca/grupo -> segmento (idempotente)."""
    click.echo(f'{carregar_dicionario_inicial()} termo(s) novo(s) no dicionário.')
