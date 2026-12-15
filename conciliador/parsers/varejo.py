"""Relatório 'Resumo de Vendas' do Varejo Fácil (Formato x Data)."""
from __future__ import annotations

import datetime as dt
import os
import re

from ..limites import ArquivoRecusado
from ..models import LinhaIgnorada, LinhaVF
from ..util import CampoIlegivel, exigir_valor, norm, parse_valor
from . import leitura

_MESES = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10,
          "nov": 11, "dec": 12}


def _abrir_linhas(caminho: str) -> list[tuple]:
    dados = leitura.ler_bytes(caminho)
    if dados[:2] == b"PK":  # xlsx (mesmo com extensão .xls)
        abas = leitura.abas_xlsx(caminho)
    elif dados[:4] == b"\xd0\xcf\x11\xe0":  # .xls antigo
        abas = leitura.abas_xls(caminho)
    else:
        raise ValueError("Arquivo não é uma planilha Excel.")
    for linhas in abas:
        if linhas and any(norm(c) == "formato" for c in linhas[0]):
            return linhas
    raise ValueError("Não encontrei a aba com as colunas 'Formato' / 'Total Vendido'.")


_DATA_TITULO_ING = re.compile(r"data:\s*\w{3}\s+(\w{3})\s+(\d{1,2})\s+(\d{4})", re.I)


def _data_do_titulo(c) -> dt.date | None:
    """Data do título de um bloco ('Data: Mon Oct 05 2026 ...' ou 'Data 05/10/2026'). None se não é título de data;
    ValueError se é título de data mas a data não existe (ex.: 31/02)."""
    if isinstance(c, dt.datetime):
        return c.date()
    if isinstance(c, dt.date):
        return c
    if not isinstance(c, str) or not c.strip().lower().startswith("data"):
        return None
    m = _DATA_TITULO_ING.search(c)
    if m and m[1].lower() in _MESES:
        return _montar(int(m[3]), _MESES[m[1].lower()], int(m[2]), c)
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})", c)
    if m:
        return _montar(int(m[3]), int(m[2]), int(m[1]), c)
    return None


def _montar(a: int, mo: int, d: int, original: str) -> dt.date:
    try:
        return dt.date(a, mo, d)
    except ValueError:
        raise ValueError(f"data inválida no título do bloco: {original.strip()[:40]!r}") from None


def eh_varejo(caminho: str) -> bool:
    try:
        _abrir_linhas(caminho)
        return True
    except ArquivoRecusado:
        raise
    except Exception:
        return False


def ler_varejo(caminho: str, ignoradas: list[LinhaIgnorada] | None = None) -> list[LinhaVF]:
    """Lê o 'Resumo de Vendas' do Varejo Fácil. Linhas com valor ilegível ou blocos com data impossível não abortam
    a leitura: entram em `ignoradas` (arquivo, nº da linha, motivo)."""
    ignoradas = ignoradas if ignoradas is not None else []
    nome = os.path.basename(caminho)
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
    bloco_invalido = False  # título de data impossível: as linhas do bloco não podem ser atribuídas a nenhum dia
    for num, r in enumerate(linhas[1:], start=2):
        try:
            d = _data_do_titulo(r[0] if r else None)
        except ValueError as e:
            ignoradas.append(LinhaIgnorada(nome, num, str(e) + " (as vendas deste bloco foram ignoradas)", "Varejo Fácil"))
            atual, bloco_invalido = None, True
            continue
        if d:
            atual, bloco_invalido = d, False
            continue
        fmt = r[i_fmt] if i_fmt < len(r) else None
        if not fmt:
            continue
        fmt = str(fmt).strip()
        if fmt.lower().startswith("total"):
            continue
        m = re.match(r"^(\d{1,3})\s*-\s*(.*)$", fmt)
        if not m:  # ex.: 'SEM FATURAMENTO'
            continue
        if atual is None:
            if bloco_invalido:
                ignoradas.append(LinhaIgnorada(nome, num, f"venda '{fmt}' em bloco de data inválida", "Varejo Fácil"))
            continue
        try:
            total = exigir_valor(r[i_tot] if i_tot < len(r) else None, "Total vendido")
            n = parse_valor(r[i_n]) if i_n is not None and i_n < len(r) else 0.0
        except (CampoIlegivel, ValueError) as e:
            ignoradas.append(LinhaIgnorada(nome, num, f"{fmt}: {e}", "Varejo Fácil"))
            continue
        saida.append(LinhaVF(atual, m[1].zfill(3), m[2].strip(), round(total, 2), n or 0.0))
    if not saida:
        extra = f" ({len(ignoradas)} linha(s) ilegível(is); a primeira: {ignoradas[0]})" if ignoradas else ""
        raise ValueError("Nenhuma linha de venda encontrada no relatório do Varejo Fácil" + extra + ".")
    return saida
