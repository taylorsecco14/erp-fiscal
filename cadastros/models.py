from django.core.exceptions import ValidationError
from django.db import models

UFS = [
    (uf, uf)
    for uf in (
        "AC AL AM AP BA CE DF ES GO MA MG MS MT PA PB PE PI PR RJ RN RO RR RS SC SE SP TO EX"
    ).split()
]

ORIGENS = [
    ("0", "0 - Nacional"),
    ("1", "1 - Estrangeira, importação direta"),
    ("2", "2 - Estrangeira, adquirida no mercado interno"),
    ("3", "3 - Nacional com mais de 40% de conteúdo importado"),
    ("4", "4 - Nacional, processos produtivos básicos"),
    ("5", "5 - Nacional com até 40% de conteúdo importado"),
    ("6", "6 - Estrangeira direta, sem similar (CAMEX)"),
    ("7", "7 - Estrangeira no mercado interno, sem similar (CAMEX)"),
    ("8", "8 - Nacional com mais de 70% de conteúdo importado"),
]


def so_digitos(valor: str) -> str:
    return "".join(c for c in (valor or "") if c.isdigit())


def cnpj_valido(cnpj: str) -> bool:
    cnpj = so_digitos(cnpj)
    if len(cnpj) != 14 or len(set(cnpj)) == 1:
        return False
    for tamanho in (12, 13):
        pesos = list(range(tamanho - 7, 1, -1)) + list(range(9, 1, -1))
        soma = sum(int(d) * p for d, p in zip(cnpj[:tamanho], pesos))
        digito = 0 if soma % 11 < 2 else 11 - soma % 11
        if int(cnpj[tamanho]) != digito:
            return False
    return True


def cpf_valido(cpf: str) -> bool:
    cpf = so_digitos(cpf)
    if len(cpf) != 11 or len(set(cpf)) == 1:
        return False
    for tamanho in (9, 10):
        soma = sum(int(d) * p for d, p in zip(cpf[:tamanho], range(tamanho + 1, 1, -1)))
        digito = (soma * 10) % 11 % 10
        if int(cpf[tamanho]) != digito:
            return False
    return True


class Endereco(models.Model):
    logradouro = models.CharField(max_length=120, blank=True)
    numero = models.CharField("número", max_length=20, blank=True)
    complemento = models.CharField(max_length=60, blank=True)
    bairro = models.CharField(max_length=60, blank=True)
    municipio = models.CharField("município", max_length=60, blank=True)
    codigo_municipio = models.CharField("código IBGE do município", max_length=7, blank=True)
    uf = models.CharField("UF", max_length=2, choices=UFS, default="SC")
    cep = models.CharField("CEP", max_length=9, blank=True)
    pais = models.CharField("país", max_length=60, default="Brasil")
    codigo_pais = models.CharField("código do país (BACEN)", max_length=4, default="1058")
    telefone = models.CharField(max_length=20, blank=True)
    email = models.EmailField("e-mail", blank=True)

    class Meta:
        abstract = True


class Empresa(Endereco):
    """Empresa emitente (Secco, Comercial R4...)."""

    REGIMES = [("1", "Simples Nacional"), ("2", "Simples Nacional - excesso"), ("3", "Regime normal")]

    razao_social = models.CharField("razão social", max_length=120)
    nome_fantasia = models.CharField(max_length=120, blank=True)
    cnpj = models.CharField("CNPJ", max_length=18, unique=True)
    inscricao_estadual = models.CharField("inscrição estadual", max_length=20)
    inscricao_municipal = models.CharField("inscrição municipal", max_length=20, blank=True)
    crt = models.CharField("regime tributário (CRT)", max_length=1, choices=REGIMES, default="3")
    serie_nfe = models.PositiveIntegerField("série da NF-e", default=2)
    proximo_numero_nfe = models.PositiveIntegerField("próximo número da NF-e (produção)", default=1)
    proximo_numero_homologacao = models.PositiveIntegerField(
        "próximo número em homologação", default=1, help_text="Numeração separada para as notas de teste."
    )
    ativa = models.BooleanField(default=True)

    class Meta:
        verbose_name = "empresa"
        ordering = ["razao_social"]

    def __str__(self):
        return self.nome_fantasia or self.razao_social

    def clean(self):
        if not cnpj_valido(self.cnpj):
            raise ValidationError({"cnpj": "CNPJ inválido."})
        self.cnpj = so_digitos(self.cnpj)


