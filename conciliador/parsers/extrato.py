"""Extratos bancários: PDF (layout ASA validado + genérico), OFX e CSV/XLSX tabular."""
from __future__ import annotations

import datetime as dt
import os
import re

from .. import limites
from ..limites import ArquivoRecusado
from ..models import Extrato, Lancamento, LinhaIgnorada
from ..util import CampoIlegivel, exigir_data, exigir_valor, norm, parse_data, parse_valor
from . import leitura

MAX_DESCRICAO = 500  # descrições maiores são truncadas na leitura (relatório e regex não precisam de mais que isso)
MAX_LINHA_PDF = 500  # linhas de PDF maiores que isso não são lançamentos (e travariam regex com backtracking)

# As linhas de PDF têm os espaços colapsados (' ' único) ANTES de casar: sem '\s*' adjacente a '.*?' não há backtracking polinomial.
# 30/10/26 às 09:13:22 Cred Liquid Cart Debito R$ 362,14 R$ 2.868,53   (valor negativo: -R$ 2.506,39)
_RX_ASA = re.compile(r"^(\d{2}/\d{2}/\d{2,4}) às (\d{2}:\d{2}:\d{2}) (.*?) ?(-?)R\$ ?([\d.]+,\d{2}) R\$ ?([\d.]+,\d{2})$")
# genérico: 30/10/2026 DESCRIÇÃO ... 1.234,56 [C|D] [saldo]
_VAL = r"-?R?\$? ?[\d.]+,\d{2}-? ?[CD]?"
_RX_GEN = re.compile(rf"^(\d{{2}}/\d{{2}}(?:/\d{{2,4}})?) (.*?) ({_VAL})(?: {_VAL})?$")
_RX_INICIA_DATA = re.compile(r"^\d{2}/\d{2}")


def _tipo(caminho: str) -> str:
    limites.checar_tamanho(caminho)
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
    except ArquivoRecusado:
        raise
    except Exception:
        return False


# ----------------------------------------------------------------------------------------- PDF
def parse_linhas_pdf(linhas: list[str], arquivo: str, banco: str, conta: str, ano_padrao: int,
                     ignoradas: list[LinhaIgnorada] | None = None) -> tuple[list[Lancamento], str]:
    ignoradas = ignoradas if ignoradas is not None else []
    saida: list[Lancamento] = []
    prontas: list[tuple[int, str]] = []
    for n, ln in enumerate(linhas, start=1):
        ln = re.sub(r"\s+", " ", ln).strip()
        if len(ln) > MAX_LINHA_PDF:
            if _RX_INICIA_DATA.match(ln):
                ignoradas.append(LinhaIgnorada(arquivo, n, f"linha com mais de {MAX_LINHA_PDF} caracteres (não parece um lançamento)", "Extrato"))
            continue
        prontas.append((n, ln))
    for n, ln in prontas:
        m = _RX_ASA.match(ln)
        if m:
            d, h, desc, neg, v, s = m.groups()
            try:
                data = exigir_data(d, "Data")
                val = exigir_valor(v, "Valor")
                saldo = parse_valor(s)
            except (CampoIlegivel, ValueError) as e:
                ignoradas.append(LinhaIgnorada(arquivo, n, str(e), "Extrato"))
                continue
            saida.append(Lancamento(data, h, desc.strip(), -val if neg else val, saldo, arquivo, banco, conta))
    if saida:
        return saida, "PDF (layout ASA)"
    for n, ln in prontas:  # melhor esforço para outros layouts
        m = _RX_GEN.match(ln)
        if not m:
            continue
        d, desc, v = m.groups()
        if len(d) == 5:
            d += f"/{ano_padrao}"
        s = v.strip()
        neg = s.startswith("-") or s.endswith("-") or s.upper().endswith("D")
        try:
            data = exigir_data(d, "Data")
            val = exigir_valor(re.sub(r"[CD]$", "", s.strip(), flags=re.I), "Valor")
        except CampoIlegivel as e:
            ignoradas.append(LinhaIgnorada(arquivo, n, str(e), "Extrato"))
            continue
        saida.append(Lancamento(data, "", desc.strip(), -abs(val) if neg else abs(val), None, arquivo, banco, conta))
    return saida, "PDF (genérico)"


