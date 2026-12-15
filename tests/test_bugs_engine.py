"""Regressão (auditoria): tolerância em centavos, dedup, extratos sobrepostos/por conta, alertas, VF vazio, pendências, fórmulas, parâmetros."""
import datetime as dt
import os
import shutil

import openpyxl
import pytest

from builders import cfg, d, extrato, lanc, tx, vf
from conciliador import engine as E
from conciliador import pendencias, report, servico
from conciliador.config import carregar
from conciliador.models import Transacao


def _celulas(caminho):
    wb = openpyxl.load_workbook(caminho)
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                if c.value is not None:
                    yield ws.title, c


# ------------------------------------------------------------------ CA-CON-18 tolerância em centavos
@pytest.mark.parametrize("liq,banco", [(100.12, 100.07), (100.07, 100.12), (0.15, 0.10), (3.30, 3.25), (1234.57, 1234.52)])
def test_diferenca_exatamente_igual_a_tolerancia_e_aceita_no_pagamento(liq, banco):
    g = E.Grupo("debito", d(5), "Visa", "Débito", [tx(5, 5, liq, liq)], liq, {"6000023184"})
    l = lanc(5, banco)
    E.casar([g], [l], cfg())
    assert g.status == E.OK, (liq, banco)


def test_diferenca_de_6_centavos_nao_e_aceita():
    g = E.Grupo("debito", d(5), "Visa", "Débito", [tx(5, 5, 100.13, 100.13)], 100.13, {"6000023184"})
    E.casar([g], [lanc(5, 100.07)], cfg())
    assert g.status == E.DIVERGENTE


def test_venda_dia_diferenca_igual_a_tolerancia_e_ok():
    r = E.conciliar("debito", [vf(5, 100.07)], [tx(5, 6, 100.12, 100.0)], [extrato([lanc(6, 100.0)])], cfg())
    assert r.categorias["debito"].dias[0].status_venda == E.V_OK


def test_totais_do_resumo_sao_arredondados_em_centavos():
    r = E.conciliar("debito", [vf(5, 20.0)], [tx(5, 6, 10.0, 0.1, nsu="1"), tx(5, 7, 10.0, 0.2, nsu="2")], [extrato([lanc(6, 0.1), lanc(7, 0.2)])], cfg())
    st = report.indicadores(r)["debito"]
    assert st["esperado"] == 0.3 and st["ok"] == 0.3


# ------------------------------------------------------------------ CA-CON-19 dedup só com NSU
def test_vendas_iguais_sem_nsu_nao_sao_removidas():
    trans = [tx(5, 5, 50.0, 50.0, nsu="") for _ in range(3)]
    r = E.conciliar("debito", [vf(5, 150.0)], trans, [extrato([lanc(5, 150.0)])], cfg())
    assert len(r.transacoes) == 3 and not r.duplicadas
    assert r.categorias["debito"].dias[0].status_venda == E.V_OK
    assert any("sem NSU" in a for a in r.alertas)


def test_linhas_identicas_com_nsu_continuam_sendo_removidas():
    trans = [tx(5, 5, 50.0, 50.0, nsu="999") for _ in range(2)]
    r = E.conciliar("debito", [vf(5, 50.0)], trans, [extrato([lanc(5, 50.0)])], cfg())
    assert len(r.transacoes) == 1 and len(r.duplicadas) == 1


def test_nsu_em_notacao_cientifica_nao_e_identificador_para_dedup():
    trans = [tx(5, 5, 50.0, 50.0, nsu="8,69966E+11") for _ in range(2)]
    r = E.conciliar("debito", [vf(5, 100.0)], trans, [extrato([lanc(5, 100.0)])], cfg())
    assert len(r.transacoes) == 2 and not r.duplicadas


def test_complementar_sem_nsu_nao_e_removido():
    from conciliador.parsers.safra import remover_complementares
    a, b = tx(5, 5, 50.0, 50.0, nsu=""), tx(5, 5, 0.0, 0.0, nsu="")
    ok, n = remover_complementares([a, b])
    assert len(ok) == 2 and n == 0
    a2, b2 = tx(5, 5, 50.0, 50.0, nsu="7"), tx(5, 5, 0.0, 0.0, nsu="7")
    ok, n = remover_complementares([a2, b2])
    assert ok == [a2] and n == 1


