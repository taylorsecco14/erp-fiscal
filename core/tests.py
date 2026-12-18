import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from django.test import TestCase, override_settings

from core.backup import copias, existe_copia_de_hoje, fazer_backup


class Backup(TestCase):
    def test_copia_confere_e_respeita_limite(self):
        with tempfile.TemporaryDirectory() as tmp:
            origem = Path(tmp) / "db.sqlite3"
            with closing(sqlite3.connect(origem)) as c:
                c.execute("create table t (x)")
                c.execute("insert into t values (42)")
                c.commit()
            pasta = Path(tmp) / "backups"
            banco = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": origem}}
            with override_settings(DATABASES=banco):
                for nome in ("erp-2020-01-01_000000.sqlite3", "erp-2020-01-02_000000.sqlite3"):
                    pasta.mkdir(exist_ok=True)
                    (pasta / nome).write_bytes(b"")
                self.assertFalse(existe_copia_de_hoje(pasta))
                destino = fazer_backup(pasta, manter=2)
            self.assertTrue(existe_copia_de_hoje(pasta))
            self.assertEqual([c.name for c in copias(pasta)][-1], destino.name)
            self.assertEqual(len(copias(pasta)), 2)
            self.assertEqual(sorted(p.name for p in pasta.iterdir()), sorted(c.name for c in copias(pasta)))
            with closing(sqlite3.connect(destino)) as c:
                self.assertEqual(c.execute("select x from t").fetchone()[0], 42)


ARMAZENAMENTO_SIMPLES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


@override_settings(STORAGES=ARMAZENAMENTO_SIMPLES)
class PrimeiroAcesso(TestCase):
    def test_cria_o_primeiro_usuario_pelo_navegador(self):
        from django.contrib.auth import get_user_model

        self.assertRedirects(self.client.get("/"), "/primeiro-acesso/")
        resposta = self.client.post(
            "/primeiro-acesso/",
            {"username": "taylor", "email": "", "password1": "Secco-2026-erp!", "password2": "Secco-2026-erp!"},
        )
        self.assertRedirects(resposta, "/admin/")
        self.assertTrue(get_user_model().objects.get(username="taylor").is_superuser)
        # Depois do primeiro, a tela não cria mais ninguém.
        self.client.logout()
        self.assertRedirects(self.client.get("/primeiro-acesso/"), "/admin/", fetch_redirect_response=False)

    def test_nao_funciona_de_fora_do_computador(self):
        resposta = self.client.get("/primeiro-acesso/", REMOTE_ADDR="203.0.113.9")
        self.assertEqual(resposta.status_code, 403)


@override_settings(STORAGES=ARMAZENAMENTO_SIMPLES)
class TelasDoAdmin(TestCase):
    """Todas as listas e telas de inclusão abrem sem erro."""

    def test_telas_abrem(self):
        from io import StringIO

        from django.contrib import admin
        from django.contrib.auth import get_user_model
        from django.core.management import call_command
        from django.urls import reverse

        call_command("configurar_secco", stdout=StringIO())
        usuario = get_user_model().objects.create_superuser("t", "", "Senha-forte-123")
        self.client.force_login(usuario)
        for modelo, modelo_admin in admin.site._registry.items():
            info = (modelo._meta.app_label, modelo._meta.model_name)
            with self.subTest(modelo=info):
                self.assertEqual(self.client.get(reverse("admin:%s_%s_changelist" % info)).status_code, 200)
                if modelo_admin.has_add_permission(type("R", (), {"user": usuario})()):
                    self.assertEqual(self.client.get(reverse("admin:%s_%s_add" % info)).status_code, 200)
