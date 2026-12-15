"""Fase 4 (decisões do dono): faixa de VALOR DIVERGENTE configurável (sem regra 1x1), balde próprio de ESTORNO, conta por igualdade,
extratos repetidos, cache de leitura seguro e limitado."""
import os
import threading

import openpyxl

from builders import cfg, d, extrato, grupo, lanc, tx, vf
from conciliador import cli, config, engine as E, pendencias, report, servico
from conciliador.config import carregar
from conciliador.models import Extrato
from conciliador.parsers import leitura
from conciliador.util import conta_compativel


# ------------------------------------------------------------------ (a) faixa de valor divergente
def test_faixa_dentro_de_10_por_cento_e_divergente():
    g, l = grupo(5, 100.0), lanc(5, 90.0)  # exatamente 10% do maior valor: aceita
    E.casar([g], [l], cfg())
    assert g.status == E.DIVERGENTE and l.status == E.DIVERGENTE


def test_faixa_fora_de_10_por_cento_nao_pareia():
    g, l = grupo(5, 100.0), lanc(5, 89.0)  # 11%
    E.casar([g], [l], cfg())
    assert g.status == E.NAO_LOC and l.status == E.SEM_REG


def test_um_para_um_10_contra_5000_nao_localizado_e_sem_registro():
    r = E.conciliar("debito", [vf(5, 5000.0)], [tx(5, 6, 5000.0, 5000.0)], [extrato([lanc(6, 10.0)])], cfg())
    rc = r.categorias["debito"]
    assert rc.grupos[0].status == E.NAO_LOC and rc.lancamentos[0].status == E.SEM_REG


def test_faixa_vem_do_config():
    g, l = grupo(5, 100.0), lanc(5, 89.0)
    E.casar([g], [l], cfg(faixa_divergente=0.2))
    assert g.status == E.DIVERGENTE


def test_faixa_do_config_validada(tmp_path):
    def carrega(valor):
        p = tmp_path / "c.json"
        p.write_text('{"faixa_divergente": %s}' % valor, encoding="utf-8")
        return config.carregar(str(p))

    assert carrega("0.2")["faixa_divergente"] == 0.2 and not carrega("0.2").avisos
    assert carrega("0.5")["faixa_divergente"] == 0.5
    for ruim in ("0", "-0.1", "0.51", '"10%"', "true", "null"):
        c = carrega(ruim)
        assert c["faixa_divergente"] == config.PADRAO["faixa_divergente"] == 0.10
        assert any("faixa_divergente" in a for a in c.avisos), ruim


def test_faixa_aparece_nos_parametros_usados():
    ps = dict(config.parametros_efetivos(carregar("/inexistente")))
    assert ps["Faixa máxima para VALOR DIVERGENTE (% do maior valor)"] == "10%"


# ------------------------------------------------------------------ (b) estorno: balde próprio
def _res_estorno():
    trans = [tx(5, 6, 100.0, 100.0, nsu="1"), tx(5, 6, 30.0, -30.0, nsu="2", produto="Master")]
    return E.conciliar("debito", [vf(5, 130.0)], trans, [extrato([lanc(6, 100.0)])], cfg())


def test_indicadores_separam_estorno_de_confirmado_e_furo():
    s = report.indicadores(_res_estorno())["debito"]
    assert s["ok"] == 100.0 and s["estorno"] == -30.0 and s["nao_loc"] == 0.0 and s["sem_extrato"] == 0.0
    assert s["esperado"] == 70.0 == s["ok"] + s["nao_loc"] + s["sem_extrato"] + s["estorno"]
    t = report.totais({"debito": s})
    assert t["est"] == -30.0 and t["esp"] == 70.0


def test_manchete_nao_diz_todos_confirmados_com_estorno():
    t = report.titulo_resumo(report.indicadores(_res_estorno()))
    assert "Todos" not in t and "estorno" in t and "-R$ 30,00" in t and "R$ 100,00" in t


def test_manchete_sem_estorno_continua_igual():
    r = E.conciliar("debito", [vf(5, 100.0)], [tx(5, 6, 100.0, 100.0)], [extrato([lanc(6, 100.0)])], cfg())
    assert report.titulo_resumo(report.indicadores(r)) == "Todos os R$ 100,00 esperados do Safra foram confirmados no banco."


def test_so_estorno_na_manchete():
    r = E.conciliar("debito", [vf(5, 30.0)], [tx(5, 6, 30.0, -30.0)], [extrato([])], cfg())
    t = report.titulo_resumo(report.indicadores(r))
    assert "estornos" in t and "-R$ 30,00" in t


