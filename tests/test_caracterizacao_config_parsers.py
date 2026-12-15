"""Caracterização: config.carregar, util.parse_*, parsers de extrato, pendências (gate de geração)."""
import datetime as dt
import json

import openpyxl
import pytest

from builders import cfg, d, extrato, lanc, tx, vf
from conciliador import engine as E
from conciliador import pendencias
from conciliador.config import PADRAO, carregar
from conciliador.parsers.extrato import _ler_tabular, ler_extrato
from conciliador.util import parse_data, parse_valor


# ------------------------------------------------------------------------------ config
def test_config_arquivo_ausente_devolve_padrao(tmp_path):
    assert carregar(str(tmp_path / "nao_existe.json")) == PADRAO


def test_config_merge_parcial_preserva_demais_chaves(tmp_path):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"formatos_vf": {"pix": ["999"]}, "tolerancia_venda_dia": 0.5}), encoding="utf-8")
    c = carregar(str(p))
    assert c["formatos_vf"]["pix"] == ["999"]
    assert c["formatos_vf"]["credito"] == PADRAO["formatos_vf"]["credito"]  # chave irmã intacta
    assert c["formatos_vf"]["debito"] == PADRAO["formatos_vf"]["debito"]
    assert c["tolerancia_venda_dia"] == 0.5
    assert c["tolerancia_pagamento"] == PADRAO["tolerancia_pagamento"]
    assert c["extrato_regex"] == PADRAO["extrato_regex"]


def test_config_aceita_bom_utf8(tmp_path):
    p = tmp_path / "config.json"
    p.write_bytes(b"\xef\xbb\xbf" + json.dumps({"janela_dias_pagamento": 9}).encode())
    assert carregar(str(p))["janela_dias_pagamento"] == 9


def test_config_nao_contamina_o_padrao_global(tmp_path):
    c = carregar(str(tmp_path / "x.json"))
    c["formatos_vf"]["pix"].append("zzz")
    c["tolerancia_venda_dia"] = 99
    assert "zzz" not in PADRAO["formatos_vf"]["pix"] and PADRAO["tolerancia_venda_dia"] == 0.05
    assert carregar(str(tmp_path / "x.json")) == PADRAO


# ------------------------------------------------------------------------------ util
@pytest.mark.parametrize("entrada,esperado", [("1.234,56", 1234.56), ("R$ 10,00", 10.0), ("-5,00", -5.0), ("10,5", 10.5),
                                              ("1.234.567,89", 1234567.89), (7, 7.0), (None, None), ("", None)])
def test_parse_valor_casos_validos(entrada, esperado):
    assert parse_valor(entrada) == esperado


@pytest.mark.parametrize("entrada,esperado", [("05/10/2026", dt.date(2026, 10, 5)), ("5/1/26", dt.date(2026, 1, 5)),
                                              ("2026-10-05", dt.date(2026, 10, 5)), ("20261005", dt.date(2026, 10, 5)),
                                              ("05/10/2026 13:45:00", dt.date(2026, 10, 5)),
                                              (dt.datetime(2026, 10, 5, 8, 0), dt.date(2026, 10, 5)), (dt.date(2026, 10, 5), dt.date(2026, 10, 5)),
                                              (None, None), ("", None), ("texto", None)])
def test_parse_data_casos_validos(entrada, esperado):
    assert parse_data(entrada) == esperado


# ------------------------------------------------------------------------------ parsers de extrato
def test_ler_csv_ponto_e_virgula_com_linhas_antes_do_cabecalho(tmp_path):
    p = tmp_path / "e.csv"
    p.write_text("Extrato da conta;;\nData;Descrição;Valor;Saldo\n06/10/2026;Cred Liquid Cart Debito;198,62;198,62\n"
                 "07/10/2026;Transferência Débito;-50,00;148,62\n", encoding="utf-8")
    e = ler_extrato(str(p))
    assert e.formato == "CSV/XLSX" and (e.inicio, e.fim) == (d(6), d(7))
    assert [(x.data, x.descricao, x.valor) for x in e.lancamentos] == [(d(6), "Cred Liquid Cart Debito", 198.62), (d(7), "Transferência Débito", -50.0)]


def test_ler_csv_cp1252_e_delimitador_virgula(tmp_path):
    p = tmp_path / "e.csv"
    p.write_bytes('Data,Histórico,Valor\n06/10/2026,PIX RECEBIDO,"1.234,56"\n'.encode("cp1252"))
    e = _ler_tabular(str(p), "csv")
    assert len(e.lancamentos) == 1 and e.lancamentos[0].valor == 1234.56 and e.lancamentos[0].descricao == "PIX RECEBIDO"


