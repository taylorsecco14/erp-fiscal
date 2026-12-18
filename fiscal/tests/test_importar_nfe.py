from decimal import Decimal as D
from io import StringIO
from pathlib import Path

from django.core.management import call_command
from django.test import TestCase

from cadastros.models import Participante, Produto
from fiscal.importar_nfe import ErroImportacao, importar_xml
from fiscal.models import NotaFiscal

XML = (Path(__file__).parent / "dados" / "nfe_venda_exemplo.xml").read_bytes()


class ImportarXml(TestCase):
    def setUp(self):
        call_command("configurar_secco", stdout=StringIO())

    def test_cria_cliente_produtos_e_nota_historica(self):
        r = importar_xml(XML)
        self.assertEqual((r.notas_criadas, r.participantes_criados, r.produtos_criados), (1, 1, 2))
        nota = NotaFiscal.objects.get()
        self.assertEqual((nota.serie, nota.numero, nota.status), (1, 4909, NotaFiscal.Status.AUTORIZADA))
        self.assertEqual(nota.ambiente, "producao")
        self.assertEqual(nota.valor_total, D("436.59"))
        self.assertEqual(nota.valor_credito_presumido, D("39.86"))
        self.assertEqual(nota.operacao.nome, "Venda")
        self.assertEqual(nota.itens.count(), 2)
        self.assertEqual(nota.itens.first().valor_icms, D("50.57"))
        produto = Produto.objects.get(codigo="1864251014")
        self.assertEqual((produto.ncm, produto.cest, produto.origem, produto.aliquota_ipi), ("95030031", "2806400", "1", D("6.50")))
        cliente = Participante.objects.get(documento="11222333000181")
        self.assertEqual((cliente.uf, cliente.indicador_ie, cliente.municipio), ("SC", "1", "BLUMENAU"))

    def test_importar_de_novo_nao_duplica(self):
        importar_xml(XML)
        r = importar_xml(XML)
        self.assertEqual((r.notas_criadas, r.notas_existentes), (0, 1))
        self.assertEqual(NotaFiscal.objects.count(), 1)

    def test_numero_da_serie_antiga_nao_atrapalha_a_serie_nova(self):
        importar_xml(XML)
        empresa = NotaFiscal.objects.get().empresa
        self.assertEqual((empresa.serie_nfe, empresa.proximo_numero_nfe), (2, 1))

    def test_xml_sem_autorizacao_e_recusado(self):
        sem_protocolo = XML.replace(b"<cStat>100</cStat>", b"<cStat>539</cStat>")
        with self.assertRaises(ErroImportacao):
            importar_xml(sem_protocolo)
