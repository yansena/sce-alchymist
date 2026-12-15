"""Correções da rodada final de QA: BUG-F1 (manchete x cartão), BUG-F2 (conta ausente/curta), BUG-F3 (parse_valor), BUG-F4 (mensagem de limite), ENT-05."""
import re

import pytest

from builders import cfg, extrato, lanc, tx, vf
from conciliador import cli, engine as E, limites, report, servico
from conciliador.util import brl, parse_valor


# ------------------------------------------------------------------ BUG-F1
def _res_qa():
    """Safra débito no mesmo dia: Visa 100 (ok), Master 50 (sem crédito), Elo 100 (crédito 95), Amex 20 (conta sem extrato), Maestro -35 (estorno)."""
    trans = [tx(5, 6, 100.0, 100.0, nsu="1", produto="Visa"), tx(5, 6, 50.0, 50.0, nsu="2", produto="Master"),
             tx(5, 6, 100.0, 100.0, nsu="3", produto="Elo"), tx(5, 6, 20.0, 20.0, nsu="4", produto="Amex", conta="9999999"),
             tx(5, 6, 35.0, -35.0, nsu="5", produto="Maestro")]
    return E.conciliar("debito", [vf(5, 305.0)], trans, [extrato([lanc(6, 100.0), lanc(6, 95.0)], conta="6000023184")], cfg())


def test_manchete_usa_o_mesmo_esperado_do_cartao_e_do_console(capsys):
    r = _res_qa()
    stats = report.indicadores(r)
    esp = report.totais(stats)["esp"]
    s = stats["debito"]
    assert esp == s["esperado"] == s["ok"] + s["nao_loc"] + s["sem_extrato"] + s["estorno"]
    assert s["estorno"] == -35.0
    manchete = report.titulo_resumo(stats)
    assert f"Dos {brl(esp)} esperados" in manchete and brl(-35.0) in manchete and "estornos" in manchete
    assert brl(esp + 35.0) not in manchete  # o esperado SEM estorno (295,50) não pode aparecer
    cli.resumo_console(r, stats)
    assert brl(esp) in capsys.readouterr().out


def test_manchete_x_cartao_x_indicador_no_xlsx(tmp_path):
    import openpyxl
    r = _res_qa()
    stats = report.indicadores(r)
    arq = tmp_path / "r.xlsx"
    report.gerar(r, str(arq), {}, [extrato([])])
    ws = openpyxl.load_workbook(arq)["Resumo"]
    textos = [str(c.value) for linha in ws.iter_rows() for c in linha if c.value is not None]
    esp = brl(report.totais(stats)["esp"])
    assert any(t == esp for t in textos)  # cartão
    assert any(t.startswith(f"Dos {esp} esperados") for t in textos)  # manchete


# ------------------------------------------------------------------ BUG-F2
@pytest.mark.parametrize("conta", ["", "12", "  "])
def test_lote_sem_conta_ou_curta_pareia_por_data_e_valor(conta):
    r = E.conciliar("debito", [vf(5, 100.0)], [tx(5, 6, 100.0, 100.0, conta=conta)], [extrato([lanc(6, 100.0)], conta="6000023184")], cfg())
    rc = r.categorias["debito"]
    assert [g.status for g in rc.grupos] == [E.OK]
    assert all(l.status != E.SEM_REG for l in rc.lancamentos)
    assert report.indicadores(r)["debito"]["ok"] == 100.0
    assert all("()" not in a and "conta de recebimento" not in a for a in rc.alertas + r.alertas)


def test_conta_conhecida_sem_extrato_continua_sem_extrato_e_alerta_cita_so_a_conta():
    r = E.conciliar("debito", [vf(5, 100.0)], [tx(5, 6, 100.0, 100.0, conta="7777777")], [extrato([lanc(6, 100.0)], conta="6000023184")], cfg())
    rc = r.categorias["debito"]
    assert [g.status for g in rc.grupos] == [E.SEM_EXTRATO]
    assert any("7777777" in a and "()" not in a for a in rc.alertas)


def test_alerta_nunca_cita_conta_vazia_misturada():
    gs = [E.Grupo.__new__(E.Grupo), E.Grupo.__new__(E.Grupo)]
    for g, c in zip(gs, ({""}, {"7777777"})):
        g.contas, g.status = c, E.SEM_EXTRATO
    (a,) = E.alertas_conta_extrato(gs)
    assert "7777777" in a and "()" not in a and ", ," not in a


# ------------------------------------------------------------------ BUG-F3
@pytest.mark.parametrize("v", ["1e3", "1E3", "12abc", "1,5e2", "R$ 1x0", "abc10"])
def test_parse_valor_recusa_letras_e_notacao_cientifica(v):
    with pytest.raises(ValueError):
        parse_valor(v)


@pytest.mark.parametrize("v,esperado", [("R$ 1.260,93", 1260.93), ("-R$ 3,00", -3.0), ("(12,00)", -12.0), ("1,234.56", 1234.56), (" 10,5 ", 10.5), ("r$ 2,00", 2.0)])
def test_parse_valor_formatos_validos_continuam(v, esperado):
    assert parse_valor(v) == esperado


# ------------------------------------------------------------------ BUG-F4
def test_mensagem_de_limite_nunca_parece_igual_ao_limite(tmp_path):
    p = tmp_path / "g.csv"
    with open(p, "wb") as f:
        f.truncate(limites.MAX_BYTES + 1)
    with pytest.raises(limites.ArquivoRecusado) as e:
        limites.checar_tamanho(str(p))
    m = str(e.value)
    assert "50 MB, acima" not in m and "tem 50,1 MB (52.428.801 bytes)" in m and "limite de 50 MB" in m


# ------------------------------------------------------------------ ENT-05
def test_safra_sem_colunas_obrigatorias_diz_quais_faltam(tmp_path):
    p = tmp_path / "s.csv"
    p.write_text("NSU\tProduto\tModalidade\n1\tVisa\tDébito\n", encoding="utf-8")
    a = servico.Sessao().adicionar(str(p))
    assert not a.ok and "Não reconheci" in a.texto
    assert "Parece o relatório do Safra" in a.detalhe and "ValorRecebido" in a.detalhe and "DataVenda" in a.detalhe
    assert "NSU" not in a.detalhe.split("colunas:")[1]


def test_arquivo_qualquer_nao_vira_safra(tmp_path):
    p = tmp_path / "x.csv"
    p.write_text("a;b\n1;2\n", encoding="utf-8")
    a = servico.Sessao().adicionar(str(p))
    assert "Parece o relatório do Safra" not in a.detalhe
