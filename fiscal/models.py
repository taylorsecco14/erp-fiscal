from decimal import Decimal

from django.db import models

from cadastros.models import UFS, Empresa, Participante, Produto

DINHEIRO = {"max_digits": 15, "decimal_places": 2, "default": Decimal("0")}
PERCENTUAL = {"max_digits": 7, "decimal_places": 4, "default": Decimal("0")}


class AliquotaUF(models.Model):
    """Alíquota interna de ICMS de cada UF (usada no DIFAL e nas vendas internas)."""

    uf = models.CharField("UF", max_length=2, choices=UFS, unique=True)
    aliquota_interna = models.DecimalField("alíquota interna (%)", max_digits=5, decimal_places=2)
    fcp = models.DecimalField("FCP (%)", max_digits=5, decimal_places=2, default=0)
    conferida_por = models.CharField(
        max_length=60, blank=True, help_text="Quem confirmou o valor (ex.: contador, data)."
    )

    class Meta:
        verbose_name = "alíquota de ICMS por UF"
        verbose_name_plural = "alíquotas de ICMS por UF"
        ordering = ["uf"]

    def __str__(self):
        return f"{self.uf}: {self.aliquota_interna}%"


class Operacao(models.Model):
    """Regra fiscal de uma operação (natureza da operação + tributação)."""

    TIPOS = [("1", "Saída"), ("0", "Entrada")]
    FINALIDADES = [("1", "Normal"), ("2", "Complementar"), ("3", "Ajuste"), ("4", "Devolução")]

    empresa = models.ForeignKey(Empresa, on_delete=models.PROTECT, related_name="operacoes")
    nome = models.CharField(max_length=60, help_text="Ex.: Venda, Venda para não contribuinte, Importação")
    natureza = models.CharField("natureza da operação", max_length=60, default="VENDA")
    tipo = models.CharField(max_length=1, choices=TIPOS, default="1")
    finalidade = models.CharField(max_length=1, choices=FINALIDADES, default="1")
    cfop_dentro_uf = models.CharField("CFOP dentro do estado", max_length=4)
    cfop_fora_uf = models.CharField("CFOP para outro estado", max_length=4, blank=True)
    importacao = models.BooleanField("é importação", default=False)

    icms_cst = models.CharField("CST do ICMS", max_length=3, default="00")
    icms_aliquota_importacao = models.DecimalField("alíquota ICMS na importação (%)", **PERCENTUAL)
    icms_diferimento = models.DecimalField("diferimento do ICMS (%)", **PERCENTUAL)
    beneficio_fiscal = models.CharField("código do benefício (cBenef)", max_length=10, blank=True)
    credito_presumido_codigo = models.CharField("código do crédito presumido", max_length=10, blank=True)
    credito_presumido_aliquota = models.DecimalField("crédito presumido (%)", **PERCENTUAL)
    credito_presumido_so_dentro_uf = models.BooleanField("crédito presumido só dentro do estado", default=True)
    credito_presumido_ncms = models.CharField(
        "NCMs com crédito presumido",
        max_length=500,
        blank=True,
        help_text="Separados por vírgula. Aceita prefixo (ex.: 9503). Vazio = todos.",
    )

    ipi_cst = models.CharField("CST do IPI", max_length=2, default="50")
    pis_cst = models.CharField("CST do PIS", max_length=2, default="01")
    pis_aliquota = models.DecimalField("alíquota PIS (%)", max_digits=7, decimal_places=4, default=Decimal("1.65"))
    cofins_cst = models.CharField("CST do COFINS", max_length=2, default="01")
    cofins_aliquota = models.DecimalField(
        "alíquota COFINS (%)", max_digits=7, decimal_places=4, default=Decimal("7.60")
    )
    excluir_icms_base_pis_cofins = models.BooleanField("tirar o ICMS da base do PIS/COFINS", default=True)

    ibs_cbs_cst = models.CharField("CST do IBS/CBS", max_length=3, default="000")
    ibs_cbs_classificacao = models.CharField("classificação tributária (cClassTrib)", max_length=6, default="000001")
    cbs_aliquota = models.DecimalField("CBS (%)", max_digits=7, decimal_places=4, default=Decimal("0.90"))
    ibs_uf_aliquota = models.DecimalField("IBS estadual (%)", max_digits=7, decimal_places=4, default=Decimal("0.10"))
    ibs_municipio_aliquota = models.DecimalField("IBS municipal (%)", **PERCENTUAL)

    informacoes_complementares = models.TextField(blank=True)
    ativa = models.BooleanField(default=True)

    class Meta:
        verbose_name = "operação fiscal"
        verbose_name_plural = "operações fiscais"
        ordering = ["nome"]

    def __str__(self):
        cfops = "/".join(c for c in (self.cfop_dentro_uf, self.cfop_fora_uf) if c)
        return f"{self.nome} ({cfops})"

    @property
    def lista_ncms_credito(self) -> tuple[str, ...]:
        return tuple(n.strip().replace(".", "") for n in self.credito_presumido_ncms.split(",") if n.strip())


