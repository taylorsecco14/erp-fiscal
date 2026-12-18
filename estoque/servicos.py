"""Movimenta o estoque e mantém o custo médio dos produtos."""

from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import Sum

from cadastros.models import Produto
from fiscal.models import NotaFiscal

from .models import MovimentoEstoque

ZERO = Decimal("0")
QUATRO_CASAS = Decimal("0.0001")


def saldo(produto: Produto) -> Decimal:
    return produto.movimentos.aggregate(t=Sum("quantidade"))["t"] or ZERO


def _atualizar_custo_medio(produto: Produto, quantidade: Decimal, custo: Decimal) -> None:
    """Custo médio ponderado: só entradas com custo mexem nele."""
    if quantidade <= 0 or custo <= 0:
        return
    anterior = saldo(produto)
    if anterior <= 0:
        novo = custo
    else:
        novo = (anterior * produto.custo_medio + quantidade * custo) / (anterior + quantidade)
    produto.custo_medio = novo.quantize(QUATRO_CASAS, ROUND_HALF_UP)
    produto.save(update_fields=["custo_medio"])


@transaction.atomic
def registrar(movimento: MovimentoEstoque) -> MovimentoEstoque:
    """Grava um movimento atualizando antes o custo médio (o saldo usado é o de antes do movimento)."""
    produto = Produto.objects.select_for_update().get(pk=movimento.produto_id)
    if movimento.quantidade > 0 and movimento.custo_unitario > 0:
        _atualizar_custo_medio(produto, movimento.quantidade, movimento.custo_unitario)
    elif not movimento.custo_unitario:
        movimento.custo_unitario = produto.custo_medio
    movimento.empresa_id = movimento.empresa_id or produto.empresa_id
    movimento.save()
    return movimento


def custo_de_entrada(item) -> Decimal:
    """Custo unitário de uma entrada por importação.

    Considera produto + II + despesas (Siscomex etc.) + frete + seguro - desconto. IPI, PIS,
    COFINS e ICMS ficam fora por serem recuperáveis no Lucro Real (confirmar com o contador).
    """
    total = (
        item.valor_produtos + item.ii_valor + item.valor_outras + item.valor_frete + item.valor_seguro
        - item.valor_desconto
    )
    return (total / item.quantidade).quantize(QUATRO_CASAS, ROUND_HALF_UP) if item.quantidade else ZERO


@transaction.atomic
def movimentar_nota(nota: NotaFiscal) -> list[MovimentoEstoque]:
    """Lança no estoque os itens de uma nota autorizada. Rodar de novo não duplica."""
    if nota.status != NotaFiscal.Status.AUTORIZADA:
        return []
    if nota.movimentos_estoque.exists():
        return []
    entrada = nota.operacao.tipo == "0"
    movimentos = []
    for item in nota.itens.select_related("produto"):
        if not item.produto_id or not item.quantidade:
            continue
        if entrada:
            custo = custo_de_entrada(item) if nota.operacao.importacao else ZERO
            mov = MovimentoEstoque(
                produto=item.produto, tipo=MovimentoEstoque.Tipo.ENTRADA_NOTA, quantidade=item.quantidade,
                custo_unitario=custo,
            )
        else:
            mov = MovimentoEstoque(
                produto=item.produto, tipo=MovimentoEstoque.Tipo.SAIDA_NOTA, quantidade=-item.quantidade,
            )
        mov.empresa = nota.empresa
        mov.nota = nota
        mov.item_nota = item
        mov.data = nota.data_emissao or mov.data
        mov.observacao = str(nota)
        movimentos.append(registrar(mov))
    return movimentos


@transaction.atomic
def estornar_nota(nota: NotaFiscal) -> list[MovimentoEstoque]:
    """Desfaz no estoque os movimentos de uma nota cancelada. Rodar de novo não duplica."""
    if nota.movimentos_estoque.filter(tipo=MovimentoEstoque.Tipo.ESTORNO).exists():
        return []
    estornos = []
    for original in nota.movimentos_estoque.exclude(tipo=MovimentoEstoque.Tipo.ESTORNO):
        estornos.append(
            MovimentoEstoque.objects.create(
                empresa=original.empresa, produto=original.produto, tipo=MovimentoEstoque.Tipo.ESTORNO,
                quantidade=-original.quantidade, custo_unitario=original.custo_unitario, nota=nota,
                item_nota=original.item_nota, observacao=f"Cancelamento da {nota}",
            )
        )
    return estornos


def ao_autorizar(sender, nota, **kwargs):
    with transaction.atomic():
        movimentar_nota(nota)


def ao_cancelar(sender, nota, **kwargs):
    with transaction.atomic():
        estornar_nota(nota)
