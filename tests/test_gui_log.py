"""Log de erros da janela: rotativo e sem caminhos completos (não precisa de display)."""
import pytest

gui = pytest.importorskip("conciliador.gui")


def test_sem_caminhos_reduz_ao_nome_do_arquivo():
    t = gui._sem_caminhos('File "C:\\Users\\Maria\\Documentos\\vendas março.xls" e C:/dados/rec.csv falhou')
    assert "Maria" not in t and "C:" not in t
    assert "rec.csv" in t


def test_registrar_erro_rotaciona(tmp_path, monkeypatch):
    monkeypatch.setattr(gui.config, "pasta_app", lambda: str(tmp_path))
    monkeypatch.setattr(gui, "_LOG_ERRO", None)
    for _ in range(3):
        gui.registrar_erro("x" * 600_000 + " C:\\segredo\\arq.xlsx")
    nomes = sorted(p.name for p in tmp_path.iterdir())
    assert "erro.log" in nomes and "erro.log.1" in nomes
    assert "segredo" not in (tmp_path / "erro.log").read_text(encoding="utf-8")
    gui._LOG_ERRO.close()
