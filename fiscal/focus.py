"""Integração com a API de emissão Focus NFe (https://focusnfe.com.br).

O sistema calcula tudo; a Focus só assina o XML com o certificado A1 da empresa
(cadastrado no painel dela) e transmite à SEFAZ.

Campos conforme a referência oficial: https://campos.focusnfe.com.br/nfe/NotaFiscalXML.html
"""

from __future__ import annotations

from decimal import Decimal

import requests
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from cadastros.models import so_digitos

from .models import CartaCorrecao, Inutilizacao, NotaFiscal
from .motor import ErroFiscal
from .sinais import avisar_mudanca

URLS = {
    "homologacao": "https://homologacao.focusnfe.com.br",
    "producao": "https://api.focusnfe.com.br",
}
NOME_HOMOLOGACAO = "NF-E EMITIDA EM AMBIENTE DE HOMOLOGACAO - SEM VALOR FISCAL"

STATUS_FOCUS = {
    "autorizado": NotaFiscal.Status.AUTORIZADA,
    "cancelado": NotaFiscal.Status.CANCELADA,
    "erro_autorizacao": NotaFiscal.Status.REJEITADA,
    "denegado": NotaFiscal.Status.DENEGADA,
    "processando_autorizacao": NotaFiscal.Status.PROCESSANDO,
}


def _num(valor) -> str:
    """Decimal como texto, sem notação científica."""
    return format(Decimal(valor), "f")


def _destinatario(nota: NotaFiscal, ambiente: str) -> dict:
    d = nota.destinatario
    dados = {
        "nome_destinatario": NOME_HOMOLOGACAO if ambiente == "homologacao" else d.nome,
        "indicador_inscricao_estadual_destinatario": d.indicador_ie,
        "logradouro_destinatario": d.logradouro,
        "numero_destinatario": d.numero or "S/N",
        "bairro_destinatario": d.bairro,
        "municipio_destinatario": d.municipio,
        "uf_destinatario": d.uf,
        "pais_destinatario": d.pais,
        "codigo_pais_destinatario": d.codigo_pais,
    }
    if d.pessoa == "J":
        dados["cnpj_destinatario"] = so_digitos(d.documento)
    elif d.pessoa == "F":
        dados["cpf_destinatario"] = so_digitos(d.documento)
    else:
        dados["id_estrangeiro_destinatario"] = d.documento
    opcionais = {
        "inscricao_estadual_destinatario": so_digitos(d.inscricao_estadual) if d.indicador_ie == "1" else "",
        "complemento_destinatario": d.complemento,
        "codigo_municipio_destinatario": d.codigo_municipio,
        "cep_destinatario": so_digitos(d.cep),
        "telefone_destinatario": so_digitos(d.telefone),
        "email_destinatario": d.email,
    }
    dados.update({k: v for k, v in opcionais.items() if v})
    return dados