# ------------------------------------------------------------------ CA-CON-20 + B6/B7/B8 extratos
def test_extratos_sobrepostos_da_mesma_conta_alertam_e_nao_confirmam_dois_lotes():
    t1 = tx(5, 6, 100.0, 100.0, nsu="1", produto="Visa")
    t2 = tx(5, 6, 100.0, 100.0, nsu="2", produto="Mastercard")
    a = extrato([lanc(6, 100.0)], conta="600002318-4", inicio=d(1), fim=d(10))
    b = extrato([lanc(6, 100.0)], conta="600002318-4", inicio=d(5), fim=d(15))
    b.arquivo = "ext2.csv"
    r = E.conciliar("debito", [vf(5, 200.0)], [t1, t2], [a, b], cfg())
    rc = r.categorias["debito"]
    assert sorted(g.status for g in rc.grupos) == [E.NAO_LOC, E.OK]
    assert sum(1 for l in rc.lancamentos) == 1
    assert any("sobrep" in a_.lower() or "cruzam" in a_.lower() for a_ in r.alertas)


def test_mesmo_extrato_duas_vezes_sem_conta_nao_vira_sem_registro():
    a = extrato([lanc(6, 100.0)], inicio=d(1), fim=d(10))
    b = extrato([lanc(6, 100.0)], inicio=d(1), fim=d(10))
    b.arquivo = "copia.csv"
    r = E.conciliar("debito", [vf(5, 100.0)], [tx(5, 6, 100.0, 100.0)], [a, b], cfg())
    rc = r.categorias["debito"]
    assert [g.status for g in rc.grupos] == [E.OK] and not [l for l in rc.lancamentos if l.status == E.SEM_REG]
    assert any("sobrep" in x.lower() or "cruzam" in x.lower() or "idêntic" in x.lower() for x in r.alertas)


def test_periodo_coberto_e_por_conta_e_nao_a_uniao_global():
    ta = tx(5, 25, 100.0, 100.0, nsu="1", conta="6000023184")  # conta A, paga em 25: A só cobre 1-10
    tb = tx(5, 5, 50.0, 50.0, nsu="2", conta="5878181", categoria="debito")  # conta B, paga em 5: B só cobre 20-30
    ea = extrato([lanc(6, 1.0)], conta="600002318-4", inicio=d(1), fim=d(10))
    eb = extrato([lanc(22, 1.0)], conta="5878181", inicio=d(20), fim=d(30))
    r = E.conciliar("debito", [vf(5, 150.0)], [ta, tb], [ea, eb], cfg())
    st = {g.contas.copy().pop(): g.status for g in r.categorias["debito"].grupos}
    assert st["6000023184"] == E.FORA and st["5878181"] == E.FORA


def test_extrato_sem_conta_alerta_que_verificacao_de_conta_esta_inoperante():
    r = E.conciliar("debito", [vf(5, 100.0)], [tx(5, 6, 100.0, 100.0)], [extrato([lanc(6, 100.0)])], cfg())
    assert any("sem número de conta" in a for a in r.alertas)


# ------------------------------------------------------------------ CA-CON-04 / CA-ENT-11
def test_alerta_de_dias_fora_do_periodo():
    vfs = [vf(1, 10.0), vf(5, 100.0), vf(6, 50.0), vf(20, 10.0)]
    trans = [tx(5, 6, 100.0, 100.0, nsu="1"), tx(6, 7, 50.0, 50.0, nsu="2")]
    r = E.conciliar("debito", vfs, trans, [extrato([lanc(6, 100.0), lanc(7, 50.0)])], cfg())
    dias = {x.data.day: x.status_venda for x in r.categorias["debito"].dias}
    assert dias[1] == E.V_FORA and dias[20] == E.V_FORA
    assert any("fora do período" in a.lower() for a in r.categorias["debito"].alertas)


def test_nsu_cientifico_aparece_em_qualidade_dos_dados(cenario, tmp_path):
    out = servico.processar("pix", {"varejo": cenario["vf"], "safra": cenario["safra"], "extratos": [cenario["ext_pix"]]},
                            carregar("/inexistente"), str(tmp_path / "o"))
    textos = [str(c.value) for t, c in _celulas(out.relatorio) if t == "Qualidade dos dados"]
    assert any("notação científica" in x for x in textos)


# ------------------------------------------------------------------ item 14: VF vazio
def test_vf_vazio_nao_quebra():
    r = E.conciliar("debito", [], [tx(5, 6, 100.0, 100.0)], [extrato([lanc(6, 100.0)])], cfg())
    dias = r.categorias["debito"].dias
    assert [x.status_venda for x in dias] == [E.V_SO_OP]
    assert any("Varejo Fácil" in a for a in r.alertas)


# ------------------------------------------------------------------ PEN-06/07
def _res_pend(trans, lancs, vfs):
    return E.conciliar("debito", vfs, trans, [extrato(lancs)], cfg())


