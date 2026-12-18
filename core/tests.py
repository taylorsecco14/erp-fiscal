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
