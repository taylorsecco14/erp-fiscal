from django.contrib import admin

from .models import Empresa, Participante, Produto

ENDERECO = (
    "Endereço e contato",
    {
        "fields": (
            ("logradouro", "numero", "complemento"),
            ("bairro", "municipio", "codigo_municipio"),
            ("uf", "cep"),
            ("pais", "codigo_pais"),
            ("telefone", "email"),
        )
    },
)


@admin.register(Empresa)
class EmpresaAdmin(admin.ModelAdmin):
    list_display = ("razao_social", "cnpj", "uf", "serie_nfe", "proximo_numero_nfe", "ativa")
    fieldsets = (
        (None, {"fields": ("razao_social", "nome_fantasia", ("cnpj", "inscricao_estadual", "inscricao_municipal"), "crt", "ativa")}),
        ("Numeração da NF-e", {"fields": (("serie_nfe", "proximo_numero_nfe", "proximo_numero_homologacao"),)}),
        ENDERECO,
    )


@admin.register(Participante)
class ParticipanteAdmin(admin.ModelAdmin):
    list_display = ("nome", "documento", "uf", "indicador_ie", "cliente", "fornecedor", "ativo")
    list_filter = ("empresa", "uf", "cliente", "fornecedor", "transportadora", "indicador_ie", "ativo")
    search_fields = ("nome", "nome_fantasia", "documento", "email")
    fieldsets = (
        (None, {"fields": ("empresa", "pessoa", "nome", "nome_fantasia", "documento", ("inscricao_estadual", "indicador_ie"))}),
        ("Papéis", {"fields": (("cliente", "fornecedor", "transportadora"), "consumidor_final", "ativo")}),
        ENDERECO,
        ("Observações", {"fields": ("observacoes",)}),
    )


@admin.register(Produto)
class ProdutoAdmin(admin.ModelAdmin):
    list_display = ("codigo", "descricao", "ncm", "unidade", "aliquota_ipi", "preco_venda", "ativo")
    list_filter = ("empresa", "origem", "ativo")
    search_fields = ("codigo", "descricao", "ncm", "gtin")
    fieldsets = (
        (None, {"fields": ("empresa", ("codigo", "gtin"), "descricao", "unidade", "ativo")}),
        ("Fiscal", {"fields": (("ncm", "cest"), "origem", "aliquota_ipi", "informacoes_adicionais")}),
        ("Preço e peso", {"fields": (("preco_venda", "custo_medio"), ("peso_liquido", "peso_bruto"))}),
    )