def test_resumo_console_mostra_o_balde_de_estorno(capsys):
    r = _res_estorno()
    cli.resumo_console(r, report.indicadores(r))
    saida = capsys.readouterr().out
    assert "Estornos / ajustes" in saida and "-R$ 30,00" in saida


def test_resumo_console_balde_visivel_mesmo_zerado(capsys):
    r = E.conciliar("debito", [vf(5, 100.0)], [tx(5, 6, 100.0, 100.0)], [extrato([lanc(6, 100.0)])], cfg())
    cli.resumo_console(r, report.indicadores(r))
    assert "Estornos / ajustes" in capsys.readouterr().out


def test_relatorio_excel_tem_linha_e_coluna_de_estorno(tmp_path):
    r = _res_estorno()
    f = tmp_path / "rel.xlsx"
    report.gerar(r, str(f), {}, [])
    wb = openpyxl.load_workbook(f)
    resumo = [str(c) for row in wb["Resumo"].iter_rows(values_only=True) for c in row if c is not None]
    assert any("estornos / ajustes" in c.lower() for c in resumo)
    cab = next(row for row in wb["Vendas por dia"].iter_rows(values_only=True) if row[0] == "MODALIDADE")
    assert "ESTORNO / AJUSTE" in [str(c).upper() for c in cab]


def test_pendencias_estorno_nao_e_furo_e_tem_total_proprio(tmp_path):
    r = _res_estorno()
    dados = pendencias.coletar(r)
    por_tipo = {v.tipo for v in dados["vendas"]}
    assert por_tipo == {"ESTORNO"}  # nenhum FURO, nenhum 'Não verificável'
    assert dados["vendas"][0].liquido == -30.0
    assert dados["pagto"] == []  # estorno não é lote esperado no banco: não gera 'banco não recebeu'
    # o dia com estorno NÃO é dia OK silencioso: aparece em 'Por dia de venda', com a origem explicada
    assert len(dados["venda"]) == 1 and dados["ok_dias"] == 0 and "Estorno" in dados["venda"][0].onde
    assert pendencias.tem_pendencia(dados)
    f = tmp_path / "pend.xlsx"
    pendencias.gerar(r, str(f), dados)
    ws = openpyxl.load_workbook(f)["Resumo"]
    linhas = {str(row[1]): row for row in ws.iter_rows(values_only=True) if row[1]}
    assert not any("não foram localizadas" in str(c) for row in ws.iter_rows(values_only=True) for c in row if c)
    est = next(k for k in linhas if "Estornos / ajustes" in k)
    assert est


def test_pendencias_furo_e_estorno_convivem_e_valor_dos_furos_exclui_estorno():
    trans = [tx(5, 6, 100.0, 100.0, nsu="1"), tx(5, 6, 50.0, 50.0, nsu="2", produto="Elo"), tx(5, 6, 30.0, -30.0, nsu="3", produto="Master")]
    r = E.conciliar("debito", [vf(5, 180.0)], trans, [extrato([lanc(6, 100.0)])], cfg())
    vendas = pendencias.coletar(r)["vendas"]
    assert [(v.tipo, v.liquido) for v in vendas] == [("FURO", 50.0), ("ESTORNO", -30.0)]


def test_modo_pix_ignora_estorno_na_pontuacao():
    g_ok, g_est = grupo(5, 100.0, "pix"), grupo(5, -30.0, "pix")
    g_ok.status, g_est.status = E.OK, E.ESTORNO
    assert E._pontuar_modo_pix([g_ok, g_est]) == 1.0  # só os lotes avaliáveis entram no denominador


# ------------------------------------------------------------------ _consolidar_extratos
def _ext(arquivo, lancs, ini, fim, conta="6000023184"):
    return Extrato(arquivo, "", conta, d(ini), d(fim), lancs, "OFX")


def test_creditos_identicos_legitimos_no_mesmo_arquivo_sao_preservados():
    a = _ext("a.ofx", [lanc(9, 50.0), lanc(9, 50.0)], 1, 10)  # dois Pix iguais no mesmo dia, legítimos
    b = _ext("b.ofx", [lanc(9, 50.0)], 8, 20)  # o segundo extrato repete UM deles
    out, alertas = E._consolidar_extratos([a, b])
    assert len(out[0].lancamentos) == 2  # o 1º arquivo nunca perde nada
    assert len(out[1].lancamentos) == 0 and any("1 lançamento(s) repetido(s)" in x for x in alertas)


def test_dois_creditos_identicos_sem_sobreposicao_ficam_todos():
    a = _ext("a.ofx", [lanc(2, 50.0), lanc(2, 50.0)], 1, 5)
    b = _ext("b.ofx", [lanc(12, 50.0), lanc(12, 50.0)], 10, 20)
    out, _ = E._consolidar_extratos([a, b])
    assert len(out[0].lancamentos) == 2 and len(out[1].lancamentos) == 2


