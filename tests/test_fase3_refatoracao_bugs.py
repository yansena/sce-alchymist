"""Fase 3: refatoração do motor (funções puras), CLI sobre Sessao e bugs baixos (N8, N6, N10, B12, D7, exemplo de config, limites)."""
import copy
import datetime as dt
import json
import os
import threading
import time

import openpyxl
import pytest

from builders import cfg, d, extrato, grupo, lanc, tx, vf
from conciliador import cli, config, engine as E, instalador, limites, report, servico
from conciliador.models import Lancamento
from conciliador.parsers.extrato import _nome_banco


# ------------------------------------------------------------------ contrato com a GUI: Sessao.remover_extrato
def test_remover_extrato_tira_so_aquele_e_limpa_cache(cenario, monkeypatch):
    s = servico.Sessao()
    for chave in ("vf", "safra", "ext", "ext_pix"):
        assert s.adicionar(cenario[chave]).ok
    a, b = s.extratos
    monkeypatch.chdir(os.path.dirname(a))  # relpath exige mesmo drive (CI: cwd em D:, tmp em C:)
    s.remover_extrato(os.path.relpath(a))  # caminho relativo/normalizável também vale
    assert s.extratos == [b] and a not in s.resumos and s.pronto
    assert not any(k[0] == a for k in servico._LEITURAS)
    s.remover_extrato(a)  # já removido: ignora sem erro
    s.remover_extrato("/nao/existe.csv")
    assert s.extratos == [b]


def test_segundo_varejo_ou_safra_substitui_e_avisa(cenario, tmp_path):
    outro = tmp_path / "vf2.xlsx"
    import shutil
    shutil.copy(cenario["vf"], outro)
    s = servico.Sessao()
    primeiro = s.adicionar(cenario["vf"])
    assert primeiro.ok and primeiro.substituiu is None
    segundo = s.adicionar(str(outro))
    assert segundo.ok and segundo.tipo == "varejo" and segundo.substituiu == os.path.abspath(cenario["vf"])
    assert "substituiu" in segundo.detalhe.lower()
    assert s.varejo == os.path.abspath(str(outro)) and os.path.abspath(cenario["vf"]) not in s.resumos
    assert s.adicionar(str(outro)).substituiu is None  # o mesmo arquivo de novo não é substituição


def test_sessao_sem_setattr_dinamico():
    import inspect
    assert "setattr" not in inspect.getsource(servico.Sessao)


# ------------------------------------------------------------------ CLI usa Sessao
def test_cli_coletar_usa_sessao_e_sem_codigo_morto(cenario, capsys):
    arqs = cli.coletar([cenario["vf"], cenario["safra"], cenario["ext"]], direto=True)
    assert arqs["varejo"] and arqs["safra"] and len(arqs["extratos"]) == 1
    saida = capsys.readouterr().out
    assert "[OK]" in saida and servico.NOMES_TIPO["varejo"] in saida
    assert not hasattr(cli, "_rotulo_status") and not hasattr(cli, "NOMES_TIPO")
    with pytest.raises(cli.EntradaIncompleta):
        cli.coletar([cenario["vf"]], direto=True)


def test_cli_avisa_quando_segundo_arquivo_substitui(cenario, tmp_path, capsys):
    import shutil
    outro = tmp_path / "safra2.csv"
    shutil.copy(cenario["safra"], outro)
    cli.coletar([cenario["safra"], str(outro), cenario["vf"], cenario["ext"]], direto=True)
    assert "Substituiu o arquivo anterior" in capsys.readouterr().out


# ------------------------------------------------------------------ BUG-N8: divergência com vários lançamentos
def test_n8_um_lote_dois_lancamentos_pareia_o_mais_proximo():
    r = E.conciliar("debito", [vf(5, 100.0)], [tx(5, 6, 100.0, 100.0)], [extrato([lanc(6, 90.0), lanc(6, 70.0)])], cfg())
    g = r.categorias["debito"].grupos[0]
    assert g.status == E.DIVERGENTE and g.recebido == 90.0 and "90" in g.obs
    assert sorted(l.status for l in r.categorias["debito"].lancamentos) == sorted([E.DIVERGENTE, E.SEM_REG])


def test_n8_lancamento_muito_diferente_nao_e_pareado():
    r = E.conciliar("debito", [vf(5, 100.0)], [tx(5, 6, 100.0, 100.0)], [extrato([lanc(6, 20.0), lanc(6, 30.0)])], cfg())
    assert r.categorias["debito"].grupos[0].status == E.NAO_LOC
    assert [l.status for l in r.categorias["debito"].lancamentos] == [E.SEM_REG, E.SEM_REG]


