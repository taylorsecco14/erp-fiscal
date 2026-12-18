"""Confere o motor contra a NF-e de importação 4322 (DI 26/0477894-6, 56 itens)."""

import csv
from decimal import Decimal as D
from pathlib import Path

from django.test import SimpleTestCase

from fiscal.motor import ItemImportacao, RegraImportacao, calcular_importacao

DADOS = Path(__file__).parent / "dados" / "nfe_4322_importacao.csv"


def ler_itens():
    with DADOS.open() as f:
        linhas = list(csv.DictReader(f, delimiter=";"))
    itens = [
        ItemImportacao(
            ncm=l["NCM"],
            quantidade=D(l["qCom"]),
            valor_unitario=D(l["vUnCom"]),
            ii_base=D(l["II.vBC"]),
            ii_valor=D(l["vII"]),
            ipi_aliquota=D(l["pIPI"]),
            ipi_valor=D(l["vIPI"]),
            pis_aliquota=D("2.10"),
            pis_valor=D(l["vPIS"]),
            cofins_aliquota=D("9.65"),
            cofins_valor=D(l["vCOFINS"]),
            outras_despesas=D(l["vOutro"]),
            pis_cofins_base=D(l["PIS.vBC"]),
        )
        for l in linhas
    ]
    return linhas, itens


class NotaDeImportacao(SimpleTestCase):
    def setUp(self):
        self.linhas, itens = ler_itens()
        self.nota = calcular_importacao(itens, RegraImportacao())

    def test_totais_batem_com_o_xml(self):
        t = self.nota.totais
        self.assertEqual(len(self.nota.itens), 56)
        self.assertEqual(t.valor_produtos, D("52214.01"))
        self.assertEqual(t.ii, D("10420.18"))
        self.assertEqual(t.ipi, D("4086.74"))
        self.assertEqual(t.pis, D("1096.48"))
        self.assertEqual(t.cofins, D("5038.64"))
        self.assertEqual(t.outras_despesas, D("223.64"))
        self.assertEqual(t.valor_nota, D("73079.69"))
        self.assertEqual(t.icms, D("0"))  # 100% diferido (TTD)

    def test_base_ibs_cbs_bate_item_a_item(self):
        # 31 dos 56 itens batem ao centavo; os demais ficam a até 5 centavos porque o
        # sistema anterior soma os valores da DI antes de arredondar o rateio por item.
        # Quando o XML da DI for importado direto, usaremos esses valores sem arredondar.
        exatos = 0
        for linha, item in zip(self.linhas, self.nota.itens):
            self.assertAlmostEqual(item.ibs_cbs_base, D(linha["IBSCBS.vBC"]), delta=D("0.05"))
            exatos += item.ibs_cbs_base == D(linha["IBSCBS.vBC"])
        self.assertGreaterEqual(exatos, 31)
        self.assertAlmostEqual(self.nota.totais.ibs_cbs_base, D("68992.95"), delta=D("0.10"))

    def test_base_icms_total_bate_e_diferimento_fecha(self):
        # Total do XML: 83.045,07. O sistema anterior distribui a base entre os itens por
        # outro critério (ainda a confirmar), por isso a conferência é no total.
        self.assertAlmostEqual(self.nota.totais.icms_base, D("83045.07"), delta=D("0.10"))
        for item in self.nota.itens:
            self.assertEqual(item.icms_operacao, item.icms_diferido)
            self.assertEqual(item.cfop, "3102")
