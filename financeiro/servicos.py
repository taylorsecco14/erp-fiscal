"""Contas a receber geradas pelas notas de venda."""

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.utils import timezone

from fiscal.models import NotaFiscal

from .models import Titulo

CENTAVO = Decimal("0.01")


def dias_da_condicao(condicao: str) -> list[int]:
    """'30/60/90' -> [30, 60, 90]; vazio ou '0' -> [0] (à vista)."""
    dias = [int(p) for p in condicao.replace(" ", "").replace(",", "/").split("/") if p.isdigit()]
    return dias or [0]


def dividir_parcelas(total: Decimal, condicao: str, data_base: date) -> list[tuple[int, date, Decimal]]:
    """Parcelas iguais; a primeira absorve a diferença de centavos."""
    dias = dias_da_condicao(condicao)
    n = len(dias)
    parte = (total / n).quantize(CENTAVO, ROUND_HALF_UP)
    valores = [parte] * n
    valores[0] = total - parte * (n - 1)
    return [(i + 1, data_base + timedelta(days=d), v) for i, (d, v) in enumerate(zip(dias, valores))]


@transaction.atomic
def gerar_titulos_da_nota(nota: NotaFiscal) -> list[Titulo]:
    """Cria as contas a receber de uma nota de venda autorizada. Rodar de novo não duplica."""
    if nota.status != NotaFiscal.Status.AUTORIZADA or nota.operacao.tipo != "1":
        return []
    if nota.forma_pagamento == "90" or not nota.valor_total or nota.titulos.exists():
        return []
    pedido = getattr(nota, "pedido_venda", None)
    condicao = pedido.condicao_pagamento if pedido else ""
    emissao = timezone.localtime(nota.data_emissao).date() if nota.data_emissao else timezone.localdate()
    parcelas = dividir_parcelas(nota.valor_total, condicao, emissao)
    total = len(parcelas)
    return [
        Titulo.objects.create(
            empresa=nota.empresa, tipo=Titulo.Tipo.RECEBER, participante=nota.destinatario,
            documento=f"NF {nota.numero} {n}/{total}", descricao=nota.referencia_pedido, parcela=n,
            emissao=emissao, vencimento=vencimento, valor=valor, forma_pagamento=nota.forma_pagamento, nota=nota,
        )
        for n, vencimento, valor in parcelas
    ]


@transaction.atomic
def cancelar_titulos_da_nota(nota: NotaFiscal) -> int:
    return nota.titulos.filter(status=Titulo.Status.ABERTO).update(status=Titulo.Status.CANCELADO)


def baixar(titulo: Titulo, data_pagamento: date | None = None, valor_pago: Decimal | None = None) -> Titulo:
    titulo.status = Titulo.Status.PAGO
    titulo.data_pagamento = data_pagamento or timezone.localdate()
    titulo.valor_pago = titulo.valor if valor_pago is None else valor_pago
    titulo.save()
    return titulo


def ao_autorizar(sender, nota, **kwargs):
    with transaction.atomic():
        gerar_titulos_da_nota(nota)


def ao_cancelar(sender, nota, **kwargs):
    with transaction.atomic():
        cancelar_titulos_da_nota(nota)
