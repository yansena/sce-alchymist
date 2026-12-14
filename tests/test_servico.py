import os

from conciliador import cli, servico


def test_sessao_reconhece_pelo_conteudo_em_qualquer_ordem(cenario):
    s = servico.Sessao()
    for chave in ("ext", "vf", "safra"):  # ordem embaralhada de propósito
        a = s.adicionar(cenario[chave])
        assert a.ok, a.texto
    assert s.pronto and s.varejo == os.path.abspath(cenario["vf"]) and s.safra == os.path.abspath(cenario["safra"])
    assert len(s.extratos) == 1
    assert "dias" in s.resumos[s.varejo] and "transações" in s.resumos[s.safra]


def test_sessao_varios_extratos_substitui_o_resto(cenario):
    s = servico.Sessao()
    for chave in ("vf", "safra", "ext", "ext_pix", "ext"):  # o mesmo extrato duas vezes não duplica
        assert s.adicionar(cenario[chave]).ok
    assert len(s.extratos) == 2
    s.remover("extratos", s.extratos[0])
    assert len(s.extratos) == 1 and s.pronto
    s.remover("safra")
    assert not s.pronto and s.safra is None
    s.limpar()
    assert s.extratos == [] and s.varejo is None and s.resumos == {}


def test_sessao_explica_arquivo_nao_reconhecido(tmp_path):
    ruim = tmp_path / "x.csv"
    ruim.write_text("coluna a;coluna b\n1;2\n")
    a = servico.Sessao().adicionar(str(ruim))
    assert not a.ok and "Não reconheci" in a.texto and a.detalhe
    parcial = tmp_path / "safra_parcial.csv"
    parcial.write_text("DataVenda;ValorRecebido\n01/10/2026;1,00\n")
    assert "faltam as colunas" in servico.Sessao().adicionar(str(parcial)).detalhe
    assert not servico.Sessao().adicionar(str(tmp_path / "nao_existe.pdf")).ok


def test_processar_gera_saida_e_log(cenario, tmp_path):
    msgs = []
    out = servico.processar("debito", {"varejo": cenario["vf"], "safra": cenario["safra"], "extratos": [cenario["ext"]]},
                            {**__import__("conciliador.config", fromlist=["x"]).carregar("/inexistente")}, str(tmp_path / "saida"), log=msgs.append)
    assert os.path.isfile(out.relatorio) and out.pendencias and os.path.isfile(out.pendencias)
    assert out.pend_furos == 1  # a venda Mastercard de 100,00 nunca foi paga
    assert out.titulo.startswith("Dos R$") and out.totais["nl"] == 99.31
    assert out.alertas == out.res.alertas + [f"Débito: {a}" for a in out.res.categorias["debito"].alertas]
    assert msgs[0] == "Lendo arquivos..." and msgs[-1] == "Concluído."


def test_processar_um_dia_sem_pendencias_nao_gera_arquivo(cenario, tmp_path):
    out = servico.processar("pix", {"varejo": cenario["vf"], "safra": cenario["safra"], "extratos": [cenario["ext_pix"]]},
                            __import__("conciliador.config", fromlist=["x"]).carregar("/inexistente"), str(tmp_path / "s"))
    assert out.pendencias is None and not out.pend_sem_nada


def test_cli_continua_reexportando_as_funcoes(cenario):
    assert cli.detectar_tipo(cenario["vf"]) == "varejo"
    assert cli.separar_caminhos('"C:\\a b\\c.pdf" d.csv') == ["C:\\a b\\c.pdf", "d.csv"]
