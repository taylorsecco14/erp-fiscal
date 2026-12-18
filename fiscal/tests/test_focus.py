"""Envio à API de emissão, sem rede: a sessão HTTP é simulada."""

from datetime import date
from decimal import Decimal as D
from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from cadastros.models import Empresa, Participante, Produto
from fiscal import focus
from fiscal.models import DeclaracaoImportacao, ItemNota, NotaFiscal, Operacao
from fiscal.motor import ErroFiscal
from fiscal.servicos import calcular_nota


class RespostaFalsa:
    def __init__(self, codigo, corpo):
        self.status_code = codigo
        self._corpo = corpo
        self.text = str(corpo)

    def json(self):
        return self._corpo


class SessaoFalsa:
    def __init__(self, *respostas):
        self.respostas = list(respostas)
        self.chamadas = []
        self.auth = None

    def request(self, metodo, url, **kwargs):
        self.chamadas.append((metodo, url, kwargs))
        return RespostaFalsa(*self.respostas.pop(0))


class Base(TestCase):
    def setUp(self):
        call_command("configurar_secco", stdout=StringIO())
        self.empresa = Empresa.objects.get(cnpj="02355673000190")
        self.produto = Produto.objects.create(
            empresa=self.empresa, codigo="1864251014", descricao="BOB ESPONJA NATAL 18CM", ncm="95030031",
            cest="2806400", unidade="PC", origem="1", aliquota_ipi=D("6.50"),
        )
        self.cliente_sc = Participante.objects.create(
            empresa=self.empresa, nome="CLIENTE SC LTDA", documento="11222333000181", uf="SC",
            indicador_ie="1", inscricao_estadual="250000000", municipio="BLUMENAU", logradouro="RUA A",
        )

    def nota(self, cliente=None, operacao="Venda"):
        nota = NotaFiscal.objects.create(
            empresa=self.empresa, destinatario=cliente or self.cliente_sc,
            operacao=Operacao.objects.get(empresa=self.empresa, nome=operacao),
            volumes=8, peso_bruto=D("100"), peso_liquido=D("100"), modalidade_frete="4",
        )
        ItemNota.objects.create(nota=nota, produto=self.produto, quantidade=D("54"), valor_unitario=D("5.1720370370"))
        calcular_nota(nota)
        nota.refresh_from_db()
        return nota


