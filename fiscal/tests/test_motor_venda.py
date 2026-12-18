"""Confere o motor de cálculo contra notas de venda autorizadas da Secco (dez/2026).

Os valores esperados foram copiados dos XMLs autorizados pela SEFAZ.
"""

from decimal import Decimal as D

from django.test import SimpleTestCase

from fiscal.motor import Destino, ErroFiscal, ItemVenda, RegraOperacao, calcular_venda

VENDA = RegraOperacao(
    cfop_dentro_uf="5102",
    cfop_fora_uf="6102",
    credito_presumido_codigo="SC850065",
    credito_presumido_aliquota=D("13.40"),
    credito_presumido_ncms=("95030031",),
)
VENDA_NAO_CONTRIBUINTE = RegraOperacao(cfop_dentro_uf="5102", cfop_fora_uf="6108")


def campos(item):
    return (
        item.valor_produtos,
        item.ipi_valor,
        item.icms_base,
        item.icms_valor,
        item.pis_base,
        item.pis_valor,
        item.cofins_valor,
        item.ibs_cbs_base,
        item.cbs_valor,
        item.ibs_uf_valor,
    )


# Os 7 primeiros campos (produto, IPI, ICMS, PIS, COFINS) batem ao centavo.
# A base de IBS/CBS do sistema anterior às vezes fica 1 centavo acima de
# vProd - ICMS - PIS - COFINS (arredondamento interno dele). Seguimos a fórmula
# da lei com valores arredondados e aceitamos 1 centavo nesses 3 campos.
EXATOS = 7


def conferir(teste, item, esperado):
    obtido = campos(item)
    teste.assertEqual(obtido[:EXATOS], esperado[:EXATOS])
    for o, e in zip(obtido[EXATOS:], esperado[EXATOS:]):
        teste.assertAlmostEqual(o, e, delta=D("0.01"))


class VendaDentroDeSC(SimpleTestCase):
    """NF 4909: 5102, cliente contribuinte em SC, consumidor final, 5 itens."""

    def setUp(self):
        itens = [
            ItemVenda("95030031", D("54"), D("5.1720370370"), D("6.50"), cest="2806400"),
            ItemVenda("95030031", D("30"), D("6.0253333333"), D("6.50"), cest="2806400"),
            ItemVenda("95030031", D("6"), D("6.1833333333"), D("6.50"), cest="2806400"),
            ItemVenda("95030031", D("30"), D("4.6803333333"), D("6.50"), cest="2806400"),
            ItemVenda("95030039", D("2"), D("65.33"), D("6.50")),
        ]
        self.nota = calcular_venda(itens, VENDA, "SC", Destino("SC", True, True), D("17"))

    def test_itens_2_a_5_batem_ao_centavo(self):
        esperado = [
            (D("180.76"), D("11.75"), D("192.51"), D("32.73"), D("148.03"), D("2.44"), D("11.25"), D("134.34"), D("1.21"), D("0.13")),
            (D("37.10"), D("2.41"), D("39.51"), D("6.72"), D("30.38"), D("0.50"), D("2.31"), D("27.57"), D("0.25"), D("0.03")),
            (D("140.41"), D("9.13"), D("149.54"), D("25.42"), D("114.99"), D("1.90"), D("8.74"), D("104.36"), D("0.94"), D("0.10")),
            (D("130.66"), D("8.49"), D("139.15"), D("23.66"), D("107.00"), D("1.77"), D("8.13"), D("97.10"), D("0.87"), D("0.10")),
        ]
        for item, valores in zip(self.nota.itens[1:], esperado):
            conferir(self, item, valores)

    def test_item_1_tem_um_centavo_de_diferenca_conhecida(self):
        # O XML autorizado traz base de ICMS 297,45, mas 279,29 + 18,15 = 297,44.
        # Diferença de arredondamento do sistema anterior; a SEFAZ aceita as duas.
        item = self.nota.itens[0]
        self.assertEqual(item.valor_produtos, D("279.29"))
        self.assertEqual(item.ipi_valor, D("18.15"))
        self.assertEqual(item.icms_base, D("297.44"))
        self.assertAlmostEqual(item.icms_valor, D("50.57"), delta=D("0.01"))

    def test_credito_presumido_so_nos_ncms_da_regra(self):
        cp = [i.credito_presumido_valor for i in self.nota.itens]
        # XML: 39,86 / 25,80 / 5,29 / 20,04 e nada no kit 9503.00.39
        self.assertEqual(cp[1:], [D("25.80"), D("5.29"), D("20.04"), D("0")])
        self.assertAlmostEqual(cp[0], D("39.86"), delta=D("0.01"))
        self.assertEqual(self.nota.itens[1].credito_presumido_codigo, "SC850065")
        self.assertEqual(self.nota.itens[4].credito_presumido_codigo, "")

    def test_totais(self):
        t = self.nota.totais
        self.assertEqual(t.valor_produtos, D("768.22"))
        self.assertEqual(t.ipi, D("49.93"))
        self.assertEqual(t.valor_nota, D("818.15"))
        self.assertEqual(self.nota.itens[0].cfop, "5102")


class VendaInterestadualContribuinte(SimpleTestCase):
    """NF 4905: 6102 para contribuinte no RS, mercadoria importada (4%)."""

    def test_bate_ao_centavo(self):
        nota = calcular_venda(
            [ItemVenda("95030031", D("20"), D("70.007"), D("6.50"), cest="2806400")],
            VENDA, "SC", Destino("RS", True, True), D("17"),
        )
        item = nota.itens[0]
        self.assertEqual(item.cfop, "6102")
        conferir(
            self,
            item,
            (D("1400.14"), D("91.01"), D("1491.15"), D("59.65"), D("1340.49"), D("22.12"), D("101.88"), D("1216.49"), D("10.95"), D("1.22")),
        )
        self.assertEqual(item.icms_aliquota, D("4"))
        self.assertEqual(item.credito_presumido_valor, D("0"))  # crédito presumido só dentro de SC
        self.assertEqual(item.difal_valor, D("0"))  # contribuinte recolhe o próprio DIFAL
        self.assertEqual(nota.totais.valor_nota, D("1491.15"))


class VendaInterestadualNaoContribuinte(SimpleTestCase):
    """NF 4901: 6108 para não contribuinte em PE, com DIFAL."""

    def test_bate_ao_centavo_com_difal(self):
        nota = calcular_venda(
            [ItemVenda("27101921", D("5"), D("47.35"), D("6.50"))],
            VENDA_NAO_CONTRIBUINTE, "SC", Destino("PE", False, True), D("17"), D("20.50"),
        )
        item = nota.itens[0]
        self.assertEqual(item.cfop, "6108")
        conferir(
            self,
            item,
            (D("236.75"), D("15.39"), D("252.14"), D("10.09"), D("226.66"), D("3.74"), D("17.23"), D("205.70"), D("1.85"), D("0.21")),
        )
        self.assertEqual(item.difal_valor, D("41.60"))
        self.assertEqual(nota.totais.valor_nota, D("252.14"))
        self.assertIn("R$ 41,60 referentes ao ICMS para a UF destino (PE)", nota.observacoes[0])

    def test_sem_aliquota_do_destino_nao_calcula(self):
        with self.assertRaises(ErroFiscal):
            calcular_venda(
                [ItemVenda("27101921", D("5"), D("47.35"), D("6.50"))],
                VENDA_NAO_CONTRIBUINTE, "SC", Destino("PE", False, True), D("17"),
            )
