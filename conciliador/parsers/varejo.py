"""Relatório 'Resumo de Vendas' do Varejo Fácil (Formato x Data)."""
from __future__ import annotations

import datetime as dt
import io
import re

from ..models import LinhaVF
from ..util import norm, parse_valor

_MESES = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10,
          "nov": 11, "dec": 12}


def _abrir_linhas(caminho: str) -> list[tuple]:
    with open(caminho, "rb") as f:
        dados = f.read()
    if dados[:2] == b"PK":  # xlsx (mesmo com extensão .xls)
        import openpyxl

        wb = openpyxl.load_workbook(io.BytesIO(dados), data_only=True)
        for ws in wb.worksheets:
            linhas = [tuple(r) for r in ws.iter_rows(values_only=True)]
            if linhas and any(norm(c) == "formato" for c in linhas[0]):
                return linhas
        raise ValueError("Não encontrei a aba com as colunas 'Formato' / 'Total Vendido'.")
    if dados[:4] == b"\xd0\xcf\x11\xe0":  # .xls antigo
        try:
            import xlrd
        except ImportError as e:  # pragma: no cover
            raise ValueError("Arquivo .xls antigo: biblioteca xlrd não disponível. Salve como .xlsx.") from e
        wb = xlrd.open_workbook(file_contents=dados)
        for ws in wb.sheets():
            linhas = [tuple(ws.row_values(i)) for i in range(ws.nrows)]
            if linhas and any(norm(c) == "formato" for c in linhas[0]):
                return linhas
        raise ValueError("Não encontrei a aba com as colunas 'Formato' / 'Total Vendido'.")
    raise ValueError("Arquivo não é uma planilha Excel.")


def _data_do_titulo(c) -> dt.date | None:
    if isinstance(c, dt.datetime):
        return c.date()
    if isinstance(c, dt.date):
        return c
    if not isinstance(c, str) or not c.strip().lower().startswith("data"):
        return None
    m = re.search(r"data:\s*\w{3}\s+(\w{3})\s+(\d{1,2})\s+(\d{4})", c, re.I)
    if m and m[1].lower() in _MESES:
        return dt.date(int(m[3]), _MESES[m[1].lower()], int(m[2]))
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})", c)
    if m:
        return dt.date(int(m[3]), int(m[2]), int(m[1]))
    return None


def eh_varejo(caminho: str) -> bool:
    try:
        _abrir_linhas(caminho)
        return True
    except Exception:
        return False


def ler_varejo(caminho: str) -> list[LinhaVF]:
    linhas = _abrir_linhas(caminho)
    cab = [norm(c) for c in linhas[0]]
    try:
        i_fmt = cab.index("formato")
        i_tot = cab.index("totalvendido")
    except ValueError as e:
        raise ValueError("Cabeçalho do Varejo Fácil sem 'Formato'/'Total Vendido'.") from e
    i_n = cab.index("nvendas") if "nvendas" in cab else None
    saida: list[LinhaVF] = []
    atual: dt.date | None = None
    for r in linhas[1:]:
        d = _data_do_titulo(r[0])
        if d:
            atual = d
            continue
        fmt = r[i_fmt] if i_fmt < len(r) else None
        if not fmt or atual is None:
            continue
        fmt = str(fmt).strip()
        if fmt.lower().startswith("total"):
            continue
        m = re.match(r"^(\d{1,3})\s*-\s*(.*)$", fmt)
        if not m:  # ex.: 'SEM FATURAMENTO'
            continue
        total = parse_valor(r[i_tot])
        if total is None:
            continue
        n = parse_valor(r[i_n]) if i_n is not None and i_n < len(r) else 0.0
        saida.append(LinhaVF(atual, m[1].zfill(3), m[2].strip(), round(total, 2), n or 0.0))
    if not saida:
        raise ValueError("Nenhuma linha de venda encontrada no relatório do Varejo Fácil.")
    return saida