def test_ler_xlsx_tabular(tmp_path):
    p = tmp_path / "e.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Extrato"])
    ws.append(["Data", "Descrição", "Valor"])
    ws.append([dt.datetime(2026, 10, 6), "Cred Liquid Cart Credito", 99.29])
    ws.append(["07/10/2026", "Transferência", "-10,00"])
    wb.save(p)
    e = ler_extrato(str(p))
    assert [(x.data, x.valor) for x in e.lancamentos] == [(d(6), 99.29), (d(7), -10.0)]
    assert e.lancamentos[0].descricao == "Cred Liquid Cart Credito"


def test_ler_csv_com_colunas_credito_e_debito(tmp_path):
    p = tmp_path / "e.csv"
    p.write_text("Data;Histórico;Crédito;Débito\n06/10/2026;Entrada;100,00;\n07/10/2026;Saída;;30,00\n", encoding="utf-8")
    assert [x.valor for x in ler_extrato(str(p)).lancamentos] == [100.0, -30.0]


def test_ler_ofx_simples(tmp_path):
    p = tmp_path / "e.ofx"
    p.write_text("OFXHEADER:100\n<OFX><ORG>Banco X<ACCTID>600002318-4<DTSTART>20261001<DTEND>20261031\n"
                 "<STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20261005<TRNAMT>29.85<MEMO>PIX RECEBIDO</STMTTRN>"
                 "<STMTTRN><DTPOSTED>20261006<TRNAMT>-10.00<MEMO>Tarifa</STMTTRN></OFX>", encoding="utf-8")
    e = ler_extrato(str(p))
    assert e.formato == "OFX" and e.conta == "600002318-4" and e.banco == "Banco X"
    assert (e.inicio, e.fim) == (d(1), d(31))
    assert [(x.data, x.valor, x.conta) for x in e.lancamentos] == [(d(5), 29.85, "600002318-4"), (d(6), -10.0, "600002318-4")]


def test_extrato_sem_cabecalho_valido_levanta_erro(tmp_path):
    p = tmp_path / "e.csv"
    p.write_text("a;b;c\n1;2;3\n", encoding="utf-8")
    with pytest.raises(ValueError):
        ler_extrato(str(p))


# ------------------------------------------------------------------------------ pendências (gate de geração)
def _res(vfs, trans, lancs):
    return E.conciliar("debito", vfs, trans, [extrato(lancs)], cfg())


def test_pendencias_geradas_com_varios_dias_e_algo_pendente():
    r = _res([vf(5, 100.0), vf(6, 50.0)], [tx(5, 6, 100.0, 99.0, nsu="1"), tx(6, 7, 50.0, 49.5, nsu="2")], [lanc(6, 99.0)])  # dia 7 não pago
    assert pendencias.multiplos_dias(r)
    dados = pendencias.coletar(r)
    assert pendencias.tem_pendencia(dados)
    assert [(v[3], v[10]) for v in dados["vendas"]] == [("2", "FURO")]


def test_pendencias_nao_geradas_com_varios_dias_e_tudo_conciliado():
    r = _res([vf(5, 100.0), vf(6, 50.0)], [tx(5, 6, 100.0, 99.0, nsu="1"), tx(6, 7, 50.0, 49.5, nsu="2")], [lanc(6, 99.0), lanc(7, 49.5)])
    assert pendencias.multiplos_dias(r)
    assert not pendencias.tem_pendencia(pendencias.coletar(r))


def test_pendencias_nao_geradas_com_um_dia_mesmo_com_pendencia():
    r = _res([vf(5, 100.0)], [tx(5, 6, 100.0, 99.0)], [])  # um dia de venda, uma data de pagamento, nada pago
    assert not pendencias.multiplos_dias(r)
    assert pendencias.tem_pendencia(pendencias.coletar(r))  # a pendência existe; só o gate de dias a suprime


def test_lancamento_do_banco_sem_registro_conta_como_pendencia_de_credito():
    r = _res([vf(5, 100.0), vf(6, 50.0)], [tx(5, 6, 100.0, 99.0, nsu="1"), tx(6, 7, 50.0, 49.5, nsu="2")], [lanc(6, 99.0), lanc(7, 49.5), lanc(25, 7.0)])
    dados = pendencias.coletar(r)
    assert [c[4] for c in dados["creditos"]] == [7.0]
    assert pendencias.tem_pendencia(dados)