def test_n8_varios_lotes_e_lancamentos_cada_um_com_o_seu():
    trans = [tx(5, 6, 100.0, 100.0, nsu="1"), tx(5, 6, 50.0, 50.0, nsu="2", produto="Master")]
    r = E.conciliar("debito", [vf(5, 150.0)], trans, [extrato([lanc(6, 45.0), lanc(6, 95.0)])], cfg())
    por_prod = {g.produto: g for g in r.categorias["debito"].grupos}
    assert por_prod["Visa"].recebido == 95.0 and por_prod["Master"].recebido == 45.0
    assert all(g.status == E.DIVERGENTE for g in por_prod.values())


def test_n8_1x1_tambem_respeita_a_faixa_de_divergencia():
    """Decisão do dono: acabou a regra antiga '1x1 pareia sempre'. R$ 10 x R$ 100 (90% de diferença) não é VALOR DIVERGENTE."""
    gs, l = [grupo(5, 100.0)], lanc(5, 10.0)
    E.casar(gs, [l], cfg())
    assert gs[0].status == E.NAO_LOC and l.status == E.SEM_REG


# ------------------------------------------------------------------ casamento por conta
def test_lancamento_de_outra_conta_nao_casa():
    g = grupo(5, 100.0, conta="6000023184")
    l = lanc(5, 100.0)
    l.conta = "999999999-9"
    E.casar([g], [l], cfg())
    assert g.status == E.NAO_LOC and l.status == E.SEM_REG


def test_lancamento_da_mesma_conta_formato_diferente_casa():
    g = grupo(5, 100.0, conta="6000023184")
    l = lanc(5, 100.0)
    l.conta = "600002318-4"
    E.casar([g], [l], cfg())
    assert g.status == E.OK


def test_lancamento_sem_conta_conhecida_continua_casando():
    g = grupo(5, 100.0)
    l = lanc(5, 100.0)  # conta "" (CSV/XLSX)
    E.casar([g], [l], cfg())
    assert g.status == E.OK


def test_conta_diferente_tambem_vale_na_combinacao_e_outra_data():
    g1, g2 = grupo(5, 60.0), grupo(5, 40.0)
    l = lanc(5, 100.0)
    l.conta = "111111111-1"
    E.casar([g1, g2], [l], cfg())
    assert g1.status == E.NAO_LOC and g2.status == E.NAO_LOC
    g3, l3 = grupo(5, 100.0), lanc(7, 100.0)
    l3.conta = "111111111-1"
    E.casar([g3], [l3], cfg())
    assert g3.status == E.NAO_LOC


# ------------------------------------------------------------------ BUG-N6: caminho sem aspas com espaço
def test_n6_caminho_existente_com_espaco_sem_aspas(tmp_path):
    pasta = tmp_path / "Meus Docs"
    pasta.mkdir()
    arq = pasta / "vendas de outubro.csv"
    arq.write_text("x")
    assert servico.separar_caminhos(str(arq)) == [str(arq)]
    assert servico.separar_caminhos(f"& {arq}") == [str(arq)]
    assert servico.separar_caminhos(f'{arq} "C:\\a b\\c.pdf" C:\\x\\y.csv') == [str(arq), "C:\\a b\\c.pdf", "C:\\x\\y.csv"]


def test_n6_texto_que_nao_existe_continua_separando_por_espaco():
    assert servico.separar_caminhos("C:\\x\\a.csv C:\\y\\b.pdf") == ["C:\\x\\a.csv", "C:\\y\\b.pdf"]
    assert servico.separar_caminhos('"C:\\a b\\c.pdf" d.csv') == ["C:\\a b\\c.pdf", "d.csv"]


# ------------------------------------------------------------------ BUG-N10: múltiplas lojas com poucos dias
def test_n10_alerta_de_multiplas_lojas_com_um_dia():
    r = E.conciliar("debito", [vf(5, 400.0)], [tx(5, 6, 100.0, 100.0)], [extrato([lanc(6, 100.0)])], cfg())
    assert any("mais de uma loja" in a for a in r.categorias["debito"].alertas)


def test_n10_sem_alerta_quando_os_totais_conferem():
    r = E.conciliar("debito", [vf(5, 100.0)], [tx(5, 6, 100.0, 100.0)], [extrato([lanc(6, 100.0)])], cfg())
    assert not any("mais de uma loja" in a for a in r.categorias["debito"].alertas)


# ------------------------------------------------------------------ Divergências com valor positivo
def test_divergencias_sem_registro_mostra_valor_positivo(tmp_path):
    r = E.conciliar("debito", [vf(5, 100.0)], [tx(5, 6, 100.0, 100.0)], [extrato([lanc(6, 100.0), lanc(9, 55.0)])], cfg())
    caminho = str(tmp_path / "r.xlsx")
    report.gerar(r, caminho, {}, [])
    ws = openpyxl.load_workbook(caminho)["Divergências"]
    linhas = [[c.value for c in row] for row in ws.iter_rows()]
    sem = [x for x in linhas if "SEM REGISTRO" in str(x)]
    assert sem and all(x[4] == 55.0 for x in sem)


