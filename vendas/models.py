from decimal import Decimal

from django.db import models
from django.utils import timezone

from cadastros.models import Empresa, Participante, Produto
from fiscal.models import NotaFiscal, Operacao

DINHEIRO = {"max_digits": 15, "decimal_places": 2, "default": Decimal("0")}


class PedidoVenda(models.Model):
    class Status(models.TextChoices):
        ORCAMENTO = "orcamento", "Orçamento"
        APROVADO = "aprovado", "Aprovado"
        FATURADO = "faturado", "Faturado"
        CANCELADO = "cancelado", "Cancelado"

    empresa = models.ForeignKey(Empresa, on_delete=models.PROTECT, related_name="pedidos")
    numero = models.PositiveIntegerField("número", editable=False)
    data = models.DateField(default=timezone.localdate)
    cliente = models.ForeignKey(Participante, on_delete=models.PROTECT, related_name="pedidos")
    operacao = models.ForeignKey(
        Operacao, on_delete=models.PROTECT, verbose_name="operação", limit_choices_to={"importacao": False, "ativa": True}
    )
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ORCAMENTO)
    vendedor = models.CharField(max_length=60, blank=True)
    pedido_cliente = models.CharField("pedido do cliente", max_length=60, blank=True)

    condicao_pagamento = models.CharField(
        "condição de pagamento", max_length=60, blank=True,
        help_text="Dias de cada parcela separados por barra, ex.: 30/60/90. Vazio ou 0 = à vista.",
    )
    forma_pagamento = models.CharField(
        "forma de pagamento", max_length=2, choices=NotaFiscal.FORMAS_PAGAMENTO, default="15"
    )

    modalidade_frete = models.CharField("frete", max_length=1, choices=NotaFiscal.MODALIDADES_FRETE, default="9")
    transportadora = models.ForeignKey(
        Participante, on_delete=models.PROTECT, null=True, blank=True, related_name="pedidos_transportados"
    )
    valor_frete = models.DecimalField("valor do frete", **DINHEIRO)
    volumes = models.PositiveIntegerField("quantidade de volumes", default=0)
    especie = models.CharField("espécie dos volumes", max_length=60, blank=True, default="VOLUME")
    peso_liquido = models.DecimalField("peso líquido (kg)", max_digits=12, decimal_places=3, default=0)
    peso_bruto = models.DecimalField("peso bruto (kg)", max_digits=12, decimal_places=3, default=0)

    observacoes = models.TextField("observações para a nota", blank=True)
    observacoes_internas = models.TextField("observações internas", blank=True)

    valor_produtos = models.DecimalField(**DINHEIRO, editable=False)
    valor_desconto = models.DecimalField("desconto", **DINHEIRO, editable=False)
    valor_total = models.DecimalField("total (sem impostos)", **DINHEIRO, editable=False)

    nota = models.OneToOneField(
        NotaFiscal, on_delete=models.SET_NULL, null=True, blank=True, related_name="pedido_venda", editable=False
    )
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "pedido de venda"
        verbose_name_plural = "pedidos de venda"
        ordering = ["-numero"]
        constraints = [models.UniqueConstraint(fields=["empresa", "numero"], name="pedido_numero_unico")]

    def __str__(self):
        return f"Pedido {self.numero}"

    @property
    def editavel(self) -> bool:
        return self.status in (self.Status.ORCAMENTO, self.Status.APROVADO)


class ItemPedido(models.Model):
    pedido = models.ForeignKey(PedidoVenda, on_delete=models.CASCADE, related_name="itens")
    produto = models.ForeignKey(Produto, on_delete=models.PROTECT)
    quantidade = models.DecimalField(max_digits=15, decimal_places=4)
    valor_unitario = models.DecimalField(
        "valor unitário", max_digits=21, decimal_places=10, null=True, blank=True,
        help_text="Vazio = preço de venda do cadastro.",
    )
    desconto = models.DecimalField("desconto (R$)", **DINHEIRO)

    class Meta:
        verbose_name = "item"
        ordering = ["pk"]

    def __str__(self):
        return f"{self.quantidade} x {self.produto.codigo}"

    def save(self, *args, **kwargs):
        if self.valor_unitario is None:
            self.valor_unitario = self.produto.preco_venda
        super().save(*args, **kwargs)

    @property
    def valor_bruto(self) -> Decimal:
        return (self.quantidade * (self.valor_unitario or 0)).quantize(Decimal("0.01"))