class MontarPayload(Base):
    def test_venda_sc_com_credito_presumido(self):
        p = focus.montar_payload(self.nota(), "homologacao")
        self.assertEqual(p["cnpj_emitente"], "02355673000190")
        self.assertEqual(p["nome_destinatario"], focus.NOME_HOMOLOGACAO)
        self.assertEqual(p["cnpj_destinatario"], "11222333000181")
        self.assertEqual(p["local_destino"], 1)
        self.assertEqual(p["formas_pagamento"][0]["forma_pagamento"], "15")
        self.assertEqual(p["volumes"][0]["quantidade"], 8)
        item = p["items"][0]
        self.assertEqual(item["cfop"], "5102")
        self.assertEqual(item["valor_bruto"], "279.29")
        self.assertEqual(item["icms_situacao_tributaria"], "00")
        self.assertEqual(item["ipi_valor"], "18.15")
        self.assertEqual(item["infos_credito_presumido"][0]["codigo_beneficio_fiscal"], "SC850065")
        self.assertEqual(item["ibs_cbs_classificacao_tributaria"], "000001")
        self.assertIn("credito presumido", p["informacoes_adicionais_contribuinte"])

    def test_producao_usa_nome_real(self):
        p = focus.montar_payload(self.nota(), "producao")
        self.assertEqual(p["nome_destinatario"], "CLIENTE SC LTDA")

    def test_difal_vai_nos_campos_da_uf_destino(self):
        pe = Participante.objects.create(
            empresa=self.empresa, nome="MEI PE", documento="60235677000102", uf="PE", indicador_ie="9",
        )
        p = focus.montar_payload(self.nota(pe, "Venda para não contribuinte"), "homologacao")
        item = p["items"][0]
        self.assertEqual(p["local_destino"], 2)
        self.assertEqual(item["cfop"], "6108")
        self.assertEqual(item["icms_aliquota_interna_uf_destino"], "20.5000")
        self.assertEqual(item["icms_aliquota_interestadual"], "4.0000")
        self.assertNotIn("inscricao_estadual_destinatario", p)

    def test_importacao_leva_di_e_diferimento(self):
        fornecedor = Participante.objects.create(
            empresa=self.empresa, nome="WEALTHY SUCCESS TRADING LIMITED", pessoa="E", documento="",
            uf="EX", pais="CHINA", codigo_pais="1600", indicador_ie="9", fornecedor=True, cliente=False,
        )
        nota = NotaFiscal.objects.create(
            empresa=self.empresa, destinatario=fornecedor, forma_pagamento="90",
            operacao=Operacao.objects.get(empresa=self.empresa, nome="Importação"),
        )
        DeclaracaoImportacao.objects.create(
            nota=nota, numero="2604778946", data_registro=date(2026, 3, 27), local_desembaraco="ITAJAI",
            data_desembaraco=date(2026, 3, 31), codigo_exportador="10",
        )
        ItemNota.objects.create(
            nota=nota, produto=self.produto, quantidade=D("2"), valor_unitario=D("206.0918431328"),
            aliquota_ipi=D("9.75"), ii_base=D("412.19"), ii_valor=D("65.94"), ipi_valor_di=D("46.61"),
            pis_valor_di=D("8.65"), cofins_valor_di=D("39.77"), pis_aliquota_di=D("2.10"),
            cofins_aliquota_di=D("9.65"), pis_cofins_base_di=D("412.19"), valor_outras=D("1.84"),
            adicao_numero=1, adicao_sequencial=1,
        )
        calcular_nota(nota)
        nota.refresh_from_db()
        p = focus.montar_payload(nota, "homologacao")
        item = p["items"][0]
        self.assertEqual(p["tipo_documento"], 0)
        self.assertEqual(p["local_destino"], 3)
        self.assertEqual(p["id_estrangeiro_destinatario"], "")
        self.assertEqual(item["cfop"], "3102")
        self.assertEqual(item["icms_situacao_tributaria"], "51")
        self.assertEqual(item["icms_valor"], "0.00")
        self.assertEqual(item["icms_valor_operacao"], item["icms_valor_diferido"])
        self.assertEqual(item["codigo_beneficio_fiscal"], "SC830015")
        self.assertEqual(item["documentos_importacao"][0]["numero"], "2604778946")
        self.assertEqual(item["ii_valor"], "65.94")
        self.assertEqual(p["formas_pagamento"][0]["valor_pagamento"], "0")
        self.assertEqual(p["valor_total"], "574.99")


class Transmitir(Base):
    def test_numera_em_homologacao_sem_tocar_na_producao(self):
        sessao = SessaoFalsa((202, {"status": "processando_autorizacao"}))
        nota = focus.transmitir(self.nota(), focus.ClienteFocus("tok", "homologacao", sessao))
        self.empresa.refresh_from_db()
        self.assertEqual((nota.serie, nota.numero, nota.status), (2, 1, NotaFiscal.Status.PROCESSANDO))
        self.assertEqual((self.empresa.proximo_numero_homologacao, self.empresa.proximo_numero_nfe), (2, 1))
        metodo, url, kwargs = sessao.chamadas[0]
        self.assertEqual((metodo, url), ("POST", "https://homologacao.focusnfe.com.br/v2/nfe"))
        self.assertEqual(kwargs["params"]["ref"], nota.referencia_api)
        self.assertEqual(sessao.auth, ("tok", ""))

    def test_consulta_autorizada_grava_chave(self):
        sessao = SessaoFalsa(
            (202, {"status": "processando_autorizacao"}),
            (200, {"status": "autorizado", "chave_nfe": "NFe4226" + "0" * 40, "protocolo": "142260000000001",
                   "mensagem_sefaz": "Autorizado o uso da NF-e", "caminho_xml_nota_fiscal": "/arquivos/x.xml",
                   "caminho_danfe": "/arquivos/x.pdf"}),
        )
        cliente = focus.ClienteFocus("tok", "homologacao", sessao)
        nota = focus.consultar(focus.transmitir(self.nota(), cliente), cliente)
        self.assertEqual(nota.status, NotaFiscal.Status.AUTORIZADA)
        self.assertEqual(len(nota.chave), 44)
        self.assertEqual(nota.caminho_danfe, "/arquivos/x.pdf")

    def test_rejeicao_guarda_mensagem_e_permite_reenviar(self):
        sessao = SessaoFalsa(
            (422, {"codigo": "requisicao_invalida", "mensagem": "Erro de validação",
                   "erros": [{"campo": "cep_destinatario", "mensagem": "inválido"}]}),
            (202, {"status": "processando_autorizacao"}),
        )
        cliente = focus.ClienteFocus("tok", "homologacao", sessao)
        nota = focus.transmitir(self.nota(), cliente)
        self.assertEqual(nota.status, NotaFiscal.Status.REJEITADA)
        self.assertIn("cep_destinatario", nota.mensagem_sefaz)
        de_novo = focus.transmitir(nota, cliente)
        self.assertEqual(de_novo.numero, nota.numero)  # reaproveita o número
        self.assertEqual(sessao.chamadas[0][2]["params"]["ref"], sessao.chamadas[1][2]["params"]["ref"])

    def test_sem_token_nao_envia(self):
        with self.assertRaises(ErroFiscal):
            focus.ClienteFocus("", "homologacao")

    def test_cancelamento_exige_justificativa(self):
        nota = self.nota()
        nota.status = NotaFiscal.Status.AUTORIZADA
        with self.assertRaises(ErroFiscal):
            focus.cancelar(nota, "curta", focus.ClienteFocus("tok", "homologacao", SessaoFalsa()))


