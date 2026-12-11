"""Relatório de recebimentos de cartões/Pix do Safra (CSV com tabulação, ISO-8859-1)."""
from __future__ import annotations

import csv
import io

from ..models import Transacao
from ..util import norm, parse_data, parse_valor, sem_acentos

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
    with open(caminho, "rb") as f:
        dados = f.read()
    if dados[:2] == b"PK":
        import openpyxl

        wb = openpyxl.load_workbook(io.BytesIO(dados), data_only=True)
        return [list(r) for r in wb.worksheets[0].iter_rows(values_only=True)]
    txt = _decodificar(dados)
    primeira = txt.split("\n", 1)[0]
    delim = max(["\t", ";", ","], key=primeira.count)
    return list(csv.reader(io.StringIO(txt), delimiter=delim))


def faltando(caminho: str) -> list[str]:
    """Colunas que faltam para ser um relatório do Safra ([] = é um relatório do Safra)."""
    linhas = _linhas_tabela(caminho)
    cab = {norm(c) for c in (linhas[0] if linhas else [])}
    f = [nome for k, nome in OBRIGATORIAS.items() if k not in cab]
    if not (set(CONTA) & cab):
        f.append("Conta/NumeroConta")
    return f


def parece_safra(caminho: str) -> bool:
    """Tem pelo menos a data da venda e o valor recebido (mesmo que falte algo)."""
    try:
        linhas = _linhas_tabela(caminho)
        cab = {norm(c) for c in (linhas[0] if linhas else [])}
        return {"datavenda", "valorrecebido"} <= cab
    except Exception:
        return False


def eh_safra(caminho: str) -> bool:
    try:
        return not faltando(caminho)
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


def ler_safra(caminho: str) -> list[Transacao]:
    linhas = _linhas_tabela(caminho)
    if not linhas:
        raise ValueError("Arquivo do Safra vazio.")
    cab = [norm(c) for c in linhas[0]]
    faltam = [nome for k, nome in OBRIGATORIAS.items() if k not in cab]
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
        dv, dp = parse_data(g("datavenda")), parse_data(g("datapagamento"))
        bruto, liq = parse_valor(g("valortotalvenda")), parse_valor(g("valorrecebido"))
        og = lambda k: (r[opc[k]] if k in opc and opc[k] < len(r) else None)  # noqa: E731
        if "valorbrutoparcela" in opc and parse_valor(og("valorbrutoparcela")) is not None:
            bruto = parse_valor(og("valorbrutoparcela"))  # layout completo: bruto da parcela (linhas complementares = 0)
        if not (dv and dp and bruto is not None and liq is not None):
            continue
        produto = str(g("produto") or "").strip()
        modal = str(g("modalidade") or "").strip()
        saida.append(Transacao(
            linha=n, data_venda=dv, data_pagto=dp, nsu=str(g("nsu") or "").strip(), produto=produto,
            modalidade=modal, categoria=categoria_da_modalidade(modal, produto), bruto=bruto,
            taxa_pct=parse_valor(g("taxaadmpercentual")) or 0.0, liquido=liq, conta=str(g("conta") or "").strip(),
            liquido_parcela=parse_valor(og("valorliquidoparcela")), negociacao=str(og("tiponegociacao") or "").strip(),
            banco=str(og("banco") or "").strip(), parcela=str(og("numeroparcela") or "").strip(),
            total_parcelas=int(parse_valor(og("totalparcelas")) or 0)))
    if not saida:
        raise ValueError("Nenhuma transação válida no relatório do Safra.")
    return saida


def remover_complementares(trans: list[Transacao]) -> tuple[list[Transacao], int]:
    """Linhas com valor recebido zero de um NSU que já tem outra linha com valor são só complemento
    (ex.: parte livre x gravada do mesmo recebível) e não representam outra venda nem falta de pagamento."""
    com_valor = {(t.data_venda, t.nsu, t.produto, t.parcela) for t in trans if t.liquido > 0.005}
    ok = [t for t in trans if t.liquido > 0.005 or (t.data_venda, t.nsu, t.produto, t.parcela) not in com_valor]
    return ok, len(trans) - len(ok)
