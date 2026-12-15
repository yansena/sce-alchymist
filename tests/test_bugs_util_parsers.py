"""Regressão (auditoria QA/pentest): valores, datas, linhas ilegíveis, limites de entrada, ReDoS e arquivos corrompidos."""
import datetime as dt
import io
import time
import zipfile

import openpyxl
import pytest

from conciliador import servico
from conciliador.limites import ArquivoRecusado
from conciliador.models import LinhaIgnorada
from conciliador.parsers.extrato import ler_extrato
from conciliador.parsers.safra import ler_safra
from conciliador.parsers.varejo import ler_varejo
from conciliador.util import centavos, parse_data, parse_valor


# ------------------------------------------------------------------ CA-ENT-08 parse_valor
@pytest.mark.parametrize("entrada,esperado", [
    ("1.260", 1260.0), ("R$ 1.234", 1234.0), ("1.234.567", 1234567.0), ("1.260,00", 1260.0), ("12.5", 12.5), ("29.85", 29.85),
    ("1,234.56", 1234.56), ("(12,00)", -12.0), ("-1.260", -1260.0), ("1.260-", -1260.0), ("0.123", 0.123), ("1,5", 1.5),
])
def test_parse_valor_milhar_e_formatos(entrada, esperado):
    assert parse_valor(entrada) == esperado


@pytest.mark.parametrize("entrada", [".", ",", "abc", "R$", "1.2.3", "--", "1,2,3"])
def test_parse_valor_ilegivel_levanta_valueerror(entrada):
    with pytest.raises(ValueError):
        parse_valor(entrada)


def test_parse_valor_vazio_e_none():
    assert parse_valor(None) is None and parse_valor("  ") is None and parse_valor("") is None


def test_parse_valor_ponto_decimal_para_ofx():
    assert parse_valor("1.260", ponto_decimal=True) == 1.26
    assert parse_valor("-10.00", ponto_decimal=True) == -10.0
    assert parse_valor("1234,56", ponto_decimal=True) == 1234.56
    assert parse_valor("1,234.56", ponto_decimal=True) == 1234.56


def test_centavos_helper():
    assert centavos(0.05) == 5 and centavos(100.12 - 100.07) == 5 and centavos(-1.005 + 0.0) in (-100, -101) and centavos(89.55000000000001) == 8955


# ------------------------------------------------------------------ CA-ENT-09 parse_data
def test_parse_data_impossivel_levanta_valueerror():
    with pytest.raises(ValueError):
        parse_data("31/02/2026")
    with pytest.raises(ValueError):
        parse_data("2026-13-40")
    assert parse_data("texto") is None


# ------------------------------------------------------------------ CA-ENT-09/10 linhas ilegíveis
CAB = "DataVenda\tDataPagamento\tNSU\tProduto\tModalidade\tValorTotalVenda\tTaxaAdmPercentual\tValorRecebido\tConta"


def _safra(tmp_path, linhas, nome="rec.csv"):
    p = tmp_path / nome
    p.write_bytes(("\r\n".join([CAB] + linhas) + "\r\n").encode("cp1252"))
    return str(p)


def test_safra_linhas_ilegiveis_sao_registradas_com_arquivo_linha_e_motivo(tmp_path):
    p = _safra(tmp_path, [
        "05/10/2026\t06/10/2026\t1\tVisa\tDébito\t100,00\t0,69\t99,31\t6000023184",
        "31/02/2026\t06/10/2026\t2\tVisa\tDébito\t100,00\t0,69\t99,31\t6000023184",
        "05/10/2026\t06/10/2026\t3\tVisa\tDébito\tabc\t0,69\t99,31\t6000023184",
        "xx/yy\t06/10/2026\t4\tVisa\tDébito\t100,00\t0,69\t99,31\t6000023184",
        "05/10/2026\t06/10/2026\t5\tVisa\tDébito\t100,00\t0,69\t\t6000023184",
        "05/10/2026\t06/10/2026\t6\tVisa\tDébito\t50,00\t0,69\t49,65\t6000023184"])
    ign: list[LinhaIgnorada] = []
    t = ler_safra(p, ignoradas=ign)
    assert [x.nsu for x in t] == ["1", "6"]
    assert [i.linha for i in ign] == [3, 4, 5, 6]
    assert all(i.arquivo == "rec.csv" and i.motivo for i in ign)
    assert "31/02/2026" in ign[0].motivo and "inválida" in ign[0].motivo.lower() or "ilegível" in ign[0].motivo.lower()


