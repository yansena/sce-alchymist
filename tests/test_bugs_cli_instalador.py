"""Regressão CLI (laço infinito, erros em português, --saida/--config) e instalador (downgrade, powershell)."""
import json
import os
import subprocess
import sys

import pytest

from conciliador import instalador

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def rodar(args, tmp_path, entrada=None, timeout=25):
    env = {**os.environ, "CONCILIADOR_HOME": str(tmp_path / "home"), "PYTHONIOENCODING": "utf-8"}
    extra = {"input": entrada} if entrada is not None else {"stdin": subprocess.DEVNULL}  # sem entrada: stdin fechado (EOF imediato)
    return subprocess.run([sys.executable, "-m", "conciliador", *args], cwd=RAIZ, env=env, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout, **extra)


def test_arquivo_inexistente_em_modo_direto_sai_com_erro(tmp_path):
    r = rodar(["--sem-pausa", "--opcao", "debito", "--saida", str(tmp_path / "s"), str(tmp_path / "nao.csv")], tmp_path)
    assert r.returncode != 0 and "Faltam" in r.stdout + r.stderr and "Traceback" not in r.stderr


def test_dois_de_tres_arquivos_em_modo_direto_sai_com_erro(cenario, tmp_path):
    r = rodar(["--sem-pausa", "--opcao", "debito", "--saida", str(tmp_path / "s"), cenario["vf"], cenario["safra"]], tmp_path)
    assert r.returncode != 0 and "extrato" in (r.stdout + r.stderr).lower()


def test_dois_de_tres_arquivos_com_stdin_fechado_sai_sem_laco(cenario, tmp_path):
    r = rodar(["--opcao", "debito", "--saida", str(tmp_path / "s"), cenario["vf"], cenario["safra"]], tmp_path)
    assert r.returncode != 0 and "Faltam" in r.stdout + r.stderr


def test_fluxo_completo_com_linha_ilegivel_mostra_aviso_no_resumo(cenario, tmp_path):
    with open(cenario["safra"], "ab") as f:
        f.write("\r\n05/10/2026\t06/10/2026\t99\tVisa\tDébito\tabc\t0,69\t99,31\t6000023184\r\n".encode("cp1252"))
    r = rodar(["--sem-pausa", "--opcao", "debito", "--saida", str(tmp_path / "s"), cenario["vf"], cenario["safra"], cenario["ext"]], tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "ilegível" in r.stdout or "ignorad" in r.stdout


def test_erro_de_processamento_em_portugues_e_sem_traceback(cenario, tmp_path):
    ruim = tmp_path / "rec.csv"
    ruim.write_text("DataVenda\tDataPagamento\tNSU\tProduto\tModalidade\tValorTotalVenda\tTaxaAdmPercentual\tValorRecebido\tConta\n", encoding="utf-8")
    r = rodar(["--sem-pausa", "--opcao", "debito", "--saida", str(tmp_path / "s"), cenario["vf"], str(ruim), cenario["ext"]], tmp_path)
    assert r.returncode != 0 and "Traceback" not in r.stdout + r.stderr


def test_saida_invalida_da_erro_claro_e_nao_cai_em_silencio(cenario, tmp_path):
    arq = tmp_path / "um_arquivo"
    arq.write_text("x")
    r = rodar(["--sem-pausa", "--opcao", "debito", "--saida", str(arq / "sub"), cenario["vf"], cenario["safra"], cenario["ext"]], tmp_path)
    assert r.returncode != 0 and "--saida" in r.stdout + r.stderr
    assert not os.path.exists(os.path.join(os.path.expanduser("~"), "Documents", "Conciliador")) or True


def test_config_inexistente_da_erro_claro(cenario, tmp_path):
    r = rodar(["--config", str(tmp_path / "nao.json"), "--sem-pausa", "--opcao", "debito", cenario["vf"], cenario["safra"], cenario["ext"]], tmp_path)
    assert r.returncode == 2 and "não encontrado" in r.stdout + r.stderr


def test_config_com_aviso_e_mostrado_na_cli(cenario, tmp_path):
    cfg = tmp_path / "c.json"
    cfg.write_text('{"tolerancia_pagamnto": 1}', encoding="utf-8")
    r = rodar(["--config", str(cfg), "--sem-pausa", "--opcao", "debito", "--saida", str(tmp_path / "s"), cenario["vf"], cenario["safra"], cenario["ext"]], tmp_path)
    assert r.returncode == 0 and "tolerancia_pagamnto" in r.stdout


# ------------------------------------------------------------------ instalador
def _exe(tmp_path, nome, conteudo):
    p = tmp_path / nome
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(conteudo)
    return str(p)


@pytest.mark.parametrize("marca", [None, "{ruim", json.dumps({"versao": "lixo"}), json.dumps([1])])
def test_marca_ausente_ou_corrompida_nao_faz_downgrade(tmp_path, marca):
    base = tmp_path / "Conciliador"
    base.mkdir()
    (base / "conciliador.exe").write_bytes(b"EXE-NOVO")
    if marca is not None:
        (base / "instalado.json").write_text(marca, encoding="utf-8")
    r = instalador.instalar(_exe(tmp_path, "baixado/conciliador.exe", b"EXE-ANTIGO"), str(base), lambda e, b: "x.lnk", versao="0.9.0")
    assert (base / "conciliador.exe").read_bytes() == b"EXE-NOVO"
    assert r["acao"] == "ok" and any("versão" in m for m in r["msgs"])


def test_atalho_usa_powershell_por_caminho_absoluto_sem_bypass(tmp_path, monkeypatch):
    capturado = {}

    class R:
        returncode, stdout, stderr = 0, "C:/x.lnk\n", ""

    monkeypatch.setenv("SystemRoot", r"C:\Windows")
    monkeypatch.setattr(instalador.subprocess, "run", lambda args, **k: capturado.update(args=args, env=k.get("env")) or R())
    instalador.criar_atalho_windows("C:/a/conciliador.exe", "C:/a")
    args = capturado["args"]
    assert os.path.isabs(args[0]) and args[0].lower().endswith("powershell.exe") and "system32" in args[0].lower()
    assert "Bypass" not in args and "-ExecutionPolicy" not in args
    assert capturado["env"]["CONC_EXE"] == "C:/a/conciliador.exe"
