"""Importa XMLs de NF-e autorizadas (arquivos ou pastas, inclusive .zip).

Uso: python manage.py importar_xml_nfe caminho/para/xmls [outro.xml ...]
"""

from pathlib import Path

from django.core.management.base import BaseCommand

from fiscal.importar_nfe import importar_lote, ler_zip


def _arquivos(caminhos):
    for caminho in map(Path, caminhos):
        if caminho.is_dir():
            yield from ((p.name, p.read_bytes()) for p in sorted(caminho.rglob("*.xml")))
            for z in sorted(caminho.rglob("*.zip")):
                yield from ler_zip(z.name, z)
        elif caminho.suffix.lower() == ".zip":
            yield from ler_zip(caminho.name, caminho)
        else:
            yield caminho.name, caminho.read_bytes()


class Command(BaseCommand):
    help = "Importa XMLs de NF-e já autorizadas (migração e histórico)."

    def add_arguments(self, parser):
        parser.add_argument("caminhos", nargs="+")

    def handle(self, *args, caminhos, **opts):
        total = importar_lote(_arquivos(caminhos))
        self.stdout.write(
            f"Notas importadas: {total.notas_criadas} | já existiam: {total.notas_existentes} | "
            f"canceladas: {total.notas_canceladas} | "
            f"clientes/fornecedores novos: {total.participantes_criados} | produtos novos: {total.produtos_criados} | "
            f"com problema: {len(total.erros)}"
        )
        for erro in total.erros:
            self.stderr.write(erro)
