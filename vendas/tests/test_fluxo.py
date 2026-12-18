"""Fluxo completo: pedido -> NF-e -> SEFAZ (simulada) -> estoque e contas a receber."""

from datetime import date, timedelta
from decimal import Decimal as D
from io import StringIO

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from cadastros.models import Empresa, Participante, Produto
from estoque import servicos as estoque
from estoque.models import MovimentoEstoque
from financeiro.models import Titulo
from financeiro.servicos import dividir_parcelas
from fiscal import focus
from fiscal.models import DeclaracaoImportacao, ItemNota, NotaFiscal, Operacao
from fiscal.motor import ErroFiscal
from fiscal.servicos import calcular_nota
from fiscal.tests.test_focus import SessaoFalsa
from vendas import servicos as vendas
from vendas.models import ItemPedido, PedidoVenda

AUTORIZADO = {"status": "autorizado", "chave_nfe": "NFe4226" + "0" * 40, "protocolo": "1"}


class Base(TestCase):
    def setUp(self):
        call_command("configurar_secco", stdout=StringIO())
        self.empresa = Empresa.objects.get(cnpj="02355673000190")
        self.produto = Produto.objects.create(
            empresa=self.empresa, codigo="1864251014", descricao="BOB ESPONJA NATAL 18CM", ncm="95030031",
            cest="2806400", unidade="PC", origem="1", aliquota_ipi=D("6.50"), preco_venda=D("5.172037037"),
        )
        self.cliente = Participante.objects.create(
            empresa=self.empresa, nome="CLIENTE SC LTDA", documento="11222333000181", uf="SC",
            indicador_ie="1", inscricao_estadual="250000000", municipio="BLUMENAU", logradouro="RUA A",
        )
        self.venda = Operacao.objects.get(empresa=self.empresa, nome="Venda")

    def autorizar(self, nota):
        sessao = SessaoFalsa((202, {"status": "processando_autorizacao"}), (200, AUTORIZADO))
        cliente = focus.ClienteFocus("tok", "homologacao", sessao)
        return focus.consultar(focus.transmitir(nota, cliente), cliente)

    def pedido(self, condicao="30/60/90", frete=D("0")):
        pedido = PedidoVenda.objects.create(
            empresa=self.empresa, numero=vendas.proximo_numero(self.empresa), cliente=self.cliente,
            operacao=self.venda, condicao_pagamento=condicao, valor_frete=frete, observacoes="Pedido do cliente 77",
        )
        ItemPedido.objects.create(pedido=pedido, produto=self.produto, quantidade=D("54"))
        vendas.atualizar_totais(pedido)
        return pedido


class PedidoParaNota(Base):
    def test_gera_nota_calculada_com_preco_do_cadastro(self):
        pedido = self.pedido()
        self.assertEqual(pedido.numero, 1)
        self.assertEqual(pedido.valor_total, D("279.29"))
        nota = vendas.gerar_nota(pedido)
        pedido.refresh_from_db()
        self.assertEqual(pedido.status, PedidoVenda.Status.FATURADO)
        self.assertEqual(nota.status, NotaFiscal.Status.RASCUNHO)
        self.assertEqual(nota.valor_produtos, D("279.29"))
        self.assertEqual(nota.valor_ipi, D("18.15"))
        self.assertEqual(nota.indicador_pagamento, "1")
        self.assertIn("Pedido do cliente 77", nota.informacoes_complementares)
        self.assertIn("credito presumido", nota.informacoes_complementares)
        with self.assertRaises(ErroFiscal):
            vendas.gerar_nota(pedido)  # não fatura duas vezes

    def test_frete_rateado_entre_itens(self):
        self.assertEqual(vendas.ratear(D("10"), [D("1"), D("1"), D("1")]), [D("3.33"), D("3.33"), D("3.34")])
        pedido = self.pedido(frete=D("10.00"))
        ItemPedido.objects.create(pedido=pedido, produto=self.produto, quantidade=D("10"), valor_unitario=D("2"))
        nota = vendas.gerar_nota(pedido)
        self.assertEqual(sum(i.valor_frete for i in nota.itens.all()), D("10.00"))
        self.assertEqual(nota.valor_frete, D("10.00"))


