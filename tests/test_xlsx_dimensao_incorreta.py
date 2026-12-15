"""Regressão: XLSX cujo <dimension ref="A1"> está errado (export real do Varejo Fácil) devia ser lido por inteiro."""
import datetime as dt
import re
import zipfile

import openpyxl

from conciliador import servico
from conciliador.parsers import extrato, leitura, safra, varejo

from amostra import CAB_SAFRA, gravar_vf


def _forcar_dimensao_a1(origem, destino):
    with zipfile.ZipFile(origem) as zin, zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            dados = zin.read(item.filename)
            if item.filename.startswith("xl/worksheets/sheet"):
                txt = dados.decode("utf-8")
                assert "<dimension" in txt

                txt = re.sub(r'<dimension ref="[^"]*"\s*/>', '<dimension ref="A1"/>', txt)
                assert 'ref="A1"/>' in txt
                dados = txt.encode("utf-8")
            zout.writestr(item, dados)


def test_varejo_xlsx_com_dimensao_errada(tmp_path):
    ok = tmp_path / "ok.xlsx"
    gravar_vf(str(ok), {dt.date(2026, 10, 5): {"004 - VISA DEBITO": 200.0, "012 - PIX ": 90.0}})
    ruim = tmp_path / "ResumoVendas_ruim.xls"
    _forcar_dimensao_a1(ok, ruim)
    assert servico.detectar_tipo(str(ruim)) == "varejo"
    linhas = varejo.ler_varejo(str(ruim))
    assert {(l.codigo, l.total) for l in linhas} == {("004", 200.0), ("012", 90.0)}
    leitura.limpar_cache()


def test_safra_xlsx_com_dimensao_errada(tmp_path):
    ok = tmp_path / "s.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(CAB_SAFRA.split("\t"))
    ws.append(["05/10/2026", "06/10/2026", "111", "Visa", "Débito", "200,00", "0,69", "198,62", "6000023184"])
    wb.save(ok)
    ruim = tmp_path / "safra_ruim.xlsx"
    _forcar_dimensao_a1(ok, ruim)
    assert safra.eh_safra(str(ruim))
    assert len(safra.ler_safra(str(ruim))) == 1
    leitura.limpar_cache()


def test_extrato_xlsx_com_dimensao_errada(tmp_path):
    ok = tmp_path / "e.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Data", "Descrição", "Valor"])
    ws.append(["05/10/2026", "PIX RECEBIDO", "90,00"])
    wb.save(ok)
    ruim = tmp_path / "extrato_ruim.xlsx"
    _forcar_dimensao_a1(ok, ruim)
    leitura.limpar_cache()
    ex = extrato.ler_extrato(str(ruim))
    assert len(ex.lancamentos) == 1
    leitura.limpar_cache()
