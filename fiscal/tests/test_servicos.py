"""Fluxo completo no banco: cadastros + operação + nota + cálculo."""

from decimal import Decimal as D
from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from cadastros.models import Empresa, Participante, Produto, cnpj_valido, cpf_valido
from fiscal.models import ItemNota, NotaFiscal, Operacao
from fiscal.motor import ErroFiscal
from fiscal.servicos import calcular_nota


class FluxoDeVenda(TestCase):
    def setUp(self):
        call_command("configurar_secco", stdout=StringIO())
        self.empresa = Empresa.objects.get(cnpj="02355673000190")
        self.produto = Produto.objects.create(
            empresa=self.empresa, codigo="P1", descricao="PELUCIA", ncm="95030031",
            cest="2806400", unidade="KIT35", origem="1", aliquota_ipi=D("6.50"),
        )

    def nota_para(self, uf, indicador_ie, operacao, quantidade, preco):
        cliente = Participante.objects.create(
            empresa=self.empresa, nome=f"Cliente {uf}", uf=uf, indicador_ie=indicador_ie,
            inscricao_estadual="123" if indicador_ie == "1" else "",
        )
        nota = NotaFiscal.objects.create(
            empresa=self.empresa, destinatario=cliente,
            operacao=Operacao.objects.get(empresa=self.empresa, nome=operacao),
        )
        ItemNota.objects.create(nota=nota, produto=self.produto, quantidade=D(quantidade), valor_unitario=D(preco))
        return nota

    def test_venda_para_rs_igual_a_nota_4905(self):
        nota = self.nota_para("RS", "1", "Venda", "20", "70.007")
        calcular_nota(nota)
        nota.refresh_from_db()
        item = nota.itens.get()
        self.assertEqual(item.cfop, "6102")
        self.assertEqual(item.ncm, "95030031")  # copiado do cadastro do produto
        self.assertEqual(item.aliquota_ipi, D("6.50"))
        self.assertEqual((nota.valor_produtos, nota.valor_ipi, nota.base_icms, nota.valor_icms), (D("1400.14"), D("91.01"), D("1491.15"), D("59.65")))
        self.assertEqual((nota.valor_pis, nota.valor_cofins, nota.valor_total), (D("22.12"), D("101.88"), D("1491.15")))
        self.assertEqual(nota.valor_credito_presumido, D("0"))

    def test_venda_dentro_de_sc_tem_credito_presumido(self):
        nota = self.nota_para("SC", "1", "Venda", "6", "6.1833333333")
        calcular_nota(nota)
        nota.refresh_from_db()
        self.assertEqual(nota.itens.get().cfop, "5102")
        self.assertEqual(nota.valor_icms, D("6.72"))
        self.assertEqual(nota.valor_credito_presumido, D("5.29"))
        self.assertIn("credito presumido: R$ 5,29", nota.informacoes_complementares)

    def test_nao_contribuinte_em_uf_sem_aliquota_cadastrada_avisa(self):
        nota = self.nota_para("BA", "9", "Venda para não contribuinte", "1", "100")
        with self.assertRaises(ErroFiscal) as erro:
            calcular_nota(nota)
        self.assertIn("BA", str(erro.exception))

    def test_nota_autorizada_nao_recalcula(self):
        nota = self.nota_para("SC", "1", "Venda", "1", "10")
        nota.status = NotaFiscal.Status.AUTORIZADA
        nota.save()
        with self.assertRaises(ErroFiscal):
            calcular_nota(nota)


class Validadores(TestCase):
    def test_cnpj(self):
        self.assertTrue(cnpj_valido("02.355.673/0001-90"))
        self.assertFalse(cnpj_valido("02.355.673/0001-91"))
        self.assertFalse(cnpj_valido("11111111111111"))

    def test_cpf(self):
        self.assertTrue(cpf_valido("529.982.247-25"))
        self.assertFalse(cpf_valido("529.982.247-24"))