class NotaFiscal(models.Model):
    class Status(models.TextChoices):
        RASCUNHO = "rascunho", "Em digitação"
        PROCESSANDO = "processando", "Enviada à SEFAZ"
        AUTORIZADA = "autorizada", "Autorizada"
        REJEITADA = "rejeitada", "Rejeitada"
        DENEGADA = "denegada", "Denegada"
        CANCELADA = "cancelada", "Cancelada"

    MODALIDADES_FRETE = [
        ("0", "0 - Por conta do emitente (CIF)"),
        ("1", "1 - Por conta do destinatário (FOB)"),
        ("2", "2 - Por conta de terceiros"),
        ("3", "3 - Transporte próprio do remetente"),
        ("4", "4 - Transporte próprio do destinatário"),
        ("9", "9 - Sem frete"),
    ]
    PRESENCAS = [
        ("0", "0 - Não se aplica"),
        ("1", "1 - Presencial"),
        ("2", "2 - Internet"),
        ("3", "3 - Teleatendimento"),
        ("9", "9 - Outros"),
    ]

    empresa = models.ForeignKey(Empresa, on_delete=models.PROTECT, related_name="notas")
    operacao = models.ForeignKey(Operacao, on_delete=models.PROTECT, verbose_name="operação")
    destinatario = models.ForeignKey(
        Participante, on_delete=models.PROTECT, related_name="notas", verbose_name="cliente / remetente"
    )
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.RASCUNHO)
    ambiente = models.CharField(max_length=12, default="homologacao", editable=False)
    serie = models.PositiveIntegerField("série", null=True, blank=True)
    numero = models.PositiveIntegerField("número", null=True, blank=True)
    data_emissao = models.DateTimeField("emissão", null=True, blank=True)
    consumidor_final = models.BooleanField(default=True)
    presenca = models.CharField("indicador de presença", max_length=1, choices=PRESENCAS, default="9")

    modalidade_frete = models.CharField("frete", max_length=1, choices=MODALIDADES_FRETE, default="9")
    transportadora = models.ForeignKey(
        Participante, on_delete=models.PROTECT, null=True, blank=True, related_name="fretes"
    )
    volumes = models.PositiveIntegerField("quantidade de volumes", default=0)
    especie = models.CharField("espécie dos volumes", max_length=60, blank=True, default="VOLUME")
    marca = models.CharField("marca dos volumes", max_length=60, blank=True)
    peso_liquido = models.DecimalField("peso líquido (kg)", max_digits=12, decimal_places=3, default=0)
    peso_bruto = models.DecimalField("peso bruto (kg)", max_digits=12, decimal_places=3, default=0)

    FORMAS_PAGAMENTO = [
        ("01", "01 - Dinheiro"),
        ("03", "03 - Cartão de crédito"),
        ("04", "04 - Cartão de débito"),
        ("14", "14 - Duplicata mercantil"),
        ("15", "15 - Boleto bancário"),
        ("16", "16 - Depósito bancário"),
        ("17", "17 - PIX"),
        ("18", "18 - Transferência bancária"),
        ("90", "90 - Sem pagamento"),
        ("99", "99 - Outros"),
    ]
    indicador_pagamento = models.CharField(
        "pagamento", max_length=1, choices=[("0", "À vista"), ("1", "A prazo")], default="0"
    )
    forma_pagamento = models.CharField("forma de pagamento", max_length=2, choices=FORMAS_PAGAMENTO, default="15")

    observacoes = models.TextField(
        "observações desta nota", blank=True, help_text="Entram nas informações complementares junto com o texto da operação."
    )
    informacoes_complementares = models.TextField(blank=True)
    referencia_pedido = models.CharField("pedido / processo", max_length=120, blank=True)

    # Totais (preenchidos pelo cálculo)
    valor_produtos = models.DecimalField(**DINHEIRO)
    valor_frete = models.DecimalField(**DINHEIRO)
    valor_seguro = models.DecimalField(**DINHEIRO)
    valor_desconto = models.DecimalField(**DINHEIRO)
    valor_outras = models.DecimalField("outras despesas", **DINHEIRO)
    valor_ii = models.DecimalField("II", **DINHEIRO)
    valor_ipi = models.DecimalField("IPI", **DINHEIRO)
    base_icms = models.DecimalField("base do ICMS", **DINHEIRO)
    valor_icms = models.DecimalField("ICMS", **DINHEIRO)
    valor_pis = models.DecimalField("PIS", **DINHEIRO)
    valor_cofins = models.DecimalField("COFINS", **DINHEIRO)
    base_ibs_cbs = models.DecimalField("base IBS/CBS", **DINHEIRO)
    valor_cbs = models.DecimalField("CBS", **DINHEIRO)
    valor_ibs = models.DecimalField("IBS", **DINHEIRO)
    valor_difal = models.DecimalField("ICMS UF destino (DIFAL)", **DINHEIRO)
    valor_credito_presumido = models.DecimalField("crédito presumido", **DINHEIRO)
    valor_total = models.DecimalField("total da nota", **DINHEIRO)

    # Retorno da SEFAZ
    referencia_api = models.CharField(max_length=60, blank=True, editable=False)
    chave = models.CharField("chave de acesso", max_length=44, blank=True)
    protocolo = models.CharField(max_length=20, blank=True)
    mensagem_sefaz = models.TextField("mensagem da SEFAZ", blank=True)
    caminho_xml = models.CharField(max_length=255, blank=True)
    caminho_danfe = models.CharField(max_length=255, blank=True)

    criada_em = models.DateTimeField(auto_now_add=True)
    atualizada_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "nota fiscal"
        verbose_name_plural = "notas fiscais"
        ordering = ["-criada_em"]
        constraints = [
            models.UniqueConstraint(
                fields=["empresa", "ambiente", "serie", "numero"],
                condition=models.Q(numero__isnull=False),
                name="nota_numero_unico",
            )
        ]

    def __str__(self):
        if self.numero:
            return f"NF-e {self.serie:03d}/{self.numero:09d}"
        return f"NF-e em digitação #{self.pk}"

    @property
    def editavel(self) -> bool:
        return self.status in (self.Status.RASCUNHO, self.Status.REJEITADA)


