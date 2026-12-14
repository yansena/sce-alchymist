import openpyxl

from conciliador import engine as E, pendencias
from conciliador.config import carregar
from conciliador.parsers.extrato import ler_extrato
from conciliador.parsers.safra import ler_safra
from conciliador.parsers.varejo import ler_varejo


def rodar(cenario, opcao, extratos):
    return E.conciliar(opcao, ler_varejo(cenario["vf"]), ler_safra(cenario["safra"]), [ler_extrato(p) for p in extratos], carregar("/inexistente"))


def test_varios_dias_gera_pendencias(cenario, tmp_path):
    r = rodar(cenario, "debito", [cenario["ext"]])
    assert pendencias.multiplos_dias(r)
    dados = pendencias.coletar(r)
    # único furo: Mastercard 100,00 vendido em 05/10 (líquido 99,31), nunca pago
    furos = [v for v in dados["vendas"] if v[10] == "FURO"]
    assert [(v[3], v[7]) for v in furos] == [("112", 99.31)]
    assert dados["creditos"] == []
    assert [p[1].day for p in dados["pagto"]] == [6]  # só a data de pagamento 06/10 tem lote sem pagamento
    f = tmp_path / "pend.xlsx"
    pendencias.gerar(r, str(f), dados)
    wb = openpyxl.load_workbook(f)
    assert wb.sheetnames == ["Resumo", "Por dia de venda", "Por dia de pagamento", "Vendas não conciliadas", "Créditos sem venda"]
    linhas = list(wb["Vendas não conciliadas"].iter_rows(values_only=True))
    assert linhas[1][3] == "112" and linhas[1][10] == "FURO"
    dia = list(wb["Por dia de venda"].iter_rows(values_only=True))[1]
    assert dia[0] == "Débito" and "não confirmado" in dia[11].lower()


def test_um_dia_nao_gera(cenario):
    r = rodar(cenario, "pix", [cenario["ext_pix"]])  # 1 dia de venda e 1 data de pagamento
    assert not pendencias.multiplos_dias(r)


def test_sem_pendencia_nao_exporta(cenario, tmp_path):
    ext = tmp_path / "completo.csv"
    ext.write_text("Data;Descrição;Valor\n06/10/2026;Cred Liquid Cart Debito;198,62\n06/10/2026;Cred Liquid Cart Debito;99,31\n"
                   "07/10/2026;Cred Liquid Cart Debito;49,66\n", encoding="utf-8")
    r = rodar(cenario, "debito", [str(ext)])
    d = pendencias.coletar(r)
    assert d["vendas"] == [] and d["creditos"] == [] and d["pagto"] == [] and d["venda"] == []
    assert not pendencias.tem_pendencia(d)
