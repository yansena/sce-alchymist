"""Relatório de recebimentos de cartões/Pix do Safra (CSV com tabulação, ISO-8859-1)."""
from __future__ import annotations

import csv
import io

from ..models import Transacao
from ..util import norm, parse_data, parse_valor, sem_acentos

OBRIGATORIAS = {
    "datavenda": "DataVenda", "datapagamento": "DataPagamento", "nsu": "NSU", "produto": "Produto",
    "modalidade": "Modalidade", "valortotalvenda": "ValorTotalVenda", "taxaadmpercentual": "TaxaAdmPercentual",
    "valorrecebido": "ValorRecebido", "conta": "Conta",
}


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


def eh_safra(caminho: str) -> bool:
    try:
        linhas = _linhas_tabela(caminho)
        return bool(linhas) and set(OBRIGATORIAS) <= {norm(c) for c in linhas[0]}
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
    if faltam:
        raise ValueError("Relatório do Safra sem as colunas: " + ", ".join(faltam))
    ix = {k: cab.index(k) for k in OBRIGATORIAS}
    saida: list[Transacao] = []
    for n, r in enumerate(linhas[1:], start=2):
        if not r or all(not str(c or "").strip() for c in r):
            continue
        g = lambda k: (r[ix[k]] if ix[k] < len(r) else None)  # noqa: E731
        dv, dp = parse_data(g("datavenda")), parse_data(g("datapagamento"))
        bruto, liq = parse_valor(g("valortotalvenda")), parse_valor(g("valorrecebido"))
        if not (dv and dp and bruto is not None and liq is not None):
            continue
        produto = str(g("produto") or "").strip()
        modal = str(g("modalidade") or "").strip()
        saida.append(Transacao(
            linha=n, data_venda=dv, data_pagto=dp, nsu=str(g("nsu") or "").strip(), produto=produto,
            modalidade=modal, categoria=categoria_da_modalidade(modal, produto), bruto=bruto,
            taxa_pct=parse_valor(g("taxaadmpercentual")) or 0.0, liquido=liq, conta=str(g("conta") or "").strip()))
    if not saida:
        raise ValueError("Nenhuma transação válida no relatório do Safra.")
    return saida
