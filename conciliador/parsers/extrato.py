"""Extratos bancários: PDF (layout ASA validado + genérico), OFX e CSV/XLSX tabular."""
from __future__ import annotations

import csv
import datetime as dt
import io
import os
import re

from ..models import Extrato, Lancamento
from ..util import norm, parse_data, parse_valor

# 30/10/26 às 09:13:22 Cred Liquid Cart Debito R$ 362,14 R$ 2.868,53   (valor negativo: -R$ 2.506,39)
_RX_ASA = re.compile(r"^(\d{2}/\d{2}/\d{2,4})\s+às\s+(\d{2}:\d{2}:\d{2})\s+(.*?)\s*(-?)R\$\s*([\d.]+,\d{2})\s+R\$\s*([\d.]+,\d{2})$")
# genérico: 30/10/2026 DESCRIÇÃO ... 1.234,56 [C|D] [saldo]
_RX_GEN = re.compile(r"^(\d{2}/\d{2}(?:/\d{2,4})?)\s+(.*?)\s+(-?R?\$?\s?[\d.]+,\d{2}-?\s?[CD]?)(?:\s+-?R?\$?\s?[\d.]+,\d{2}-?\s?[CD]?)?$")


def _tipo(caminho: str) -> str:
    with open(caminho, "rb") as f:
        cab = f.read(4096)
    if cab[:4] == b"%PDF":
        return "pdf"
    if cab[:2] == b"PK":
        return "xlsx"
    if b"<OFX" in cab.upper() or b"OFXHEADER" in cab.upper():
        return "ofx"
    return "csv"


def ler_extrato(caminho: str) -> Extrato:
    t = _tipo(caminho)
    if t == "pdf":
        return _ler_pdf(caminho)
    if t == "ofx":
        return _ler_ofx(caminho)
    return _ler_tabular(caminho, t)


def eh_extrato(caminho: str) -> bool:
    try:
        return bool(ler_extrato(caminho).lancamentos)
    except Exception:
        return False


# ----------------------------------------------------------------------------------------- PDF
def parse_linhas_pdf(linhas: list[str], arquivo: str, banco: str, conta: str, ano_padrao: int) -> tuple[list[Lancamento], str]:
    saida: list[Lancamento] = []
    for ln in linhas:
        ln = ln.strip()
        m = _RX_ASA.match(ln)
        if m:
            d, h, desc, neg, v, s = m.groups()
            val = parse_valor(v)
            saida.append(Lancamento(parse_data(d), h, desc.strip(), -val if neg else val, parse_valor(s), arquivo, banco, conta))
    if saida:
        return saida, "PDF (layout ASA)"
    for ln in linhas:  # melhor esforço para outros layouts
        m = _RX_GEN.match(ln.strip())
        if not m:
            continue
        d, desc, v = m.groups()
        if len(d) == 5:
            d += f"/{ano_padrao}"
        data = parse_data(d)
        s = v.strip()
        neg = s.startswith("-") or s.endswith("-") or s.upper().endswith("D")
        val = parse_valor(re.sub(r"[CD]$", "", s.strip(), flags=re.I))
        if data and val is not None:
            saida.append(Lancamento(data, "", desc.strip(), -abs(val) if neg else abs(val), None, arquivo, banco, conta))
    return saida, "PDF (genérico)"


def _ler_pdf(caminho: str) -> Extrato:
    import pdfplumber

    linhas: list[str] = []
    with pdfplumber.open(caminho) as pdf:
        for pg in pdf.pages:
            linhas.extend((pg.extract_text() or "").split("\n"))
    topo = "\n".join(linhas[:40])
    banco = linhas[0].split("  ")[0] if linhas else ""
    banco = re.sub(r"\s+\d{2}/\d{2}/\d{4}.*$", "", banco).strip()
    cab = topo.split("Histórico")[0]
    m = re.search(r"Conta:\s*([\d.\-]+)", cab)
    conta = m[1] if m else ""
    m = re.search(r"De:\s*(\d{2}/\d{2}/\d{4})\s*At[ée]:\s*(\d{2}/\d{2}/\d{4})", topo)
    ini, fim = (parse_data(m[1]), parse_data(m[2])) if m else (None, None)
    lanc, fmt = parse_linhas_pdf(linhas, os.path.basename(caminho), banco, conta, (fim or dt.date.today()).year)
    if not lanc:
        raise ValueError("Não consegui ler os lançamentos deste PDF (layout não reconhecido).")
    return _fechar(Extrato(os.path.basename(caminho), banco, conta, ini, fim, lanc, fmt))