def test_extrato_sem_periodo_gera_alerta():
    a = _ext("a.ofx", [lanc(2, 50.0)], 1, 5)
    b = Extrato("b.csv", "", "", None, None, [lanc(2, 50.0)], "CSV/XLSX")
    _, alertas = E._consolidar_extratos([a, b])
    assert any("b.csv" in x and "período" in x for x in alertas)
    _, sozinho = E._consolidar_extratos([b])
    assert not any("identificar o período" in x for x in sozinho)  # um extrato só: nada a comparar


# ------------------------------------------------------------------ conta por sufixo
def test_conta_compativel_igualdade_e_sufixo_de_agencia():
    assert conta_compativel("6000023184", "600002318-4")  # igual normalizado
    assert conta_compativel("23184", "600002318-4")  # Safra sem o prefixo da agência (layout real)
    assert conta_compativel("0006000023184", "600002318-4")  # zeros à esquerda
    assert not conta_compativel("23184", "123184")  # outra conta que termina igual
    assert not conta_compativel("3184", "13184")
    assert not conta_compativel("", "600002318-4") and not conta_compativel("123", "600002318-4")


def test_conta_curta_ou_desconhecida_nao_restringe():
    g = grupo(5, 100.0, conta="23184")
    lan = lanc(5, 100.0)
    lan.conta = "123"  # curta demais para comparar
    E.casar([g], [lan], cfg())
    assert g.status == E.OK
    g2, l2 = grupo(5, 100.0, conta="23184"), lanc(5, 100.0)
    l2.conta = "123184"  # conta conhecida e DIFERENTE: não casa
    E.casar([g2], [l2], cfg())
    assert g2.status == E.NAO_LOC


# ------------------------------------------------------------------ cache: thread-safe e limitado por memória estimada
def test_cache_do_servico_e_da_leitura_seguros_com_threads(cenario):
    caminho = cenario["vf"]
    erros: list[BaseException] = []
    parar = threading.Event()

    def leitor():
        try:
            while not parar.is_set():
                servico._lido("varejo", caminho)
                leitura.ler_bytes(caminho)
        except BaseException as e:  # noqa: BLE001
            erros.append(e)

    def esquecedor():
        try:
            for _ in range(300):
                servico.esquecer_arquivo(caminho)
                servico.limpar_cache()
        except BaseException as e:  # noqa: BLE001
            erros.append(e)

    ths = [threading.Thread(target=leitor) for _ in range(3)]
    for t in ths:
        t.start()
    esq = [threading.Thread(target=esquecedor) for _ in range(2)]
    for t in esq:
        t.start()
    for t in esq:
        t.join(30)
    parar.set()
    for t in ths:
        t.join(30)
    assert erros == []


def test_cache_de_leitura_limitado_pela_memoria_estimada(tmp_path, monkeypatch):
    monkeypatch.setattr(leitura, "_MAX_MEMORIA_CACHE", 1_500_000)
    leitura.limpar_cache()
    abas = [[(1,) * 10] * 1000]  # 10.000 células ~ 800 KB estimados
    arqs = []
    for i in range(3):
        p = tmp_path / f"{i}.xlsx"
        p.write_bytes(b"x")
        arqs.append(str(p))
        leitura._guardar(str(p), "xlsx", abas)
    assert len(leitura._CACHE) == 1 and next(iter(leitura._CACHE))[0] == os.path.abspath(arqs[-1])  # só cabe 1 (2 x 800 KB > 1,5 MB)
    gigante = [[(1,) * 10] * 3000]  # sozinho passa do orçamento: não é guardado
    leitura._guardar(arqs[0], "xlsx", gigante)
    assert len(leitura._CACHE) == 0
    leitura.limpar_cache()


# ------------------------------------------------------------------ Sessao.remover limpa resumo e cache (varejo/safra)
def test_remover_varejo_e_safra_limpa_resumos_e_cache(cenario):
    s = servico.Sessao()
    for chave in ("vf", "safra", "ext"):
        assert s.adicionar(cenario[chave]).ok
    vf_p, sa_p = s.varejo, s.safra
    s.remover("varejo")
    s.remover("safra")
    assert s.varejo is None and s.safra is None
    assert vf_p not in s.resumos and sa_p not in s.resumos
    assert not any(k[0] in (vf_p, sa_p) for k in servico._LEITURAS)
    assert not any(k[0] in (vf_p, sa_p) for k in leitura._CACHE)
    s.remover("varejo")  # já vazio: ignora
