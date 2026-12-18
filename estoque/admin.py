from decimal import Decimal

from django.contrib import admin, messages
from django.db.models import DecimalField, ExpressionWrapper, F, Sum, Value
from django.db.models.functions import Coalesce

from . import servicos
from .models import MovimentoEstoque, PosicaoEstoque


@admin.register(MovimentoEstoque)
class MovimentoEstoqueAdmin(admin.ModelAdmin):
    list_display = ("data", "produto", "tipo", "quantidade", "custo_unitario", "nota", "observacao")
    list_filter = ("tipo", "empresa", "data")
    search_fields = ("produto__codigo", "produto__descricao", "observacao")
    autocomplete_fields = ("produto",)
    date_hierarchy = "data"
    fields = ("empresa", "produto", "data", "quantidade", "custo_unitario", "observacao")

    def has_change_permission(self, request, obj=None):
        return obj is None  # movimento gravado não muda; corrija com outro ajuste

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        obj.tipo = MovimentoEstoque.Tipo.AJUSTE
        servicos.registrar(obj)
        messages.info(request, f"Saldo de {obj.produto.codigo}: {servicos.saldo(obj.produto)}")


@admin.register(PosicaoEstoque)
class PosicaoEstoqueAdmin(admin.ModelAdmin):
    list_display = ("codigo", "descricao", "unidade", "saldo", "custo_medio", "valor_em_estoque")
    list_filter = ("empresa", "ativo")
    search_fields = ("codigo", "descricao", "ncm")
    fields = ("codigo", "descricao", "unidade", "custo_medio")
    readonly_fields = fields

    def get_queryset(self, request):
        zero = Value(Decimal("0"), output_field=DecimalField(max_digits=15, decimal_places=4))
        return (
            super().get_queryset(request)
            .annotate(_saldo=Coalesce(Sum("movimentos__quantidade"), zero))
            .annotate(
                _valor=ExpressionWrapper(
                    F("_saldo") * F("custo_medio"), output_field=DecimalField(max_digits=18, decimal_places=2)
                )
            )
        )

    @admin.display(description="saldo", ordering="_saldo")
    def saldo(self, obj):
        return obj._saldo

    @admin.display(description="valor em estoque (custo)", ordering="_valor")
    def valor_em_estoque(self, obj):
        return round(obj._valor, 2)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
