"""Prepara o sistema para rodar no computador. Pode ser rodado de novo sem estragar nada."""

import secrets
import sys
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand

MODELO_ENV = """# Configuração do ERP Fiscal neste computador. NÃO envie este arquivo para ninguém.
DJANGO_SECRET_KEY={chave}
DJANGO_DEBUG=0

# Token da Focus NFe: cole depois do sinal de igual, sem espaços.
FOCUS_NFE_TOKEN=
# homologacao (testes, sem valor fiscal) ou producao (só depois do ok do contador)
FOCUS_NFE_AMBIENTE=homologacao

# Pasta das cópias de segurança diárias do banco. Uma pasta sincronizada (Dropbox, OneDrive)
# protege contra perda do computador.
{linha_backup}
ERP_BACKUPS_MANTIDOS=60
"""


class Command(BaseCommand):
    help = "Cria o .env, o banco e o primeiro usuário para uso no computador."

    def criar_env(self) -> None:
        arquivo = Path(settings.BASE_DIR) / ".env"
        if arquivo.exists():
            self.stdout.write(".env já existe, mantido como está.")
            return
        dropbox = Path.home() / "Dropbox"
        if dropbox.is_dir():
            linha_backup = f"ERP_PASTA_BACKUP={dropbox / 'ERP Fiscal - backups'}"
        else:
            linha_backup = "# ERP_PASTA_BACKUP=C:\\caminho\\da\\pasta"
        arquivo.write_text(
            MODELO_ENV.format(chave=secrets.token_urlsafe(50), linha_backup=linha_backup), encoding="utf-8"
        )
        self.stdout.write(self.style.SUCCESS(f"Criado {arquivo}"))

    def handle(self, *args, **opts):
        self.criar_env()
        call_command("migrate", interactive=False, verbosity=1)
        call_command("collectstatic", interactive=False, verbosity=0)
        call_command("configurar_secco")
        if not get_user_model().objects.filter(is_superuser=True).exists():
            if sys.stdin is None or not sys.stdin.isatty():
                self.stdout.write("\nFalta criar o usuário. Rode numa janela: python manage.py createsuperuser")
            else:
                self.stdout.write("\nCrie agora o seu usuário de acesso (a senha é só sua, digite você mesmo):")
                try:
                    call_command("createsuperuser")
                except (EOFError, KeyboardInterrupt):
                    self.stdout.write("\nUsuário não criado. Rode depois: python manage.py createsuperuser")
        self.stdout.write(self.style.SUCCESS("\nInstalação concluída."))