class DeclaracaoImportacao(models.Model):
    """Dados da DI ou DUIMP que vão na NF-e de entrada."""

    VIAS = [
        ("1", "1 - Marítima"),
        ("2", "2 - Fluvial"),
        ("4", "4 - Aérea"),
        ("5", "5 - Postal"),
        ("6", "6 - Ferroviária"),
        ("7", "7 - Rodoviária"),
        ("11", "11 - Courier"),
    ]
    INTERMEDIO = [("1", "1 - Conta própria"), ("2", "2 - Conta e ordem"), ("3", "3 - Encomenda")]

    nota = models.OneToOneField(NotaFiscal, on_delete=models.CASCADE, related_name="declaracao_importacao")
    numero = models.CharField("número da DI / DUIMP", max_length=15)
    data_registro = models.DateField()
    local_desembaraco = models.CharField("local do desembaraço", max_length=60)
    uf_desembaraco = models.CharField("UF do desembaraço", max_length=2, choices=UFS, default="SC")
    data_desembaraco = models.DateField("data do desembaraço")
    via_transporte = models.CharField(max_length=2, choices=VIAS, default="1")
    valor_afrmm = models.DecimalField("AFRMM", **DINHEIRO)
    forma_intermedio = models.CharField("forma de importação", max_length=1, choices=INTERMEDIO, default="1")
    codigo_exportador = models.CharField("código do exportador", max_length=60, blank=True)
    taxa_siscomex = models.DecimalField("taxa Siscomex", **DINHEIRO)

    class Meta:
        verbose_name = "declaração de importação"
        verbose_name_plural = "declarações de importação"

    def __str__(self):
        return f"DI {self.numero}"


