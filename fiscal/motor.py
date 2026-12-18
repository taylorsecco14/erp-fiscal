"""Motor de cálculo de impostos da NF-e.

Python puro (sem Django), para poder ser testado isoladamente contra notas reais.
Todos os valores são Decimal e arredondados para 2 casas com ROUND_HALF_UP.

Regras reproduzidas a partir de notas autorizadas da Secco (ver fiscal/tests):

Venda (5102, 6102, 6108):
    vProd           = quantidade x valor unitário
    IPI             = vProd x alíquota do produto                    (CST 50)
    base ICMS       = vProd + frete + seguro + outras - desconto
                      (+ IPI quando o destinatário é consumidor final)
    ICMS            = base ICMS x alíquota (interna ou interestadual)
    crédito presumido (TTD SC) = base ICMS x % do benefício (só onde a regra mandar)
    base PIS/COFINS = vProd - ICMS                                   (exclusão do ICMS)
    base IBS/CBS    = vProd - ICMS - PIS - COFINS
    DIFAL           = base ICMS x (alíq. interna destino - alíq. interestadual),
                      só para não contribuinte em outra UF (base única)
    vNF             = vProd + IPI + frete + seguro + outras - desconto

Importação (3102): II, IPI, PIS e COFINS vêm prontos da DI/DUIMP (não recalcula).
    vNF             = vProd + II + IPI + PIS + COFINS + outras (taxa Siscomex rateada)
    base ICMS       = (II.vBC + II + IPI + PIS + COFINS + outras) / (1 - alíq. ICMS)
    ICMS da operação = base x alíquota; diferido conforme % de diferimento
    base IBS/CBS    = base PIS/COFINS da DI + II + PIS + COFINS + outras
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

ZERO = Decimal("0")
CEM = Decimal("100")
CENTAVO = Decimal("0.01")

# Origens que, em operação interestadual, usam a alíquota de 4% (Resolução do Senado 13/2012).
ORIGENS_IMPORTADAS = {"1", "2", "3", "8"}

# UFs do Sul e Sudeste, exceto Espírito Santo (regra das alíquotas de 7% e 12%).
SUL_SUDESTE_SEM_ES = {"PR", "RS", "SC", "MG", "RJ", "SP"}


def dinheiro(valor) -> Decimal:
    """Arredonda para centavos, meio para cima."""
    return Decimal(valor).quantize(CENTAVO, rounding=ROUND_HALF_UP)


def pct(base: Decimal, aliquota: Decimal) -> Decimal:
    """Aplica uma alíquota em % sobre uma base e arredonda para centavos."""
    return dinheiro(base * aliquota / CEM)


class ErroFiscal(ValueError):
    """Falta um dado para calcular a nota com segurança."""


def aliquota_interestadual(uf_origem: str, uf_destino: str, origem_mercadoria: str) -> Decimal:
    if str(origem_mercadoria) in ORIGENS_IMPORTADAS:
        return Decimal("4")
    if uf_origem in SUL_SUDESTE_SEM_ES and uf_destino not in SUL_SUDESTE_SEM_ES:
        return Decimal("7")
    return Decimal("12")


@dataclass
class RegraOperacao:
    """Como tributar uma operação (equivale à 'parametrização por operação')."""

    cfop_dentro_uf: str
    cfop_fora_uf: str
    icms_cst: str = "00"
    ipi_cst: str = "50"
    pis_cst: str = "01"
    pis_aliquota: Decimal = Decimal("1.65")
    cofins_cst: str = "01"
    cofins_aliquota: Decimal = Decimal("7.60")
    excluir_icms_base_pis_cofins: bool = True
    ibs_cbs_cst: str = "000"
    ibs_cbs_classificacao: str = "000001"
    cbs_aliquota: Decimal = Decimal("0.90")
    ibs_uf_aliquota: Decimal = Decimal("0.10")
    ibs_municipio_aliquota: Decimal = Decimal("0.00")
    credito_presumido_codigo: str = ""
    credito_presumido_aliquota: Decimal = ZERO
    credito_presumido_so_dentro_uf: bool = True
    credito_presumido_ncms: tuple[str, ...] = ()  # vazio = todos os NCMs


@dataclass
class ItemVenda:
    ncm: str
    quantidade: Decimal
    valor_unitario: Decimal
    aliquota_ipi: Decimal = ZERO
    origem: str = "1"
    cest: str = ""
    frete: Decimal = ZERO
    seguro: Decimal = ZERO
    outras_despesas: Decimal = ZERO
    desconto: Decimal = ZERO


@dataclass
class Destino:
    uf: str
    contribuinte: bool  # indIEDest = 1
    consumidor_final: bool  # indFinal = 1


@dataclass
class ResultadoItem:
    cfop: str
    valor_produtos: Decimal
    ipi_base: Decimal
    ipi_aliquota: Decimal
    ipi_valor: Decimal
    icms_base: Decimal
    icms_aliquota: Decimal
    icms_valor: Decimal
    pis_base: Decimal
    pis_valor: Decimal
    cofins_base: Decimal
    cofins_valor: Decimal
    ibs_cbs_base: Decimal
    cbs_valor: Decimal
    ibs_uf_valor: Decimal
    ibs_municipio_valor: Decimal
    credito_presumido_codigo: str = ""
    credito_presumido_aliquota: Decimal = ZERO
    credito_presumido_valor: Decimal = ZERO
    difal_base: Decimal = ZERO
    difal_aliquota_destino: Decimal = ZERO
    difal_valor: Decimal = ZERO
    frete: Decimal = ZERO
    seguro: Decimal = ZERO
    outras_despesas: Decimal = ZERO
    desconto: Decimal = ZERO
    # Só na importação
    ii_base: Decimal = ZERO
    ii_valor: Decimal = ZERO
    icms_operacao: Decimal = ZERO
    icms_diferido: Decimal = ZERO
    icms_percentual_diferimento: Decimal = ZERO

    @property
    def ibs_valor(self) -> Decimal:
        return self.ibs_uf_valor + self.ibs_municipio_valor


@dataclass
class Totais:
    valor_produtos: Decimal = ZERO
    frete: Decimal = ZERO
    seguro: Decimal = ZERO
    desconto: Decimal = ZERO
    outras_despesas: Decimal = ZERO
    ii: Decimal = ZERO
    ipi: Decimal = ZERO
    icms_base: Decimal = ZERO
    icms: Decimal = ZERO
    pis: Decimal = ZERO
    cofins: Decimal = ZERO
    ibs_cbs_base: Decimal = ZERO
    cbs: Decimal = ZERO
    ibs_uf: Decimal = ZERO
    ibs_municipio: Decimal = ZERO
    difal: Decimal = ZERO
    credito_presumido: Decimal = ZERO
    valor_nota: Decimal = ZERO

    @property
    def ibs(self) -> Decimal:
        return self.ibs_uf + self.ibs_municipio


@dataclass
class ResultadoNota:
    itens: list[ResultadoItem]
    totais: Totais
    observacoes: list[str] = field(default_factory=list)


def _regra_credito_presumido_aplica(regra: RegraOperacao, item: ItemVenda, dentro_uf: bool) -> bool:
    if not regra.credito_presumido_codigo or regra.credito_presumido_aliquota <= 0:
        return False
    if regra.credito_presumido_so_dentro_uf and not dentro_uf:
        return False
    if regra.credito_presumido_ncms:
        return any(item.ncm.replace(".", "").startswith(n.replace(".", "")) for n in regra.credito_presumido_ncms)
    return True


def calcular_item_venda(
    item: ItemVenda,
    regra: RegraOperacao,
    uf_emitente: str,
    destino: Destino,
    aliquota_interna_origem: Decimal,
    aliquota_interna_destino: Decimal | None = None,
) -> ResultadoItem:
    dentro_uf = destino.uf == uf_emitente
    valor_produtos = dinheiro(item.quantidade * item.valor_unitario)
    acessorias = item.frete + item.seguro + item.outras_despesas - item.desconto

    ipi_base = valor_produtos + acessorias
    ipi_valor = pct(ipi_base, item.aliquota_ipi)

    icms_base = valor_produtos + acessorias
    if destino.consumidor_final:
        icms_base += ipi_valor
    if dentro_uf:
        icms_aliquota = aliquota_interna_origem
    else:
        icms_aliquota = aliquota_interestadual(uf_emitente, destino.uf, item.origem)
    icms_valor = pct(icms_base, icms_aliquota)

    piscofins_base = valor_produtos - (icms_valor if regra.excluir_icms_base_pis_cofins else ZERO)
    pis_valor = pct(piscofins_base, regra.pis_aliquota)
    cofins_valor = pct(piscofins_base, regra.cofins_aliquota)

    ibs_cbs_base = valor_produtos - icms_valor - pis_valor - cofins_valor
    resultado = ResultadoItem(
        cfop=regra.cfop_dentro_uf if dentro_uf else regra.cfop_fora_uf,
        valor_produtos=valor_produtos,
        ipi_base=ipi_base,
        ipi_aliquota=item.aliquota_ipi,
        ipi_valor=ipi_valor,
        icms_base=icms_base,
        icms_aliquota=icms_aliquota,
        icms_valor=icms_valor,
        pis_base=piscofins_base,
        pis_valor=pis_valor,
        cofins_base=piscofins_base,
        cofins_valor=cofins_valor,
        ibs_cbs_base=ibs_cbs_base,
        cbs_valor=pct(ibs_cbs_base, regra.cbs_aliquota),
        ibs_uf_valor=pct(ibs_cbs_base, regra.ibs_uf_aliquota),
        ibs_municipio_valor=pct(ibs_cbs_base, regra.ibs_municipio_aliquota),
        frete=item.frete,
        seguro=item.seguro,
        outras_despesas=item.outras_despesas,
        desconto=item.desconto,
    )

    if _regra_credito_presumido_aplica(regra, item, dentro_uf):
        resultado.credito_presumido_codigo = regra.credito_presumido_codigo
        resultado.credito_presumido_aliquota = regra.credito_presumido_aliquota
        resultado.credito_presumido_valor = pct(icms_base, regra.credito_presumido_aliquota)

    # DIFAL: venda interestadual para consumidor final não contribuinte (EC 87/2015), base única.
    if not dentro_uf and destino.consumidor_final and not destino.contribuinte:
        if aliquota_interna_destino is None:
            raise ErroFiscal(
                f"Falta a alíquota interna de ICMS de {destino.uf} para calcular o DIFAL. "
                "Cadastre em Alíquotas de ICMS por UF."
            )
        resultado.difal_base = icms_base
        resultado.difal_aliquota_destino = aliquota_interna_destino
        resultado.difal_valor = pct(icms_base, max(aliquota_interna_destino - icms_aliquota, ZERO))

    return resultado


def totalizar(itens: list[ResultadoItem]) -> Totais:
    t = Totais()
    for i in itens:
        t.valor_produtos += i.valor_produtos
        t.frete += i.frete
        t.seguro += i.seguro
        t.desconto += i.desconto
        t.outras_despesas += i.outras_despesas
        t.ii += i.ii_valor
        t.ipi += i.ipi_valor
        t.icms_base += i.icms_base
        t.icms += i.icms_valor
        t.pis += i.pis_valor
        t.cofins += i.cofins_valor
        t.ibs_cbs_base += i.ibs_cbs_base
        t.cbs += i.cbs_valor
        t.ibs_uf += i.ibs_uf_valor
        t.ibs_municipio += i.ibs_municipio_valor
        t.difal += i.difal_valor
        t.credito_presumido += i.credito_presumido_valor
    return t


def calcular_venda(
    itens: list[ItemVenda],
    regra: RegraOperacao,
    uf_emitente: str,
    destino: Destino,
    aliquota_interna_origem: Decimal,
    aliquota_interna_destino: Decimal | None = None,
) -> ResultadoNota:
    if not itens:
        raise ErroFiscal("A nota precisa de pelo menos um item.")
    resultados = [
        calcular_item_venda(i, regra, uf_emitente, destino, aliquota_interna_origem, aliquota_interna_destino)
        for i in itens
    ]
    t = totalizar(resultados)
    t.valor_nota = t.valor_produtos + t.ipi + t.frete + t.seguro + t.outras_despesas - t.desconto
    obs = []
    if t.credito_presumido:
        obs.append(f"Valor de ICMS credito presumido: R$ {formatar_brl(t.credito_presumido)}")
    if t.difal:
        obs.append(
            f"A NF-e recolheu R$ 0,00 referentes ao Fundo de Combate a Pobreza e R$ {formatar_brl(t.difal)} "
            f"referentes ao ICMS para a UF destino ({destino.uf}), e R$ 0,00 referentes ao ICMS da UF de origem "
            f"({uf_emitente})"
        )
    return ResultadoNota(itens=resultados, totais=t, observacoes=obs)


# ---------------------------------------------------------------------------
# Importação


@dataclass
class ItemImportacao:
    """Um item da DI/DUIMP já com os tributos federais rateados pela Receita."""

    ncm: str
    quantidade: Decimal
    valor_unitario: Decimal
    ii_base: Decimal  # valor aduaneiro do item
    ii_valor: Decimal
    ipi_aliquota: Decimal
    ipi_valor: Decimal
    pis_aliquota: Decimal
    pis_valor: Decimal
    cofins_aliquota: Decimal
    cofins_valor: Decimal
    outras_despesas: Decimal = ZERO  # taxa Siscomex, AFRMM etc. já rateados
    origem: str = "1"
    pis_cofins_base: Decimal | None = None  # base de PIS/COFINS da DI; se vazia, usa o valor aduaneiro

    @property
    def base_pis_cofins(self) -> Decimal:
        return self.ii_base if self.pis_cofins_base is None else self.pis_cofins_base


@dataclass
class RegraImportacao:
    cfop: str = "3102"
    icms_cst: str = "51"
    icms_aliquota: Decimal = Decimal("12")
    icms_percentual_diferimento: Decimal = Decimal("100")
    beneficio_fiscal: str = "SC830015"
    ibs_cbs_cst: str = "000"
    ibs_cbs_classificacao: str = "000001"
    cbs_aliquota: Decimal = Decimal("0.90")
    ibs_uf_aliquota: Decimal = Decimal("0.10")
    ibs_municipio_aliquota: Decimal = Decimal("0.00")


def calcular_item_importacao(item: ItemImportacao, regra: RegraImportacao) -> ResultadoItem:
    valor_produtos = dinheiro(item.quantidade * item.valor_unitario)
    tributos = item.ii_valor + item.ipi_valor + item.pis_valor + item.cofins_valor + item.outras_despesas
    icms_base = dinheiro((item.ii_base + tributos) / (1 - regra.icms_aliquota / CEM))
    icms_operacao = pct(icms_base, regra.icms_aliquota)
    icms_diferido = pct(icms_operacao, regra.icms_percentual_diferimento)
    ibs_cbs_base = item.base_pis_cofins + item.ii_valor + item.pis_valor + item.cofins_valor + item.outras_despesas
    return ResultadoItem(
        cfop=regra.cfop,
        valor_produtos=valor_produtos,
        ipi_base=item.ii_base + item.ii_valor,
        ipi_aliquota=item.ipi_aliquota,
        ipi_valor=item.ipi_valor,
        icms_base=icms_base,
        icms_aliquota=regra.icms_aliquota,
        icms_valor=icms_operacao - icms_diferido,
        pis_base=item.base_pis_cofins,
        pis_valor=item.pis_valor,
        cofins_base=item.base_pis_cofins,
        cofins_valor=item.cofins_valor,
        ibs_cbs_base=ibs_cbs_base,
        cbs_valor=pct(ibs_cbs_base, regra.cbs_aliquota),
        ibs_uf_valor=pct(ibs_cbs_base, regra.ibs_uf_aliquota),
        ibs_municipio_valor=pct(ibs_cbs_base, regra.ibs_municipio_aliquota),
        outras_despesas=item.outras_despesas,
        ii_base=item.ii_base,
        ii_valor=item.ii_valor,
        icms_operacao=icms_operacao,
        icms_diferido=icms_diferido,
        icms_percentual_diferimento=regra.icms_percentual_diferimento,
    )


def calcular_importacao(itens: list[ItemImportacao], regra: RegraImportacao) -> ResultadoNota:
    if not itens:
        raise ErroFiscal("A nota precisa de pelo menos um item.")
    resultados = [calcular_item_importacao(i, regra) for i in itens]
    t = totalizar(resultados)
    t.valor_nota = t.valor_produtos + t.ii + t.ipi + t.pis + t.cofins + t.outras_despesas
    return ResultadoNota(itens=resultados, totais=t)


def formatar_brl(valor: Decimal) -> str:
    texto = f"{dinheiro(valor):,.2f}"
    return texto.replace(",", "X").replace(".", ",").replace("X", ".")