def _item(nota: NotaFiscal, item, importacao: bool) -> dict:
    op = nota.operacao
    dados = {
        "numero_item": item.ordem,
        "codigo_produto": item.codigo,
        "descricao": item.descricao,
        "cfop": item.cfop,
        "codigo_ncm": item.ncm,
        "unidade_comercial": item.unidade,
        "quantidade_comercial": _num(item.quantidade),
        "valor_unitario_comercial": _num(item.valor_unitario),
        "unidade_tributavel": item.unidade,
        "quantidade_tributavel": _num(item.quantidade),
        "valor_unitario_tributavel": _num(item.valor_unitario),
        "valor_bruto": _num(item.valor_produtos),
        "codigo_barras_comercial": item.produto.gtin if item.produto_id and item.produto.gtin else "SEM GTIN",
        "codigo_barras_tributavel": item.produto.gtin if item.produto_id and item.produto.gtin else "SEM GTIN",
        "inclui_no_total": 1,
        "icms_origem": item.origem,
        "icms_situacao_tributaria": op.icms_cst,
        "icms_modalidade_base_calculo": 3,
        "icms_base_calculo": _num(item.base_icms),
        "icms_aliquota": _num(item.aliquota_icms),
        "icms_valor": _num(item.valor_icms),
        "ipi_situacao_tributaria": op.ipi_cst,
        "ipi_codigo_enquadramento_legal": "999",
        "ipi_base_calculo": _num(item.base_ipi),
        "ipi_aliquota": _num(item.aliquota_ipi or 0),
        "ipi_valor": _num(item.valor_ipi),
        "pis_situacao_tributaria": op.pis_cst,
        "pis_base_calculo": _num(item.base_pis_cofins),
        "pis_aliquota_porcentual": _num(item.pis_aliquota_di if importacao else op.pis_aliquota),
        "pis_valor": _num(item.valor_pis),
        "cofins_situacao_tributaria": op.cofins_cst,
        "cofins_base_calculo": _num(item.base_pis_cofins),
        "cofins_aliquota_porcentual": _num(item.cofins_aliquota_di if importacao else op.cofins_aliquota),
        "cofins_valor": _num(item.valor_cofins),
        "ibs_cbs_situacao_tributaria": op.ibs_cbs_cst,
        "ibs_cbs_classificacao_tributaria": op.ibs_cbs_classificacao,
        "ibs_cbs_base_calculo": _num(item.base_ibs_cbs),
        "ibs_uf_aliquota": _num(op.ibs_uf_aliquota),
        "ibs_uf_valor": _num(item.valor_ibs_uf),
        "ibs_mun_aliquota": _num(op.ibs_municipio_aliquota),
        "ibs_mun_valor": _num(item.valor_ibs_municipio),
        "ibs_valor_total": _num(item.valor_ibs_uf + item.valor_ibs_municipio),
        "cbs_aliquota": _num(op.cbs_aliquota),
        "cbs_valor": _num(item.valor_cbs),
    }
    for campo, valor in (
        ("valor_frete", item.valor_frete),
        ("valor_seguro", item.valor_seguro),
        ("valor_desconto", item.valor_desconto),
        ("valor_outras_despesas", item.valor_outras),
    ):
        if valor:
            dados[campo] = _num(valor)
    if item.cest:
        dados["cest"] = item.cest
    if item.informacoes_adicionais:
        dados["informacoes_adicionais_item"] = item.informacoes_adicionais[:500]
    if op.beneficio_fiscal:
        dados["codigo_beneficio_fiscal"] = op.beneficio_fiscal
    if op.icms_cst == "51":
        dados.update(
            {
                "icms_reducao_base_calculo": "0.0000",
                "icms_valor_operacao": _num(item.valor_icms_operacao),
                "icms_percentual_diferimento": _num(op.icms_diferimento),
                "icms_valor_diferido": _num(item.valor_icms_diferido),
            }
        )
    if item.valor_credito_presumido:
        dados["infos_credito_presumido"] = [
            {
                "codigo_beneficio_fiscal": item.credito_presumido_codigo,
                "percentual": _num(item.credito_presumido_aliquota),
                "valor": _num(item.valor_credito_presumido),
            }
        ]
    if item.base_difal:
        dados.update(
            {
                "icms_base_calculo_uf_destino": _num(item.base_difal),
                "fcp_base_calculo_uf_destino": _num(item.base_difal),
                "fcp_percentual_uf_destino": "0.00",
                "icms_aliquota_interna_uf_destino": _num(item.aliquota_interna_destino),
                "icms_aliquota_interestadual": _num(item.aliquota_icms),
                "icms_percentual_partilha": "100.00",
                "fcp_valor_uf_destino": "0.00",
                "icms_valor_uf_destino": _num(item.valor_difal),
                "icms_valor_uf_remetente": "0.00",
            }
        )
    if importacao:
        di = nota.declaracao_importacao
        dados.update(
            {
                "ii_base_calculo": _num(item.ii_base),
                "ii_despesas_aduaneiras": "0.00",
                "ii_valor": _num(item.ii_valor),
                "ii_valor_iof": "0.00",
                "documentos_importacao": [
                    {
                        "numero": di.numero,
                        "data_registro": di.data_registro.isoformat(),
                        "local_desembaraco_aduaneiro": di.local_desembaraco,
                        "uf_desembaraco_aduaneiro": di.uf_desembaraco,
                        "data_desembaraco_aduaneiro": di.data_desembaraco.isoformat(),
                        "via_transporte": di.via_transporte,
                        "valor_afrmm": _num(di.valor_afrmm),
                        "forma_intermedio": di.forma_intermedio,
                        "codigo_exportador": di.codigo_exportador or "1",
                        "adicoes": [
                            {
                                "numero": item.adicao_numero or 1,
                                "numero_sequencial_item": item.adicao_sequencial or item.ordem,
                                "codigo_fabricante_estrangeiro": item.codigo_fabricante or "1",
                            }
                        ],
                    }
                ],
            }
        )
    return dados