class ItemNota(models.Model):
    nota = models.ForeignKey(NotaFiscal, on_delete=models.CASCADE, related_name="itens")
    produto = models.ForeignKey(Produto, on_delete=models.PROTECT, null=True, blank=True)
    ordem = models.PositiveIntegerField(default=1)
    codigo = models.CharField("código", max_length=60, blank=True)
    descricao = models.CharField("descrição", max_length=120, blank=True)
    ncm = models.CharField("NCM", max_length=8, blank=True)
    cest = models.CharField("CEST", max_length=7, blank=True)
    unidade = models.CharField(max_length=6, blank=True)
    origem = models.CharField(max_length=1, blank=True)
    quantidade = models.DecimalField(max_digits=15, decimal_places=4)
    valor_unitario = models.DecimalField("valor unitário", max_digits=21, decimal_places=10)
    aliquota_ipi = models.DecimalField("IPI (%)", max_digits=5, decimal_places=2, null=True, blank=True)
    valor_frete = models.DecimalField("frete", **DINHEIRO)
    valor_seguro = models.DecimalField("seguro", **DINHEIRO)
    valor_desconto = models.DecimalField("desconto", **DINHEIRO)
    valor_outras = models.DecimalField("outras despesas", **DINHEIRO)
    informacoes_adicionais = models.TextField(blank=True)

    # Importação (valores da DI/DUIMP, já rateados)
    ii_base = models.DecimalField("valor aduaneiro", **DINHEIRO)
    ii_valor = models.DecimalField("II", **DINHEIRO)
    pis_cofins_base_di = models.DecimalField("base PIS/COFINS da DI", **DINHEIRO)
    ipi_valor_di = models.DecimalField("IPI da DI", **DINHEIRO)
    pis_valor_di = models.DecimalField("PIS da DI", **DINHEIRO)
    cofins_valor_di = models.DecimalField("COFINS da DI", **DINHEIRO)
    pis_aliquota_di = models.DecimalField("PIS da DI (%)", **PERCENTUAL)
    cofins_aliquota_di = models.DecimalField("COFINS da DI (%)", **PERCENTUAL)
    adicao_numero = models.PositiveIntegerField("número da adição", null=True, blank=True)
    adicao_sequencial = models.PositiveIntegerField("sequencial na adição", null=True, blank=True)
    codigo_fabricante = models.CharField("código do fabricante estrangeiro", max_length=60, blank=True)

    # Resultado do cálculo
    cfop = models.CharField("CFOP", max_length=4, blank=True)
    valor_produtos = models.DecimalField("valor dos produtos", **DINHEIRO)
    base_ipi = models.DecimalField(**DINHEIRO)
    valor_ipi = models.DecimalField("IPI", **DINHEIRO)
    base_icms = models.DecimalField(**DINHEIRO)
    aliquota_icms = models.DecimalField(**PERCENTUAL)
    valor_icms = models.DecimalField("ICMS", **DINHEIRO)
    valor_icms_operacao = models.DecimalField(**DINHEIRO)
    valor_icms_diferido = models.DecimalField(**DINHEIRO)
    base_pis_cofins = models.DecimalField(**DINHEIRO)
    valor_pis = models.DecimalField("PIS", **DINHEIRO)
    valor_cofins = models.DecimalField("COFINS", **DINHEIRO)
    base_ibs_cbs = models.DecimalField(**DINHEIRO)
    valor_cbs = models.DecimalField("CBS", **DINHEIRO)
    valor_ibs_uf = models.DecimalField(**DINHEIRO)
    valor_ibs_municipio = models.DecimalField(**DINHEIRO)
    credito_presumido_codigo = models.CharField(max_length=10, blank=True)
    credito_presumido_aliquota = models.DecimalField(**PERCENTUAL)
    valor_credito_presumido = models.DecimalField(**DINHEIRO)
    base_difal = models.DecimalField(**DINHEIRO)
    aliquota_interna_destino = models.DecimalField(**PERCENTUAL)
    valor_difal = models.DecimalField("DIFAL", **DINHEIRO)

    class Meta:
        verbose_name = "item"
        ordering = ["ordem", "pk"]

    def __str__(self):
        return f"{self.ordem}. {self.descricao or self.codigo}"

    def save(self, *args, **kwargs):
        # Copia os dados do cadastro do produto quando o item é criado a partir dele.
        if self.produto_id:
            p = self.produto
            self.codigo = self.codigo or p.codigo
            self.descricao = self.descricao or p.descricao
            self.ncm = self.ncm or p.ncm
            self.cest = self.cest or p.cest
            self.unidade = self.unidade or p.unidade
            self.origem = self.origem or p.origem
            if self.aliquota_ipi is None:
                self.aliquota_ipi = p.aliquota_ipi
            if not self.informacoes_adicionais:
                self.informacoes_adicionais = p.informacoes_adicionais
        super().save(*args, **kwargs)


