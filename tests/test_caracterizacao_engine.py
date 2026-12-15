"""Caracterização do comportamento CORRETO atual do motor (protege a refatoração de engine.conciliar)."""
import pytest

from builders import CFG, cfg, d, extrato, grupo, lanc, tx, vf
from conciliador import engine as E


# ------------------------------------------------------------------------------ casar (Safra x Banco)
def test_casar_mesma_data_e_valor_ok():
    g, l = grupo(5, 100.0), lanc(5, 100.0)
    E.casar([g], [l], CFG)
    assert g.status == E.OK and l.status == E.OK and g.recebido == 100.0


@pytest.mark.parametrize("deslocamento,status", [(3, E.OUTRA_DATA), (5, E.OUTRA_DATA), (6, E.NAO_LOC)])
def test_casar_janela_de_dias_para_pagamento_em_outra_data(deslocamento, status):
    g, l = grupo(5, 100.0), lanc(5 + deslocamento, 100.0)
    E.casar([g], [l], CFG)
    assert g.status == status
    if status == E.OUTRA_DATA:
        assert l.status == E.OUTRA_DATA and g.recebido == 100.0
    else:
        assert l.status == E.SEM_REG and g.recebido == 0.0


def test_casar_pagamento_antecipado_dentro_da_janela_tambem_e_outra_data():
    g, l = grupo(10, 80.0), lanc(8, 80.0)
    E.casar([g], [l], CFG)
    assert g.status == E.OUTRA_DATA


def test_casar_valor_divergente_com_um_lote_e_um_lancamento_no_dia():
    g, l = grupo(5, 100.0), lanc(5, 90.0)
    E.casar([g], [l], CFG)
    assert g.status == E.DIVERGENTE and l.status == E.DIVERGENTE
    assert g.recebido == 90.0 and g.dif == -10.0


def test_casar_dois_lotes_em_um_lancamento():
    gs, l = [grupo(5, 60.0), grupo(5, 40.0)], lanc(5, 100.0)
    E.casar(gs, [l], CFG)
    assert [g.status for g in gs] == [E.OK, E.OK] and l.status == E.OK


def test_casar_tres_lotes_em_um_lancamento():
    gs, l = [grupo(5, 10.0), grupo(5, 20.0), grupo(5, 30.0)], lanc(5, 60.0)
    E.casar(gs, [l], CFG)
    assert [g.status for g in gs] == [E.OK] * 3 and l.status == E.OK


def test_casar_um_lote_pago_em_varios_lancamentos():
    g, ls = grupo(5, 100.0), [lanc(5, 60.0), lanc(5, 40.0)]
    E.casar([g], ls, CFG)
    assert g.status == E.OK and len(g.lancs) == 2 and g.recebido == 100.0
    assert all(x.status == E.OK for x in ls)


def test_casar_sem_combinar_nao_agrupa_lotes():
    gs, l = [grupo(5, 60.0), grupo(5, 40.0)], lanc(5, 100.0)
    E.casar(gs, [l], CFG, combinar=False)
    assert [g.status for g in gs] == [E.NAO_LOC, E.NAO_LOC] and l.status == E.SEM_REG


def test_casar_nao_localizado_e_sem_registro_na_operadora():
    g, l = grupo(5, 100.0), lanc(20, 7.0)
    E.casar([g], [l], CFG)
    assert g.status == E.NAO_LOC and g.lancs == []
    assert l.status == E.SEM_REG


def test_casar_cada_lancamento_so_paga_um_lote():
    gs, l = [grupo(5, 100.0), grupo(5, 100.0)], lanc(5, 100.0)
    E.casar(gs, [l], CFG)
    assert sorted(g.status for g in gs) == sorted([E.OK, E.NAO_LOC])


def test_casar_tolerancia_pagamento_aceita_diferenca_de_centavos():
    g, l = grupo(5, 100.0), lanc(5, 100.03)
    E.casar([g], [l], CFG)
    assert g.status == E.OK


# ------------------------------------------------------------------------------ classificação de lançamentos
def test_classificar_lancamentos_por_regex_padrao():
    ext = extrato([lanc(5, 10.0, "Cred Liquid Cart Debito"), lanc(5, 20.0, "Cred Liquid Cart Credito"), lanc(5, 5.0, "PIX RECEBIDO FULANO"),
                   lanc(5, -30.0, "Transferência Débito"), lanc(5, 1.0, "Depósito qualquer")])
    por_cat, outros = E.classificar_lancamentos([ext], CFG)
    assert [x.valor for x in por_cat["debito"]] == [10.0]
    assert [x.valor for x in por_cat["credito"]] == [20.0]
    assert [x.valor for x in por_cat["pix"]] == [5.0]
    assert sorted(x.valor for x in outros) == [-30.0, 1.0]
    assert all(x.categoria is None for x in outros)