def montar_payload(nota: NotaFiscal, ambiente: str) -> dict:
    """Monta o JSON de emissão a partir de uma nota já calculada."""
    if not nota.itens.exists():
        raise ErroFiscal("A nota não tem itens.")
    if nota.valor_total <= 0:
        raise ErroFiscal("Calcule os impostos antes de transmitir.")
    op = nota.operacao
    importacao = op.importacao
    if importacao and not hasattr(nota, "declaracao_importacao"):
        raise ErroFiscal("Nota de importação precisa dos dados da DI/DUIMP.")
    uf_destino = nota.destinatario.uf
    if uf_destino == "EX" or importacao:
        local_destino = 3
    elif uf_destino == nota.empresa.uf:
        local_destino = 1
    else:
        local_destino = 2

    payload = {
        "natureza_operacao": op.natureza,
        "data_emissao": (nota.data_emissao or timezone.localtime()).isoformat(timespec="seconds"),
        "tipo_documento": int(op.tipo),
        "finalidade_emissao": int(op.finalidade),
        "local_destino": local_destino,
        "consumidor_final": 1 if nota.consumidor_final else 0,
        "presenca_comprador": int(nota.presenca),
        "cnpj_emitente": so_digitos(nota.empresa.cnpj),
        "serie": nota.serie,
        "numero": nota.numero,
        **_destinatario(nota, ambiente),
        "modalidade_frete": int(nota.modalidade_frete),
        "valor_produtos": _num(nota.valor_produtos),
        "valor_frete": _num(nota.valor_frete),
        "valor_seguro": _num(nota.valor_seguro),
        "valor_desconto": _num(nota.valor_desconto),
        "valor_outras_despesas": _num(nota.valor_outras),
        "valor_ipi": _num(nota.valor_ipi),
        "valor_pis": _num(nota.valor_pis),
        "valor_cofins": _num(nota.valor_cofins),
        "valor_total_ii": _num(nota.valor_ii),
        "icms_base_calculo": _num(nota.base_icms),
        "icms_valor_total": _num(nota.valor_icms),
        "icms_valor_total_uf_destino": _num(nota.valor_difal),
        "fcp_valor_total_uf_destino": "0.00",
        "icms_valor_total_uf_remetente": "0.00",
        "ibs_cbs_base_calculo": _num(nota.base_ibs_cbs),
        "cbs_valor_total": _num(nota.valor_cbs),
        "ibs_valor_total": _num(nota.valor_ibs),
        "valor_total": _num(nota.valor_total),
        "formas_pagamento": [
            {
                "indicador_pagamento": nota.indicador_pagamento,
                "forma_pagamento": nota.forma_pagamento,
                "valor_pagamento": _num(0 if nota.forma_pagamento == "90" else nota.valor_total),
            }
        ],
        "items": [_item(nota, i, importacao) for i in nota.itens.all()],
    }
    if nota.volumes or nota.peso_bruto:
        volume = {"quantidade": nota.volumes, "especie": nota.especie, "marca": nota.marca}
        volume.update({"peso_liquido": _num(nota.peso_liquido), "peso_bruto": _num(nota.peso_bruto)})
        payload["volumes"] = [{k: v for k, v in volume.items() if v not in ("", None)}]
    if nota.transportadora_id:
        t = nota.transportadora
        payload.update(
            {
                "nome_transportador": t.nome,
                "endereco_transportador": f"{t.logradouro}, {t.numero}".strip(", "),
                "municipio_transportador": t.municipio,
                "uf_transportador": t.uf,
            }
        )
        chave = "cnpj_transportador" if t.pessoa == "J" else "cpf_transportador"
        payload[chave] = so_digitos(t.documento)
        if t.inscricao_estadual:
            payload["inscricao_estadual_transportador"] = so_digitos(t.inscricao_estadual)
    if nota.informacoes_complementares:
        payload["informacoes_adicionais_contribuinte"] = nota.informacoes_complementares[:5000]
    return payload


