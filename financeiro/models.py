from decimal import Decimal

from django.db import models
from django.utils import timezone

from cadastros.models import Empresa, Participante
from fiscal.models import NotaFiscal

DINHEIRO = {"max_digits": 15, "decimal_places": 2, "default": Decimal("0")}


class Titulo(models.Model):
    """Conta a receber ou a pagar (uma parcela)."""

    class Tipo(models.TextChoices):
        RECEBER = "receber", "A receber"
        PAGAR = "pagar", "A pagar"

    class Status(models.TextChoices):
        ABERTO = "aberto", "Em aberto"
        PAGO = "pago", "Pago"
        CANCELADO = "cancelado", "Cancelado"

    empresa = models.ForeignKey(Empresa, on_delete=models.PROTECT)
    tipo = models.CharField(max_length=7, choices=Tipo.choices, default=Tipo.RECEBER)
    participante = models.ForeignKey(Participante, on_delete=models.PROTECT, verbose_name="cliente / fornecedor")
    documento = models.CharField(max_length=40, help_text="Ex.: NF 4909 1/3")
    descricao = models.CharField("descrição", max_length=200, blank=True)
    parcela = models.PositiveIntegerField(default=1)
    emissao = models.DateField("emissão", default=timezone.localdate)
    vencimento = models.DateField()
    valor = models.DecimalField(**DINHEIRO)
    forma_pagamento = models.CharField(
        "forma de pagamento", max_length=2, choices=NotaFiscal.FORMAS_PAGAMENTO, default="15"
    )
    status = models.CharField(max_length=9, choices=Status.choices, default=Status.ABERTO)
    data_pagamento = models.DateField("pago em", null=True, blank=True)
    valor_pago = models.DecimalField("valor pago", **DINHEIRO)
    juros_multa = models.DecimalField("juros e multa", **DINHEIRO)
    desconto = models.DecimalField(**DINHEIRO)
    nota = models.ForeignKey(NotaFiscal, on_delete=models.PROTECT, null=True, blank=True, related_name="titulos")
    observacao = models.TextField("observação", blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "conta a receber / pagar"
        verbose_name_plural = "contas a receber e a pagar"
        ordering = ["vencimento", "pk"]
        indexes = [models.Index(fields=["empresa", "tipo", "status", "vencimento"])]

    def __str__(self):
        return f"{self.documento} - vence {self.vencimento:%d/%m/%Y}"

    @property
    def vencido(self) -> bool:
        return self.status == self.Status.ABERTO and self.vencimento < timezone.localdate()
