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


class TelaDeImportacao(TestCase):
    def test_envia_zip_pela_tela(self):
        import io
        import zipfile

        from django.contrib.auth import get_user_model
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import override_settings

        call_command("configurar_secco", stdout=StringIO())
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as z:
            z.writestr("nota.xml", XML)
            z.writestr("lixo.xml", b"<nao-e-nfe/>")
        usuario = get_user_model().objects.create_superuser("t", "", "Senha-forte-123")
        self.client.force_login(usuario)
        simples = {
            "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
            "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
        }
        with override_settings(STORAGES=simples):
            self.assertContains(self.client.get("/admin/fiscal/notafiscal/"), "Importar XMLs")
            resposta = self.client.post(
                "/admin/fiscal/notafiscal/importar-xml/",
                {"arquivos": SimpleUploadedFile("lote.zip", buffer.getvalue(), "application/zip")},
            )
        self.assertContains(resposta, "Notas importadas: 1")
        self.assertContains(resposta, "Arquivos com problema: 1")
        self.assertEqual(NotaFiscal.objects.filter(status=NotaFiscal.Status.AUTORIZADA).count(), 1)


def evento_cancelamento(chave: str, cstat: str = "135") -> bytes:
    return f"""<procEventoNFe xmlns="http://www.portalfiscal.inf.br/nfe" versao="1.00">
<evento versao="1.00"><infEvento Id="ID110111{chave}01"><cOrgao>42</cOrgao><tpAmb>1</tpAmb>
<CNPJ>02355673000190</CNPJ><chNFe>{chave}</chNFe><dhEvento>2026-12-02T10:00:00-03:00</dhEvento>
<tpEvento>110111</tpEvento><nSeqEvento>1</nSeqEvento><verEvento>1.00</verEvento>
<detEvento versao="1.00"><descEvento>Cancelamento</descEvento><nProt>142260000000001</nProt>
<xJust>Pedido cancelado pelo cliente</xJust></detEvento></infEvento></evento>
<retEvento versao="1.00"><infEvento><tpAmb>1</tpAmb><cStat>{cstat}</cStat><chNFe>{chave}</chNFe>
<tpEvento>110111</tpEvento><nProt>142260000000099</nProt></infEvento></retEvento></procEventoNFe>""".encode()


class Cancelamentos(TestCase):
    def setUp(self):
        call_command("configurar_secco", stdout=StringIO())

    def test_evento_de_cancelamento_vem_depois_da_nota_mesmo_fora_de_ordem(self):
        from fiscal.importar_nfe import importar_lote

        importar_xml(XML)
        chave = NotaFiscal.objects.get().chave
        NotaFiscal.objects.all().delete()
        relatorio = importar_lote([("a_evento.xml", evento_cancelamento(chave)), ("b_nota.xml", XML)])
        self.assertEqual((relatorio.notas_criadas, relatorio.notas_canceladas, relatorio.erros), (1, 1, []))
        self.assertEqual(NotaFiscal.objects.get().status, NotaFiscal.Status.CANCELADA)

    def test_cancelamento_sem_protocolo_e_recusado(self):
        importar_xml(XML)
        chave = NotaFiscal.objects.get().chave
        with self.assertRaises(ErroImportacao):
            importar_xml(evento_cancelamento(chave, cstat="573"))
        self.assertEqual(NotaFiscal.objects.get().status, NotaFiscal.Status.AUTORIZADA)
