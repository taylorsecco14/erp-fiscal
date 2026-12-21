from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.template.response import TemplateResponse
from django.urls import path
from django.utils.html import format_html

from . import focus
from .importar_nfe import importar_lote, ler_zip
from .models import AliquotaUF, CartaCorrecao, DeclaracaoImportacao, Inutilizacao, ItemNota, NotaFiscal, Operacao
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


class DeclaracaoImportacaoInline(admin.StackedInline):
    model = DeclaracaoImportacao
    extra = 0
    max_num = 1


@admin.register(NotaFiscal)
class NotaFiscalAdmin(admin.ModelAdmin):
    list_display = ("__str__", "destinatario", "operacao", "valor_total", "status", "data_emissao")
    list_filter = ("empresa", "status", "operacao")
    search_fields = ("destinatario__nome", "destinatario__documento", "chave", "numero", "referencia_pedido")
    autocomplete_fields = ("destinatario", "transportadora")
    inlines = [DeclaracaoImportacaoInline, ItemNotaInline]
    actions = ["recalcular", "transmitir", "consultar", "marcar_cancelada_historico"]
    readonly_fields = (
        "informacoes_complementares", "arquivos", "status", "ambiente", "serie", "numero", "data_emissao", "chave", "protocolo", "mensagem_sefaz",
        "valor_produtos", "valor_ipi", "base_icms", "valor_icms", "valor_pis", "valor_cofins",
        "base_ibs_cbs", "valor_cbs", "valor_ibs", "valor_difal", "valor_credito_presumido", "valor_total",
    )
    fieldsets = (
        (None, {"fields": ("empresa", "operacao", "destinatario", ("consumidor_final", "presenca"), ("indicador_pagamento", "forma_pagamento"), "referencia_pedido")}),
        ("Transporte", {"fields": (("modalidade_frete", "transportadora"), ("volumes", "especie", "marca"), ("peso_liquido", "peso_bruto"))}),
        ("Totais calculados", {"fields": (("valor_produtos", "valor_ipi", "valor_total"), ("base_icms", "valor_icms", "valor_difal", "valor_credito_presumido"), ("valor_pis", "valor_cofins"), ("base_ibs_cbs", "valor_cbs", "valor_ibs"))}),
        ("Informações complementares", {"fields": ("observacoes", "informacoes_complementares")}),
        ("SEFAZ", {"fields": (("status", "ambiente", "serie", "numero", "data_emissao"), "chave", "protocolo", "mensagem_sefaz", "arquivos")}),
    )

    @admin.action(description="Marcar como cancelada (só notas do histórico importado)")
    def marcar_cancelada_historico(self, request, queryset):
        historico = queryset.filter(status=NotaFiscal.Status.AUTORIZADA, referencia_api="")
        n = historico.update(status=NotaFiscal.Status.CANCELADA, mensagem_sefaz="Cancelada (histórico, marcada à mão)")
        ignoradas = queryset.count() - n
        messages.success(request, f"{n} nota(s) do histórico marcadas como canceladas.")
        if ignoradas:
            messages.warning(request, f"{ignoradas} nota(s) ignoradas: só vale para notas importadas e autorizadas. Notas emitidas aqui se cancelam na SEFAZ.")

    def get_urls(self):
        extra = [
            path(
                "importar-xml/",
                self.admin_site.admin_view(self.importar_xml_view),
                name="fiscal_notafiscal_importar_xml",
            )
        ]
        return extra + super().get_urls()

    def importar_xml_view(self, request):
        if not self.has_add_permission(request):
            raise PermissionDenied
        relatorio = None
        if request.method == "POST":
            def arquivos():
                for enviado in request.FILES.getlist("arquivos"):
                    if enviado.name.lower().endswith(".zip"):
                        yield from ler_zip(enviado.name, enviado)
                    else:
                        yield enviado.name, enviado.read()

            relatorio = importar_lote(arquivos())
        contexto = {**self.admin_site.each_context(request), "title": "Importar XMLs de notas", "relatorio": relatorio}
        return TemplateResponse(request, "admin/fiscal/notafiscal/importar_xml.html", contexto)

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

    @admin.display(description="DANFE e XML")
    def arquivos(self, nota):
        links = [
            (rotulo, focus.url_arquivo(nota, caminho))
            for rotulo, caminho in (("DANFE (PDF)", nota.caminho_danfe), ("XML", nota.caminho_xml))
            if caminho
        ]
        if not links:
            return "-"
        return format_html(
            " · ".join(['<a href="{}" target="_blank" rel="noopener">{}</a>'] * len(links)),
            *[v for rotulo, url in links for v in (url, rotulo)],
        )

    @admin.action(description="Enviar para a SEFAZ")
    def transmitir(self, request, queryset):
        for nota in queryset:
            try:
                calcular_nota(nota)
                nota = focus.transmitir(nota)
                messages.info(request, f"{nota}: {nota.get_status_display()} {nota.mensagem_sefaz}")
            except ErroFiscal as erro:
                messages.error(request, f"{nota}: {erro}")

    @admin.action(description="Consultar situação na SEFAZ")
    def consultar(self, request, queryset):
        for nota in queryset:
            try:
                nota = focus.consultar(nota)
                messages.info(request, f"{nota}: {nota.get_status_display()} {nota.mensagem_sefaz}")
            except ErroFiscal as erro:
                messages.error(request, f"{nota}: {erro}")


@admin.register(CartaCorrecao)
class CartaCorrecaoAdmin(admin.ModelAdmin):
    list_display = ("__str__", "status", "criada_em")
    autocomplete_fields = ("nota",)
    readonly_fields = ("sequencia", "status", "protocolo", "mensagem_sefaz", "caminho_pdf")

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if not change:
            try:
                focus.emitir_carta_correcao(obj)
                messages.success(request, "Carta de correção autorizada.")
            except ErroFiscal as erro:
                messages.error(request, f"Carta de correção não autorizada: {erro}")


@admin.register(Inutilizacao)
class InutilizacaoAdmin(admin.ModelAdmin):
    list_display = ("__str__", "empresa", "ambiente", "status", "criada_em")
    readonly_fields = ("ambiente", "status", "protocolo", "mensagem_sefaz")

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if not change:
            try:
                focus.inutilizar(obj)
                messages.success(request, "Numeração inutilizada.")
            except ErroFiscal as erro:
                messages.error(request, f"Inutilização não autorizada: {erro}")