# ------------------------------------------------------------------ B12
def test_b12_combinacao_pulada_por_excesso_avisa():
    n = E.MAX_COMBINACAO + 1
    gs = [grupo(5, 10.0 + i) for i in range(n)]
    ls = [lanc(5, 500.0 + i) for i in range(n)]
    avisos: list[str] = []
    E.casar(gs, ls, cfg(), avisos=avisos)
    assert len(avisos) == 1 and "NÃO tentada" in avisos[0] and "05/10/2026" in avisos[0]


def test_b12_sem_aviso_quando_cabe_na_combinacao():
    avisos: list[str] = []
    E.casar([grupo(5, 60.0), grupo(5, 40.0)], [lanc(5, 100.0)], cfg(), avisos=avisos)
    assert avisos == []


def test_b12_aviso_de_combinacao_aparece_no_alerta_da_categoria():
    trans = [tx(5, 6, 10.0 + i, 10.0 + i, nsu=str(i), produto=f"B{i}") for i in range(E.MAX_COMBINACAO + 1)]
    lancs = [lanc(6, 500.0 + i) for i in range(E.MAX_COMBINACAO + 1)]
    r = E.conciliar("debito", [vf(5, 1000.0)], trans, [extrato(lancs)], cfg())
    assert any("NÃO tentada" in a for a in r.categorias["debito"].alertas)


def test_b12_estorno_nao_vira_zerado():
    trans = [tx(5, 6, 100.0, 100.0, nsu="1"), tx(5, 6, 30.0, -30.0, nsu="2", produto="Master")]
    r = E.conciliar("debito", [vf(5, 130.0)], trans, [extrato([lanc(6, 100.0)])], cfg())
    por = {g.produto: g for g in r.categorias["debito"].grupos}
    assert por["Master"].status == E.ESTORNO and por["Master"].status != E.ZERADO
    assert por["Visa"].status == E.OK
    assert any("NEGATIVO" in a for a in r.alertas)
    assert not any("ZERADO" in a for a in r.alertas)


def test_b12_estorno_no_dia_tem_status_proprio():
    r = E.conciliar("debito", [vf(5, 30.0)], [tx(5, 6, 30.0, -30.0)], [extrato([])], cfg())
    assert r.categorias["debito"].dias[0].status_pagto == E.ESTORNO


def test_b12_zerado_continua_zerado():
    r = E.conciliar("debito", [vf(5, 100.0)], [tx(5, 6, 100.0, 0.0)], [extrato([])], cfg())
    assert r.categorias["debito"].grupos[0].status == E.ZERADO


def _pix(i, bruto, liq, taxa=0.99):
    return tx(5, 6, bruto, liq, nsu=str(i), categoria="pix", taxa=taxa, produto="Pix", modalidade="Pix")


def test_b12_taxa_fixa_do_pix_decide_pela_maioria_e_nao_pela_primeira():
    # 1ª transação "normal" (1% de 100 = 1,00), as demais com tarifa fixa de 0,10 (muito abaixo dos 1% informados)
    ts = [_pix(0, 100.0, 99.0, 1.0)] + [_pix(i, 100.0, 99.9, 1.0) for i in range(1, 12)]
    anomalias, alertas = E.detectar_anomalias_taxa(ts, ["pix"], set(), 2)
    assert any("desconto real é fixo" in a for a in alertas)
    # inverso: a 1ª é a diferente, e a ordem não pode mudar o resultado
    ts2 = [_pix(i, 100.0, 99.9, 1.0) for i in range(1, 12)] + [_pix(0, 100.0, 99.0, 1.0)]
    assert any("desconto real é fixo" in a for a in E.detectar_anomalias_taxa(ts2, ["pix"], set(), 2)[1])


def test_b12_taxa_do_pix_coerente_nao_alerta():
    ts = [_pix(i, 100.0, 99.0, 1.0) for i in range(10)]
    assert E.detectar_anomalias_taxa(ts, ["pix"], set(), 2) == ([], [])


# ------------------------------------------------------------------ D7: nome do banco no PDF
@pytest.mark.parametrize("linhas,esperado", [
    (["Banco ASA S.A.  Extrato 01/10/2026", "Conta: 1"], "Banco ASA S.A."),
    (["Banco ASA S.A. 01/10/2026 Extrato"], "Banco ASA S.A."),
    (["", "   ", "Banco Y Conta: 123-4"], "Banco Y"),
    (["01/10/2026 algo", "Banco Z"], "Banco Z"),
    (["Banco W - Extrato de conta"], "Banco W"),
    ([], ""),
    (["12345 67890"], ""),
])
def test_d7_nome_do_banco(linhas, esperado):
    assert _nome_banco(linhas) == esperado


