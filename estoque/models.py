from django.db import models
from django.utils import timezone

from cadastros.models import Empresa, Produto
from fiscal.models import ItemNota, NotaFiscal


class MovimentoEstoque(models.Model):
    class Tipo(models.TextChoices):
        ENTRADA_NOTA = "entrada_nota", "Entrada por nota"
        SAIDA_NOTA = "saida_nota", "Saída por nota"
        ESTORNO = "estorno", "Estorno de nota cancelada"
        AJUSTE = "ajuste", "Ajuste manual"

    empresa = models.ForeignKey(Empresa, on_delete=models.PROTECT)
    produto = models.ForeignKey(Produto, on_delete=models.PROTECT, related_name="movimentos")
    data = models.DateTimeField(default=timezone.now)
    tipo = models.CharField(max_length=12, choices=Tipo.choices, default=Tipo.AJUSTE)
    quantidade = models.DecimalField(
        max_digits=15, decimal_places=4, help_text="Positivo entra no estoque, negativo sai."
    )
    custo_unitario = models.DecimalField(
        "custo unitário", max_digits=14, decimal_places=4, default=0,
        help_text="Nas entradas manuais, informe o custo para atualizar o custo médio.",
    )
    nota = models.ForeignKey(NotaFiscal, on_delete=models.PROTECT, null=True, blank=True, related_name="movimentos_estoque")
    item_nota = models.ForeignKey(ItemNota, on_delete=models.PROTECT, null=True, blank=True)
    observacao = models.CharField("observação", max_length=200, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "movimento de estoque"
        verbose_name_plural = "movimentos de estoque"
        ordering = ["-data", "-pk"]
        indexes = [models.Index(fields=["produto", "data"])]

    def __str__(self):
        return f"{self.get_tipo_display()}: {self.quantidade} {self.produto.codigo}"


class PosicaoEstoque(Produto):
    """Mesmo cadastro de produto, visto como posição de estoque."""

    class Meta:
        proxy = True
        verbose_name = "posição de estoque"
        verbose_name_plural = "posição de estoque"