def test_varejo_valor_ilegivel_e_registrado(tmp_path):
    p = tmp_path / "v.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append([None, "Formato", "Total Vendido", "Nº Vendas"])
    ws.append(["Data: Mon Oct 05 2026 00:00:00 GMT-0300"])
    ws.append([None, "004 - VISA DEBITO", 200.0, 3])
    ws.append([None, "006 - MASTER DEBITO", "abc", 3])
    ws.append(["Data: Mon Feb 31 2026 00:00:00 GMT-0300"])
    ws.append([None, "004 - VISA DEBITO", 10.0, 3])
    wb.save(p)
    ign = []
    linhas = ler_varejo(str(p), ignoradas=ign)
    assert [l.total for l in linhas] == [200.0]
    motivos = " | ".join(i.motivo for i in ign)
    assert len(ign) >= 2 and "abc" in motivos and all(i.arquivo == "v.xlsx" for i in ign)


def test_extrato_csv_linha_com_valor_ou_data_invalida_e_registrada(tmp_path):
    p = tmp_path / "e.csv"
    p.write_text("Data;Descrição;Valor\n06/10/2026;Cred Liquid Cart Debito;198,62\n31/02/2026;X;10,00\n07/10/2026;Y;abc\nSaldo final;;\n", encoding="utf-8")
    e = ler_extrato(str(p))
    assert [l.valor for l in e.lancamentos] == [198.62]
    assert [(i.linha, i.arquivo) for i in e.ignoradas] == [(3, "e.csv"), (4, "e.csv")]


def test_ofx_valor_ilegivel_e_registrado(tmp_path):
    p = tmp_path / "e.ofx"
    p.write_text("OFXHEADER:100\n<OFX><ACCTID>1234-5<STMTTRN><DTPOSTED>20261005<TRNAMT>29.85<MEMO>A</STMTTRN>"
                 "<STMTTRN><DTPOSTED>20261006<TRNAMT>xx<MEMO>B</STMTTRN></OFX>", encoding="utf-8")
    e = ler_extrato(str(p))
    assert len(e.lancamentos) == 1 and len(e.ignoradas) == 1


# ------------------------------------------------------------------ CA-SEG-01 ReDoS
def test_ofx_descricao_gigante_processa_rapido(tmp_path):
    p = tmp_path / "e.ofx"
    p.write_text("OFXHEADER:100\n<OFX><ACCTID>1234-5<STMTTRN><DTPOSTED>20261005<TRNAMT>29.85<MEMO>" + "liq" * 40000 + "</STMTTRN></OFX>", encoding="utf-8")
    from conciliador import engine as E
    from builders import cfg, d
    t0 = time.perf_counter()
    e = ler_extrato(str(p))
    por_cat, outros = E.classificar_lancamentos([e], cfg())
    assert time.perf_counter() - t0 < 2.0
    assert len(e.lancamentos[0].descricao) <= 500


def test_pdf_linha_patologica_nao_trava():
    from conciliador.parsers.extrato import parse_linhas_pdf
    ruins = ["30/10/26 às 09:13:22 " + "a " * 2000 + "R$ 1,00", "01/10 " + " " * 3000 + "x" * 3000 + " 1,00", "01/10 " + "1." * 3000]
    t0 = time.perf_counter()
    parse_linhas_pdf(ruins, "x.pdf", "", "", 2026)
    assert time.perf_counter() - t0 < 2.0


# ------------------------------------------------------------------ CA-SEG-02 limites
def test_arquivo_maior_que_limite_e_recusado(tmp_path, monkeypatch):
    from conciliador import limites
    monkeypatch.setattr(limites, "MAX_BYTES", 1000)
    p = tmp_path / "grande.csv"
    p.write_text("a;b\n" * 1000)
    with pytest.raises(ArquivoRecusado) as ei:
        servico.detectar_tipo(str(p))
    assert "grande.csv" in str(ei.value) and "MB" in str(ei.value) or "limite" in str(ei.value)
    a = servico.Sessao().adicionar(str(p))
    assert not a.ok and "limite" in (a.texto + a.detalhe).lower()


def test_csv_com_linhas_demais_e_recusado(tmp_path, monkeypatch):
    from conciliador import limites
    monkeypatch.setattr(limites, "MAX_LINHAS", 50)
    p = _safra(tmp_path, ["05/10/2026\t06/10/2026\t1\tVisa\tDébito\t100,00\t0,69\t99,31\t6000023184"] * 100)
    with pytest.raises(ArquivoRecusado) as ei:
        ler_safra(p)
    assert "linhas" in str(ei.value)


def test_xlsx_com_taxa_de_compressao_absurda_e_recusado(tmp_path):
    p = tmp_path / "bomba.xlsx"
    with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("xl/worksheets/sheet1.xml", "0" * (30 * 1024 * 1024))
    with pytest.raises(ArquivoRecusado) as ei:
        ler_extrato(str(p))
    assert "compress" in str(ei.value).lower()
    a = servico.Sessao().adicionar(str(p))
    assert not a.ok


def test_xlsx_descomprimido_acima_do_limite_e_recusado(tmp_path, monkeypatch):
    from conciliador import limites
    monkeypatch.setattr(limites, "MAX_XLSX_DESCOMPRIMIDO", 10_000)
    p = tmp_path / "x.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    for i in range(2000):
        ws.append([f"linha {i}", i, "texto qualquer para ocupar espaço" * 3])
    wb.save(p)
    with pytest.raises(ArquivoRecusado) as ei:
        ler_extrato(str(p))
    assert "descomprim" in str(ei.value).lower()