class Participante(Endereco):
    """Cliente, fornecedor ou transportadora."""

    PESSOAS = [("J", "Pessoa jurídica"), ("F", "Pessoa física"), ("E", "Estrangeiro")]
    INDICADORES_IE = [
        ("1", "1 - Contribuinte do ICMS"),
        ("2", "2 - Contribuinte isento"),
        ("9", "9 - Não contribuinte"),
    ]

    empresa = models.ForeignKey(Empresa, on_delete=models.PROTECT, related_name="participantes")
    pessoa = models.CharField(max_length=1, choices=PESSOAS, default="J")
    nome = models.CharField("nome / razão social", max_length=120)
    nome_fantasia = models.CharField(max_length=120, blank=True)
    documento = models.CharField("CNPJ / CPF / ID estrangeiro", max_length=20, blank=True)
    inscricao_estadual = models.CharField("inscrição estadual", max_length=20, blank=True)
    indicador_ie = models.CharField("indicador da IE", max_length=1, choices=INDICADORES_IE, default="1")
    cliente = models.BooleanField(default=True)
    fornecedor = models.BooleanField(default=False)
    transportadora = models.BooleanField(default=False)
    consumidor_final = models.BooleanField(
        "consumidor final",
        default=True,
        help_text="Compra para uso próprio (soma o IPI na base do ICMS). Locadoras de máquinas costumam ser.",
    )
    observacoes = models.TextField("observações", blank=True)
    ativo = models.BooleanField(default=True)

    class Meta:
        verbose_name = "empresa ou pessoa"
        verbose_name_plural = "empresas e pessoas"
        ordering = ["nome"]
        constraints = [
            models.UniqueConstraint(
                fields=["empresa", "documento"],
                condition=~models.Q(documento=""),
                name="participante_documento_unico_por_empresa",
            )
        ]

    def __str__(self):
        return f"{self.nome} ({self.uf})"

    @property
    def contribuinte(self) -> bool:
        return self.indicador_ie == "1"

    def clean(self):
        if self.pessoa == "J":
            if not cnpj_valido(self.documento):
                raise ValidationError({"documento": "CNPJ inválido."})
            self.documento = so_digitos(self.documento)
        elif self.pessoa == "F":
            if not cpf_valido(self.documento):
                raise ValidationError({"documento": "CPF inválido."})
            self.documento = so_digitos(self.documento)
            if self.indicador_ie == "1" and not self.inscricao_estadual:
                self.indicador_ie = "9"
        if self.indicador_ie == "1" and not self.inscricao_estadual:
            raise ValidationError({"inscricao_estadual": "Contribuinte do ICMS precisa da inscrição estadual."})


class Produto(models.Model):
    empresa = models.ForeignKey(Empresa, on_delete=models.PROTECT, related_name="produtos")
    codigo = models.CharField("código", max_length=60)
    descricao = models.CharField("descrição", max_length=120)
    ncm = models.CharField("NCM", max_length=10)
    cest = models.CharField("CEST", max_length=9, blank=True)
    gtin = models.CharField("GTIN / código de barras", max_length=14, blank=True, default="")
    unidade = models.CharField(max_length=6, default="PC")
    origem = models.CharField(max_length=1, choices=ORIGENS, default="1")
    aliquota_ipi = models.DecimalField("alíquota do IPI (%)", max_digits=5, decimal_places=2, default=0)
    preco_venda = models.DecimalField("preço de venda", max_digits=14, decimal_places=4, default=0)
    custo_medio = models.DecimalField("custo médio", max_digits=14, decimal_places=4, default=0)
    peso_liquido = models.DecimalField("peso líquido (kg)", max_digits=12, decimal_places=4, default=0)
    peso_bruto = models.DecimalField("peso bruto (kg)", max_digits=12, decimal_places=4, default=0)
    informacoes_adicionais = models.TextField(
        "informações adicionais do item", blank=True, help_text="Vai no campo infAdProd de cada nota."
    )
    ativo = models.BooleanField(default=True)

    class Meta:
        verbose_name = "produto"
        ordering = ["codigo"]
        constraints = [models.UniqueConstraint(fields=["empresa", "codigo"], name="produto_codigo_unico_por_empresa")]

    def __str__(self):
        return f"{self.codigo} - {self.descricao}"

    def clean(self):
        ncm = so_digitos(self.ncm)
        if len(ncm) != 8:
            raise ValidationError({"ncm": "O NCM tem 8 dígitos."})
        self.ncm = ncm
        if self.cest:
            self.cest = so_digitos(self.cest)
