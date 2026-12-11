import datetime as dt

import pytest

from conciliador.cli import detectar_tipo, separar_caminhos
from conciliador.parsers.extrato import _RX_ASA, ler_extrato, parse_linhas_pdf
from conciliador.parsers.safra import ler_safra
from conciliador.parsers.varejo import ler_varejo
from conciliador.util import conta_compativel, parse_valor


def test_parse_valor():
    assert parse_valor("1.260,93") == 1260.93 and parse_valor("R$ 12,5") == 12.5 and parse_valor("-R$ 3,00") == -3.0
    assert parse_valor("1260,93") == 1260.93 and parse_valor("  ") is None and parse_valor(5) == 5.0


def test_conta_compativel():
    assert conta_compativel("23184", "600002318-4") and conta_compativel("6000023184", "600002318-4")
    assert not conta_compativel("5878181", "600002318-4") and not conta_compativel("", "600002318-4")


def test_linhas_asa():
    linhas = ["30/10/26 às 09:13:22 Cred Liquid Cart Debito R$ 362,14 R$ 2.868,53",
              "30/10/26 às 10:17:59 Transferência Débito ALCHYMIST HOTELS BRASIL LTDA -R$ 2.506,39 R$ 1.370,53",
              "Ag.: | Conta:", "Página 1 de 9"]
    lanc, fmt = parse_linhas_pdf(linhas, "x.pdf", "ASA", "600002318-4", 2026)
    assert fmt.endswith("ASA)") and [l.valor for l in lanc] == [362.14, -2506.39]
    assert lanc[0].data == dt.date(2026, 10, 30) and lanc[0].descricao == "Cred Liquid Cart Debito" and lanc[0].saldo == 2868.53


def test_linhas_generico():
    lanc, fmt = parse_linhas_pdf(["05/10 PIX RECEBIDO 1.234,56 C", "05/10 TARIFA 10,00 D"], "x.pdf", "B", "1", 2026)
    assert [l.valor for l in lanc] == [1234.56, -10.0] and lanc[0].data == dt.date(2026, 10, 5)


def test_separar_caminhos_arrastar_e_soltar():
    assert separar_caminhos('"C:\\Meus Docs\\vendas.xls" C:\\x\\rec.csv "C:\\y\\ext.pdf"') == ["C:\\Meus Docs\\vendas.xls", "C:\\x\\rec.csv", "C:\\y\\ext.pdf"]
    assert separar_caminhos("& 'C:\\a b\\c.pdf'") == ["C:\\a b\\c.pdf"]


def test_deteccao_de_tipo(cenario):
    assert detectar_tipo(cenario["vf"]) == "varejo"  # .xls que na verdade é xlsx
    assert detectar_tipo(cenario["safra"]) == "safra"
    assert detectar_tipo(cenario["ext"]) == "extrato"


def test_safra_e_varejo(cenario):
    t = ler_safra(cenario["safra"])
    assert len(t) == 8 and t[0].categoria == "debito" and t[3].categoria == "credito" and t[-1].categoria == "pix"
    v = ler_varejo(cenario["vf"])
    assert {(l.data.day, l.codigo) for l in v} >= {(5, "004"), (5, "012"), (1, "005")}


def test_ofx(tmp_path):
    p = tmp_path / "e.ofx"
    p.write_text("OFXHEADER:100\nCHARSET:1252\n<OFX><BANKACCTFROM><ACCTID>12345-6</ACCTID></BANKACCTFROM><BANKTRANLIST><DTSTART>20261001<DTEND>20261031\n"
                 "<STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20261005120000<TRNAMT>29.85<MEMO>PIX RECEBIDO</STMTTRN>"
                 "<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261006<TRNAMT>-10.00<MEMO>TARIFA</STMTTRN></BANKTRANLIST></OFX>", encoding="cp1252")
    e = ler_extrato(str(p))
    assert e.conta == "12345-6" and [l.valor for l in e.lancamentos] == [29.85, -10.0] and e.lancamentos[0].data == dt.date(2026, 10, 5)


def test_safra_colunas_faltando(tmp_path):
    p = tmp_path / "ruim.csv"
    p.write_text("A\tB\n1\t2\n")
    with pytest.raises(ValueError):
        ler_safra(str(p))


def test_pdf_gerado_com_layout_asa(cenario):
    e = ler_extrato(cenario["ext_pdf"])
    assert e.conta == "600002318-4" and (e.inicio, e.fim) == (dt.date(2026, 10, 1), dt.date(2026, 10, 31))
    assert [l.valor for l in e.lancamentos] == [198.62, 49.66, 99.29, -198.62]
    assert detectar_tipo(cenario["ext_pdf"]) == "extrato"
