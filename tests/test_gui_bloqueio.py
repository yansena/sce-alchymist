"""Remover/nova conciliação ficam travados durante leitura e processamento (precisa de display; pula sem)."""
import pytest

gui = pytest.importorskip("conciliador.gui")


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("CONCILIADOR_HOME", str(tmp_path))
    try:
        a = gui.App({}, {"msgs": []})
    except Exception as e:  # noqa: BLE001 — sem display
        pytest.skip(f"sem display: {e}")
    yield a
    a.destroy()


@pytest.mark.parametrize("estado,trecho", [("_rodando", "processamento"), ("_lendo", "leitura")])
def test_recusa_enquanto_ocupado(app, estado, trecho):
    chamadas = []
    app.sess.limpar = lambda: chamadas.append("limpar")
    app.sess.remover = lambda *a: chamadas.append("remover")
    app.sess.remover_extrato = lambda *a: chamadas.append("remover_extrato")
    setattr(app, estado, True if estado == "_rodando" else 1)
    app.remover("varejo")
    app.remover_extrato("x")
    app.nova()
    assert chamadas == []
    assert trecho in app.aviso_lbl.cget("text")
    app.atualizar()
    assert not app.btn_pasta.ativo and not any(b.ativo for b in app._botoes_edicao)


def test_libera_quando_livre(app):
    app.atualizar()
    assert app.btn_pasta.ativo and all(b.ativo for b in app._botoes_edicao)
