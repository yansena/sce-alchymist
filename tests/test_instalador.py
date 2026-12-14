import json
import os

from conciliador import instalador
from conciliador.instalador import instalar


def exe(tmp_path, nome="baixado/conciliador.exe", conteudo=b"EXE-v1"):
    p = tmp_path / nome
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(conteudo)
    return str(p)


def test_primeira_execucao_instala_tudo(tmp_path):
    base = str(tmp_path / "Documents" / "Conciliador")
    chamadas = []
    r = instalar(exe(tmp_path), base, lambda e, b: chamadas.append((e, b)) or "C:/Desktop/Conciliador.lnk", versao="1.0.0")
    assert r["acao"] == "primeira"
    assert os.path.isdir(os.path.join(base, "Resultados"))
    assert open(os.path.join(base, "conciliador.exe"), "rb").read() == b"EXE-v1"
    assert chamadas == [(os.path.join(base, "conciliador.exe"), base)]  # atalho aponta para a cópia instalada
    assert json.load(open(os.path.join(base, "instalado.json")))["versao"] == "1.0.0"
    assert json.load(open(os.path.join(base, "config.exemplo.json")))["formatos_vf"]
    assert any("Primeira execução" in m for m in r["msgs"]) and any("Atalho criado" in m for m in r["msgs"])


def test_pasta_existente_sem_exe_conta_como_primeira(tmp_path):
    base = tmp_path / "Documents" / "Conciliador"
    (base / "Resultados").mkdir(parents=True)  # criada por versão antiga só para guardar relatórios
    r = instalar(exe(tmp_path), str(base), lambda e, b: "x.lnk")
    assert r["acao"] == "primeira" and (base / "conciliador.exe").exists()


def test_segunda_execucao_de_outro_lugar_nao_reinstala(tmp_path):
    base = str(tmp_path / "Conciliador")
    instalar(exe(tmp_path), base, lambda e, b: "x.lnk", versao="1.0.0")
    chamadas = []
    r = instalar(exe(tmp_path, "outro/conciliador.exe", b"MESMA-VERSAO"), base, lambda e, b: chamadas.append(1), versao="1.0.0")
    assert r["acao"] == "ok" and not chamadas and r["msgs"] == []
    assert open(os.path.join(base, "conciliador.exe"), "rb").read() == b"EXE-v1"


def test_versao_mais_nova_atualiza_sem_recriar_atalho(tmp_path):
    base = str(tmp_path / "Conciliador")
    instalar(exe(tmp_path), base, lambda e, b: "x.lnk", versao="1.0.9")
    chamadas = []
    r = instalar(exe(tmp_path, "novo/conciliador.exe", b"EXE-v2"), base, lambda e, b: chamadas.append(1), versao="1.0.10")
    assert r["acao"] == "atualizada" and not chamadas
    assert open(os.path.join(base, "conciliador.exe"), "rb").read() == b"EXE-v2"


def test_versao_mais_antiga_nao_faz_downgrade(tmp_path):
    base = str(tmp_path / "Conciliador")
    instalar(exe(tmp_path, conteudo=b"NOVO"), base, lambda e, b: "x.lnk", versao="2.0.0")
    r = instalar(exe(tmp_path, "velho/conciliador.exe", b"VELHO"), base, lambda e, b: "x.lnk", versao="1.5.0")
    assert r["acao"] == "ok" and open(os.path.join(base, "conciliador.exe"), "rb").read() == b"NOVO"


def test_rodando_a_copia_instalada_nao_faz_nada(tmp_path):
    base = str(tmp_path / "Conciliador")
    instalar(exe(tmp_path), base, lambda e, b: "x.lnk")
    r = instalar(os.path.join(base, "conciliador.exe"), base, lambda e, b: 1 / 0)
    assert r["acao"] == "ok"


def test_falha_no_atalho_nao_derruba_a_instalacao(tmp_path):
    def quebra(e, b):
        raise RuntimeError("PowerShell bloqueado")

    r = instalar(exe(tmp_path), str(tmp_path / "C"), quebra)
    assert r["acao"] == "primeira" and any("PowerShell bloqueado" in m for m in r["msgs"])


def test_falha_ao_copiar_vira_erro_sem_excecao(tmp_path):
    r = instalar(str(tmp_path / "nao_existe.exe"), str(tmp_path / "C"), lambda e, b: "x")
    assert r["acao"] == "erro" and "Não consegui instalar" in r["msgs"][0]


def test_pasta_base_em_desenvolvimento_e_override(tmp_path, monkeypatch):
    monkeypatch.delenv("CONCILIADOR_HOME", raising=False)
    assert instalador.pasta_base() == os.getcwd()  # sem .exe congelado não instala
    assert instalador.garantir()["acao"] == "ignorada"
    monkeypatch.setenv("CONCILIADOR_HOME", str(tmp_path))
    assert instalador.pasta_base() == str(tmp_path)