class CartaCorrecao(models.Model):
    nota = models.ForeignKey(NotaFiscal, on_delete=models.PROTECT, related_name="cartas_correcao")
    correcao = models.TextField("correção", help_text="Entre 15 e 1000 caracteres. Não corrige valores, impostos nem destinatário.")
    sequencia = models.PositiveIntegerField("sequência", null=True, blank=True)
    status = models.CharField(max_length=20, blank=True)
    protocolo = models.CharField(max_length=20, blank=True)
    mensagem_sefaz = models.TextField(blank=True)
    caminho_pdf = models.CharField(max_length=255, blank=True)
    criada_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "carta de correção"
        verbose_name_plural = "cartas de correção"
        ordering = ["-criada_em"]

    def __str__(self):
        return f"CC-e {self.sequencia or '-'} da {self.nota}"


class Inutilizacao(models.Model):
    empresa = models.ForeignKey(Empresa, on_delete=models.PROTECT)
    ambiente = models.CharField(max_length=12, default="homologacao")
    serie = models.PositiveIntegerField("série")
    numero_inicial = models.PositiveIntegerField("número inicial")
    numero_final = models.PositiveIntegerField("número final")
    justificativa = models.CharField(max_length=255)
    status = models.CharField(max_length=20, blank=True)
    protocolo = models.CharField(max_length=20, blank=True)
    mensagem_sefaz = models.TextField(blank=True)
    criada_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "inutilização de numeração"
        verbose_name_plural = "inutilizações de numeração"
        ordering = ["-criada_em"]

    def __str__(self):
        return f"Série {self.serie}: {self.numero_inicial} a {self.numero_final}"
