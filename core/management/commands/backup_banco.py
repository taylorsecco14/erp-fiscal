from django.core.management.base import BaseCommand, CommandError

from core.backup import ErroBackup, existe_copia_de_hoje, fazer_backup


class Command(BaseCommand):
    help = "Faz uma cópia de segurança do banco (SQLite) na pasta de backups."

    def add_arguments(self, parser):
        parser.add_argument("--se-nao-houver-hoje", action="store_true", help="Só copia se ainda não houver cópia de hoje.")

    def handle(self, *args, **opts):
        if opts["se_nao_houver_hoje"] and existe_copia_de_hoje():
            self.stdout.write("Já existe cópia de hoje.")
            return
        try:
            destino = fazer_backup()
        except ErroBackup as erro:
            raise CommandError(str(erro)) from erro
        self.stdout.write(self.style.SUCCESS(f"Cópia salva em {destino}"))