def test_classificar_nao_altera_os_lancamentos_originais():
    original = lanc(5, 10.0)
    E.classificar_lancamentos([extrato([original])], CFG)
    assert original.categoria is None and original.status == ""


# ------------------------------------------------------------------------------ conciliar: status de pagamento
def conc(opcao, vfs, trans, extratos, **kw):
    return E.conciliar(opcao, vfs, trans, extratos, cfg(**kw))


def test_conciliar_conta_sem_extrato():
    r = conc("debito", [vf(5, 100.0)], [tx(5, 6, 100.0, 99.0, conta="5878181")],
             [extrato([lanc(6, 99.0)], conta="600002318-4", inicio=d(1), fim=d(31))])
    g = r.categorias["debito"].grupos[0]
    assert g.status == E.SEM_EXTRATO


def test_conciliar_fora_do_periodo_do_extrato():
    r = conc("debito", [vf(5, 100.0)], [tx(5, 20, 100.0, 99.0)], [extrato([lanc(6, 5.0)], inicio=d(1), fim=d(10))])
    assert r.categorias["debito"].grupos[0].status == E.FORA
    assert r.periodo_extrato == (d(1), d(10))
    assert r.categorias["debito"].dias[0].a_receber == 99.0


def test_conciliar_recebimento_zerado():
    r = conc("debito", [vf(5, 100.0)], [tx(5, 6, 100.0, 0.0)], [extrato([lanc(6, 5.0)], inicio=d(1), fim=d(31))])
    rc = r.categorias["debito"]
    assert rc.grupos[0].status == E.ZERADO
    assert rc.dias[0].zerado == 100.0 and rc.dias[0].status_pagto == "RECEBIMENTO ZERADO"


def test_conciliar_ok_ponta_a_ponta_e_totais_do_dia():
    r = conc("debito", [vf(5, 300.0)], [tx(5, 6, 200.0, 198.62, nsu="1"), tx(5, 6, 100.0, 99.31, nsu="2", produto="Master")],
             [extrato([lanc(6, 198.62), lanc(6, 99.31)])])
    rc = r.categorias["debito"]
    assert [g.status for g in rc.grupos] == [E.OK, E.OK]
    dia = rc.dias[0]
    assert (dia.vf, dia.safra_bruto, dia.safra_liquido, dia.qtd) == (300.0, 300.0, 297.93, 2)
    assert dia.confirmado == 297.93 and dia.nao_confirmado == 0.0 and dia.status_pagto == "OK"
    assert all(t.status_pagto == E.OK for t in r.transacoes)


# ------------------------------------------------------------------------------ conciliar: VF x Safra
def test_venda_dia_ok_dentro_da_tolerancia():
    r = conc("debito", [vf(5, 100.04)], [tx(5, 6, 100.0, 99.0)], [extrato([lanc(6, 99.0)])])
    assert r.categorias["debito"].dias[0].status_venda == E.V_OK


def test_venda_dia_divergente_acima_da_tolerancia():
    r = conc("debito", [vf(5, 101.0)], [tx(5, 6, 100.0, 99.0)], [extrato([lanc(6, 99.0)])])
    dia = r.categorias["debito"].dias[0]
    assert dia.status_venda == E.V_DIF and dia.dif_vf == 1.0


def test_venda_so_no_varejo_facil():
    # dia 6 no VF sem transação no Safra, mas entre dois dias com dado no Safra (dentro da cobertura)
    r = conc("debito", [vf(5, 100.0), vf(6, 50.0), vf(7, 100.0)], [tx(5, 6, 100.0, 99.0), tx(7, 8, 100.0, 99.0, nsu="2")],
             [extrato([lanc(6, 99.0), lanc(8, 99.0)])])
    dias = {x.data.day: x for x in r.categorias["debito"].dias}
    assert dias[5].status_venda == E.V_OK and dias[6].status_venda == E.V_SO_VF
    assert dias[6].status_pagto == ""


def test_venda_so_na_operadora():
    # VF tem vendas em outro formato (dinheiro) no dia 7 -> o dia está no intervalo do VF mas sem débito
    r = conc("debito", [vf(5, 100.0), vf(7, 10.0, "001", "DINHEIRO")], [tx(5, 6, 100.0, 99.0), tx(7, 8, 40.0, 39.5, nsu="2")],
             [extrato([lanc(6, 99.0), lanc(8, 39.5)])])
    dias = {x.data.day: x for x in r.categorias["debito"].dias}
    assert dias[7].status_venda == E.V_SO_OP and dias[7].vf == 0.0 and dias[7].safra_bruto == 40.0