class CartaEInutilizacao(Base):
    def nota_autorizada(self):
        nota = self.nota()
        nota.status = NotaFiscal.Status.AUTORIZADA
        nota.ambiente = "homologacao"
        nota.referencia_api = "1-homo-2-1"
        nota.save()
        return nota

    def test_carta_de_correcao_autorizada(self):
        from fiscal.models import CartaCorrecao

        sessao = SessaoFalsa((200, {"status": "autorizado", "numero_carta_correcao": 1, "protocolo": "142260000000002",
                                    "mensagem_sefaz": "Evento registrado", "caminho_pdf_carta_correcao": "/arquivos/cce.pdf"}))
        carta = CartaCorrecao(nota=self.nota_autorizada(), correcao="Corrigir o peso bruto para 120 kg.")
        focus.emitir_carta_correcao(carta, focus.ClienteFocus("tok", "homologacao", sessao))
        self.assertEqual((carta.sequencia, carta.status, carta.caminho_pdf), (1, "autorizado", "/arquivos/cce.pdf"))
        metodo, url, kwargs = sessao.chamadas[0]
        self.assertEqual(url, "https://homologacao.focusnfe.com.br/v2/nfe/1-homo-2-1/carta_correcao")
        self.assertEqual(kwargs["json"]["correcao"], "Corrigir o peso bruto para 120 kg.")

    def test_carta_so_para_nota_autorizada(self):
        from fiscal.models import CartaCorrecao

        carta = CartaCorrecao(nota=self.nota(), correcao="Corrigir o peso bruto para 120 kg.")
        with self.assertRaises(ErroFiscal):
            focus.emitir_carta_correcao(carta, focus.ClienteFocus("tok", "homologacao", SessaoFalsa()))

    def test_inutilizacao(self):
        from fiscal.models import Inutilizacao

        sessao = SessaoFalsa((200, {"status": "autorizado", "protocolo_sefaz": "142260000000003"}))
        inut = Inutilizacao(empresa=self.empresa, serie=2, numero_inicial=5, numero_final=7,
                            justificativa="Numeração pulada por falha no sistema.")
        focus.inutilizar(inut, focus.ClienteFocus("tok", "homologacao", sessao))
        self.assertEqual((inut.status, inut.protocolo, inut.ambiente), ("autorizado", "142260000000003", "homologacao"))
        dados = sessao.chamadas[0][2]["json"]
        self.assertEqual((dados["cnpj"], dados["numero_inicial"], dados["numero_final"]), ("02355673000190", "5", "7"))

    def test_inutilizacao_recusa_faixa_invertida(self):
        from fiscal.models import Inutilizacao

        inut = Inutilizacao(empresa=self.empresa, serie=2, numero_inicial=9, numero_final=7,
                            justificativa="Numeração pulada por falha no sistema.")
        with self.assertRaises(ErroFiscal):
            focus.inutilizar(inut, focus.ClienteFocus("tok", "homologacao", SessaoFalsa()))

    def test_link_do_danfe(self):
        nota = self.nota_autorizada()
        self.assertEqual(focus.url_arquivo(nota, "/arquivos/x.pdf"), "https://homologacao.focusnfe.com.br/arquivos/x.pdf")
        self.assertEqual(focus.url_arquivo(nota, ""), "")
