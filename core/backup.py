"""Cópia de segurança do banco SQLite (uso no computador)."""

import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.db import connection

PREFIXO = "erp-"


class ErroBackup(Exception):
    pass


def arquivo_do_banco() -> Path:
    if connection.vendor != "sqlite":
        raise ErroBackup("Cópia automática só vale para o banco no computador (SQLite).")
    return Path(settings.DATABASES["default"]["NAME"])


def copias(pasta: Path | None = None) -> list[Path]:
    pasta = pasta or settings.PASTA_BACKUP
    if not pasta.exists():
        return []
    return sorted(pasta.glob(f"{PREFIXO}*.sqlite3"))


def existe_copia_de_hoje(pasta: Path | None = None) -> bool:
    hoje = datetime.now().strftime("%Y-%m-%d")
    return any(c.name.startswith(f"{PREFIXO}{hoje}") for c in copias(pasta))


def fazer_backup(pasta: Path | None = None, manter: int | None = None) -> Path:
    """Copia o banco com a API de backup do SQLite (segura com o sistema aberto) e confere a cópia."""
    origem = arquivo_do_banco()
    if not origem.exists():
        raise ErroBackup(f"Banco não encontrado em {origem}.")
    pasta = pasta or settings.PASTA_BACKUP
    pasta.mkdir(parents=True, exist_ok=True)
    destino = pasta / f"{PREFIXO}{datetime.now():%Y-%m-%d_%H%M%S}.sqlite3"
    temporario = destino.with_suffix(".parcial")
    with closing(sqlite3.connect(origem)) as fonte, closing(sqlite3.connect(temporario)) as copia:
        fonte.backup(copia)
        copia.execute("PRAGMA journal_mode=DELETE")  # a cópia fica num arquivo só
        resultado = copia.execute("PRAGMA integrity_check").fetchone()[0]
    if resultado != "ok":
        temporario.unlink(missing_ok=True)
        raise ErroBackup(f"A cópia saiu com defeito: {resultado}")
    temporario.replace(destino)
    manter = settings.BACKUPS_MANTIDOS if manter is None else manter
    for antiga in copias(pasta)[:-manter] if manter > 0 else []:
        antiga.unlink(missing_ok=True)
    return destino
