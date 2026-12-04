import re
from unicodedata import normalize

from app.extensions import db
from app.models import Segmento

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
    ('Outros', r''),
)


def catalogo_segmentos():
    existentes = {item.nome: item for item in Segmento.query.all()}
    for nome, _ in REGRAS:
        if nome not in existentes:
            existentes[nome] = Segmento(nome=nome)
            db.session.add(existentes[nome])
    return existentes


def sugerir_segmento(cliente, catalogo=None):
    if cliente.segmento_status == 'validado':
        return
    if catalogo is None:
        catalogo = catalogo_segmentos()
    nome_normalizado = normalize('NFKD', cliente.razao_social).encode('ascii', 'ignore').decode().lower()
    nome = next(nome for nome, regra in REGRAS if re.search(regra, nome_normalizado))
    cliente.segmento = catalogo[nome]
    cliente.segmento_status = 'proposta'