_RX_FIM_NOME_BANCO = re.compile(r"\s{2,}|\s+\d{2}/\d{2}/\d{2,4}|\s+(?:Conta|Ag[êe]ncia|De|Per[íi]odo|Extrato)\s*:|\s+-\s+Extrato", re.I)


def _nome_banco(linhas: list[str]) -> str:
    """Nome do banco no topo do PDF: 1ª linha NÃO vazia, que não comece por data, até onde começam data/conta/agência.
    Não depende de espaço duplo (o texto extraído do PDF costuma ter espaços colapsados) nem de a 1ª linha estar preenchida."""
    for ln in linhas[:10]:
        ln = ln.strip()
        if not ln or _RX_INICIA_DATA.match(ln):
            continue
        nome = _RX_FIM_NOME_BANCO.split(ln, maxsplit=1)[0].strip(" -:·")
        if re.search(r"[^\W\d_]", nome):
            return nome[:80]
    return ""


def _ler_pdf(caminho: str) -> Extrato:
    import pdfplumber

    nome = os.path.basename(caminho)

    def extrair() -> list[str]:
        saida: list[str] = []
        with pdfplumber.open(caminho) as pdf:
            if len(pdf.pages) > limites.MAX_PAGINAS_PDF:
                raise ArquivoRecusado(f"O PDF {nome} tem {len(pdf.pages)} páginas, acima do limite de {limites.MAX_PAGINAS_PDF}. "
                                      "Exporte um período menor.")
            for pg in pdf.pages:
                saida.extend((pg.extract_text() or "").split("\n"))
        return saida

    try:
        linhas = limites.executar_com_limite(extrair, limites.MAX_SEGUNDOS_PDF,
                                             f"A leitura do PDF {nome} passou de {limites.MAX_SEGUNDOS_PDF} segundos e foi interrompida: "
                                             "o arquivo está corrompido ou é grande/complexo demais.")
    except ArquivoRecusado:
        raise
    except Exception as e:  # pdfminer: "No /Root object!", PDF truncado, criptografado...
        raise ValueError(f"O PDF {nome} está corrompido ou não pôde ser lido ({type(e).__name__}).") from e
    topo = "\n".join(linhas[:40])
    banco = _nome_banco(linhas)
    cab = topo.split("Histórico")[0]
    m = re.search(r"Conta:\s*([\d.\-]+)", cab)
    conta = m[1] if m else ""
    m = re.search(r"De:\s*(\d{2}/\d{2}/\d{4})\s*At[ée]:\s*(\d{2}/\d{2}/\d{4})", topo)
    try:
        ini, fim = (parse_data(m[1]), parse_data(m[2])) if m else (None, None)
    except ValueError:
        ini, fim = None, None
    ign: list[LinhaIgnorada] = []
    lanc, fmt = parse_linhas_pdf(linhas, nome, banco, conta, (fim or dt.date.today()).year, ign)
    if not lanc:
        raise ValueError("Não consegui ler os lançamentos deste PDF (layout não reconhecido).")
    e = _fechar(Extrato(nome, banco, conta, ini, fim, lanc, fmt))
    e.ignoradas = ign
    return e