class ClienteFocus:
    def __init__(self, token: str | None = None, ambiente: str | None = None, sessao=None):
        self.token = token if token is not None else settings.FOCUS_NFE_TOKEN
        self.ambiente = ambiente or settings.FOCUS_NFE_AMBIENTE
        if self.ambiente not in URLS:
            raise ErroFiscal(f"Ambiente desconhecido: {self.ambiente}")
        if not self.token:
            raise ErroFiscal("Falta o token da Focus NFe (variável FOCUS_NFE_TOKEN).")
        self.base = URLS[self.ambiente]
        self.http = sessao or requests.Session()
        self.http.auth = (self.token, "")

    def _chamar(self, metodo: str, caminho: str, **kwargs) -> tuple[int, dict]:
        resposta = self.http.request(metodo, f"{self.base}{caminho}", timeout=60, **kwargs)
        try:
            corpo = resposta.json()
        except ValueError:
            corpo = {"mensagem": resposta.text[:500]}
        return resposta.status_code, corpo

    def emitir(self, referencia: str, payload: dict) -> tuple[int, dict]:
        return self._chamar("POST", "/v2/nfe", params={"ref": referencia}, json=payload)

    def consultar(self, referencia: str) -> tuple[int, dict]:
        return self._chamar("GET", f"/v2/nfe/{referencia}", params={"completa": 0})

    def cancelar(self, referencia: str, justificativa: str) -> tuple[int, dict]:
        return self._chamar("DELETE", f"/v2/nfe/{referencia}", json={"justificativa": justificativa})

    def carta_correcao(self, referencia: str, correcao: str) -> tuple[int, dict]:
        return self._chamar("POST", f"/v2/nfe/{referencia}/carta_correcao", json={"correcao": correcao})

    def inutilizar(self, dados: dict) -> tuple[int, dict]:
        return self._chamar("POST", "/v2/nfe/inutilizacao", json=dados)

    def url_arquivo(self, caminho: str) -> str:
        return f"{self.base}{caminho}" if caminho.startswith("/") else caminho

    def baixar(self, caminho: str) -> bytes:
        resposta = self.http.get(f"{self.base}{caminho}", timeout=60)
        resposta.raise_for_status()
        return resposta.content


def _aplicar_retorno(nota: NotaFiscal, corpo: dict) -> None:
    status = STATUS_FOCUS.get(corpo.get("status", ""))
    if status:
        nota.status = status
    nota.chave = (corpo.get("chave_nfe") or nota.chave or "").removeprefix("NFe")
    nota.protocolo = corpo.get("protocolo") or nota.protocolo
    nota.caminho_xml = corpo.get("caminho_xml_nota_fiscal") or nota.caminho_xml
    nota.caminho_danfe = corpo.get("caminho_danfe") or nota.caminho_danfe
    mensagens = [corpo.get("mensagem_sefaz"), corpo.get("mensagem")]
    for erro in corpo.get("erros") or []:
        mensagens.append(f"{erro.get('campo', '')}: {erro.get('mensagem', '')}".strip(": "))
    texto = " | ".join(m for m in mensagens if m)
    if texto:
        nota.mensagem_sefaz = texto


@transaction.atomic
def transmitir(nota: NotaFiscal, cliente: ClienteFocus | None = None) -> NotaFiscal:
    """Numera a nota (se ainda não tiver número) e envia para a SEFAZ."""
    cliente = cliente or ClienteFocus()
    nota = NotaFiscal.objects.select_for_update().get(pk=nota.pk)
    if not nota.editavel:
        raise ErroFiscal(f"A nota está '{nota.get_status_display()}' e não pode ser enviada.")
    if nota.numero is not None and nota.ambiente != cliente.ambiente:
        raise ErroFiscal("Essa nota já foi numerada em outro ambiente. Duplique-a para emitir neste.")
    if nota.numero is None:
        empresa = type(nota.empresa).objects.select_for_update().get(pk=nota.empresa_id)
        campo = "proximo_numero_nfe" if cliente.ambiente == "producao" else "proximo_numero_homologacao"
        nota.serie = empresa.serie_nfe
        nota.numero = getattr(empresa, campo)
        setattr(empresa, campo, nota.numero + 1)
        empresa.save(update_fields=[campo])
    nota.ambiente = cliente.ambiente
    nota.data_emissao = timezone.localtime()
    nota.referencia_api = nota.referencia_api or f"{nota.empresa_id}-{nota.ambiente[:4]}-{nota.serie}-{nota.numero}"
    payload = montar_payload(nota, cliente.ambiente)
    anterior = nota.status
    codigo, corpo = cliente.emitir(nota.referencia_api, payload)
    if codigo in (200, 201, 202):
        nota.status = NotaFiscal.Status.PROCESSANDO
        _aplicar_retorno(nota, corpo)
    else:
        nota.status = NotaFiscal.Status.REJEITADA
        _aplicar_retorno(nota, corpo)
        nota.mensagem_sefaz = nota.mensagem_sefaz or f"Erro {codigo} na API de emissão."
    nota.save()
    avisar_mudanca(nota, anterior)
    return nota


