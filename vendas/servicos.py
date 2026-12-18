"""Pedido de venda: numeração, totais e geração da NF-e."""

from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import Max

from financeiro.servicos import dias_da_condicao
from fiscal.models import ItemNota, NotaFiscal
from fiscal.motor import ErroFiscal
from fiscal.servicos import calcular_nota

from .models import PedidoVenda

CENTAVO = Decimal("0.01")


def proximo_numero(empresa) -> int:
    return (PedidoVenda.objects.filter(empresa=empresa).aggregate(m=Max("numero"))["m"] or 0) + 1


def atualizar_totais(pedido: PedidoVenda) -> None:
    itens = list(pedido.itens.all())
    pedido.valor_produtos = sum((i.valor_bruto for i in itens), Decimal("0"))
    pedido.valor_desconto = sum((i.desconto for i in itens), Decimal("0"))
    pedido.valor_total = pedido.valor_produtos - pedido.valor_desconto + pedido.valor_frete
    pedido.save(update_fields=["valor_produtos", "valor_desconto", "valor_total"])


def ratear(total: Decimal, pesos: list[Decimal]) -> list[Decimal]:
    """Divide um valor proporcionalmente; o último item fica com a sobra dos centavos."""
    if not pesos:
        return []
    soma = sum(pesos)
    if not total or not soma:
        return [Decimal("0")] * len(pesos)
    partes = [(total * p / soma).quantize(CENTAVO, ROUND_HALF_UP) for p in pesos[:-1]]
    return partes + [total - sum(partes)]


@transaction.atomic
def gerar_nota(pedido: PedidoVenda) -> NotaFiscal:
    """Cria a NF-e (em digitação, já calculada) a partir do pedido. Ela ainda precisa ser transmitida."""
    pedido = PedidoVenda.objects.select_for_update().get(pk=pedido.pk)
    if pedido.status == PedidoVenda.Status.CANCELADO:
        raise ErroFiscal("Pedido cancelado não gera nota.")
    if pedido.nota_id and pedido.nota.status != NotaFiscal.Status.CANCELADA:
        raise ErroFiscal(f"Este pedido já tem a {pedido.nota}.")
    itens = list(pedido.itens.select_related("produto"))
    if not itens:
        raise ErroFiscal("O pedido não tem itens.")

    a_prazo = any(d > 0 for d in dias_da_condicao(pedido.condicao_pagamento))
    nota = NotaFiscal.objects.create(
        empresa=pedido.empresa,
        operacao=pedido.operacao,
        destinatario=pedido.cliente,
        consumidor_final=pedido.cliente.consumidor_final,
        indicador_pagamento="1" if a_prazo else "0",
        forma_pagamento=pedido.forma_pagamento,
        modalidade_frete=pedido.modalidade_frete,
        transportadora=pedido.transportadora,
        volumes=pedido.volumes,
        especie=pedido.especie,
        peso_liquido=pedido.peso_liquido,
        peso_bruto=pedido.peso_bruto,
        observacoes=pedido.observacoes,
        referencia_pedido=f"Pedido {pedido.numero}" + (f" / {pedido.pedido_cliente}" if pedido.pedido_cliente else ""),
    )
    fretes = ratear(pedido.valor_frete, [i.valor_bruto for i in itens])
    for ordem, (item, frete) in enumerate(zip(itens, fretes), start=1):
        ItemNota.objects.create(
            nota=nota, produto=item.produto, ordem=ordem, quantidade=item.quantidade,
            valor_unitario=item.valor_unitario, valor_desconto=item.desconto, valor_frete=frete,
        )
    calcular_nota(nota)
    pedido.nota = nota
    pedido.status = PedidoVenda.Status.FATURADO
    pedido.save(update_fields=["nota", "status"])
    return nota
