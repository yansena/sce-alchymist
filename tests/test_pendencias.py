import openpyxl

from conciliador import engine as E, pendencias
from conciliador.config import carregar
from conciliador.parsers.extrato import ler_extrato
from conciliador.parsers.safra import ler_safra
from conciliador.parsers.varejo import ler_varejo


def dados_da_aba(ws):
    """Linhas de dados (depois do cabeçalho em maiúsculas que começa por MODALIDADE)."""
    linhas = list(ws.iter_rows(values_only=True))
    i = next(i for i, r in enumerate(linhas) if r[0] == "MODALIDADE")
    return linhas[i + 1:]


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
    linhas = dados_da_aba(wb["Vendas não conciliadas"])
    assert linhas[0][3] == "112" and linhas[0][10] == "FURO"
    dia = dados_da_aba(wb["Por dia de venda"])[0]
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


def test_relatorios_tem_logo_marca_dagua_e_paleta(cenario, tmp_path):
    import zipfile

    from conciliador import report
    r = rodar(cenario, "debito", [cenario["ext"]])
    f = tmp_path / "rel.xlsx"
    report.gerar(r, str(f), {"Varejo Fácil": "v.xls"}, [])
    z = zipfile.ZipFile(f)
    midias = [n for n in z.namelist() if n.startswith("xl/media/")]
    assert len(midias) >= 3  # logo, marca d'água de impressão e marca d'água de tela
    assert any("vmlDrawing" in n for n in z.namelist())  # imagem no cabeçalho de impressão (marca d'água)
    estilos = z.read("xl/styles.xml").decode()
    assert "FF1F3A68" in estilos and "FFB8863F" in estilos  # azul-marinho e dourado do padrão
    wb = openpyxl.load_workbook(f)
    assert wb.sheetnames[0] == "Resumo" and "Transações Safra" in wb.sheetnames
    assert wb["Resumo"]["B6"].value.startswith("Dos R$")  # manchete calculada