# ----------------------------------------------------------------------------------------- OFX
def _ler_ofx(caminho: str) -> Extrato:
    with open(caminho, "rb") as f:
        dados = f.read()
    txt = dados.decode("cp1252" if re.search(rb"CHARSET:\s*1252", dados[:600]) else "utf-8", errors="replace")

    def tag(bloco: str, nome: str) -> str:
        m = re.search(rf"<{nome}>\s*([^<\r\n]*)", bloco, re.I)
        return m[1].strip() if m else ""

    conta = tag(txt, "ACCTID")
    banco = tag(txt, "ORG") or tag(txt, "BANKID")
    lanc = []
    for bloco in re.findall(r"<STMTTRN>(.*?)(?:</STMTTRN>|(?=<STMTTRN>)|$)", txt, re.I | re.S):
        data = parse_data(tag(bloco, "DTPOSTED"))
        val = parse_valor(tag(bloco, "TRNAMT").replace(",", ".") if "," in tag(bloco, "TRNAMT") and "." not in tag(bloco, "TRNAMT") else tag(bloco, "TRNAMT").replace(",", ""))
        if data is None or val is None:
            continue
        desc = " ".join(x for x in (tag(bloco, "MEMO"), tag(bloco, "NAME")) if x)
        lanc.append(Lancamento(data, "", desc, val, None, os.path.basename(caminho), banco, conta))
    if not lanc:
        raise ValueError("OFX sem lançamentos.")
    return _fechar(Extrato(os.path.basename(caminho), banco, conta, parse_data(tag(txt, "DTSTART")), parse_data(tag(txt, "DTEND")), lanc, "OFX"))


# ----------------------------------------------------------------------------------------- CSV / XLSX
def _ler_tabular(caminho: str, tipo: str) -> Extrato:
    with open(caminho, "rb") as f:
        dados = f.read()
    if tipo == "xlsx":
        import openpyxl

        wb = openpyxl.load_workbook(io.BytesIO(dados), data_only=True)
        linhas = [list(r) for r in wb.worksheets[0].iter_rows(values_only=True)]
    else:
        try:
            txt = dados.decode("utf-8-sig")
        except UnicodeDecodeError:
            txt = dados.decode("cp1252", errors="replace")
        amostra = "\n".join(txt.split("\n")[:15])
        delim = max([";", "\t", ","], key=amostra.count)
        linhas = list(csv.reader(io.StringIO(txt), delimiter=delim))
    # cabeçalho: primeira linha que tem "data" e ("valor" ou "credito")
    ci = None
    for i, r in enumerate(linhas[:40]):
        n = [norm(c) for c in r]
        if any(c.startswith("data") for c in n) and any(c.startswith(("valor", "credito")) for c in n):
            ci = i
            break
    if ci is None:
        raise ValueError("Não encontrei cabeçalho com 'Data' e 'Valor' no extrato.")
    n = [norm(c) for c in linhas[ci]]
    i_data = next(i for i, c in enumerate(n) if c.startswith("data"))
    i_desc = next((i for i, c in enumerate(n) if c.startswith(("descri", "historico", "lancamento", "memo"))), None)
    i_val = next((i for i, c in enumerate(n) if c in ("valor", "valorrs", "valordolancamento")), None)
    i_cred = next((i for i, c in enumerate(n) if c.startswith("credito")), None)
    i_deb = next((i for i, c in enumerate(n) if c.startswith("debito")), None)
    if i_val is None and i_cred is None:
        raise ValueError("Extrato sem coluna de valor.")
    lanc = []
    for r in linhas[ci + 1:]:
        if i_data >= len(r):
            continue
        d = parse_data(r[i_data])
        if not d:
            continue
        g = lambda i: parse_valor(r[i]) if i is not None and i < len(r) else None  # noqa: E731
        if i_val is not None:
            v = g(i_val)
        else:
            v = (g(i_cred) or 0.0) - abs(g(i_deb) or 0.0)
        if v is None:
            continue
        desc = str(r[i_desc]).strip() if i_desc is not None and i_desc < len(r) and r[i_desc] is not None else ""
        lanc.append(Lancamento(d, "", desc, v, None, os.path.basename(caminho)))
    if not lanc:
        raise ValueError("Extrato sem lançamentos.")
    return _fechar(Extrato(os.path.basename(caminho), "", "", None, None, lanc, "CSV/XLSX"))


def _fechar(e: Extrato) -> Extrato:
    datas = [x.data for x in e.lancamentos]
    e.inicio = e.inicio or min(datas)
    e.fim = e.fim or max(datas)
    for x in e.lancamentos:
        x.banco, x.conta = x.banco or e.banco, x.conta or e.conta
    return e