def consultar(nota: NotaFiscal, cliente: ClienteFocus | None = None) -> NotaFiscal:
    if not nota.referencia_api:
        raise ErroFiscal("Essa nota ainda não foi enviada.")
    cliente = cliente or ClienteFocus(ambiente=nota.ambiente)
    anterior = nota.status
    codigo, corpo = cliente.consultar(nota.referencia_api)
    if codigo == 200:
        _aplicar_retorno(nota, corpo)
        nota.save()
        avisar_mudanca(nota, anterior)
    else:
        raise ErroFiscal(corpo.get("mensagem") or f"Erro {codigo} ao consultar.")
    return nota


def cancelar(nota: NotaFiscal, justificativa: str, cliente: ClienteFocus | None = None) -> NotaFiscal:
    justificativa = justificativa.strip()
    if not 15 <= len(justificativa) <= 255:
        raise ErroFiscal("A justificativa do cancelamento precisa ter entre 15 e 255 caracteres.")
    if nota.status != NotaFiscal.Status.AUTORIZADA:
        raise ErroFiscal("Só nota autorizada pode ser cancelada.")
    cliente = cliente or ClienteFocus(ambiente=nota.ambiente)
    anterior = nota.status
    codigo, corpo = cliente.cancelar(nota.referencia_api, justificativa)
    _aplicar_retorno(nota, corpo)
    if codigo != 200 or corpo.get("status") != "cancelado":
        nota.save()
        raise ErroFiscal(nota.mensagem_sefaz or f"Erro {codigo} ao cancelar.")
    nota.save()
    avisar_mudanca(nota, anterior)
    return nota


def url_arquivo(nota: NotaFiscal, caminho: str) -> str:
    if not caminho:
        return ""
    return f"{URLS.get(nota.ambiente, URLS['homologacao'])}{caminho}" if caminho.startswith("/") else caminho


def emitir_carta_correcao(carta: CartaCorrecao, cliente: ClienteFocus | None = None) -> CartaCorrecao:
    texto = carta.correcao.strip()
    if not 15 <= len(texto) <= 1000:
        raise ErroFiscal("A correção precisa ter entre 15 e 1000 caracteres.")
    nota = carta.nota
    if nota.status != NotaFiscal.Status.AUTORIZADA:
        raise ErroFiscal("Só dá para corrigir nota autorizada.")
    cliente = cliente or ClienteFocus(ambiente=nota.ambiente)
    codigo, corpo = cliente.carta_correcao(nota.referencia_api, texto)
    carta.status = corpo.get("status", "") or str(codigo)
    carta.sequencia = corpo.get("numero_carta_correcao") or carta.sequencia
    carta.protocolo = corpo.get("protocolo", "")
    carta.mensagem_sefaz = corpo.get("mensagem_sefaz") or corpo.get("mensagem") or ""
    carta.caminho_pdf = corpo.get("caminho_pdf_carta_correcao", "")
    carta.save()
    if codigo != 200 or carta.status != "autorizado":
        raise ErroFiscal(carta.mensagem_sefaz or f"Erro {codigo} na carta de correção.")
    return carta


def inutilizar(inut: Inutilizacao, cliente: ClienteFocus | None = None) -> Inutilizacao:
    if inut.numero_final < inut.numero_inicial:
        raise ErroFiscal("O número final precisa ser maior ou igual ao inicial.")
    if not 15 <= len(inut.justificativa.strip()) <= 255:
        raise ErroFiscal("A justificativa precisa ter entre 15 e 255 caracteres.")
    cliente = cliente or ClienteFocus()
    inut.ambiente = cliente.ambiente
    codigo, corpo = cliente.inutilizar(
        {
            "cnpj": so_digitos(inut.empresa.cnpj),
            "serie": str(inut.serie),
            "numero_inicial": str(inut.numero_inicial),
            "numero_final": str(inut.numero_final),
            "justificativa": inut.justificativa.strip(),
        }
    )
    inut.status = corpo.get("status", "") or str(codigo)
    inut.protocolo = corpo.get("protocolo_sefaz", "") or corpo.get("protocolo", "")
    inut.mensagem_sefaz = corpo.get("mensagem_sefaz") or corpo.get("mensagem") or ""
    inut.save()
    if codigo != 200 or inut.status != "autorizado":
        raise ErroFiscal(inut.mensagem_sefaz or f"Erro {codigo} na inutilização.")
    return inut
