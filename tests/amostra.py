"""Gera arquivos SINTÉTICOS (no mesmo layout dos reais) para testes e para o teste de fumaça do .exe."""
import datetime as dt
import os
import sys

import openpyxl

CAB_SAFRA = "DataVenda\tDataPagamento\tNSU\tProduto\tModalidade\tValorTotalVenda\tTaxaAdmPercentual\tValorRecebido\tConta"


def _fmt(v):
    return f"{v:.2f}".replace(".", ",")


def linha_safra(dv, dp, nsu, produto, modal, bruto, taxa, liq, conta):
    return "\t".join([dv, dp, nsu, produto, modal, _fmt(bruto), _fmt(taxa), _fmt(liq), conta])


def gravar_vf(caminho, dias: dict):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Relatório"
    ws.append([None, "Formato", "Total Vendido", "Nº Vendas", "Qtd. Itens"])
    for d, fmts in dias.items():
        ws.append([f"Data: {d:%a %b %d %Y} 00:00:00 GMT-0300 (Horário Padrão de Brasília)"])
        for nome, tot in fmts.items():
            ws.append([None, nome, tot, 3.0, 5.0])
        ws.append([None, "Total Venda:", "  1.000,00", "  3"])
    ws.append([None, "Total Geral:", "  1.000,00", "  3"])
    wb.create_sheet("Parâmetros").append(["Parâmetros definidos para o relatório"])
    wb.save(caminho)


def gravar_pdf_asa(caminho, linhas):
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(caminho, pagesize=A4)
    c.setFont("Helvetica", 8)
    y = 800
    for ln in ["ASA SOCIEDADE DE CREDITO, FINANCIAMENTO E INVESTIMENTO SA", "Extrato da conta De: 01/10/2026 Até:31/10/2026",
               "Alchymist Hotels Brasil Ltda", "Agência: 0001 Conta: 600002318-4", "Histórico de movimentações"] + linhas:
        c.drawString(30, y, ln)
        y -= 14
    c.save()


def gerar(pasta, pdf=False) -> dict:
    """Cenário: Débito 05/10 Visa ok / Master não pago; débito 06/10 pago 09/10; crédito duplicado; 3 Pix (1 falta)."""
    os.makedirs(pasta, exist_ok=True)
    vf = os.path.join(pasta, "vendas.xls")  # extensão enganosa de propósito (é xlsx, como no Varejo Fácil)
    gravar_vf(vf, {
        dt.date(2026, 10, 5): {"004 - VISA DEBITO": 200.0, "006 - MASTER DEBITO": 100.0, "012 - PIX ": 90.0, "001 - DINHEIRO": 10.0},
        dt.date(2026, 10, 6): {"004 - VISA DEBITO": 50.0},
        dt.date(2026, 10, 1): {"005 - VISA CREDITO": 101.0},
    })
    linhas = [CAB_SAFRA,
              linha_safra("05/10/2026", "06/10/2026", "111", "Visa", "Débito", 200.0, 0.69, 198.62, "6000023184"),
              linha_safra("05/10/2026", "06/10/2026", "112", "Mastercard", "Débito", 100.0, 0.69, 99.31, "6000023184"),
              linha_safra("06/10/2026", "07/10/2026", "113", "Visa", "Débito", 50.0, 0.69, 49.66, "6000023184"),
              linha_safra("01/10/2026", "31/10/2026", "114", "Visa", "Crédito à vista", 101.0, 1.69, 99.29, "6000023184"),
              linha_safra("01/10/2026", "31/10/2026", "114", "Visa", "Crédito à vista", 101.0, 1.69, 99.29, "6000023184"),  # duplicada
              linha_safra("05/10/2026", "05/10/2026", "8,69966E+11", "Pix", "Pix", 30.0, 0.01, 29.85, "5878181"),
              linha_safra("05/10/2026", "05/10/2026", "5,51447E+11", "Pix", "Pix", 40.0, 0.01, 39.85, "5878181"),
              linha_safra("05/10/2026", "05/10/2026", "7,51036E+11", "Pix", "Pix", 20.0, 0.01, 19.85, "5878181"), ""]
    safra = os.path.join(pasta, "rec.csv")
    with open(safra, "wb") as f:
        f.write("\r\n".join(linhas).encode("cp1252"))
    out = dict(vf=vf, safra=safra)
    ext = os.path.join(pasta, "extrato_cartoes.csv")
    with open(ext, "w", encoding="utf-8") as f:
        f.write("Extrato;;;\nData;Descrição;Valor;Saldo\n06/10/2026;Cred Liquid Cart Debito;198,62;198,62\n"
                "09/10/2026;Cred Liquid Cart Debito;49,66;248,28\n31/10/2026;Cred Liquid Cart Credito;99,29;347,57\n"
                "07/10/2026;Transferência Débito;-198,62;0\n")
    out["ext"] = ext
    with open(os.path.join(pasta, "extrato_pix.csv"), "w", encoding="utf-8") as f:
        f.write("Data;Histórico;Valor\n05/10/2026;PIX RECEBIDO FULANO;29,85\n05/10/2026;PIX RECEBIDO CICLANO;39,85\n")
    out["ext_pix"] = os.path.join(pasta, "extrato_pix.csv")
    if pdf:
        out["ext_pdf"] = os.path.join(pasta, "extrato_asa.pdf")
        gravar_pdf_asa(out["ext_pdf"], [
            "06/10/26 às 05:41:29 Cred Liquid Cart Debito R$ 198,62 R$ 198,62",
            "09/10/26 às 05:41:29 Cred Liquid Cart Debito R$ 49,66 R$ 248,28",
            "31/10/26 às 05:41:29 Cred Liquid Cart Credito R$ 99,29 R$ 347,57",
            "07/10/26 às 10:17:59 Transferência Débito ALCHYMIST HOTELS BRASIL LTDA -R$ 198,62 R$ 0,00"])
    return out


if __name__ == "__main__":
    print("\n".join(f"{k}={v}" for k, v in gerar(sys.argv[1], pdf="--pdf" in sys.argv).items()))