class DepoisDaAutorizacao(Base):
    def test_venda_baixa_estoque_e_gera_parcelas(self):
        estoque.registrar(MovimentoEstoque(produto=self.produto, quantidade=D("100"), custo_unitario=D("3.00")))
        nota = self.autorizar(vendas.gerar_nota(self.pedido()))
        self.assertEqual(nota.status, NotaFiscal.Status.AUTORIZADA)
        self.assertEqual(estoque.saldo(self.produto), D("46"))
        saida = nota.movimentos_estoque.get()
        self.assertEqual((saida.quantidade, saida.custo_unitario), (D("-54"), D("3.0000")))

        titulos = list(nota.titulos.order_by("parcela"))
        self.assertEqual(len(titulos), 3)
        self.assertEqual(sum(t.valor for t in titulos), nota.valor_total)
        hoje = timezone.localdate()
        self.assertEqual([t.vencimento for t in titulos], [hoje + timedelta(days=d) for d in (30, 60, 90)])
        self.assertEqual(titulos[0].documento, f"NF {nota.numero} 1/3")

        # Consultar de novo não duplica nada.
        focus.consultar(nota, focus.ClienteFocus("tok", "homologacao", SessaoFalsa((200, AUTORIZADO))))
        self.assertEqual(nota.titulos.count(), 3)
        self.assertEqual(nota.movimentos_estoque.count(), 1)

    def test_cancelamento_devolve_estoque_e_cancela_parcelas(self):
        nota = self.autorizar(vendas.gerar_nota(self.pedido()))
        sessao = SessaoFalsa((200, {"status": "cancelado"}))
        focus.cancelar(nota, "Cliente desistiu da compra.", focus.ClienteFocus("tok", "homologacao", sessao))
        self.assertEqual(estoque.saldo(self.produto), D("0"))
        self.assertFalse(nota.titulos.filter(status=Titulo.Status.ABERTO).exists())

    def test_importacao_entra_no_estoque_com_custo(self):
        fornecedor = Participante.objects.create(
            empresa=self.empresa, nome="FORNECEDOR CHINA", pessoa="E", documento="", uf="EX", pais="CHINA",
            codigo_pais="1600", indicador_ie="9", fornecedor=True, cliente=False,
        )
        nota = NotaFiscal.objects.create(
            empresa=self.empresa, destinatario=fornecedor, forma_pagamento="90",
            operacao=Operacao.objects.get(empresa=self.empresa, nome="Importação"),
        )
        DeclaracaoImportacao.objects.create(
            nota=nota, numero="2604778946", data_registro=date(2026, 3, 27), local_desembaraco="ITAJAI",
            data_desembaraco=date(2026, 3, 31),
        )
        ItemNota.objects.create(
            nota=nota, produto=self.produto, quantidade=D("2"), valor_unitario=D("206.0918431328"),
            aliquota_ipi=D("9.75"), ii_base=D("412.19"), ii_valor=D("65.94"), ipi_valor_di=D("46.61"),
            pis_valor_di=D("8.65"), cofins_valor_di=D("39.77"), pis_aliquota_di=D("2.10"),
            cofins_aliquota_di=D("9.65"), pis_cofins_base_di=D("412.19"), valor_outras=D("1.84"),
        )
        calcular_nota(nota)
        nota = self.autorizar(NotaFiscal.objects.get(pk=nota.pk))
        self.produto.refresh_from_db()
        self.assertEqual(estoque.saldo(self.produto), D("2"))
        # (412.18 + 65.94 + 1.84) / 2
        self.assertEqual(self.produto.custo_medio, D("239.9800"))
        self.assertFalse(nota.titulos.exists())  # importação não gera conta a receber

    def test_custo_medio_ponderado(self):
        estoque.registrar(MovimentoEstoque(produto=self.produto, quantidade=D("10"), custo_unitario=D("2")))
        estoque.registrar(MovimentoEstoque(produto=self.produto, quantidade=D("30"), custo_unitario=D("4")))
        self.produto.refresh_from_db()
        self.assertEqual(self.produto.custo_medio, D("3.5000"))


class Parcelas(TestCase):
    def test_divide_e_acerta_centavos_na_primeira(self):
        hoje = timezone.localdate()
        p = dividir_parcelas(D("100.00"), "30/60/90", hoje)
        self.assertEqual([v for _, _, v in p], [D("33.34"), D("33.33"), D("33.33")])
        self.assertEqual(dividir_parcelas(D("50"), "", hoje), [(1, hoje, D("50"))])
