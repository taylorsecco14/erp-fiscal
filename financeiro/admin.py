from django.contrib import admin, messages
from django.utils import timezone

from . import servicos
from .models import Titulo


class SituacaoFiltro(admin.SimpleListFilter):
    title = "situação"
    parameter_name = "situacao"

    def lookups(self, request, model_admin):
        return [("vencido", "Vencidos"), ("hoje", "Vencem hoje"), ("aberto", "Em aberto")]

    def queryset(self, request, queryset):
        hoje = timezone.localdate()
        abertos = queryset.filter(status=Titulo.Status.ABERTO)
        if self.value() == "vencido":
            return abertos.filter(vencimento__lt=hoje)
        if self.value() == "hoje":
            return abertos.filter(vencimento=hoje)
        if self.value() == "aberto":
            return abertos
        return queryset


@admin.register(Titulo)
class TituloAdmin(admin.ModelAdmin):
    list_display = ("documento", "participante", "tipo", "vencimento", "valor", "status", "data_pagamento", "valor_pago")
    list_filter = (SituacaoFiltro, "tipo", "status", "forma_pagamento", "empresa")
    search_fields = ("documento", "participante__nome", "participante__documento", "descricao")
    autocomplete_fields = ("participante",)
    date_hierarchy = "vencimento"
    actions = ["baixar_hoje", "cancelar"]
    readonly_fields = ("nota",)
    fieldsets = (
        (None, {"fields": ("empresa", "tipo", "participante", ("documento", "parcela"), "descricao", "nota")}),
        ("Valores", {"fields": (("emissao", "vencimento"), ("valor", "forma_pagamento"))}),
        ("Pagamento", {"fields": ("status", ("data_pagamento", "valor_pago"), ("juros_multa", "desconto"), "observacao")}),
    )

    @admin.action(description="Marcar como pago hoje (valor cheio)")
    def baixar_hoje(self, request, queryset):
        n = 0
        for titulo in queryset.filter(status=Titulo.Status.ABERTO):
            servicos.baixar(titulo)
            n += 1
        messages.success(request, f"{n} conta(s) baixada(s).")

    @admin.action(description="Cancelar")
    def cancelar(self, request, queryset):
        n = queryset.filter(status=Titulo.Status.ABERTO).update(status=Titulo.Status.CANCELADO)
        messages.success(request, f"{n} conta(s) cancelada(s).")