# ------------------------------------------------------------------ config.exemplo.json = PADRAO
def test_config_exemplo_reflete_exatamente_o_padrao():
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(raiz, "config.exemplo.json"), encoding="utf-8") as f:
        assert json.load(f) == config.PADRAO


def test_instalador_atualiza_exemplo_mas_nunca_o_config_do_usuario(tmp_path):
    base = tmp_path / "Conciliador"
    exe = tmp_path / "novo" / "conciliador.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"v1")
    instalador.instalar(str(exe), str(base), None, versao="1.0.0")
    (base / "config.json").write_text('{"janela_dias_pagamento": 9}', encoding="utf-8")
    (base / "config.exemplo.json").write_text("{velho}", encoding="utf-8")  # exemplo defasado
    exe.write_bytes(b"v2")
    r = instalador.instalar(str(exe), str(base), None, versao="1.1.0")
    assert r["acao"] == "atualizada"
    assert json.load(open(base / "config.exemplo.json", encoding="utf-8")) == config.PADRAO
    assert (base / "config.json").read_text(encoding="utf-8") == '{"janela_dias_pagamento": 9}'


# ------------------------------------------------------------------ refatoração: funções puras e sem mutar entradas
def test_conciliar_nao_altera_as_entradas():
    vfs, trans, lancs = [vf(5, 100.0)], [tx(5, 6, 100.0, 100.0)], [lanc(6, 100.0)]
    antes = (copy.deepcopy(vfs), copy.deepcopy(trans), copy.deepcopy(lancs))
    r = E.conciliar("debito", vfs, trans, [extrato(lancs)], cfg())
    assert (vfs, trans, lancs) == antes
    assert vfs[0].categoria is None and trans[0].status_pagto == "" and lancs[0].status == ""
    assert r.transacoes[0].status_pagto == E.OK  # o Resultado traz as cópias com status


def test_status_venda_funcao_pura():
    dia = d(5)
    faixa = [(d(1), d(10))]
    t = [tx(5, 6, 100.0, 100.0)]
    assert E.status_venda(100.0, t, dia, d(1), d(10), faixa, 5) == E.V_OK
    assert E.status_venda(110.0, t, dia, d(1), d(10), faixa, 5) == E.V_DIF
    assert E.status_venda(0.0, t, dia, d(1), d(10), faixa, 5) == E.V_SO_OP
    assert E.status_venda(100.0, [], dia, d(1), d(10), faixa, 5) == E.V_SO_VF
    assert E.status_venda(100.0, [], dia, d(1), d(10), [], 5) == E.V_FORA
    assert E.status_venda(100.0, t, d(20), d(1), d(10), faixa, 5) == E.V_FORA_VF


def test_agregar_por_dia_funcao_pura():
    t = tx(5, 6, 100.0, 99.0)
    t.status_pagto = E.OK
    v = vf(5, 100.0)
    v.categoria = "debito"
    dias = E.agregar_por_dia("debito", [v], [t], cfg(), d(5), d(5))
    assert len(dias) == 1 and dias[0].status_venda == E.V_OK and dias[0].confirmado == 99.0 and dias[0].status_pagto == "OK"


def test_escolher_modo_pix_funcao_pura():
    ts = [_pix(1, 10.0, 10.0), _pix(2, 20.0, 20.0)]
    modo, grupos, lancs, avisos = E.escolher_modo_pix(ts, [lanc(6, 10.0, "Pix"), lanc(6, 20.0, "Pix")], [extrato([])], [], cfg())
    assert modo == "individual_liquido" and all(g.status == E.OK for g in grupos) and avisos == []


# ------------------------------------------------------------------ E: limite de tempo
def test_executar_com_limite_devolve_valor_e_repassa_erro():
    assert limites.executar_com_limite(lambda: 42, 5, "x") == 42
    with pytest.raises(KeyError):
        limites.executar_com_limite(lambda: {}["a"], 5, "x")


def test_executar_com_limite_estoura_e_descarta_resultado():
    def lento():
        while True:
            time.sleep(0.01)

    antes = threading.active_count()
    with pytest.raises(limites.ArquivoRecusado, match="demorou"):
        limites.executar_com_limite(lento, 0.3, "demorou demais")
    time.sleep(0.2)
    assert threading.active_count() <= antes  # a thread foi interrompida (código Python puro) e não ficou pendurada
