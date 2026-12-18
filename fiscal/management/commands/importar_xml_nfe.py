"""Importa XMLs de NF-e autorizadas (arquivos ou pastas, inclusive .zip).

Uso: python manage.py importar_xml_nfe caminho/para/xmls [outro.xml ...]
"""

import zipfile
from pathlib import Path

from django.core.management.base import BaseCommand

from fiscal.importar_nfe import ErroImportacao, Relatorio, importar_xml


def _arquivos(caminhos):
    for caminho in map(Path, caminhos):
        if caminho.is_dir():
            yield from ((p.name, p.read_bytes()) for p in sorted(caminho.rglob("*.xml")))
            for z in sorted(caminho.rglob("*.zip")):
                yield from _zip(z)
        elif caminho.suffix.lower() == ".zip":
            yield from _zip(caminho)
        else:
            yield caminho.name, caminho.read_bytes()


def _zip(caminho):
    with zipfile.ZipFile(caminho) as z:
        for nome in sorted(n for n in z.namelist() if n.lower().endswith(".xml")):
            yield f"{caminho.name}/{nome}", z.read(nome)


class Command(BaseCommand):
    help = "Importa XMLs de NF-e já autorizadas (migração e histórico)."

    def add_arguments(self, parser):
        parser.add_argument("caminhos", nargs="+")

    def handle(self, *args, caminhos, **opts):
        total = Relatorio()
        for nome, conteudo in _arquivos(caminhos):
            try:
                total.somar(importar_xml(conteudo))
            except ErroImportacao as erro:
                total.erros.append(f"{nome}: {erro}")
        self.stdout.write(
            f"Notas importadas: {total.notas_criadas} | já existiam: {total.notas_existentes} | "
            f"clientes/fornecedores novos: {total.participantes_criados} | produtos novos: {total.produtos_criados}"
        )
        for erro in total.erros:
            self.stderr.write(erro)
