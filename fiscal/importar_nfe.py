"""Importa XMLs de NF-e já autorizadas (nfeProc) emitidas pela própria empresa.

Serve para migrar do sistema anterior: cria clientes, fornecedores estrangeiros e
produtos que ainda não existem e grava a nota como histórico (status autorizada).
Rodar o mesmo XML duas vezes não duplica nada (a chave de acesso é única).
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from django.db import transaction

from cadastros.models import Empresa, Participante, Produto

from .models import DeclaracaoImportacao, ItemNota, NotaFiscal, Operacao

NS = {"n": "http://www.portalfiscal.inf.br/nfe"}


class ErroImportacao(ValueError):
    pass


@dataclass
class Relatorio:
    notas_criadas: int = 0
    notas_existentes: int = 0
    participantes_criados: int = 0
    produtos_criados: int = 0
    notas_canceladas: int = 0
    erros: list[str] = field(default_factory=list)

    def somar(self, outro: "Relatorio") -> None:
        self.notas_criadas += outro.notas_criadas
        self.notas_existentes += outro.notas_existentes
        self.participantes_criados += outro.participantes_criados
        self.produtos_criados += outro.produtos_criados
        self.notas_canceladas += outro.notas_canceladas
        self.erros.extend(outro.erros)


def _t(no, caminho: str, padrao: str = "") -> str:
    if no is None:
        return padrao
    achado = no.find(caminho, NS)
    return achado.text.strip() if achado is not None and achado.text else padrao


def _d(no, caminho: str) -> Decimal:
    return Decimal(_t(no, caminho, "0") or "0")


def _grupo(no, nome: str):
    """Primeiro filho de um grupo com variantes (ICMS00, ICMS51, PISAliq, PISOutr...)."""
    grupo = no.find(f"n:{nome}", NS)
    if grupo is None:
        return None
    return next(iter(grupo), None)


def _participante(empresa, no_dest, relatorio: Relatorio) -> Participante:
    cnpj = _t(no_dest, "n:CNPJ")
    cpf = _t(no_dest, "n:CPF")
    estrangeiro = no_dest.find("n:idEstrangeiro", NS) is not None
    end = no_dest.find("n:enderDest", NS)
    nome = _t(no_dest, "n:xNome")
    documento = cnpj or cpf or ("" if estrangeiro else "")
    existente = None
    if documento:
        existente = Participante.objects.filter(empresa=empresa, documento=documento).first()
    else:
        existente = Participante.objects.filter(empresa=empresa, nome=nome, uf="EX").first()
    if existente:
        return existente
    uf = _t(end, "n:UF", "EX")
    participante = Participante.objects.create(
        empresa=empresa,
        pessoa="J" if cnpj else ("F" if cpf else "E"),
        nome=nome,
        documento=documento or _t(no_dest, "n:idEstrangeiro"),
        inscricao_estadual=_t(no_dest, "n:IE"),
        indicador_ie=_t(no_dest, "n:indIEDest", "9"),
        email=_t(no_dest, "n:email")[:254],
        logradouro=_t(end, "n:xLgr"),
        numero=_t(end, "n:nro"),
        complemento=_t(end, "n:xCpl"),
        bairro=_t(end, "n:xBairro"),
        municipio=_t(end, "n:xMun"),
        codigo_municipio=_t(end, "n:cMun"),
        uf=uf,
        cep=_t(end, "n:CEP"),
        pais=_t(end, "n:xPais", "Brasil"),
        codigo_pais=_t(end, "n:cPais", "1058"),
        telefone=_t(end, "n:fone"),
        cliente=not estrangeiro,
        fornecedor=estrangeiro,
    )
    relatorio.participantes_criados += 1
    return participante


def _produto(empresa, prod, imposto, relatorio: Relatorio) -> Produto:
    codigo = _t(prod, "n:cProd")
    existente = Produto.objects.filter(empresa=empresa, codigo=codigo).first()
    if existente:
        return existente
    icms = _grupo(imposto, "ICMS")
    ipi = imposto.find("n:IPI/n:IPITrib", NS)
    gtin = _t(prod, "n:cEAN")
    produto = Produto.objects.create(
        empresa=empresa,
        codigo=codigo,
        descricao=_t(prod, "n:xProd")[:120],
        ncm=_t(prod, "n:NCM"),
        cest=_t(prod, "n:CEST"),
        gtin="" if gtin in ("", "SEM GTIN") else gtin,
        unidade=_t(prod, "n:uCom")[:6],
        origem=_t(icms, "n:orig", "0"),
        aliquota_ipi=_d(ipi, "n:pIPI") if ipi is not None else Decimal("0"),
        preco_venda=Decimal(_t(prod, "n:vUnCom", "0")),
    )
    relatorio.produtos_criados += 1
    return produto


def _operacao(empresa, ide, cfop: str) -> Operacao:
    operacao = Operacao.objects.filter(empresa=empresa).filter(cfop_dentro_uf=cfop).first() or (
        Operacao.objects.filter(empresa=empresa, cfop_fora_uf=cfop).first()
    )
    if operacao:
        return operacao
    operacao, _ = Operacao.objects.get_or_create(
        empresa=empresa,
        nome=f"Histórico CFOP {cfop}",
        defaults={
            "natureza": _t(ide, "n:natOp")[:60],
            "tipo": _t(ide, "n:tpNF", "1"),
            "finalidade": _t(ide, "n:finNFe", "1"),
            "cfop_dentro_uf": cfop,
            "importacao": cfop.startswith("3"),
            "ativa": False,
        },
    )
    return operacao


CANCELAMENTO = "110111"


def _importar_evento(raiz, relatorio: Relatorio) -> Relatorio:
    """Evento de cancelamento homologado: marca a nota do histórico como cancelada."""
    evento = raiz.find(".//n:infEvento", NS)
    tipo = _t(evento, "n:tpEvento")
    if tipo != CANCELAMENTO:
        return relatorio  # carta de correção e outros eventos: nada a fazer no histórico
    retorno = raiz.find(".//n:retEvento/n:infEvento", NS)
    if retorno is None or _t(retorno, "n:cStat") not in ("135", "155"):
        raise ErroImportacao("Cancelamento sem protocolo da SEFAZ.")
    chave = _t(evento, "n:chNFe")
    nota = NotaFiscal.objects.filter(chave=chave).first()
    if nota is None:
        raise ErroImportacao(f"Cancelamento da NF-e {chave}, que não foi importada.")
    if nota.status != NotaFiscal.Status.CANCELADA:
        nota.status = NotaFiscal.Status.CANCELADA
        nota.mensagem_sefaz = f"Cancelada (histórico), protocolo {_t(retorno, 'n:nProt')}"
        nota.save(update_fields=["status", "mensagem_sefaz"])
        relatorio.notas_canceladas += 1
    return relatorio


@transaction.atomic
def importar_xml(conteudo: bytes | str) -> Relatorio:
    relatorio = Relatorio()
    try:
        raiz = ET.fromstring(conteudo)
    except ET.ParseError as erro:
        raise ErroImportacao(f"XML inválido: {erro}") from erro
    if raiz.tag.endswith("procEventoNFe") or raiz.tag.endswith("evento"):
        return _importar_evento(raiz, relatorio)
    inf = raiz.find(".//n:infNFe", NS)
    if inf is None:
        raise ErroImportacao("Não é um XML de NF-e.")
    chave = inf.get("Id", "").removeprefix("NFe")
    prot = raiz.find(".//n:protNFe/n:infProt", NS)
    if prot is None or _t(prot, "n:cStat") not in ("100", "150"):
        raise ErroImportacao(f"NF-e {chave} sem protocolo de autorização; só notas autorizadas são importadas.")
    if NotaFiscal.objects.filter(chave=chave).exists():
        relatorio.notas_existentes += 1
        return relatorio

    emit = inf.find("n:emit", NS)
    cnpj_emit = _t(emit, "n:CNPJ")
    empresa = Empresa.objects.filter(cnpj=cnpj_emit).first()
    if empresa is None:
        raise ErroImportacao(f"Emitente {cnpj_emit} não está cadastrado como empresa.")

    ide = inf.find("n:ide", NS)
    destinatario = _participante(empresa, inf.find("n:dest", NS), relatorio)
    dets = inf.findall("n:det", NS)
    primeiro_cfop = _t(dets[0], "n:prod/n:CFOP")
    operacao = _operacao(empresa, ide, primeiro_cfop)
    tot = inf.find("n:total/n:ICMSTot", NS)
    tot_rt = inf.find("n:total/n:IBSCBSTot", NS)
    transp = inf.find("n:transp", NS)
    vol = transp.find("n:vol", NS) if transp is not None else None
    pag = inf.find("n:pag/n:detPag", NS)

    nota = NotaFiscal.objects.create(
        empresa=empresa,
        operacao=operacao,
        destinatario=destinatario,
        status=NotaFiscal.Status.AUTORIZADA,
        ambiente="producao" if _t(ide, "n:tpAmb") == "1" else "homologacao",
        serie=int(_t(ide, "n:serie", "0")),
        numero=int(_t(ide, "n:nNF", "0")),
        data_emissao=datetime.fromisoformat(_t(ide, "n:dhEmi")),
        consumidor_final=_t(ide, "n:indFinal") == "1",
        presenca=_t(ide, "n:indPres", "9"),
        modalidade_frete=_t(transp, "n:modFrete", "9"),
        volumes=int(Decimal(_t(vol, "n:qVol", "0") or "0")),
        especie=_t(vol, "n:esp")[:60],
        marca=_t(vol, "n:marca")[:60],
        peso_liquido=_d(vol, "n:pesoL") if vol is not None else Decimal("0"),
        peso_bruto=_d(vol, "n:pesoB") if vol is not None else Decimal("0"),
        indicador_pagamento=_t(pag, "n:indPag", "0") or "0",
        forma_pagamento=_t(pag, "n:tPag", "90"),
        informacoes_complementares=_t(inf, "n:infAdic/n:infCpl"),
        valor_produtos=_d(tot, "n:vProd"),
        valor_frete=_d(tot, "n:vFrete"),
        valor_seguro=_d(tot, "n:vSeg"),
        valor_desconto=_d(tot, "n:vDesc"),
        valor_outras=_d(tot, "n:vOutro"),
        valor_ii=_d(tot, "n:vII"),
        valor_ipi=_d(tot, "n:vIPI"),
        base_icms=_d(tot, "n:vBC"),
        valor_icms=_d(tot, "n:vICMS"),
        valor_pis=_d(tot, "n:vPIS"),
        valor_cofins=_d(tot, "n:vCOFINS"),
        valor_difal=_d(tot, "n:vICMSUFDest"),
        base_ibs_cbs=_d(tot_rt, "n:vBCIBSCBS") if tot_rt is not None else Decimal("0"),
        valor_cbs=_d(tot_rt, "n:gCBS/n:vCBS") if tot_rt is not None else Decimal("0"),
        valor_ibs=_d(tot_rt, "n:gIBS/n:vIBS") if tot_rt is not None else Decimal("0"),
        valor_total=_d(tot, "n:vNF"),
        chave=chave,
        protocolo=_t(prot, "n:nProt"),
        mensagem_sefaz=_t(prot, "n:xMotivo"),
        referencia_api=f"importada-{chave}",
    )

    credito_total = Decimal("0")
    di_criada = False
    for det in dets:
        prod = det.find("n:prod", NS)
        imposto = det.find("n:imposto", NS)
        produto = _produto(empresa, prod, imposto, relatorio)
        icms = _grupo(imposto, "ICMS")
        ipi = imposto.find("n:IPI/n:IPITrib", NS)
        pis = _grupo(imposto, "PIS")
        cofins = _grupo(imposto, "COFINS")
        ii = imposto.find("n:II", NS)
        difal = imposto.find("n:ICMSUFDest", NS)
        rt = imposto.find("n:IBSCBS/n:gIBSCBS", NS)
        cred = prod.find("n:gCred", NS)
        di = prod.find("n:DI", NS)
        adi = di.find("n:adi", NS) if di is not None else None
        credito = _d(cred, "n:vCredPresumido") if cred is not None else Decimal("0")
        credito_total += credito
        ItemNota.objects.create(
            nota=nota,
            produto=produto,
            ordem=int(det.get("nItem", "1")),
            codigo=_t(prod, "n:cProd"),
            descricao=_t(prod, "n:xProd")[:120],
            ncm=_t(prod, "n:NCM"),
            cest=_t(prod, "n:CEST"),
            unidade=_t(prod, "n:uCom")[:6],
            origem=_t(icms, "n:orig"),
            quantidade=_d(prod, "n:qCom"),
            valor_unitario=_d(prod, "n:vUnCom"),
            aliquota_ipi=_d(ipi, "n:pIPI") if ipi is not None else Decimal("0"),
            valor_frete=_d(prod, "n:vFrete"),
            valor_seguro=_d(prod, "n:vSeg"),
            valor_desconto=_d(prod, "n:vDesc"),
            valor_outras=_d(prod, "n:vOutro"),
            informacoes_adicionais=_t(det, "n:infAdProd"),
            ii_base=_d(ii, "n:vBC") if ii is not None else Decimal("0"),
            ii_valor=_d(ii, "n:vII") if ii is not None else Decimal("0"),
            adicao_numero=int(_t(adi, "n:nAdicao", "0")) or None,
            adicao_sequencial=int(_t(adi, "n:nSeqAdic", "0")) or None,
            codigo_fabricante=_t(adi, "n:cFabricante"),
            cfop=_t(prod, "n:CFOP"),
            valor_produtos=_d(prod, "n:vProd"),
            base_ipi=_d(ipi, "n:vBC") if ipi is not None else Decimal("0"),
            valor_ipi=_d(ipi, "n:vIPI") if ipi is not None else Decimal("0"),
            base_icms=_d(icms, "n:vBC"),
            aliquota_icms=_d(icms, "n:pICMS"),
            valor_icms=_d(icms, "n:vICMS"),
            valor_icms_operacao=_d(icms, "n:vICMSOp"),
            valor_icms_diferido=_d(icms, "n:vICMSDif"),
            base_pis_cofins=_d(pis, "n:vBC"),
            valor_pis=_d(pis, "n:vPIS"),
            valor_cofins=_d(cofins, "n:vCOFINS"),
            base_ibs_cbs=_d(rt, "n:vBC") if rt is not None else Decimal("0"),
            valor_cbs=_d(rt, "n:gCBS/n:vCBS") if rt is not None else Decimal("0"),
            valor_ibs_uf=_d(rt, "n:gIBSUF/n:vIBSUF") if rt is not None else Decimal("0"),
            valor_ibs_municipio=_d(rt, "n:gIBSMun/n:vIBSMun") if rt is not None else Decimal("0"),
            credito_presumido_codigo=_t(cred, "n:cCredPresumido"),
            credito_presumido_aliquota=_d(cred, "n:pCredPresumido") if cred is not None else Decimal("0"),
            valor_credito_presumido=credito,
            base_difal=_d(difal, "n:vBCUFDest") if difal is not None else Decimal("0"),
            aliquota_interna_destino=_d(difal, "n:pICMSUFDest") if difal is not None else Decimal("0"),
            valor_difal=_d(difal, "n:vICMSUFDest") if difal is not None else Decimal("0"),
        )
        if di is not None and not di_criada:
            DeclaracaoImportacao.objects.create(
                nota=nota,
                numero=_t(di, "n:nDI"),
                data_registro=_t(di, "n:dDI"),
                local_desembaraco=_t(di, "n:xLocDesemb")[:60],
                uf_desembaraco=_t(di, "n:UFDesemb", "SC"),
                data_desembaraco=_t(di, "n:dDesemb"),
                via_transporte=_t(di, "n:tpViaTransp", "1"),
                valor_afrmm=_d(di, "n:vAFRMM"),
                forma_intermedio=_t(di, "n:tpIntermedio", "1"),
                codigo_exportador=_t(di, "n:cExportador"),
            )
            di_criada = True

    nota.valor_credito_presumido = credito_total
    nota.save(update_fields=["valor_credito_presumido"])
    relatorio.notas_criadas += 1
    return relatorio


def ler_zip(nome: str, dados) -> Iterator[tuple[str, bytes]]:
    """Lê os XMLs de um .zip (caminho ou arquivo aberto)."""
    with zipfile.ZipFile(dados) as z:
        for interno in sorted(n for n in z.namelist() if n.lower().endswith(".xml")):
            yield f"{nome}/{interno}", z.read(interno)


def importar_lote(arquivos) -> Relatorio:
    """Importa vários XMLs; um arquivo com problema não impede os outros."""
    total = Relatorio()
    eventos = []
    for nome, conteudo in _notas_antes_dos_eventos(arquivos, eventos):
        try:
            total.somar(importar_xml(conteudo))
        except ErroImportacao as erro:
            total.erros.append(f"{nome}: {erro}")
        except Exception as erro:  # XML fora do padrão esperado: registra e segue
            total.erros.append(f"{nome}: erro inesperado ({type(erro).__name__}: {erro})")
    return total


def _notas_antes_dos_eventos(arquivos, eventos: list):
    """Entrega as notas primeiro e os eventos (cancelamentos) no fim, para achar a nota já importada."""
    for nome, conteudo in arquivos:
        cabeca = conteudo[:400] if isinstance(conteudo, bytes) else conteudo[:400].encode()
        if b"procEventoNFe" in cabeca or b"<evento" in cabeca:
            eventos.append((nome, conteudo))
        else:
            yield nome, conteudo
    yield from eventos
