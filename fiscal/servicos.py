"""Liga o banco de dados ao motor de cálculo."""

from decimal import Decimal

from django.db import transaction

from . import motor
from .models import AliquotaUF, ItemNota, NotaFiscal


def _aliquota_interna(uf: str) -> Decimal | None:
    registro = AliquotaUF.objects.filter(uf=uf).first()
    return registro.aliquota_interna if registro else None


def regra_da_operacao(operacao) -> motor.RegraOperacao:
    return motor.RegraOperacao(
        cfop_dentro_uf=operacao.cfop_dentro_uf,
        cfop_fora_uf=operacao.cfop_fora_uf or operacao.cfop_dentro_uf,
        icms_cst=operacao.icms_cst,
        ipi_cst=operacao.ipi_cst,
        pis_cst=operacao.pis_cst,
        pis_aliquota=operacao.pis_aliquota,
        cofins_cst=operacao.cofins_cst,
        cofins_aliquota=operacao.cofins_aliquota,
        excluir_icms_base_pis_cofins=operacao.excluir_icms_base_pis_cofins,
        ibs_cbs_cst=operacao.ibs_cbs_cst,
        ibs_cbs_classificacao=operacao.ibs_cbs_classificacao,
        cbs_aliquota=operacao.cbs_aliquota,
        ibs_uf_aliquota=operacao.ibs_uf_aliquota,
        ibs_municipio_aliquota=operacao.ibs_municipio_aliquota,
        credito_presumido_codigo=operacao.credito_presumido_codigo,
        credito_presumido_aliquota=operacao.credito_presumido_aliquota,
        credito_presumido_so_dentro_uf=operacao.credito_presumido_so_dentro_uf,
        credito_presumido_ncms=operacao.lista_ncms_credito,
    )


def regra_de_importacao(operacao) -> motor.RegraImportacao:
    return motor.RegraImportacao(
        cfop=operacao.cfop_dentro_uf,
        icms_cst=operacao.icms_cst,
        icms_aliquota=operacao.icms_aliquota_importacao,
        icms_percentual_diferimento=operacao.icms_diferimento,
        beneficio_fiscal=operacao.beneficio_fiscal,
        ibs_cbs_cst=operacao.ibs_cbs_cst,
        ibs_cbs_classificacao=operacao.ibs_cbs_classificacao,
        cbs_aliquota=operacao.cbs_aliquota,
        ibs_uf_aliquota=operacao.ibs_uf_aliquota,
        ibs_municipio_aliquota=operacao.ibs_municipio_aliquota,
    )


@transaction.atomic
def calcular_nota(nota: NotaFiscal) -> motor.ResultadoNota:
    """Recalcula todos os impostos e totais da nota e grava no banco."""
    if not nota.editavel:
        raise motor.ErroFiscal("Só dá para recalcular nota em digitação ou rejeitada.")
    itens = list(nota.itens.all())
    operacao = nota.operacao

    if operacao.importacao:
        entrada = [
            motor.ItemImportacao(
                ncm=i.ncm,
                quantidade=i.quantidade,
                valor_unitario=i.valor_unitario,
                ii_base=i.ii_base,
                ii_valor=i.ii_valor,
                ipi_aliquota=i.aliquota_ipi or Decimal("0"),
                ipi_valor=i.ipi_valor_di,
                pis_aliquota=i.pis_aliquota_di,
                pis_valor=i.pis_valor_di,
                cofins_aliquota=i.cofins_aliquota_di,
                cofins_valor=i.cofins_valor_di,
                outras_despesas=i.valor_outras,
                origem=i.origem or "1",
                pis_cofins_base=i.pis_cofins_base_di or None,
            )
            for i in itens
        ]
        resultado = motor.calcular_importacao(entrada, regra_de_importacao(operacao))
    else:
        uf_emitente = nota.empresa.uf
        aliquota_origem = _aliquota_interna(uf_emitente)
        if aliquota_origem is None:
            raise motor.ErroFiscal(f"Cadastre a alíquota interna de ICMS de {uf_emitente}.")
        destino = motor.Destino(
            uf=nota.destinatario.uf,
            contribuinte=nota.destinatario.contribuinte,
            consumidor_final=nota.consumidor_final,
        )
        entrada = [
            motor.ItemVenda(
                ncm=i.ncm,
                quantidade=i.quantidade,
                valor_unitario=i.valor_unitario,
                aliquota_ipi=i.aliquota_ipi or Decimal("0"),
                origem=i.origem or "0",
                cest=i.cest,
                frete=i.valor_frete,
                seguro=i.valor_seguro,
                outras_despesas=i.valor_outras,
                desconto=i.valor_desconto,
            )
            for i in itens
        ]
        resultado = motor.calcular_venda(
            entrada,
            regra_da_operacao(operacao),
            uf_emitente,
            destino,
            aliquota_origem,
            _aliquota_interna(destino.uf),
        )

    for item, r in zip(itens, resultado.itens):
        _gravar_item(item, r)
    _gravar_totais(nota, resultado)
    return resultado


def _gravar_item(item: ItemNota, r: motor.ResultadoItem) -> None:
    item.cfop = r.cfop
    item.valor_produtos = r.valor_produtos
    item.base_ipi = r.ipi_base
    item.valor_ipi = r.ipi_valor
    item.base_icms = r.icms_base
    item.aliquota_icms = r.icms_aliquota
    item.valor_icms = r.icms_valor
    item.valor_icms_operacao = r.icms_operacao
    item.valor_icms_diferido = r.icms_diferido
    item.base_pis_cofins = r.pis_base
    item.valor_pis = r.pis_valor
    item.valor_cofins = r.cofins_valor
    item.base_ibs_cbs = r.ibs_cbs_base
    item.valor_cbs = r.cbs_valor
    item.valor_ibs_uf = r.ibs_uf_valor
    item.valor_ibs_municipio = r.ibs_municipio_valor
    item.credito_presumido_codigo = r.credito_presumido_codigo
    item.credito_presumido_aliquota = r.credito_presumido_aliquota
    item.valor_credito_presumido = r.credito_presumido_valor
    item.base_difal = r.difal_base
    item.aliquota_interna_destino = r.difal_aliquota_destino
    item.valor_difal = r.difal_valor
    item.save()


def _gravar_totais(nota: NotaFiscal, resultado: motor.ResultadoNota) -> None:
    t = resultado.totais
    nota.valor_produtos = t.valor_produtos
    nota.valor_frete = t.frete
    nota.valor_seguro = t.seguro
    nota.valor_desconto = t.desconto
    nota.valor_outras = t.outras_despesas
    nota.valor_ii = t.ii
    nota.valor_ipi = t.ipi
    nota.base_icms = t.icms_base
    nota.valor_icms = t.icms
    nota.valor_pis = t.pis
    nota.valor_cofins = t.cofins
    nota.base_ibs_cbs = t.ibs_cbs_base
    nota.valor_cbs = t.cbs
    nota.valor_ibs = t.ibs
    nota.valor_difal = t.difal
    nota.valor_credito_presumido = t.credito_presumido
    nota.valor_total = t.valor_nota
    automaticas = "\n".join(resultado.observacoes)
    base = nota.operacao.informacoes_complementares.strip()
    nota.informacoes_complementares = "\n".join(x for x in (base, nota.observacoes.strip(), automaticas) if x)
    nota.save()