def test_pdf_com_paginas_demais_e_recusado(tmp_path, monkeypatch):
    from conciliador import limites
    monkeypatch.setattr(limites, "MAX_PAGINAS_PDF", 2)
    from reportlab.pdfgen import canvas
    p = tmp_path / "e.pdf"
    c = canvas.Canvas(str(p))
    for i in range(4):
        c.drawString(30, 800, f"pagina {i}")
        c.showPage()
    c.save()
    with pytest.raises(ArquivoRecusado) as ei:
        ler_extrato(str(p))
    assert "página" in str(ei.value)


def test_xlsx_com_entidade_xml_nao_expande(tmp_path):
    """XML com entidade externa/expansão não pode ser resolvido (defusedxml)."""
    p = tmp_path / "e.xlsx"
    wb = openpyxl.Workbook()
    wb.active.append(["Data", "Descrição", "Valor"])
    wb.active.append(["06/10/2026", "A", "1,00"])
    wb.save(p)
    bruto = io.BytesIO()
    with zipfile.ZipFile(p) as zin, zipfile.ZipFile(bruto, "w", zipfile.ZIP_DEFLATED) as zout:
        for it in zin.infolist():
            dados = zin.read(it.filename)
            if it.filename == "xl/worksheets/sheet1.xml":
                dados = dados.replace(b"<worksheet", b'<!DOCTYPE x [<!ENTITY a "AAAAAAAAAA"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;">]><worksheet', 1)
            zout.writestr(it, dados)
    p.write_bytes(bruto.getvalue())
    with pytest.raises(ValueError) as ei:
        ler_extrato(str(p))
    assert "XML" in str(ei.value) or "Excel" in str(ei.value)


def test_leitura_e_cacheada_entre_detectar_descrever_e_processar(cenario, monkeypatch, tmp_path):
    from conciliador.parsers import leitura
    chamadas = {"n": 0}
    orig = leitura._ler_abas_xlsx

    def contador(*a, **k):
        chamadas["n"] += 1
        return orig(*a, **k)

    monkeypatch.setattr(leitura, "_ler_abas_xlsx", contador)
    s = servico.Sessao()
    assert s.adicionar(cenario["vf"]).ok
    antes = chamadas["n"]
    assert antes <= 1  # detectar + descrever = 1 leitura do xlsx
    from conciliador.config import carregar
    servico.processar("debito", {"varejo": cenario["vf"], "safra": cenario["safra"], "extratos": [cenario["ext"]]}, carregar("/inexistente"), str(tmp_path / "o"))
    assert chamadas["n"] == antes  # processar reaproveita


# ------------------------------------------------------------------ BUG-N3 corrompidos
def test_pdf_corrompido_nao_e_extrato(tmp_path):
    p = tmp_path / "ruim.pdf"
    p.write_bytes(b"%PDF-1.4\nlixo sem estrutura")
    assert servico.detectar_tipo(str(p)) is None
    a = servico.Sessao().adicionar(str(p))
    assert not a.ok and "Não reconheci" in a.texto and "corromp" in a.detalhe.lower()


def test_ofx_corrompido_nao_e_extrato(tmp_path):
    p = tmp_path / "ruim.ofx"
    p.write_text("OFXHEADER:100\n<OFX><STMTTRN>isto nao e um lancamento</OFX>", encoding="utf-8")
    assert servico.detectar_tipo(str(p)) is None
    assert not servico.Sessao().adicionar(str(p)).ok


# ------------------------------------------------------------------ CA-CLI-07 erros em português
def test_processar_arquivo_corrompido_da_erro_em_portugues(cenario, tmp_path):
    from conciliador.config import carregar
    ruim = tmp_path / "ruim.pdf"
    ruim.write_bytes(b"%PDF-1.4\nlixo")
    with pytest.raises(ValueError) as ei:
        servico.processar("debito", {"varejo": cenario["vf"], "safra": cenario["safra"], "extratos": [str(ruim)]}, carregar("/inexistente"), str(tmp_path / "o"))
    msg = str(ei.value)
    assert "ruim.pdf" in msg and "Root" not in msg and "object" not in msg


def test_executar_com_limite_interrompe_codigo_python_em_laco():
    from conciliador import limites

    def laco():
        while True:
            pass

    t0 = time.perf_counter()
    with pytest.raises(ArquivoRecusado) as ei:
        limites.executar_com_limite(laco, 0.5, "demorou demais")
    assert "demorou" in str(ei.value) and time.perf_counter() - t0 < 5
    assert limites.executar_com_limite(lambda: 42, 5, "x") == 42
    with pytest.raises(KeyError):
        limites.executar_com_limite(lambda: {}["a"], 5, "x")