# ----------------------------------------------------------------------------------------- OFX
def _ler_ofx(caminho: str) -> Extrato:
    dados = leitura.ler_bytes(caminho)
    nome = os.path.basename(caminho)
    txt = dados.decode("cp1252" if re.search(rb"CHARSET:\s*1252", dados[:600]) else "utf-8", errors="replace")

    def tag(bloco: str, nome_tag: str) -> str:
        m = re.search(rf"<{nome_tag}>\s*([^<\r\n]*)", bloco, re.I)
        return m[1].strip() if m else ""

    conta = tag(txt, "ACCTID")
    banco = tag(txt, "ORG") or tag(txt, "BANKID")
    lanc: list[Lancamento] = []
    ign: list[LinhaIgnorada] = []
    for n, bloco in enumerate(re.findall(r"<STMTTRN>(.*?)(?:</STMTTRN>|(?=<STMTTRN>)|$)", txt, re.I | re.S), start=1):
        try:
            data = exigir_data(tag(bloco, "DTPOSTED"), "Data")
            val = exigir_valor(tag(bloco, "TRNAMT"), "Valor", ponto_decimal=True)  # OFX: ponto é decimal
        except CampoIlegivel as e:
            ign.append(LinhaIgnorada(nome, n, f"lançamento OFX nº {n}: {e}", "Extrato"))
            continue
        desc = " ".join(x for x in (tag(bloco, "MEMO"), tag(bloco, "NAME")) if x)
        lanc.append(Lancamento(data, "", desc, val, None, nome, banco, conta))
    if not lanc:
        raise ValueError("OFX sem lançamentos legíveis." + (f" ({len(ign)} lançamento(s) ilegível(is))" if ign else ""))
    try:
        ini, fim = parse_data(tag(txt, "DTSTART")), parse_data(tag(txt, "DTEND"))
    except ValueError:
        ini = fim = None
    e = _fechar(Extrato(nome, banco, conta, ini, fim, lanc, "OFX"))
    e.ignoradas = ign
    return e


# ----------------------------------------------------------------------------------------- CSV / XLSX
def _ler_tabular(caminho: str, tipo: str) -> Extrato:
    dados = leitura.ler_bytes(caminho)
    nome = os.path.basename(caminho)
    if tipo == "xlsx":
        abas = leitura.abas_xlsx(caminho)
        linhas = [list(r) for r in abas[0]] if abas else []
    else:
        try:
            txt = dados.decode("utf-8-sig")
        except UnicodeDecodeError:
            txt = dados.decode("cp1252", errors="replace")
        amostra = "\n".join(txt.split("\n")[:15])
        delim = max([";", "\t", ","], key=amostra.count)
        linhas = leitura.linhas_csv(txt, delim, caminho)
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
    lanc: list[Lancamento] = []
    ign: list[LinhaIgnorada] = []
    for num, r in enumerate(linhas[ci + 1:], start=ci + 2):
        if i_data >= len(r):
            continue
        try:
            d = parse_data(r[i_data])
        except ValueError as e:
            ign.append(LinhaIgnorada(nome, num, f"Data {e}", "Extrato"))
            continue
        if not d:  # linha sem data (título, saldo final, total): não é lançamento
            continue
        g = lambda i, rot: parse_valor_campo(r[i], rot) if i is not None and i < len(r) else None  # noqa: E731
        try:
            if i_val is not None:
                v = g(i_val, "Valor")
            else:
                v = (g(i_cred, "Crédito") or 0.0) - abs(g(i_deb, "Débito") or 0.0)
        except CampoIlegivel as e:
            ign.append(LinhaIgnorada(nome, num, str(e), "Extrato"))
            continue
        if v is None:
            continue
        desc = str(r[i_desc]).strip() if i_desc is not None and i_desc < len(r) and r[i_desc] is not None else ""
        lanc.append(Lancamento(d, "", desc, v, None, nome))
    if not lanc:
        raise ValueError("Extrato sem lançamentos." + (f" ({len(ign)} linha(s) ilegível(is))" if ign else ""))
    e = _fechar(Extrato(nome, "", "", None, None, lanc, "CSV/XLSX"))
    e.ignoradas = ign
    return e


def parse_valor_campo(v, rotulo: str) -> float | None:
    """Vazio = None; texto que não é número = CampoIlegivel."""
    try:
        return parse_valor(v)
    except ValueError:
        raise CampoIlegivel(f"{rotulo} ilegível ({str(v)!r})") from None


def _fechar(e: Extrato) -> Extrato:
    datas = [x.data for x in e.lancamentos]
    e.inicio = e.inicio or min(datas)
    e.fim = e.fim or max(datas)
    for x in e.lancamentos:
        x.banco, x.conta = x.banco or e.banco, x.conta or e.conta
        x.descricao = x.descricao[:MAX_DESCRICAO]
    return e