def _dois_dias_safra(**kw):
    vfs = [vf(5, 100.0), vf(7, 10.0), vf(9, 100.0), vf(20, 10.0)]
    trans = [tx(5, 6, 100.0, 99.0), tx(9, 10, 100.0, 99.0, nsu="2")]
    r = conc("debito", vfs, trans, [extrato([lanc(6, 99.0), lanc(10, 99.0)])], **kw)
    return {x.data.day: x.status_venda for x in r.categorias["debito"].dias}


def test_venda_fora_do_periodo_do_safra_respeita_lacuna():
    st = _dois_dias_safra()
    assert st[7] == E.V_SO_VF  # lacuna de 3 dias entre 05 e 09: ainda dentro da cobertura
    assert st[20] == E.V_FORA  # muito depois do último dado do Safra


def test_lacuna_de_cobertura_e_configuravel():
    assert _dois_dias_safra(lacuna_cobertura_dias=1)[7] == E.V_FORA


def test_venda_fora_do_periodo_do_varejo_facil():
    r = conc("debito", [vf(5, 100.0)], [tx(5, 6, 100.0, 99.0), tx(12, 13, 30.0, 29.5, nsu="2")], [extrato([lanc(6, 99.0), lanc(13, 29.5)])])
    assert {x.data.day: x.status_venda for x in r.categorias["debito"].dias}[12] == E.V_FORA_VF


def test_formatos_vf_fora_das_categorias_sao_listados():
    r = conc("debito", [vf(5, 100.0), vf(5, 10.0, "001", "DINHEIRO")], [tx(5, 6, 100.0, 99.0)], [extrato([lanc(6, 99.0)])])
    assert ("001", "DINHEIRO", 10.0) in r.formatos_ignorados
    assert r.formatos_considerados["debito"] == sorted(CFG["formatos_vf"]["debito"])


# ------------------------------------------------------------------------------ Pix
def pix(dia, bruto, liq, nsu):
    return tx(dia, dia, bruto, liq, nsu=nsu, categoria="pix", taxa=0.5, produto="Pix", modalidade="Pix", conta="5878181")


def conc_pix(trans, lancs):
    return conc("pix", [vf(5, sum(t.bruto for t in trans), "012", "PIX")], trans, [extrato([lanc(x[0], x[1], "PIX RECEBIDO") for x in lancs])])


TRANS_PIX = [pix(5, 30.0, 29.85, "a"), pix(5, 40.0, 39.85, "b"), pix(5, 20.0, 19.85, "c")]


def test_pix_modo_individual_liquido():
    rc = conc_pix(TRANS_PIX, [(5, 29.85), (5, 39.85), (5, 19.85)]).categorias["pix"]
    assert rc.modo_pix == "individual_liquido"
    assert [g.status for g in rc.grupos] == [E.OK] * 3


def test_pix_modo_individual_bruto():
    rc = conc_pix(TRANS_PIX, [(5, 30.0), (5, 40.0), (5, 20.0)]).categorias["pix"]
    assert rc.modo_pix == "individual_bruto"
    assert [g.status for g in rc.grupos] == [E.OK] * 3


def test_pix_modo_dia():
    rc = conc_pix(TRANS_PIX, [(5, 89.55)]).categorias["pix"]
    assert rc.modo_pix == "dia"
    assert len(rc.grupos) == 1 and rc.grupos[0].status == E.OK and rc.grupos[0].esperado == 89.55


# ------------------------------------------------------------------------------ anomalia de taxa
def test_anomalia_de_taxa_em_cartao():
    certa = tx(5, 6, 100.0, 99.0, nsu="1", taxa=1.0)
    errada = tx(5, 6, 100.0, 90.0, nsu="2", taxa=1.0)
    r = conc("debito", [vf(5, 200.0)], [certa, errada], [extrato([lanc(6, 99.0), lanc(6, 90.0)])])
    assert [t.nsu for t in r.anomalias_taxa] == ["2"]


def test_sem_anomalia_quando_liquido_bate_com_taxa():
    r = conc("debito", [vf(5, 100.0)], [tx(5, 6, 100.0, 99.0, taxa=1.0)], [extrato([lanc(6, 99.0)])])
    assert r.anomalias_taxa == []


def test_anomalia_de_taxa_em_pix_destoando_da_tarifa_dominante():
    trans = [pix(5, 10.0, 9.85, str(i)) for i in range(10)] + [pix(5, 10.0, 9.00, "x")]
    r = conc("pix", [vf(5, 110.0, "012", "PIX")], trans, [extrato([lanc(5, 9.85)])])
    assert [t.nsu for t in r.anomalias_taxa] == ["x"]
