import datetime as dt

from conciliador import engine as E
from conciliador.config import carregar
from conciliador.parsers.extrato import ler_extrato
from conciliador.parsers.safra import ler_safra
from conciliador.parsers.varejo import ler_varejo


def rodar(cenario, opcao, extratos):
    return E.conciliar(opcao, ler_varejo(cenario["vf"]), ler_safra(cenario["safra"]), [ler_extrato(p) for p in extratos], carregar("/inexistente"))


def test_debito_status_por_lote(cenario):
    r = rodar(cenario, "debito", [cenario["ext"]])
    st = {(g.data_pagto.day, g.produto): g.status for g in r.categorias["debito"].grupos}
    assert st[(6, "Visa")] == E.OK
    assert st[(6, "Mastercard")] == E.NAO_LOC
    assert st[(7, "Visa")] == E.OUTRA_DATA  # pago no dia 9
    g = next(g for g in r.categorias["debito"].grupos if g.status == E.OUTRA_DATA)
    assert "09/10/2026" in g.obs


def test_vendas_por_dia_varejo_x_safra(cenario):
    r = rodar(cenario, "debito", [cenario["ext"]])
    dias = {d.data.day: d for d in r.categorias["debito"].dias}
    assert dias[5].vf == 300.0 and dias[5].safra_bruto == 300.0 and dias[5].status_venda == E.V_OK
    assert dias[5].confirmado == 198.62 and dias[5].nao_confirmado == 99.31
    assert dias[5].status_pagto == "NÃO CONFIRMADO NO BANCO"
    assert dias[6].status_pagto == "OK"  # pago com atraso conta como confirmado


def test_dinheiro_fica_fora_e_e_listado(cenario):
    r = rodar(cenario, "debito", [cenario["ext"]])
    assert ("001", "DINHEIRO", 10.0) in r.formatos_ignorados


def test_credito_remove_duplicata_e_bate(cenario):
    r = rodar(cenario, "credito", [cenario["ext"]])
    assert len(r.duplicadas) == 1
    g = r.categorias["credito"].grupos
    assert len(g) == 1 and g[0].esperado == 99.29 and g[0].status == E.OK
    assert r.categorias["credito"].dias[0].status_venda == E.V_OK  # 101,00 no VF == 101,00 (sem a duplicata)


def test_pix_com_extrato_de_outra_conta(cenario, tmp_path):
    ofx = tmp_path / "outra.ofx"
    ofx.write_text("OFXHEADER:100\n<OFX><ACCTID>600002318-4</ACCTID><DTSTART>20261001<DTEND>20261031\n"
                   "<STMTTRN><DTPOSTED>20261005<TRNAMT>29.85<MEMO>PIX</STMTTRN></OFX>")
    rc = rodar(cenario, "pix", [str(ofx)]).categorias["pix"]  # Pix cai na conta 5878181, extrato é da 600002318-4
    assert all(g.status == E.SEM_EXTRATO for g in rc.grupos)
    assert any("envie o extrato do banco correto" in a for a in rc.alertas)


def test_pix_individual_com_um_faltando(cenario):
    r = rodar(cenario, "pix", [cenario["ext_pix"]])
    rc = r.categorias["pix"]
    assert rc.modo_pix == "individual_liquido"
    assert sorted(g.status for g in rc.grupos) == sorted([E.OK, E.OK, E.NAO_LOC])
    assert next(g for g in rc.grupos if g.status == E.NAO_LOC).esperado == 19.85
    assert any("fixo de R$ 0,15" in a for a in r.alertas)


def test_pix_lancado_por_dia(cenario, tmp_path):
    p = tmp_path / "pix_dia.csv"
    p.write_text("Data;Histórico;Valor\n05/10/2026;PIX RECEBIDOS DO DIA;89,55\n", encoding="utf-8")
    rc = rodar(cenario, "pix", [str(p)]).categorias["pix"]
    assert rc.modo_pix == "dia" and rc.grupos[0].status == E.OK


def test_todas_e_credito_do_banco_sem_registro(cenario, tmp_path):
    p = tmp_path / "x.csv"
    p.write_text("Data;Descrição;Valor\n31/10/2026;Cred Liquid Cart Credito;99,29\n31/10/2026;Cred Liquid Cart Credito;10,00\n", encoding="utf-8")
    r = rodar(cenario, "todas", [str(p)])
    assert set(r.categorias) == {"credito", "debito", "pix"}
    assert [l.valor for l in r.categorias["credito"].lancamentos if l.status == E.SEM_REG] == [10.0]


def test_recebimento_zerado_vira_alerta(cenario, tmp_path):
    s = open(cenario["safra"], encoding="cp1252").read().rstrip() + "\r\n" + \
        "05/10/2026\t06/10/2026\t999\tVisa\tDébito\t77,00\t0,69\t0,00\t23184\r\n"
    (tmp_path / "z.csv").write_bytes(s.encode("cp1252"))
    r = E.conciliar("debito", ler_varejo(cenario["vf"]), ler_safra(str(tmp_path / "z.csv")), [ler_extrato(cenario["ext"])], carregar("/inexistente"))
    assert any("ZERADO" in a for a in r.alertas)
    assert any(g.status == E.ZERADO for g in r.categorias["debito"].grupos)


def test_dia_fora_do_periodo_do_safra_nao_conta(cenario):
    r = rodar(cenario, "debito", [cenario["ext"]])
    assert all(d.status_venda in (E.V_OK, E.V_FORA, E.V_FORA_VF, E.V_DIF) for d in r.categorias["debito"].dias)
