"""Relatório de recebimentos de cartões/Pix do Safra (CSV com tabulação, ISO-8859-1)."""
from __future__ import annotations

import os

from ..limites import ArquivoRecusado
from ..models import LinhaIgnorada, Transacao
from ..util import CampoIlegivel, exigir_data, exigir_valor, norm, parse_valor, sem_acentos
from . import leitura

OBRIGATORIAS = {
    "datavenda": "DataVenda", "datapagamento": "DataPagamento", "nsu": "NSU", "produto": "Produto",
    "modalidade": "Modalidade", "valortotalvenda": "ValorTotalVenda", "taxaadmpercentual": "TaxaAdmPercentual",
    "valorrecebido": "ValorRecebido",
}
CONTA = ("conta", "numeroconta")  # layout simples usa 'Conta'; layout completo usa 'NumeroConta'


def _decodificar(dados: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return dados.decode(enc)
        except UnicodeDecodeError:
            pass
    return dados.decode("latin-1")


def _linhas_tabela(caminho: str) -> list[list]:
    dados = leitura.ler_bytes(caminho)
    if dados[:2] == b"PK":
        abas = leitura.abas_xlsx(caminho)
        return [list(r) for r in abas[0]] if abas else []
    txt = _decodificar(dados)
    primeira = txt.split("\n", 1)[0]
    delim = max(["\t", ";", ","], key=primeira.count)
    return leitura.linhas_csv(txt, delim, caminho)


def faltando(caminho: str) -> list[str]:
    """Colunas que faltam para ser um relatório do Safra ([] = é um relatório do Safra)."""
    linhas = _linhas_tabela(caminho)
    cab = {norm(c) for c in (linhas[0] if linhas else [])}
    f = [nome for k, nome in OBRIGATORIAS.items() if k not in cab]
    if not (set(CONTA) & cab):
        f.append("Conta/NumeroConta")
    return f


def parece_safra(caminho: str) -> bool:
    """Parece um relatório do Safra mesmo faltando colunas: tem a data da venda e o valor recebido, ou pelo menos 3 das colunas características.
    Só serve para explicar o motivo de um arquivo não reconhecido (nunca decide o tipo)."""
    try:
        linhas = _linhas_tabela(caminho)
        cab = {norm(c) for c in (linhas[0] if linhas else [])}
        return {"datavenda", "valorrecebido"} <= cab or len(cab & set(OBRIGATORIAS)) >= 3
    except ArquivoRecusado:
        raise
    except Exception:
        return False


def eh_safra(caminho: str) -> bool:
    try:
        return not faltando(caminho)
    except ArquivoRecusado:
        raise
    except Exception:
        return False


def categoria_da_modalidade(modalidade: str, produto: str) -> str | None:
    m = sem_acentos(modalidade or "").lower()
    if m.startswith("credito"):
        return "credito"
    if m.startswith("debito"):
        return "debito"
    if m.startswith("pix") or sem_acentos(produto or "").lower().startswith("pix"):
        return "pix"
    return None


def ler_safra(caminho: str, ignoradas: list[LinhaIgnorada] | None = None) -> list[Transacao]:
    """Lê o relatório do Safra. Linhas com data/valor ilegível NÃO abortam a leitura: entram em `ignoradas`
    (arquivo, nº da linha, motivo) para serem mostradas ao usuário."""
    ignoradas = ignoradas if ignoradas is not None else []
    nome = os.path.basename(caminho)
    linhas = _linhas_tabela(caminho)
    if not linhas:
        raise ValueError("Arquivo do Safra vazio.")
    cab = [norm(c) for c in linhas[0]]
    faltam = [nome_c for k, nome_c in OBRIGATORIAS.items() if k not in cab]
    k_conta = next((k for k in CONTA if k in cab), None)
    if not k_conta:
        faltam.append("Conta/NumeroConta")
    if faltam:
        raise ValueError("Relatório do Safra sem as colunas: " + ", ".join(faltam))
    ix = {k: cab.index(k) for k in OBRIGATORIAS}
    ix["conta"] = cab.index(k_conta)
    opc = {k: cab.index(k) for k in ("valorbrutoparcela", "valorliquidoparcela", "tiponegociacao", "banco", "numeroparcela", "totalparcelas") if k in cab}
    saida: list[Transacao] = []
    for n, r in enumerate(linhas[1:], start=2):
        if not r or all(not str(c or "").strip() for c in r):
            continue
        g = lambda k: (r[ix[k]] if ix[k] < len(r) else None)  # noqa: E731
        og = lambda k: (r[opc[k]] if k in opc and opc[k] < len(r) else None)  # noqa: E731
        try:
            dv = exigir_data(g("datavenda"), "Data da venda")
            dp = exigir_data(g("datapagamento"), "Data do pagamento")
            try:
                bruto = exigir_valor(g("valortotalvenda"), "Valor total da venda")
            except CampoIlegivel:
                bruto = None
            if "valorbrutoparcela" in opc and parse_valor_ou_none(og("valorbrutoparcela")) is not None:
                bruto = parse_valor_ou_none(og("valorbrutoparcela"))  # layout completo: bruto da parcela (linhas complementares = 0)
            if bruto is None:
                bruto = exigir_valor(g("valortotalvenda"), "Valor total da venda")
            liq = exigir_valor(g("valorrecebido"), "Valor recebido")
            taxa = _taxa(g("taxaadmpercentual"))
            liq_parcela = parse_valor_ou_none(og("valorliquidoparcela"))
            tot_parc = int(parse_valor_ou_none(og("totalparcelas")) or 0)
        except CampoIlegivel as e:
            ignoradas.append(LinhaIgnorada(nome, n, str(e), "Safra"))
            continue
        produto = str(g("produto") or "").strip()
        modal = str(g("modalidade") or "").strip()
        saida.append(Transacao(
            linha=n, data_venda=dv, data_pagto=dp, nsu=str(g("nsu") or "").strip(), produto=produto,
            modalidade=modal, categoria=categoria_da_modalidade(modal, produto), bruto=bruto,
            taxa_pct=taxa, liquido=liq, conta=str(g("conta") or "").strip(),
            liquido_parcela=liq_parcela, negociacao=str(og("tiponegociacao") or "").strip(),
            banco=str(og("banco") or "").strip(), parcela=str(og("numeroparcela") or "").strip(),
            total_parcelas=tot_parc))
    if not saida:
        extra = f" ({len(ignoradas)} linha(s) ilegível(is); a primeira: {ignoradas[0]})" if ignoradas else ""
        raise ValueError("Nenhuma transação válida no relatório do Safra" + extra + ".")
    return saida


def parse_valor_ou_none(v) -> float | None:
    """Campo opcional: vazio = None; texto ilegível = erro de linha (CampoIlegivel)."""
    try:
        return parse_valor(v)
    except ValueError:
        raise CampoIlegivel(f"valor ilegível ({str(v)!r})") from None


def _taxa(v) -> float:
    t = parse_valor_ou_none(v) or 0.0
    if abs(t) > 100:  # '1.690' lido como milhar: percentual nunca passa de 100 -> era ponto decimal
        t = parse_valor(v, ponto_decimal=True)
    return t


def remover_complementares(trans: list[Transacao]) -> tuple[list[Transacao], int]:
    """Linhas com valor recebido zero de um NSU que já tem outra linha com valor são só complemento
    (ex.: parte livre x gravada do mesmo recebível) e não representam outra venda nem falta de pagamento."""
    # só com NSU preenchido: sem identificador não há como afirmar que a linha zerada é complemento de outra venda
    com_valor = {(t.data_venda, t.nsu, t.produto, t.parcela) for t in trans if t.liquido > 0.005 and t.nsu}
    ok = [t for t in trans if t.liquido > 0.005 or not t.nsu or (t.data_venda, t.nsu, t.produto, t.parcela) not in com_valor]
    return ok, len(trans) - len(ok)
