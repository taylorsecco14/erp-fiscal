from django.contrib import admin, messages
from django.urls import reverse
from django.utils.html import format_html

from fiscal.motor import ErroFiscal

from . import servicos
from .models import ItemPedido, PedidoVenda


class ItemPedidoInline(admin.TabularInline):
    model = ItemPedido
    extra = 1
    autocomplete_fields = ("produto",)
    fields = ("produto", "quantidade", "valor_unitario", "desconto", "total_item")
    readonly_fields = ("total_item",)

    @admin.display(description="total do item")
    def total_item(self, obj):
        return obj.valor_bruto - obj.desconto if obj and obj.pk else "-"


@admin.register(PedidoVenda)
class PedidoVendaAdmin(admin.ModelAdmin):
    list_display = ("numero", "data", "cliente", "valor_total", "status", "link_nota")
    list_filter = ("status", "empresa", "operacao", "data")
    search_fields = ("numero", "cliente__nome", "cliente__documento", "pedido_cliente")
    autocomplete_fields = ("cliente", "transportadora")
    date_hierarchy = "data"
    inlines = [ItemPedidoInline]
    actions = ["aprovar", "gerar_nota", "cancelar"]
    readonly_fields = ("numero", "valor_produtos", "valor_desconto", "valor_total", "link_nota")
    fieldsets = (
        (None, {"fields": (("empresa", "numero", "data"), "cliente", "operacao", "status", ("vendedor", "pedido_cliente"))}),
        ("Pagamento", {"fields": (("condicao_pagamento", "forma_pagamento"),)}),
        ("Transporte", {"fields": (("modalidade_frete", "transportadora", "valor_frete"), ("volumes", "especie"), ("peso_liquido", "peso_bruto"))}),
        ("Observações", {"fields": ("observacoes", "observacoes_internas")}),
        ("Totais", {"fields": (("valor_produtos", "valor_desconto", "valor_total"), "link_nota")}),
    )

    @admin.display(description="nota fiscal")
    def link_nota(self, obj):
        if not obj.nota_id:
            return "-"
        url = reverse("admin:fiscal_notafiscal_change", args=[obj.nota_id])
        return format_html('<a href="{}">{} ({})</a>', url, obj.nota, obj.nota.get_status_display())

    def get_readonly_fields(self, request, obj=None):
        campos = list(super().get_readonly_fields(request, obj))
        if obj and not obj.editavel:
            campos += [f.name for f in obj._meta.fields if f.editable and f.name not in campos]
        return campos

    def has_delete_permission(self, request, obj=None):
        return obj is None or obj.status == PedidoVenda.Status.ORCAMENTO

    def save_model(self, request, obj, form, change):
        if not obj.numero:
            obj.numero = servicos.proximo_numero(obj.empresa)
        super().save_model(request, obj, form, change)

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        servicos.atualizar_totais(form.instance)

    @admin.action(description="Aprovar pedido")
    def aprovar(self, request, queryset):
        n = queryset.filter(status=PedidoVenda.Status.ORCAMENTO).update(status=PedidoVenda.Status.APROVADO)
        messages.success(request, f"{n} pedido(s) aprovado(s).")

    @admin.action(description="Gerar NF-e (fica em digitação para conferir e transmitir)")
    def gerar_nota(self, request, queryset):
        for pedido in queryset:
            try:
                nota = servicos.gerar_nota(pedido)
                messages.success(request, f"{pedido}: {nota} criada, total R$ {nota.valor_total}.")
            except ErroFiscal as erro:
                messages.error(request, f"{pedido}: {erro}")

    @admin.action(description="Cancelar pedido")
    def cancelar(self, request, queryset):
        n = queryset.filter(status__in=[PedidoVenda.Status.ORCAMENTO, PedidoVenda.Status.APROVADO]).update(
            status=PedidoVenda.Status.CANCELADO
        )
        messages.success(request, f"{n} pedido(s) cancelado(s). Pedido faturado se cancela pela nota.")