def test_pagamento_divergente_conta_o_valor_recebido():
    r = _res_pend([tx(5, 6, 100.0, 100.0, nsu="1")], [lanc(6, 90.0)], [vf(5, 100.0)])
    dados = pendencias.coletar(r)
    (linha,) = dados["pagto"]
    assert linha.esperado == 100.0 and linha.banco == 90.0 and linha.dif == -10.0
    assert "valor diferente" in linha.onde.lower()


def test_creditos_sem_registro_nao_sao_somados_duas_vezes():
    r = _res_pend([tx(5, 6, 100.0, 100.0, nsu="1")], [lanc(6, 20.0), lanc(6, 30.0)], [vf(5, 100.0)])  # fora da faixa de divergência
    dados = pendencias.coletar(r)
    (linha,) = dados["pagto"]
    assert linha.banco == 0.0 and linha.sem_registro == 50.0 and linha.dif == -100.0
    assert sum(c.valor for c in dados["creditos"]) == 50.0


def test_resumo_de_pendencias_confere_com_as_abas(tmp_path):
    r = _res_pend([tx(5, 6, 100.0, 100.0, nsu="1"), tx(6, 7, 50.0, 50.0, nsu="2", produto="Mastercard")],
                  [lanc(6, 90.0), lanc(9, 33.33)], [vf(5, 100.0), vf(6, 50.0)])
    dados = pendencias.coletar(r)
    caminho = str(tmp_path / "p.xlsx")
    pendencias.gerar(r, caminho, dados)
    wb = openpyxl.load_workbook(caminho)
    resumo = {}
    for row in wb["Resumo"].iter_rows(values_only=True):
        vals = [x for x in row if x is not None]
        if len(vals) >= 2 and isinstance(vals[0], str):
            resumo[vals[0].strip()] = vals[-1]
    ab = wb["Por dia de pagamento"]
    linhas = [r_ for r_ in ab.iter_rows(min_row=6, values_only=True) if r_[0]]
    assert resumo["Safra esperava nas datas com pendência (R$)"] == pytest.approx(sum(x[2] for x in linhas))
    assert resumo["Banco recebeu nessas datas (R$)"] == pytest.approx(sum(x[3] for x in linhas))
    assert resumo["Créditos no banco sem registro (R$)"] == pytest.approx(sum(x[7] for x in linhas)) == pytest.approx(33.33)


# ------------------------------------------------------------------ CA-REL-06 / CA-SEG-03 fórmulas
def test_nome_de_arquivo_com_igual_nao_vira_formula(cenario, tmp_path):
    pasta = tmp_path / "ent"
    pasta.mkdir()
    safra = pasta / "=1+1.csv"
    shutil.copy(cenario["safra"], safra)
    vfx = pasta / "=SUM(1,2).xls"
    shutil.copy(cenario["vf"], vfx)
    out = servico.processar("debito", {"varejo": str(vfx), "safra": str(safra), "extratos": [cenario["ext"]]}, carregar("/inexistente"), str(tmp_path / "o"))
    formulas = [(t, c.coordinate) for t, c in _celulas(out.relatorio) if c.data_type == "f"]
    assert not formulas
    assert any(c.value == "=1+1.csv" and c.data_type == "s" for t, c in _celulas(out.relatorio))
    if out.pendencias:
        assert not [1 for t, c in _celulas(out.pendencias) if c.data_type == "f"]


# ------------------------------------------------------------------ CA-REL-07 parâmetros no relatório
def test_parametros_efetivos_e_origem_aparecem_no_relatorio(cenario, tmp_path):
    cfgx = carregar("/inexistente")
    out = servico.processar("debito", {"varejo": cenario["vf"], "safra": cenario["safra"], "extratos": [cenario["ext"]]}, cfgx, str(tmp_path / "o"))
    textos = " | ".join(str(c.value) for t, c in _celulas(out.relatorio) if t == "Resumo")
    for esperado in ("Tolerância", "Janela", "padrão"):
        assert esperado in textos, esperado


def test_avisos_de_config_aparecem_nos_alertas(cenario, tmp_path):
    p = tmp_path / "config.json"
    p.write_text('{"tolerancia_pagamnto": 1}', encoding="utf-8")
    c = carregar(str(p))
    out = servico.processar("debito", {"varejo": cenario["vf"], "safra": cenario["safra"], "extratos": [cenario["ext"]]}, c, str(tmp_path / "o"))
    assert out.avisos_config and any("tolerancia_pagamnto" in a for a in out.alertas)
