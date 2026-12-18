from django.contrib import admin, messages

from .models import AliquotaUF, ItemNota, NotaFiscal, Operacao
from .motor import ErroFiscal
from .servicos import calcular_nota

admin.site.site_header = "ERP Fiscal"
admin.site.site_title = "ERP Fiscal"
admin.site.index_title = "Cadastros e notas fiscais"


@admin.register(AliquotaUF)
class AliquotaUFAdmin(admin.ModelAdmin):
    list_display = ("uf", "aliquota_interna", "fcp", "conferida_por")


@admin.register(Operacao)
class OperacaoAdmin(admin.ModelAdmin):
    list_display = ("nome", "cfop_dentro_uf", "cfop_fora_uf", "tipo", "importacao", "ativa")
    list_filter = ("empresa", "tipo", "importacao", "ativa")
    fieldsets = (
        (None, {"fields": ("empresa", "nome", "natureza", ("tipo", "finalidade"), ("cfop_dentro_uf", "cfop_fora_uf"), "importacao", "ativa")}),
        ("ICMS", {"fields": ("icms_cst", ("icms_aliquota_importacao", "icms_diferimento"), "beneficio_fiscal")}),
        ("Crédito presumido (TTD)", {"fields": (("credito_presumido_codigo", "credito_presumido_aliquota"), "credito_presumido_so_dentro_uf", "credito_presumido_ncms")}),
        ("IPI, PIS e COFINS", {"fields": ("ipi_cst", ("pis_cst", "pis_aliquota"), ("cofins_cst", "cofins_aliquota"), "excluir_icms_base_pis_cofins")}),
        ("IBS e CBS (Reforma Tributária)", {"fields": (("ibs_cbs_cst", "ibs_cbs_classificacao"), ("cbs_aliquota", "ibs_uf_aliquota", "ibs_municipio_aliquota"))}),
        ("Texto padrão", {"fields": ("informacoes_complementares",)}),
    )


class ItemNotaInline(admin.TabularInline):
    model = ItemNota
    extra = 1
    autocomplete_fields = ("produto",)
    fields = ("ordem", "produto", "quantidade", "valor_unitario", "aliquota_ipi", "cfop", "valor_produtos", "valor_ipi", "base_icms", "valor_icms", "valor_pis", "valor_cofins", "valor_difal")
    readonly_fields = ("cfop", "valor_produtos", "valor_ipi", "base_icms", "valor_icms", "valor_pis", "valor_cofins", "valor_difal")


@admin.register(NotaFiscal)
class NotaFiscalAdmin(admin.ModelAdmin):
    list_display = ("__str__", "destinatario", "operacao", "valor_total", "status", "data_emissao")
    list_filter = ("empresa", "status", "operacao")
    search_fields = ("destinatario__nome", "destinatario__documento", "chave", "numero", "referencia_pedido")
    autocomplete_fields = ("destinatario", "transportadora")
    inlines = [ItemNotaInline]
    actions = ["recalcular"]
    readonly_fields = (
        "status", "serie", "numero", "data_emissao", "chave", "protocolo", "mensagem_sefaz",
        "valor_produtos", "valor_ipi", "base_icms", "valor_icms", "valor_pis", "valor_cofins",
        "base_ibs_cbs", "valor_cbs", "valor_ibs", "valor_difal", "valor_credito_presumido", "valor_total",
    )
    fieldsets = (
        (None, {"fields": ("empresa", "operacao", "destinatario", ("consumidor_final", "presenca"), "referencia_pedido")}),
        ("Transporte", {"fields": (("modalidade_frete", "transportadora"), ("volumes", "especie", "marca"), ("peso_liquido", "peso_bruto"))}),
        ("Totais calculados", {"fields": (("valor_produtos", "valor_ipi", "valor_total"), ("base_icms", "valor_icms", "valor_difal", "valor_credito_presumido"), ("valor_pis", "valor_cofins"), ("base_ibs_cbs", "valor_cbs", "valor_ibs"))}),
        ("Informações complementares", {"fields": ("informacoes_complementares",)}),
        ("SEFAZ", {"fields": (("status", "serie", "numero", "data_emissao"), "chave", "protocolo", "mensagem_sefaz")}),
    )

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        nota = form.instance
        if nota.editavel and nota.itens.exists():
            try:
                calcular_nota(nota)
            except ErroFiscal as erro:
                messages.warning(request, f"Impostos não calculados: {erro}")

    @admin.action(description="Recalcular impostos")
    def recalcular(self, request, queryset):
        for nota in queryset:
            try:
                calcular_nota(nota)
            except ErroFiscal as erro:
                messages.error(request, f"{nota}: {erro}")
