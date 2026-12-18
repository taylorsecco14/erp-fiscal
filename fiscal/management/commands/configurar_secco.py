"""Cria (ou atualiza) a Secco, as alíquotas conhecidas e as operações fiscais observadas.

Uso: python manage.py configurar_secco
Pode rodar mais de uma vez: só cria o que falta e atualiza as regras.
"""

from decimal import Decimal as D

from django.core.management.base import BaseCommand
from django.db import transaction

from cadastros.models import Empresa
from fiscal.models import AliquotaUF, Operacao

SECCO = {
    "razao_social": "SECCO IMPORTACOES LOCACOES E VENDAS LTDA",
    "nome_fantasia": "SECCO IMPORTACOES LOCACOES E VENDAS",
    "inscricao_estadual": "253623570",
    "crt": "3",
    "logradouro": "RODOVIA BR-470",
    "numero": "2451",
    "complemento": "GALPAO",
    "bairro": "RIO MORTO",
    "municipio": "INDAIAL",
    "codigo_municipio": "4207502",
    "uf": "SC",
    "cep": "89082545",
    # Série nova: nunca colide com a série 001 usada no sistema atual durante a transição.
    "serie_nfe": 2,
}

# Só alíquotas vistas em notas autorizadas. As demais UFs o contador confirma e cadastra.
ALIQUOTAS = [
    ("SC", D("17.00"), "nota 4909 (dez/2026)"),
    ("PE", D("20.50"), "nota 4901 (dez/2026)"),
]

COMUM = {
    "ipi_cst": "50",
    "pis_cst": "01",
    "pis_aliquota": D("1.65"),
    "cofins_cst": "01",
    "cofins_aliquota": D("7.60"),
    "excluir_icms_base_pis_cofins": True,
    "ibs_cbs_cst": "000",
    "ibs_cbs_classificacao": "000001",
    "cbs_aliquota": D("0.90"),
    "ibs_uf_aliquota": D("0.10"),
    "ibs_municipio_aliquota": D("0"),
}

OPERACOES = [
    {
        "nome": "Venda",
        "natureza": "VENDA",
        "tipo": "1",
        "cfop_dentro_uf": "5102",
        "cfop_fora_uf": "6102",
        "icms_cst": "00",
        "credito_presumido_codigo": "SC850065",
        "credito_presumido_aliquota": D("13.40"),
        "credito_presumido_so_dentro_uf": True,
        "credito_presumido_ncms": "95030031",
        **COMUM,
    },
    {
        "nome": "Venda para não contribuinte",
        "natureza": "VENDA",
        "tipo": "1",
        "cfop_dentro_uf": "5102",
        "cfop_fora_uf": "6108",
        "icms_cst": "00",
        **COMUM,
    },
    {
        "nome": "Importação",
        "natureza": "IMPORTACAO",
        "tipo": "0",
        "cfop_dentro_uf": "3102",
        "cfop_fora_uf": "",
        "importacao": True,
        "icms_cst": "51",
        "icms_aliquota_importacao": D("12.00"),
        "icms_diferimento": D("100"),
        "beneficio_fiscal": "SC830015",
        **{**COMUM, "ipi_cst": "00", "pis_cst": "50", "pis_aliquota": D("2.10"), "cofins_cst": "50", "cofins_aliquota": D("9.65")},
    },
]


class Command(BaseCommand):
    help = "Configura a Secco com as regras fiscais observadas nas notas reais."

    @transaction.atomic
    def handle(self, *args, **opts):
        empresa, criada = Empresa.objects.get_or_create(cnpj="02355673000190", defaults=SECCO)
        self.stdout.write(f"Empresa: {empresa} ({'criada' if criada else 'já existia'})")
        for uf, aliquota, fonte in ALIQUOTAS:
            AliquotaUF.objects.update_or_create(uf=uf, defaults={"aliquota_interna": aliquota, "conferida_por": fonte})
        for dados in OPERACOES:
            op, criada = Operacao.objects.update_or_create(empresa=empresa, nome=dados["nome"], defaults=dados)
            self.stdout.write(f"Operação: {op} ({'criada' if criada else 'atualizada'})")
        self.stdout.write(self.style.SUCCESS("Pronto."))
