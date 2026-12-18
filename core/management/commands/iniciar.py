"""Abre o sistema no computador: atualiza o banco, faz a cópia do dia e liga o servidor."""

import socket
import threading
import time
import webbrowser

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand

from core.backup import ErroBackup, existe_copia_de_hoje, fazer_backup


def porta_em_uso(porta: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", porta)) == 0


class Command(BaseCommand):
    help = "Liga o ERP no computador e abre o navegador."

    def add_arguments(self, parser):
        parser.add_argument("--porta", type=int, default=int(getattr(settings, "PORTA_LOCAL", 8000)))
        parser.add_argument("--sem-navegador", action="store_true")

    def backup_do_dia(self):
        try:
            if not existe_copia_de_hoje():
                self.stdout.write(f"Cópia de segurança: {fazer_backup()}")
        except ErroBackup as erro:
            self.stderr.write(f"ATENÇÃO, cópia de segurança falhou: {erro}")

    def vigiar_backup(self):
        while True:  # se o computador ficar ligado vários dias, faz a cópia de cada dia
            time.sleep(60 * 60)
            self.backup_do_dia()

    def handle(self, *args, **opts):
        porta = opts["porta"]
        endereco = f"http://127.0.0.1:{porta}/admin/"
        if porta_em_uso(porta):
            self.stdout.write(f"O sistema já está aberto. Abrindo {endereco}")
            if not opts["sem_navegador"]:
                webbrowser.open(endereco)
            return

        call_command("migrate", interactive=False, verbosity=0)
        self.backup_do_dia()
        threading.Thread(target=self.vigiar_backup, daemon=True).start()

        from waitress import serve

        from config.wsgi import application

        self.stdout.write(self.style.SUCCESS(f"ERP Fiscal ligado em {endereco}"))
        self.stdout.write("Deixe esta janela aberta enquanto usa o sistema. Para desligar, feche a janela.")
        if not opts["sem_navegador"]:
            threading.Timer(1.5, webbrowser.open, args=[endereco]).start()
        serve(application, host="127.0.0.1", port=porta, threads=8, _quiet=True)
