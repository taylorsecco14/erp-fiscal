"""Avisos para os outros módulos (estoque, financeiro) quando uma nota muda de situação."""

import logging

from django.dispatch import Signal

nota_autorizada = Signal()  # argumento: nota
nota_cancelada = Signal()  # argumento: nota

log = logging.getLogger(__name__)


def avisar_mudanca(nota, status_anterior) -> list[str]:
    """Dispara o aviso certo. Um erro num módulo não desfaz a nota, que já vale na SEFAZ."""
    from .models import NotaFiscal

    if nota.status == status_anterior:
        return []
    if nota.status == NotaFiscal.Status.AUTORIZADA:
        sinal = nota_autorizada
    elif nota.status == NotaFiscal.Status.CANCELADA:
        sinal = nota_cancelada
    else:
        return []
    problemas = []
    for receptor, resposta in sinal.send_robust(sender=NotaFiscal, nota=nota):
        if isinstance(resposta, Exception):
            log.error("Falha em %s para %s: %s", getattr(receptor, "__qualname__", receptor), nota, resposta)
            problemas.append(str(resposta))
    return problemas
